"""Bounded non-AI observations. Findings are warnings, never a PII-free assertion."""
import re
from uuid import uuid4
from django.utils import timezone
from django.db import transaction
from . import models as m, service, reporting, delegation, private_storage
from .evidence import Invalid, string
from .views import api, document
from .bulk_intake import writes

RULES='content-risk/1'
LIMITS=dict(characters=1_000_000,findings=1000)
PATTERNS=(('email_address',r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b'),
    ('possible_phone_or_identifier',r'(?<!\w)(?:\+234[ -]?\d[\d -]{8,12}\d|0[789]\d{9}|\d{11})(?!\w)'),
    ('possible_credential',r'\b(?:api[_ -]?key|password|secret|access[_ -]?token)\s*[:=]\s*["\x27]?[^\s,"\x27}]{6,}'),
    ('suspicious_instruction',r'\b(?:ignore (?:all |the )?(?:previous|prior|system) instructions|reveal (?:the |your )?system prompt|disable (?:the )?(?:security|safety) checks)\b'))


def analyse(chunks,metadata=None):
    findings=[];used=0;truncated=False
    for locator,text in chunks:
        remaining=LIMITS['characters']-used
        if remaining<=0: truncated=True;break
        scanned=text[:remaining];used+=len(scanned)
        if len(scanned)<len(text): truncated=True
        for kind,pattern in PATTERNS:
            for match in re.finditer(pattern,scanned,re.I):
                if len(findings)>=LIMITS['findings']: truncated=True;break
                ref=dict(kind=kind,locator=locator,start=match.start(),end=match.end())
                findings.append(dict(id=service.digest(service.canonical(ref).encode()),**ref,preview='[VALUE WITHHELD]'))
    warnings=list((metadata or {}).get('warnings',[]))
    limited=truncated or not chunks or not any(t.strip() for _,t in chunks) or bool(warnings) or bool((metadata or {}).get('requires_visual_review'))
    return dict(rules_version=RULES,findings=findings,coverage='limited' if limited else 'extracted_text_only',
        characters_checked=used,truncated=truncated,requires_review=bool(findings) or limited,
        limitations=['Deterministic patterns only; names, context, hidden images, handwriting and all sensitive identifiers are not comprehensively detected.',
            'No general prompt-injection protection or PII-free/compliance guarantee is provided.'],extraction_warnings=warnings)


def observe(source,chunks,metadata=None):
    field='evidence' if isinstance(source,m.Evidence) else 'deliverable'
    sha=source.digest if field=='evidence' else source.sha256
    payload=analyse(chunks,metadata);fingerprint=service.digest(service.canonical(dict(sha256=sha,chunks=chunks,rules=RULES,metadata=metadata)).encode())
    row=m.ContentRiskObservation.objects.filter(**{field:source},fingerprint=fingerprint,rules_version=RULES).order_by('-created_at').first()
    if row and (row.payload!=payload or row.sha256!=sha): raise service.Conflict('Stored content observations failed integrity checks')
    return row or m.ContentRiskObservation.objects.create(**{field:source},sha256=sha,rules_version=RULES,fingerprint=fingerprint,payload=payload)


def evidence_observation(version,rows=None):
    chunks=list(rows) if rows is not None else list(m.Exhibit.objects.filter(version=version).order_by('pk').values_list('locator','body'))
    extraction=m.EvidenceExtraction.objects.filter(evidence=version,sha256=version.digest).first()
    return observe(version,chunks,extraction.metadata if extraction else getattr(rows,'metadata',None))


def observation_for(request,oid):
    if delegation.current(): raise PermissionError('Content-risk review requires native customer authority')
    member=reporting.member(request)
    from django.db.models import Q
    row=m.ContentRiskObservation.objects.select_related('evidence__case','deliverable__engagement__handoff__report').filter(pk=oid).filter(
        Q(evidence__case__workspace=str(member.workspace_id))|Q(deliverable__engagement__handoff__report__workspace=member.workspace)).first()
    if not row: raise service.Missing('Content-risk observation unavailable')
    return row


def current(row):
    if row.evidence_id:
        private_storage.evidence_bytes(row.evidence,str(row.evidence.case.workspace))
        actual=evidence_observation(row.evidence)
    else:
        from .auditor import clean
        clean(row.deliverable)
        actual=m.ContentRiskObservation.objects.filter(deliverable=row.deliverable).order_by('-created_at','-pk').first()
    if not actual or actual.pk!=row.pk or actual.rules_version!=RULES: raise service.Conflict('Content or detector observations changed; refresh before review')


def lineage_authors(row):
    authors=set();seen=set()
    for _ in range(20):
        if row.pk in seen: raise service.Conflict('Invalid redaction provenance cycle')
        seen.add(row.pk)
        authors.add(row.evidence.actor if row.evidence_id else 'user:'+str(row.deliverable.uploaded_by_id))
        parent=m.RedactedDerivative.objects.select_related('source__evidence','source__deliverable').filter(evidence_id=row.evidence_id).first() if row.evidence_id else None
        if not parent: return authors
        authors.add('user:'+str(parent.created_by_id));row=parent.source
    raise service.Conflict('Redaction provenance exceeds 20 generations')


def evidence_provenance(version):
    parent=m.RedactedDerivative.objects.select_related('source__evidence','source__deliverable').filter(evidence=version).first()
    if not parent: return None,set()
    actors=lineage_authors(parent.source)|{'user:'+str(parent.created_by_id)}
    if parent.approved_by_id: actors.add('user:'+str(parent.approved_by_id))
    return dict(derivative_id=str(parent.pk),source_observation_id=str(parent.source_id),source_sha256=parent.source.sha256,
        source_evidence_id=parent.source.evidence_id,source_deliverable_id=str(parent.source.deliverable_id) if parent.source.deliverable_id else None,
        approved_by_user_id=parent.approved_by_id,approved_at=parent.approved_at.isoformat() if parent.approved_at else None),actors


def data(row):
    latest=row.decisions.order_by('-revision').first()
    return dict(id=str(row.pk),evidence_id=row.evidence_id,deliverable_id=str(row.deliverable_id) if row.deliverable_id else None,
        sha256=row.sha256,fingerprint=row.fingerprint,**row.payload,revision=latest.revision if latest else 0,
        decision=latest.outcome if latest else 'unreviewed',history=list(row.decisions.order_by('revision').values('revision','outcome','reason','reviewer_id','created_at')),
        derivatives=[dict(id=str(d.pk),evidence_id=d.evidence_id,assessment_id=d.evidence.case_id,sha256=d.evidence.digest,approved_at=d.approved_at,approved_by_user_id=d.approved_by_id) for d in row.redactedderivative_set.select_related('evidence').order_by('created_at')])


def event(request,resource,action):
    m.AccessEvent.objects.create(workspace=request.principal['workspace'],actor=request.principal['actor'],resource=resource,operation=action)


@api('GET','POST')
def evidence(request,case,eid):
    if delegation.current(): raise PermissionError('Content-risk review requires native customer authority')
    reporting.member(request)
    row=m.Evidence.objects.select_related('case').filter(pk=eid,case_id=case['id']).first()
    if not row: raise service.Missing('Evidence unavailable')
    private_storage.evidence_bytes(row,case['workspace'])
    if row.status not in service.PROCESSED: raise service.Conflict('Wait for document processing')
    result=evidence_observation(row)
    if request.method=='POST': event(request,'content-risk/'+str(result.pk),'content_risk_refreshed')
    return data(result)


@api('GET','POST')
def review(request,oid):
    row=observation_for(request,oid)
    if request.method=='GET': return data(row)
    reporting.reviewer(request);current(row);body=document(request)
    if set(body)!={'base_revision','fingerprint','outcome','reason','inspected_original'} or body['inspected_original'] is not True: raise Invalid('Review the original and send base_revision, fingerprint, outcome, reason, inspected_original:true')
    if type(body['base_revision']) is not int or body['base_revision']!=data(row)['revision'] or body['fingerprint']!=row.fingerprint: raise service.Conflict('Review the current content observations')
    if request.principal['actor'] in lineage_authors(row): raise PermissionError('Independent content-risk reviewer required across the source lineage')
    if body['outcome'] not in ('cleared','needs_redaction','restricted'): raise Invalid('Use cleared, needs_redaction or restricted')
    from django.db import IntegrityError
    try:
        with transaction.atomic():
            m.ContentRiskDecision.objects.create(observation=row,revision=body['base_revision']+1,outcome=body['outcome'],reason=string(body['reason'],'review rationale',2000),reviewer=request.user)
    except IntegrityError: raise service.Conflict('Content-risk decision changed; refresh before reviewing') from None
    event(request,'content-risk/'+str(row.pk),'content_risk_reviewed');return data(row)


@writes
@api('POST')
def redact(request,oid):
    row=observation_for(request,oid);member=reporting.member(request);current(row)
    if member.role=='viewer': raise PermissionError('Contributor or reviewer required')
    body=document(request)
    if set(body)!={'fingerprint','finding_ids','manual_ranges','assessment_id','reason'} or body['fingerprint']!=row.fingerprint: raise Invalid('Send current fingerprint, finding_ids, manual_ranges, assessment_id and reason')
    reason=string(body['reason'],'redaction reason',2000)
    if row.evidence_id:
        version=row.evidence;case=version.case
        if body['assessment_id']!=case.pk: raise Invalid('Derivative must use the source assessment')
        chunks=list(m.Exhibit.objects.filter(version=version).order_by('pk').values_list('locator','body'))
    else:
        from .auditor import clean
        from .evidence import extract
        case=m.Assessment.objects.filter(pk=body['assessment_id'],workspace=request.principal['workspace']).first()
        if not case: raise service.Missing('Target assessment unavailable')
        raw=clean(row.deliverable)
        if row.deliverable.filename.lower().endswith('.json'):
            import json
            chunks=[('line:1',service.canonical(json.loads(raw.decode('utf-8-sig'))))]
        else: _,chunks=extract(row.deliverable.filename,raw,{})
    ids=body['finding_ids'];manual=body['manual_ranges']
    if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids) or not isinstance(manual,list) or len(ids)+len(manual)>1000: raise Invalid('Provide up to 1000 unique findings/manual ranges')
    known={f['id']:f for f in row.payload['findings']}
    if set(ids)-known.keys(): raise Invalid('Unknown finding ID')
    ranges=[{k:known[i][k] for k in ('locator','start','end')} for i in ids]
    ranges+=manual
    if not ranges: raise Invalid('Select a redaction range')
    texts=dict(chunks)
    for r in ranges:
        if not isinstance(r,dict) or set(r)!={'locator','start','end'} or not isinstance(r['locator'],str) or r['locator'] not in texts or type(r['start']) is not int or type(r['end']) is not int or not 0<=r['start']<r['end']<=len(texts[r['locator']]): raise Invalid('Invalid exact extracted-text range')
    output=[]
    for loc,text in chunks:
        spans=sorted((r['start'],r['end']) for r in ranges if r['locator']==loc);merged=[]
        for start,end in spans:
            if merged and start<=merged[-1][1]: merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else: merged.append((start,end))
        for start,end in reversed(merged): text=text[:start]+'[REDACTED]'+text[end:]
        output.append('['+loc+']\n'+text)
    raw=('REDACTED EXTRACTED-TEXT DERIVATIVE\nSource SHA-256: '+row.sha256+'\nLayout/images are not reproduced. Human review required.\n\n'+'\n\n'.join(output)).encode()
    from .db import queries
    result=service.upload(queries,request.principal,{k:getattr(case,k) for k in ('id','entity','application','environment','start','end','control')},'redacted-'+uuid4().hex+'.txt',raw)
    derived=m.RedactedDerivative.objects.create(source=row,evidence_id=result['id'],ranges=dict(reason=reason,ranges=ranges),created_by=request.user)
    event(request,'redacted-derivatives/'+str(derived.pk),'redacted_derivative_created')
    return dict(id=str(derived.pk),evidence_id=result['id'],status=result['status'],requires_independent_approval=True,source_sha256=row.sha256)


@api('POST')
def approve_derivative(request,did):
    reporting.reviewer(request)
    if delegation.current(): raise PermissionError('Native customer authority required')
    derived=m.RedactedDerivative.objects.select_related('evidence__case','source__evidence','source__deliverable').filter(pk=did,evidence__case__workspace=request.principal['workspace']).first()
    if not derived: raise service.Missing('Derivative unavailable')
    current(derived.source);body=document(request)
    if set(body)!={'sha256','reason','inspected_derivative'} or body['inspected_derivative'] is not True or body['sha256']!=derived.evidence.digest: raise Invalid('Inspect the exact derivative and send sha256, reason, inspected_derivative:true')
    if derived.created_by_id==request.user.pk or request.principal['actor'] in lineage_authors(derived.source): raise PermissionError('Independent derivative approval required across the source lineage')
    if derived.approved_at: raise service.Conflict('Derivative already approved')
    private_storage.evidence_bytes(derived.evidence,request.principal['workspace'])
    obs=evidence_observation(derived.evidence)
    ensure_shareable(obs)
    derived.approved_by=request.user;derived.approved_at=timezone.now();derived.approval_reason=string(body['reason'],'approval rationale',2000);derived.save()
    event(request,'redacted-derivatives/'+str(derived.pk),'redacted_derivative_approved');return dict(id=str(derived.pk),approved_at=derived.approved_at)


def ensure_shareable(row):
    if row.rules_version!=RULES: raise service.Conflict('Refresh content-risk observations before external sharing')
    latest=row.decisions.order_by('-revision').first()
    if (row.payload['requires_review'] and (not latest or latest.outcome!='cleared')) or latest and latest.outcome!='cleared':
        raise service.Conflict('Unresolved content risks require independent customer clearance or a separately approved redacted derivative')


def check_evidence(version,verify_bytes=True):
    # Scanner transitions update the database, not every caller's cached FK.
    # Always use the current storage state for either release or denial.
    version=m.Evidence.objects.select_related('case','blob').get(pk=version.pk,case__workspace=version.case.workspace)
    if verify_bytes:
        private_storage.evidence_bytes(version,str(version.case.workspace))
        row=evidence_observation(version)
    else:
        # Navigation metadata is not a content download. A later security hold
        # must still allow the recipient to see its historical engagement.
        row=m.ContentRiskObservation.objects.filter(evidence=version).order_by('-created_at','-pk').first()
        if not row: row=evidence_observation(version)
        if row.sha256!=version.digest: raise service.Conflict('Content-risk source digest changed')
    ensure_shareable(row)
    derivative=m.RedactedDerivative.objects.filter(evidence=version).first()
    if derivative and not derivative.approved_at: raise service.Conflict('Redacted derivative needs independent approval before external sharing')


def check_report(report,verify_bytes=True):
    for ref in report.snapshot['evidence']:
        version=m.Evidence.objects.select_related('case').get(pk=ref['id'],case__workspace=str(report.workspace_id))
        check_evidence(version,verify_bytes)
