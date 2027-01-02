"""Bounded official-source monitoring. Hash changes require human impact review."""
from datetime import timedelta
import json
import re
import subprocess
import sys
from pathlib import Path
import http.client
from urllib.parse import urlsplit
from django.db import transaction
from django.utils import timezone
from . import models as m, service, incident_controls
from .operational_records import member, owner, pagination
from .evidence import Invalid, string, LIMIT
from .views import api, document

HOSTS={'ndpc.gov.ng','www.ndpc.gov.ng','cbn.gov.ng','www.cbn.gov.ng','nfiu.gov.ng','www.nfiu.gov.ng','fintrac-canafe.canada.ca','www.fintrac-canafe.canada.ca'}


def source_url(value):
    value=string(value,'official source URL',1500)
    try:
        u=urlsplit(value)
        if u.scheme!='https' or u.hostname not in HOSTS or u.port not in (None,443) or u.username or u.password or u.fragment or u.query or not u.path.startswith('/'):
            raise ValueError()
    except ValueError: raise Invalid('Use an approved official regulator HTTPS URL without credentials, query or fragment') from None
    return value


def fetch(url):
    # A process deadline also bounds DNS, TLS and slow HTTP headers/body reads.
    try:
        result=subprocess.run([sys.executable,"-I",str(Path(__file__).with_name("regulatory_fetch.py")),source_url(url)],
            capture_output=True,timeout=20,check=True)
        output=json.loads(result.stdout)
        if set(output)!={"sha256","size"} or not isinstance(output["sha256"],str) or not re.fullmatch("[0-9a-f]{64}",output["sha256"]) or type(output["size"]) is not int or not 1<=output["size"]<=LIMIT:
            raise ValueError()
        return output["sha256"],output["size"]
    except (OSError,subprocess.SubprocessError,ValueError,TypeError):
        raise OSError("source_fetch_failed") from None


def audit(watch,actor,action):
    m.AccessEvent.objects.create(workspace=str(watch.workspace_id),actor=actor,resource='regulatory-watches/'+str(watch.pk),operation=action)


def impact_data(value):
    return dict(id=str(value.pk),source_sha256=value.source_sha256,what_changed=value.what_changed,why_it_matters=value.why_it_matters,recommended_action=value.recommended_action,impact=value.impact,deadline=value.deadline,control_ids=value.control_ids,reviewed_by=value.reviewed_by_id,created_at=value.created_at)


def serialise(row):
    review=row.impact_reviews.order_by("-created_at").first()
    current=review and review.source_sha256==row.last_sha256
    return dict(impact_review=impact_data(review) if current else None,impact_review_stale=bool(review and not current),id=str(row.pk),url=row.url,title=row.title,control_ids=row.control_ids,owner_user_id=row.owner_id,active=row.active,
        checked_at=row.checked_at,last_error=row.last_error,last_sha256=row.last_sha256,
        observations=list(row.observations.order_by('-pk').values('id','previous_sha256','sha256','size','change_record_id','created_at')[:100]))


@api('GET','POST')
def collection(request):
    member(request,review=True)
    wid=request.principal['workspace']
    if request.method=='GET':
        limit,offset=pagination(request)
        qs=m.RegulatoryWatch.objects.filter(workspace_id=wid).order_by('created_at','pk')
        return dict(count=qs.count(),watches=[serialise(r) for r in qs[offset:offset+limit]])
    body=document(request)
    if set(body)!={'url','title','control_ids','owner_user_id'}: raise Invalid('Send url, title, control_ids and owner_user_id')
    url=source_url(body['url']);controls=body['control_ids']
    if not isinstance(controls,list) or len(controls)>29 or any(not isinstance(c,str) for c in controls) or len(set(controls))!=len(controls) or set(controls)-set(m.Control.objects.values_list('pk',flat=True)): raise Invalid('Use distinct known control IDs')
    if m.RegulatoryWatch.objects.filter(workspace_id=wid,url=url).exists(): raise service.Conflict('Source watch already exists')
    row=m.RegulatoryWatch.objects.create(workspace_id=wid,url=url,title=string(body['title'],'watch title',200),control_ids=controls,owner=owner(wid,body['owner_user_id']),created_by=request.user)
    audit(row,request.principal['actor'],'created')
    return serialise(row)


@api('GET','PATCH')
def detail(request,wid):
    member(request,review=True)
    row=m.RegulatoryWatch.objects.filter(pk=wid,workspace_id=request.principal['workspace']).first()
    if not row: raise service.Missing('Source watch unavailable')
    if request.method=='PATCH':
        body=document(request)
        if not body or set(body)-{'active','owner_user_id'} or 'active' in body and type(body['active']) is not bool: raise Invalid('Send boolean active and/or owner_user_id')
        if 'active' in body: row.active=body['active']
        if 'owner_user_id' in body: row.owner=owner(row.workspace_id,body['owner_user_id'])
        row.save(update_fields=['active','owner']);audit(row,request.principal['actor'],'watch_updated')
    return serialise(row)


def check_watch(identifier):
    row=m.RegulatoryWatch.objects.select_related('workspace').filter(pk=identifier,active=True,workspace__state='active').first()
    if not row: return 'skipped'
    incident_controls.require('jobs',row.workspace_id)
    # Network work stays outside the transaction; recheck closure, pause and baseline before publishing.
    baseline=row.last_sha256
    try: digest,size=fetch(row.url)
    except (OSError,http.client.HTTPException,ValueError):
        with transaction.atomic():
            current=m.RegulatoryWatch.objects.select_for_update().get(pk=identifier)
            if current.active and current.workspace.state=='active' and not incident_controls.paused('jobs',current.workspace_id):
                current.checked_at=timezone.now();current.last_error='source_fetch_failed';current.save(update_fields=['checked_at','last_error']);audit(current,'system','check_failed')
        return 'failed'
    with transaction.atomic():
        row=m.RegulatoryWatch.objects.select_related('workspace').select_for_update().get(pk=identifier)
        if not row.active or row.workspace.state!='active' or row.last_sha256!=baseline or incident_controls.paused('jobs',row.workspace_id): return 'skipped'
        row.checked_at=timezone.now();row.last_error=''
        if digest!=baseline:
            observation=m.RegulatoryObservation.objects.create(watch=row,previous_sha256=baseline,sha256=digest,size=size)
            if baseline:
                from .operational_records import owner as active_owner
                try: active_owner(row.workspace_id,row.owner_id)
                except Invalid: raise service.Conflict('Assign a current working owner before monitoring')
                work=m.OperationalRecord.objects.create(workspace=row.workspace,kind='regulatory_change',reference='source-change-'+str(observation.pk),owner=row.owner,due_date=timezone.localdate()+timedelta(days=7),created_by=row.created_by,revision=1)
                payload=dict(data=dict(watch_id=str(row.pk),previous_sha256=baseline,sha256=digest,control_ids=row.control_ids,impact='pending',impact_reason='Human relevance and legal interpretation review required',action_reference='Pending reviewer action'),
                    citations=[],owner_user_id=row.owner_id,due_date=work.due_date.isoformat(),deadline_basis='Internal seven-day triage target; not a statutory deadline',reason='Official URL content hash changed')
                m.OperationalRecordVersion.objects.create(record=work,revision=1,payload=payload,sha256=service.digest(service.canonical(payload).encode()),actor=row.created_by)
                observation.change_record=work;observation.save(update_fields=['change_record'])
            audit(row,'system','change_detected' if baseline else 'baseline_recorded')
        row.last_sha256=digest;row.save(update_fields=['last_sha256','last_error','checked_at'])
        return 'unchanged' if digest==baseline else 'changed' if baseline else 'baseline'


@api("POST")
def check_now(request,wid):
    member(request,review=True)
    row=m.RegulatoryWatch.objects.filter(pk=wid,workspace_id=request.principal["workspace"]).first()
    if not row:raise service.Missing("Source watch unavailable")
    if not row.active:raise service.Conflict("Resume this watch before checking")
    check_watch(row.pk);row.refresh_from_db();return serialise(row)


@api("POST")
def review_impact(request,wid):
    member(request,review=True)
    row=m.RegulatoryWatch.objects.filter(pk=wid,workspace_id=request.principal["workspace"]).first()
    if not row:raise service.Missing("Source watch unavailable")
    body=document(request)
    if not row.last_sha256 or body.get("source_sha256")!=row.last_sha256:raise service.Conflict("Check and inspect the current source before recording impact")
    impact=body.get("impact")
    if impact not in ("low","medium","high","critical"):raise Invalid("Select an impact")
    controls=body.get("control_ids",[])
    if not isinstance(controls,list) or any(not isinstance(c,str) for c in controls) or set(controls)-set(m.Control.objects.values_list("pk",flat=True)):raise Invalid("Select known controls")
    from .evidence import iso_day
    review=m.RegulatoryImpactReview.objects.create(watch=row,source_sha256=row.last_sha256,what_changed=string(body.get("what_changed"),"what changed",4000),why_it_matters=string(body.get("why_it_matters"),"business impact",4000),recommended_action=string(body.get("recommended_action"),"recommended action",4000),impact=impact,deadline=iso_day(body["deadline"]) if body.get("deadline") else None,control_ids=controls,reviewed_by=request.user)
    audit(row,request.principal["actor"],"impact_reviewed")
    return impact_data(review)
