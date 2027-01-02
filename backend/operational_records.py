"""Versioned privacy operations; no automatic legal deadlines or compliance decisions."""
from datetime import date, timedelta
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from . import models as m, service, workspaces, delegation, private_storage, notifications
from .evidence import Invalid, string, iso_day
from .planning import uid, freeze
from .views import api, document

KINDS={"data_subject_request","consent","privacy_incident","regulatory_change"}
FIELDS={
    "data_subject_request":{"subject_reference","request_type","received_on","identity_verified","identity_check_reference","disposition","responded_on"},
    "consent":{"subject_reference","notice_version","purpose","declared_state","granted_on","withdrawn_on","expires_on"},
    "privacy_incident":{"incident_reference","occurred_on","aware_on","authority_notice","authority_reason","authority_due_on","authority_sent_on","subject_notice","subject_reason","subject_due_on","subject_sent_on","containment_reference","resolution_reference"},
    "regulatory_change":{"watch_id","previous_sha256","sha256","control_ids","impact","impact_reason","action_reference"},
}
CHOICES={"request_type":{"access","rectification","erasure","restriction","portability","objection","other"},
    "disposition":{"pending","fulfilled","partially_fulfilled","refused"},"declared_state":{"granted","withdrawn","expired"},
    "authority_notice":{"pending","required","not_required"},"subject_notice":{"pending","required","not_required"},
    "impact":{"pending","relevant","not_relevant","uncertain"}}
NULL_DATES={"responded_on","withdrawn_on","expires_on","authority_due_on","authority_sent_on","subject_due_on","subject_sent_on"}


def member(request,write=False,review=False):
    if delegation.current(): raise PermissionError("Privacy operations require native workspace membership")
    row=workspaces.member(request.user,uid(request.principal['workspace']))
    if row.role=='viewer' or review and row.role not in notifications.REVIEW_ROLES:
        raise PermissionError("Privacy operations require a working member; reviews require a reviewer")
    return row


def owner(wid,value):
    if type(value) is not int: raise Invalid("owner_user_id must be an integer")
    row=notifications.members(wid).filter(user_id=value,role__in=notifications.WORK_ROLES).first()
    if not row: raise Invalid("Owner must be an active verified working member")
    return row.user


def query(request):
    row=member(request)
    qs=m.OperationalRecord.objects.filter(workspace=row.workspace)
    return qs if row.role in notifications.REVIEW_ROLES else qs.filter(Q(owner=request.user)|Q(created_by=request.user))


def get(request,rid):
    row=query(request).filter(pk=rid).first()
    if not row: raise service.Missing("Operational record unavailable")
    return row


def pagination(request,allowed=()):
    if set(request.GET)-{'limit','offset',*allowed}: raise Invalid("Unknown query parameter")
    try: limit,offset=int(request.GET.get('limit',50)),int(request.GET.get('offset',0))
    except ValueError: raise Invalid("Use integer pagination") from None
    if not 1<=limit<=100 or not 0<=offset<=1000000: raise Invalid("Use limit 1..100 and offset 0..1000000")
    return limit,offset


def data(kind,raw):
    if not isinstance(raw,dict) or set(raw)!=FIELDS[kind]: raise Invalid("Send exactly the documented fields for "+kind)
    result={}
    for key,value in raw.items():
        if key=='identity_verified':
            if type(value) is not bool: raise Invalid("identity_verified must be boolean")
        elif key=='control_ids':
            if not isinstance(value,list) or len(value)>29 or any(not isinstance(c,str) for c in value) or len(set(value))!=len(value) or set(value)-set(m.Control.objects.values_list('pk',flat=True)):
                raise Invalid("Use distinct catalogue control IDs")
        elif key in NULL_DATES and value is None: pass
        elif key.endswith('_on'): value=iso_day(value)
        elif key in CHOICES:
            if not isinstance(value,str) or value not in CHOICES[key]: raise Invalid("Invalid "+key)
        elif key=='watch_id': value=str(uid(value))
        elif key in ('sha256','previous_sha256'):
            import re
            if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value): raise Invalid("Use a SHA-256 hash")
        else: value=string(value,key,2000 if key.endswith('reason') else 200)
        result[key]=value
    today=timezone.localdate().isoformat()
    for key in ('received_on','responded_on','granted_on','withdrawn_on','occurred_on','aware_on','authority_sent_on','subject_sent_on'):
        if result.get(key) and result[key]>today: raise Invalid("Event dates cannot be in the future")
    for before,after in (('received_on','responded_on'),('granted_on','withdrawn_on'),('granted_on','expires_on'),('occurred_on','aware_on'),('aware_on','authority_sent_on'),('aware_on','subject_sent_on')):
        if result.get(before) and result.get(after) and result[before]>result[after]: raise Invalid("Event chronology differs")
    if kind=='consent':
        if result['declared_state']=='withdrawn' and not result['withdrawn_on']: raise Invalid("Withdrawn consent needs its withdrawal date")
        if result['declared_state']=='granted' and result['withdrawn_on']: raise Invalid("Granted consent cannot have a withdrawal date")
        if result['declared_state']=='expired' and (not result['expires_on'] or result['expires_on']>today): raise Invalid("Expired consent needs a past expiry")
    if kind=='privacy_incident':
        for who in ('authority','subject'):
            if result[who+'_notice']!='required' and (result[who+'_sent_on'] or result[who+'_due_on']): raise Invalid('Resolve the notification requirement before recording its deadline or sending')
    return result


def citations(wid,raw):
    if not isinstance(raw,list) or len(raw)>50: raise Invalid("Supply up to 50 evidence citations")
    refs=[];seen=set();total=0
    for ref in raw:
        if not isinstance(ref,dict) or set(ref)!={'version','locator'}: raise Invalid("Citation needs version and locator")
        eid=string(ref['version'],'evidence version',64); loc=string(ref['locator'],'locator',300)
        if (eid,loc) in seen: raise Invalid("Duplicate evidence citation")
        v=m.Evidence.objects.select_related('blob').filter(pk=eid,case__workspace=str(wid)).first()
        if not v: raise service.Missing("Evidence unavailable")
        if v.status not in service.PROCESSED or not v.blob_id: raise service.Conflict("Use processed, scanned evidence")
        total+=v.blob.size
        if total>50*1024*1024: raise Invalid("Citation originals exceed 50 MiB")
        private_storage.evidence_bytes(v,str(wid))
        exhibit=m.Exhibit.objects.filter(version=v,locator=loc).first()
        if not exhibit: raise Invalid("Citation locator unavailable")
        refs.append(dict(version=eid,locator=loc,sha256=v.digest,exhibit_sha256=service.digest(exhibit.body.encode()),scan_revision=v.blob.scan_revision))
        seen.add((eid,loc))
    return refs


def intact(v):
    if service.digest(service.canonical(v.payload).encode())!=v.sha256: raise service.Conflict("Operational snapshot integrity changed")


def current_support(row,v):
    intact(v)
    actual=citations(row.workspace_id,[{k:r[k] for k in ('version','locator')} for r in v.payload['citations']])
    if actual!=v.payload['citations']: raise service.Conflict("Evidence support changed; revise and review")


def audit(request,row,action):
    m.AccessEvent.objects.create(workspace=str(row.workspace_id),actor=request.principal['actor'],resource='operational-records/'+str(row.pk),operation=action)


def event(request,row,action,reason):
    m.OperationalRecordEvent.objects.create(record=row,revision=row.revision,action=action,reason=reason,actor=request.user)
    audit(request,row,action)


def serialise(row,history=False):
    v=row.versions.get(revision=row.revision); intact(v)
    result=dict(id=str(row.pk),kind=row.kind,reference=row.reference,revision=row.revision,status=row.status,
        owner_user_id=row.owner_id,due_date=row.due_date,payload=v.payload,sha256=v.sha256,created_at=row.created_at,
        legal_approval='pending',compliance_status_changed=False)
    if row.kind=='consent':
        d=v.payload['data']
        result['effective_declared_state']='expired' if d['declared_state']=='granted' and d['expires_on'] and d['expires_on']<=timezone.localdate().isoformat() else d['declared_state']
    if row.status=='closed':
        try: current_support(row,v)
        except (service.Conflict,service.Gone,service.Missing,Invalid,PermissionError): result['status']='stale'
    if history:
        for x in row.versions.all(): intact(x)
        result['versions']=[dict(revision=x.revision,payload=x.payload,sha256=x.sha256,actor_user_id=x.actor_id,created_at=x.created_at) for x in row.versions.order_by('revision')]
        result['events']=list(row.events.order_by('pk').values('revision','action','reason','actor_id','created_at'))
    return result


def revise_record(request,row,body):
    if set(body)!={'base_revision','owner_user_id','due_date','deadline_basis','data','citations','reason'}: raise Invalid("Send base_revision, owner_user_id, due_date, deadline_basis, data, citations and reason")
    if type(body['base_revision']) is not int or body['base_revision']!=row.revision: raise service.Conflict("Record revision changed")
    person=owner(row.workspace_id,body['owner_user_id']);due=iso_day(body['due_date'])
    payload=dict(data=data(row.kind,body['data']),citations=citations(row.workspace_id,body['citations']),
        owner_user_id=person.pk,due_date=due,deadline_basis=string(body['deadline_basis'],'human deadline basis',2000),reason=string(body['reason'],'revision reason',2000))
    if row.kind=='regulatory_change':
        d=payload['data']
        obs=m.RegulatoryObservation.objects.filter(watch_id=d['watch_id'],watch__workspace_id=row.workspace_id,change_record=row,sha256=d['sha256'],previous_sha256=d['previous_sha256']).first()
        if not obs or d['control_ids']!=obs.watch.control_ids: raise Invalid("Change identity must match the monitored observation")
    if row.revision and row.kind=='consent':
        previous=row.versions.get(revision=row.revision).payload
        old=previous['data']
        for key in ('subject_reference','purpose','notice_version','granted_on'):
            if old[key]!=payload['data'][key]: raise Invalid("Consent identity cannot change; record a separate consent")
        if old['declared_state'] in ('withdrawn','expired') and old['declared_state']!=payload['data']['declared_state']: raise Invalid("Do not reactivate withdrawn or expired consent")
    if row.status in ('closed','awaiting_review'):
        # Withdrawal takes effect as a declared event immediately, even for reviewed receipts.
        # It cannot be used to change identity, ownership, other dates or the reviewed deadline.
        withdrawal=(row.kind=='consent' and old['declared_state']=='granted' and payload['data']['declared_state']=='withdrawn'
            and all(old[k]==payload['data'][k] for k in old if k not in ('declared_state','withdrawn_on'))
            and all(previous[k]==payload[k] for k in ('owner_user_id','due_date','deadline_basis')))
        if not withdrawal: raise service.Conflict("Reopen or return the record before editing")
    if m.OperationalRecord.objects.filter(pk=row.pk,revision=row.revision).update(revision=F('revision')+1,owner=person,due_date=due,status='open')!=1:
        raise service.Conflict("Record revision changed")
    row.refresh_from_db()
    m.OperationalRecordVersion.objects.create(record=row,revision=row.revision,payload=payload,sha256=service.digest(service.canonical(payload).encode()),actor=request.user)
    event(request,row,'versioned',payload['reason'])
    return row


@api('GET')
def schema(request):
    member(request)
    return dict(kinds={k:sorted(v) for k,v in FIELDS.items()},choices={k:sorted(v) for k,v in CHOICES.items()},
        nullable_dates=sorted(NULL_DATES),statuses=['open','in_progress','awaiting_review','closed'],
        citation_fields=['version','locator'],deadline_policy='human-supplied; no inferred statutory deadlines')


@api('GET','POST')
def collection(request):
    member(request,write=request.method=='POST')
    if request.method=='GET':
        limit,offset=pagination(request,{'kind','status','subject_reference','audit_year'})
        qs=query(request)
        from .audit_cycles import audit_year_period
        period = audit_year_period(request)
        if period:
            qs = qs.filter(due_date__gte=period[0], due_date__lte=period[1])
        for key,allowed in (('kind',KINDS),('status',{'open','in_progress','awaiting_review','closed'})):
            if key in request.GET:
                if request.GET[key] not in allowed: raise Invalid('Invalid '+key)
                qs=qs.filter(**{key:request.GET[key]})
        if 'subject_reference' in request.GET:
            ref=string(request.GET['subject_reference'],'subject reference',200)
            qs=qs.filter(versions__revision=F('revision'),versions__payload__data__subject_reference=ref)
        return dict(count=qs.count(),records=[serialise(r) for r in qs.order_by('-created_at','pk')[offset:offset+limit]])
    body=document(request)
    if set(body)!={'kind','reference','version'} or not isinstance(body['kind'],str) or body['kind'] not in KINDS-{'regulatory_change'}: raise Invalid("Send kind, reference and version; regulatory changes come from the monitor")
    ref=string(body['reference'],'reference',100)
    if m.OperationalRecord.objects.filter(workspace_id=request.principal['workspace'],kind=body['kind'],reference=ref).exists(): raise service.Conflict("Reference already exists")
    if not isinstance(body['version'],dict): raise Invalid("version must be an object")
    row=m.OperationalRecord.objects.create(workspace_id=request.principal['workspace'],kind=body['kind'],reference=ref,owner=request.user,due_date=timezone.localdate(),created_by=request.user)
    return serialise(revise_record(request,row,body['version']))


@api('GET','POST')
def detail(request,rid):
    row=get(request,rid)
    if request.method=='POST': revise_record(request,row,document(request))
    audit(request,row,'viewed' if request.method=='GET' else 'updated')
    return serialise(row,history=True)


def ready_for_closure(row,v):
    d=v.payload['data']; refs=v.payload['citations']
    if row.kind!='regulatory_change' and not refs: raise Invalid("Closure requires supporting evidence citations")
    if row.kind=='data_subject_request' and (not d['identity_verified'] or d['disposition']=='pending' or not d['responded_on']):
        raise Invalid("Review identity verification, response disposition and response date before closure")
    if row.kind=='privacy_incident':
        for who in ('authority','subject'):
            if d[who+'_notice']=='pending': raise Invalid("Human notification decision required")
            if d[who+'_notice']=='required' and (not d[who+'_due_on'] or not d[who+'_sent_on']): raise Invalid("Required notices need a reviewed deadline and sent date")
    if row.kind=='regulatory_change':
        if d['impact'] not in ('relevant','not_relevant') or d['impact_reason']=='Human relevance and legal interpretation review required': raise Invalid("Human impact decision and reasoning required")
        if d['impact']=='relevant' and d['action_reference']=='Pending reviewer action': raise Invalid('Record the follow-up action reference before closure')


@api('POST')
def transition(request,rid):
    row=get(request,rid);body=document(request)
    if set(body)!={'base_revision','action','reason'}: raise Invalid("Send base_revision, action and reason")
    if type(body['base_revision']) is not int or body['base_revision']!=row.revision: raise service.Conflict("Record revision changed")
    action=body['action'];reason=string(body['reason'],'transition reason',2000)
    allowed={'start':({'open'},'in_progress'),'submit':({'open','in_progress'},'awaiting_review'),
        'close':({'awaiting_review'},'closed'),'return':({'awaiting_review'},'open'),'reopen':({'closed'},'open')}
    if not isinstance(action,str) or action not in allowed or row.status not in allowed[action][0]: raise service.Conflict("Invalid operational transition")
    if action in ('close','return','reopen'): member(request,review=True)
    v=row.versions.get(revision=row.revision)
    if action in ('submit','close'): current_support(row,v)
    if action=='close':
        actors=set(row.versions.values_list('actor_id',flat=True))|{row.created_by_id,row.owner_id}
        uploaders=set(m.Evidence.objects.filter(pk__in=[r['version'] for r in v.payload['citations']]).values_list('actor',flat=True))
        if request.user.pk in actors or request.principal['actor'] in uploaders: raise PermissionError("Closure requires an independent reviewer")
        ready_for_closure(row,v)
    # Bump on every transition so a delayed review can never act on an older state.
    if m.OperationalRecord.objects.filter(pk=row.pk,revision=row.revision,status=row.status).update(revision=F('revision')+1,status=allowed[action][1])!=1: raise service.Conflict("Record changed")
    row.refresh_from_db()
    m.OperationalRecordVersion.objects.create(record=row,revision=row.revision,payload=v.payload,sha256=v.sha256,actor=v.actor)
    event(request,row,action,reason)
    return serialise(row)


@api('GET')
def summary(request):
    rows=query(request)
    return dict(count=rows.count(),open=rows.exclude(status='closed').count(),overdue=rows.exclude(status='closed').filter(due_date__lt=timezone.localdate()).count(),
        awaiting_review=rows.filter(status='awaiting_review').count(),by_kind={k:rows.filter(kind=k).count() for k in sorted(KINDS)},
        note='Operational progress is separate from legal applicability and requirement decisions')


def generate_reminders(workspace=None,dry_run=False):
    today=timezone.localdate();qs=m.OperationalRecord.objects.filter(workspace__state='active').exclude(status='closed').filter(due_date__lte=today+timedelta(days=3))
    if workspace: qs=qs.filter(workspace_id=workspace)
    created=0;eligible=0
    for row in qs.iterator():
        targets=notifications.members(row.workspace_id).filter(role__in=notifications.REVIEW_ROLES).exclude(user_id=row.created_by_id) if row.status=='awaiting_review' else notifications.members(row.workspace_id).filter(user_id=row.owner_id,role__in=notifications.WORK_ROLES)
        for target in targets:
            pref=notifications.preference(row.workspace_id,target.user_id)
            if pref and not pref.deadline_reminders: continue
            eligible+=1
            key=service.digest(f'operational:{row.pk}:{row.revision}:{today}:{target.user_id}'.encode())
            if not dry_run:
                notice,new=m.Notification.objects.get_or_create(workspace_id=row.workspace_id,recipient_id=target.user_id,dedupe_key=key,
                    defaults=dict(operational_record=row,kind='operational_deadline',title='A compliance operation needs attention',
                        data=dict(record_id=str(row.pk),record_url='/v1/operational-records/'+str(row.pk),revision=row.revision,due_date=row.due_date.isoformat(),reminder_date=today.isoformat())))
                created+=int(new)
                if new and pref and pref.email_enabled: m.NotificationEmail.objects.create(notification=notice)
    return dict(eligible=eligible,created=created,dry_run=dry_run)


def deliverable(notice):
    row=notice.operational_record
    if not row or str(row.workspace_id)!=str(notice.workspace_id) or row.status=='closed' or row.revision!=notice.data.get('revision'): return False
    pref=notifications.preference(row.workspace_id,notice.recipient_id)
    target=notifications.members(row.workspace_id).filter(user_id=notice.recipient_id,role__in=notifications.WORK_ROLES).first()
    if not pref or not pref.email_enabled or not pref.deadline_reminders or not target: return False
    if notice.data.get('reminder_date')!=timezone.localdate().isoformat(): return False
    return target.role in notifications.REVIEW_ROLES and target.user_id!=row.created_by_id if row.status=='awaiting_review' else target.user_id==row.owner_id
