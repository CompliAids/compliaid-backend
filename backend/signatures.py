"""Signer-custodied keys, frozen audit signatures and report-only DPCO engagements."""
from datetime import timedelta
import io
import json
import zipfile
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db import IntegrityError
from django.http import HttpResponse
from django.utils import timezone
from . import accounts, access_grants, delegation, incident_controls, lifecycle, models as m, private_storage, reporting, security, service, signature_format as fmt
from .accounts import account_api
from .evidence import Invalid, string
from .planning import uid
from .views import api, document


def assurance(request):
    access_grants.assurance(request)
    if not request.user.is_active: raise PermissionError('Active account required')


def binding(request):
    return service.digest(fmt.encoded([request.session.session_key,request.user.get_session_auth_hash(),security.device(request.user).revision,
        str(delegation.current().pk) if delegation.current() else None]))


def audit(request,report,action):
    reporting.audit(request,report,'signing_'+action)
    security.queue_audit(request,'audit_signature_'+action,workspace=report.workspace_id)


def key_for(request,kid):
    row=m.SigningKey.objects.select_for_update().filter(pk=uid(kid),user=request.user,revoked_at=None).first()
    if not row or row.mfa_revision!=security.device(request.user).revision: raise service.Missing('Active signing key unavailable; enrol a fresh key after MFA changes')
    return row


def issue(request,purpose,payload,key=None,report=None,handoff=None):
    if m.SigningChallenge.objects.filter(actor=request.user,created_at__gte=timezone.now()-timedelta(minutes=5)).count()>=20:
        raise service.Conflict('Signing challenge limit reached; try again later')
    now=timezone.now();identity=uuid4();expires=now+timedelta(minutes=5)
    payload=dict(payload,challenge_id=str(identity),issued_at=now.isoformat(),expires_at=expires.isoformat(),algorithm='Ed25519',purpose=purpose,
        signer=dict(user_id=request.user.pk,name=request.user.first_name,email=request.user.email))
    encoded=fmt.encoded(payload)
    row=m.SigningChallenge.objects.create(pk=identity,actor=request.user,purpose=purpose,key=key,report=report,handoff=handoff,
        payload=payload,payload_sha256=fmt.digest(encoded),session_binding=binding(request),expires_at=expires)
    return dict(challenge_id=str(row.pk),payload=payload,payload_sha256=row.payload_sha256,signing_bytes_base64=fmt.b64(encoded),expires_at=expires)


def consume(request,body,purpose):
    if set(body)!={'challenge_id','signature','acknowledge_signing'} or body['acknowledge_signing'] is not True:
        raise Invalid('Send challenge_id, signature and acknowledge_signing: true')
    row=m.SigningChallenge.objects.select_for_update().filter(pk=uid(body['challenge_id']),actor=request.user,purpose=purpose).first()
    if not row: raise service.Missing('Signing challenge unavailable')
    if row.used_at or row.expires_at<=timezone.now() or row.session_binding!=binding(request): raise service.Conflict('Signing challenge expired, used or bound to another session')
    if fmt.digest(fmt.encoded(row.payload))!=row.payload_sha256: raise service.Conflict('Signing challenge integrity changed')
    public=row.payload['public_key'] if purpose=='enrol' else key_for(request,row.key_id).public_key
    try: fmt.proof(public,body['signature'],fmt.encoded(row.payload))
    except (ValueError,TypeError): raise Invalid('Signature does not verify for this exact challenge') from None
    return row


def used(challenge):
    if m.SigningChallenge.objects.filter(pk=challenge.pk,used_at=None).update(used_at=timezone.now())!=1: raise service.Conflict('Challenge already consumed')


@account_api('GET','POST')
def keys(request):
    assurance(request)
    if request.method=='GET':
        return dict(keys=list(m.SigningKey.objects.filter(user=request.user).values('id','label','public_key','fingerprint','created_at','revoked_at','revocation_reason')))
    body=document(request);challenge=consume(request,body,'enrol');p=challenge.payload
    if m.SigningKey.objects.filter(fingerprint=p['key_fingerprint']).exists(): raise service.Conflict('This public key is already registered; revoked keys cannot be reactivated')
    if m.SigningKey.objects.filter(user=request.user,revoked_at=None).count()>=10: raise service.Conflict('Revoke an unused signing key first')
    try:
        with transaction.atomic():
            row=m.SigningKey.objects.create(user=request.user,public_key=p['public_key'],fingerprint=p['key_fingerprint'],label=p['label'],mfa_revision=security.device(request.user).revision)
    except IntegrityError: raise service.Conflict('This public key is already registered') from None
    used(challenge);security.queue_audit(request,'signing_key_enrolled')
    return dict(id=str(row.pk),public_key=row.public_key,fingerprint=row.fingerprint,label=row.label)


@account_api('POST')
def key_challenge(request):
    assurance(request);body=document(request)
    if set(body)!={'public_key','label'}: raise Invalid('Send public_key and label; never send a private key')
    try: raw=fmt.raw(body['public_key'],32)
    except ValueError: raise Invalid('Use a base64-encoded raw Ed25519 public key') from None
    return issue(request,'enrol',dict(schema='compliaid-key-enrolment/1',public_key=body['public_key'],key_fingerprint=fmt.digest(raw),label=string(body['label'],'key label',100)))


@account_api('POST')
def revoke_key(request,kid):
    assurance(request);body=document(request)
    if set(body)!={'reason'}: raise Invalid('Send reason')
    row=m.SigningKey.objects.select_for_update().filter(pk=kid,user=request.user).first()
    if not row: raise service.Missing('Signing key unavailable')
    if not row.revoked_at:
        row.revoked_at=timezone.now();row.revocation_reason=string(body['reason'],'revocation reason',2000);row.save(update_fields=['revoked_at','revocation_reason'])
        m.SigningChallenge.objects.filter(key=row,used_at=None).update(used_at=timezone.now())
        security.queue_audit(request,'signing_key_revoked')
    return dict(id=str(row.pk),revoked_at=row.revoked_at)


def envelope(row):
    result=fmt.envelope(row.payload,row.public_key,row.signature)
    if result['sha256']!=row.sha256: raise service.Conflict('Stored signature digest changed')
    try: fmt.verify(result)
    except (ValueError,KeyError,TypeError): raise service.Conflict('Stored signature verification failed') from None
    if row.payload['purpose']!=row.kind or row.payload['report_id']!=str(row.report_id) or row.payload['signer']['user_id']!=row.actor_id or row.payload['key_fingerprint']!=row.key.fingerprint or row.public_key!=row.key.public_key:
        raise service.Conflict('Stored signature identity changed')
    return result


def active_signature(row):
    envelope(row)
    if row.kind=='internal' and (row.parent_id or row.handoff_id): raise service.Conflict('Invalid internal signature chain')
    if row.kind=='counter' and (not row.parent_id or row.parent.kind!='internal' or not row.handoff_id or row.payload.get('handoff_id')!=str(row.handoff_id)):
        raise service.Conflict('Invalid countersignature chain')
    if m.AuditSignatureRevocation.objects.filter(signature=row).exists() or row.key.revoked_at or not row.actor.is_active:
        raise service.Conflict('Signature or signing key is revoked/inactive')
    if not m.AccountProfile.objects.filter(user=row.actor,email_verified=True).exists(): raise service.Conflict('Signer account verification changed')
    factor=security.device(row.actor)
    if not factor or not factor.enabled or factor.revision!=row.key.mfa_revision: raise service.Conflict('Signer assurance changed')
    if row.parent_id:
        if row.parent.report_id!=row.report_id or row.payload['parent_signature_sha256']!=row.parent.sha256: raise service.Conflict('Parent signature differs')
        active_signature(row.parent)
    return row


def checked_pack(report):
    reporting.approved(report)
    if report.decision.snapshot_sha256!=report.snapshot_sha256 or not report.decision.acknowledged_limitations: raise service.Conflict('Report approval differs from the signed snapshot')
    lifecycle.active(report.workspace)
    if delegation.current():
        from .content_risk import check_report
        check_report(report)
    for ref in report.snapshot['evidence']: private_storage.require_versions(ref['assessment_id'],[ref['id']])
    pack=m.AuditPack.objects.select_related('blob','report').filter(report=report).first()
    if not pack: raise service.Conflict('Generate the approved audit pack before signing')
    data=private_storage.pack_bytes(pack)
    if len(data)!=pack.size or service.digest(data)!=pack.sha256: raise service.Conflict('Audit pack integrity changed')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info=archive.getinfo('manifest.json')
            if info.file_size>1024*1024: raise ValueError()
            if json.loads(archive.read(info))!=pack.manifest: raise ValueError()
            if pack.manifest.get('snapshot_sha256')!=report.snapshot_sha256 or pack.manifest.get('report_id')!=str(report.pk): raise ValueError()
    except (ValueError,KeyError,zipfile.BadZipFile): raise service.Conflict('Audit pack manifest integrity changed') from None
    for ref in report.snapshot['sources']:
        sha=ref['sha256'];edition=m.Edition.objects.filter(pk=sha).first()
        if not edition or service.digest(bytes(edition.original))!=sha: raise service.Conflict('Regulatory source integrity changed')
    return pack,data


def pack_fields(report):
    pack,_=checked_pack(report)
    return dict(report_id=str(report.pk),workspace_id=str(report.workspace_id),snapshot_sha256=report.snapshot_sha256,
        archive_id=str(pack.pk),archive_sha256=pack.sha256,archive_size=pack.size,manifest_sha256=fmt.digest(fmt.encoded(pack.manifest)))


def internal_authority(request,report):
    if delegation.current(): raise PermissionError('Internal signing requires native customer authority')
    reporting.reviewer(request);assurance(request)
    if report.decision.reviewed_by!=request.principal['actor'] or request.principal['actor'] in report.snapshot['approval_excluded_actors']:
        raise PermissionError('The independent named report approver must supply the internal signature')


def handoff_for(request,report,hid):
    row=m.DPCOHandoff.objects.select_related('grant','internal_signature__key','internal_signature__actor').filter(pk=uid(hid),report=report).first()
    grant=delegation.current()
    if not row or not grant or row.grant_id!=grant.pk or row.grant.grantee_id!=request.user.pk: raise service.Missing('Countersigning handoff unavailable')
    validate_handoff(grant,report);return row


def validate_handoff(grant,report=None):
    row=m.DPCOHandoff.objects.select_related('report','internal_signature__key','internal_signature__actor').filter(grant=grant).first()
    if not row: return None
    if not m.AccountProfile.objects.filter(user_id=grant.grantee_id,account_type='external_dpco').exists():
        raise PermissionError('A standalone DPCO account is required for external review')
    if m.Membership.objects.filter(user_id=grant.grantee_id,active=True).exists():
        raise PermissionError('Standalone DPCO accounts cannot hold company memberships')
    if reporting.state(row.report)!='approved': raise PermissionError('Signed report is no longer released')
    from .content_risk import check_report
    check_report(row.report,verify_bytes=False)
    reporting.intact(row.report)
    if report is not None and row.report_id!=report.pk: raise service.Missing('Report unavailable within this signing handoff')
    if not m.Membership.objects.filter(workspace_id=grant.workspace_id,user=grant.approved_by,active=True,role__in=('owner','admin'),user__is_active=True,user__accountprofile__email_verified=True).exists():
        raise PermissionError('Customer handoff authority changed')
    if row.internal_signature.report_id!=row.report_id or grant.kind!='partner' or row.internal_signature.actor_id==grant.grantee_id: raise PermissionError('Handoff identity differs')
    if m.Membership.objects.filter(workspace_id=grant.workspace_id,user_id=grant.grantee_id,active=True).exists(): raise PermissionError('External reviewer independence changed')
    active_signature(row.internal_signature)
    return row


def record_download(request,report,sha256):
    from .content_risk import check_report
    check_report(report)
    row=validate_handoff(delegation.current(),report)
    if row:
        if sha256!=row.internal_signature.payload['archive_sha256']: raise service.Conflict('Downloaded archive differs from the internal signature')
        row.downloaded_sha256=sha256;row.downloaded_at=timezone.now();row.save(update_fields=['downloaded_sha256','downloaded_at'])
        audit(request,report,'handoff_pack_downloaded')


@api('GET','POST')
def collection(request,rid):
    report=reporting.report_for(request,rid,review_only=not delegation.current());assurance(request)
    if delegation.current(): delegation.permitted('signatures.read')
    if request.method=='GET': return signature_status(report)
    m.ComplianceReport.objects.select_for_update().get(pk=report.pk)
    body=document(request)
    if set(body)!={'challenge_id','signature','acknowledge_signing'}: raise Invalid('Send challenge_id, signature and acknowledge_signing')
    challenge_id=uid(body['challenge_id'])
    purpose='counter' if delegation.current() else 'internal'
    challenge=consume(request,body,purpose)
    if challenge.report_id!=report.pk: raise service.Missing('Signing challenge unavailable for this report')
    values=pack_fields(report)
    if any(challenge.payload[k]!=v for k,v in values.items()): raise service.Conflict('Signed report support changed')
    if purpose=='internal':
        internal_authority(request,report)
        if report.signatures.filter(kind='internal').exists(): raise service.Conflict('Report already signed; use a new report snapshot to replace a revoked signature')
        parent=None;handoff=None
    else:
        delegation.permitted('signatures.countersign')
        handoff=handoff_for(request,report,challenge.handoff_id);parent=handoff.internal_signature
        from .auditor import countersign_receipt
        if challenge.payload.get('auditor_review_sha256')!=countersign_receipt(handoff): raise service.Conflict('Artifact review receipt changed after the signing challenge')
        if challenge.payload['parent_signature_sha256']!=parent.sha256: raise service.Conflict('Internal signature changed')
        if challenge.payload['external_identity']!=handoff.identity: raise service.Conflict('Reviewed external identity changed')
        if m.AuditSignature.objects.filter(handoff=handoff).exists(): raise service.Conflict('Handoff already countersigned')
        if request.principal['actor'] in report.snapshot['approval_excluded_actors']: raise PermissionError('External signer is not independent')
    key=key_for(request,challenge.key_id)
    value=fmt.envelope(challenge.payload,key.public_key,body['signature'])
    row=m.AuditSignature.objects.create(report=report,actor=request.user,key=key,challenge=challenge,kind=purpose,parent=parent,handoff=handoff,
        payload=challenge.payload,public_key=key.public_key,signature=body['signature'],sha256=value['sha256'])
    used(challenge);audit(request,report,purpose+'_signed')
    return dict(id=str(row.pk),**value,legal_acceptance='pending_professional_review')


@api('POST')
def challenge(request,rid):
    report=reporting.report_for(request,rid,review_only=not delegation.current());assurance(request)
    body=document(request)
    if set(body)-{'key_id','reason','handoff_id','acknowledge_limits'} or body.get('acknowledge_limits') is not True: raise Invalid('Send key_id, reason, acknowledge_limits: true and handoff_id for external signing')
    key=key_for(request,body.get('key_id'));fields=pack_fields(report)
    if delegation.current():
        delegation.permitted('signatures.countersign');handoff=handoff_for(request,report,body.get('handoff_id'));purpose='counter'
        if not handoff.downloaded_at or handoff.downloaded_sha256!=fields['archive_sha256']: raise service.Conflict('Download the exact signed audit pack before requesting a countersignature challenge')
        if m.AuditSignature.objects.filter(handoff=handoff).exists(): raise service.Conflict('Handoff already countersigned')
        from .auditor import countersign_receipt
        review_receipt=countersign_receipt(handoff)
        parent=handoff.internal_signature.sha256
    else:
        internal_authority(request,report);purpose='internal';parent=None;handoff=None;review_receipt=None
        if report.signatures.filter(kind='internal').exists(): raise service.Conflict('Report already signed')
    return issue(request,purpose,dict(schema='compliaid-signature/1',**fields,key_fingerprint=key.fingerprint,
        parent_signature_sha256=parent,handoff_id=str(handoff.pk) if handoff else None,
        external_identity=handoff.identity if handoff else None,**({'auditor_review_sha256':review_receipt} if review_receipt else {}),reason=string(body.get('reason'),'signing reason',2000),
        statement='I reviewed this exact audit pack and its limitations. This signature does not certify legal compliance, accreditation or regulator acceptance.'),key=key,report=report,handoff=handoff)


def signature_status(report):
    rows=[]
    for row in report.signatures.select_related('key','actor','parent__key','parent__actor').order_by('created_at','pk'):
        if delegation.current() and row.kind=='counter' and row.handoff.grant_id!=delegation.current().pk: continue
        value=envelope(row);usable=True
        try: active_signature(row)
        except service.Conflict: usable=False
        rows.append(dict(id=str(row.pk),kind=row.kind,cryptographic_valid=True,current_key_and_chain_usable=usable,envelope=value))
    support=True
    try: checked_pack(report)
    except (service.Conflict,service.Gone,service.Missing,PermissionError,Invalid): support=False
    return dict(report_id=str(report.pk),signatures=rows,current_report_support_available=support,legal_acceptance='pending_professional_review',identity_assurance='account and key possession; customer-reviewed DPCO claims, not external certification')


@api('POST')
def revoke_signature(request,rid,sid):
    report=reporting.report_for(request,rid,review_only=True);assurance(request)
    if delegation.current(): raise PermissionError('Customer authority required')
    access_grants.customer(request,report.workspace_id)
    row=report.signatures.filter(pk=sid).first()
    if not row: raise service.Missing('Signature unavailable')
    body=document(request)
    if set(body)!={'reason'}: raise Invalid('Send reason')
    _,created=m.AuditSignatureRevocation.objects.get_or_create(signature=row,defaults=dict(actor=request.user,reason=string(body['reason'],'revocation reason',2000)))
    if created: audit(request,report,'revoked')
    return dict(id=str(row.pk),revoked=True)


@api('GET','POST')
def handoffs(request,rid):
    report=reporting.report_for(request,rid,review_only=True);assurance(request)
    if delegation.current(): raise PermissionError('Native customer authority required')
    if request.method=='GET': return dict(handoffs=[handoff_data(r) for r in report.dpco_handoffs.select_related('grant').order_by('created_at')[:100]])
    access_grants.customer(request,report.workspace_id)
    body=document(request)
    required={'grantee_user_id','expires_at','identity','reason','acknowledge_identity_review'}
    if not required<=set(body) or set(body)-required-{'enable_artifact_review','enable_deliverables'} or body['acknowledge_identity_review'] is not True: raise Invalid('Send the handoff identity fields and optional explicit auditor capabilities')
    for flag in ('enable_artifact_review','enable_deliverables'):
        if type(body.get(flag,False)) is not bool: raise Invalid('Auditor capability flags must be booleans')
    person=body['grantee_user_id']
    if type(person) is not int: raise Invalid('grantee_user_id must be an account ID')
    target=get_user_model().objects.filter(pk=person,is_active=True,accountprofile__email_verified=True,is_staff=False,is_superuser=False).first()
    if not target: raise service.Missing('Verified external account unavailable')
    return offer_handoff(request,report,target,body)


def offer_handoff(request,report,target,body,approver=None,enqueue_email=True,identity_reviewed_at=None):
    approver=approver or request.user
    lifecycle.active(report.workspace)
    if not m.Membership.objects.filter(workspace=report.workspace,user=approver,active=True,role__in=('owner','admin'),user__is_active=True).exists():
        raise PermissionError('Current customer approval authority required')
    if not target.is_active or target.is_staff or target.is_superuser or not target.accountprofile.email_verified:
        raise service.Missing('Verified external account unavailable')
    from .content_risk import check_report
    check_report(report)
    parent=report.signatures.select_related('key','actor').filter(kind='internal').first()
    if not parent: raise service.Conflict('An internal cryptographic signature is required before external handoff')
    active_signature(parent);checked_pack(report)
    if report.dpco_handoffs.count()>=100: raise service.Conflict('Report handoff limit reached')
    # Preserve the existing denial for sensitive privacy-operation annexes; no implicit permission expansion.
    if report.snapshot.get('record_coverage',{}).get('operational_records'): raise service.Conflict('External handoff of sensitive operational annexes requires a separately approved privacy scope')
    if report.snapshot.get('record_coverage',{}).get('auditor_records'): raise service.Conflict('External sharing of auditor-history annexes requires a separate approval scope')
    if m.Membership.objects.filter(workspace=report.workspace,user=target,active=True).exists() or 'user:'+str(target.pk) in report.snapshot['approval_excluded_actors'] or parent.actor_id==target.pk:
        raise PermissionError('External countersigner must be independent of the customer team and source actors')
    if target.accountprofile.account_type!='external_dpco' or m.Membership.objects.filter(user=target,active=True).exists():
        raise PermissionError('Invite a standalone DPCO account with no company memberships')
    identity=body['identity']
    if not isinstance(identity,dict) or set(identity)!={'name','organisation','accreditation_reference','verification_reference'}: raise Invalid('Supply name, organisation, accreditation_reference and verification_reference')
    identity={k:string(v,k,300) for k,v in identity.items()}
    starts,expires=access_grants.period(body,'partner')
    coverage=report.snapshot.get('record_coverage',{})
    permissions={'reports.read','reports.download','signatures.read','signatures.countersign'}
    if body.get('enable_artifact_review'): permissions.add('auditor.review')
    if body.get('enable_deliverables'): permissions.add('deliverables.upload')
    annex_permissions=set(coverage.get('required_permissions',[]))|set(coverage.get('export_permissions',[]))
    if not annex_permissions<=delegation.READ_ONLY: raise service.Conflict('Report annex permission contract is unsupported for signing handoff')
    permissions.update(annex_permissions)
    grant=m.AccessGrant.objects.create(workspace=report.workspace,grantee=target,kind='partner',status='offered',permissions=sorted(permissions),
        scope=dict(assessment_ids=sorted(delegation.report_cases(report.snapshot))),starts_at=starts,expires_at=expires,reason=string(body['reason'],'handoff reason',2000),reference='DPCO report '+str(report.pk),created_by=approver,approved_by=approver)
    identity=dict(identity,reviewed_by_user_id=approver.pk,reviewed_at=(identity_reviewed_at or timezone.now()).isoformat(),assurance='customer_reviewed_not_registry_verified')
    row=m.DPCOHandoff.objects.create(report=report,grant=grant,internal_signature=parent,identity=identity,created_by=approver)
    if body.get('enable_artifact_review') or body.get('enable_deliverables'):
        from .auditor import initialise
        initialise(row,bool(body.get('enable_artifact_review')))
    access_grants.history_event(grant,'offered',approver,grant.reason,request)
    if enqueue_email: m.SigningInvitationEmail.objects.create(handoff=row)
    audit(request,report,'handoff_offered')
    return handoff_data(row)


def handoff_data(row):
    return dict(id=str(row.pk),report_id=str(row.report_id),internal_signature_sha256=row.internal_signature.sha256,grant=access_grants.summary(row.grant),identity=row.identity,
        accept_endpoint=f'/v1/access-grants/{row.grant_id}/accept',review_endpoint=f'/v1/reports/{row.report_id}/signatures',
        auditor_workflow_url=f'/v1/reports/{row.report_id}/auditor/{row.pk}' if m.AuditorEngagement.objects.filter(pk=row.pk).exists() else None,
        email_status=m.SigningInvitationEmail.objects.filter(handoff=row).values_list('status',flat=True).first())


@api('GET')
def export(request,rid):
    report=reporting.report_for(request,rid,review_only=not delegation.current());assurance(request)
    if delegation.current(): delegation.permitted('signatures.read','reports.download')
    checked_pack(report)
    root=report.signatures.select_related('key','actor').filter(kind='internal').first()
    if not root: raise service.Conflict('Sign the audit pack first')
    active_signature(root)
    rows=[root]
    for row in report.signatures.select_related('key','actor','parent__key','parent__actor').filter(kind='counter').order_by('created_at','pk'):
        # A signing engagement sees only its own external countersignature.
        if delegation.current() and row.handoff.grant_id!=delegation.current().pk: continue
        active_signature(row);rows.append(row)
    package=dict(schema='signed-audit-pack/1',signatures=[envelope(row) for row in rows],status=signature_status(report),status_as_of=timezone.now().isoformat(),status_is_signed=False,
        trust_note='Verify the unchanged original ZIP separately using independently trusted public-key fingerprints. No trusted timestamp, PKI accreditation or legal certification is asserted.')
    data=fmt.encoded(package)
    audit(request,report,'detached_exported')
    response=HttpResponse(data,content_type='application/json');response['Content-Disposition']=f'attachment; filename="audit-signatures-{report.pk}.json"'
    response['Cache-Control']='private, no-store';response['X-Content-SHA256']=service.digest(data)
    return response


def dispatch_invitations(limit=100,workspace=None):
    """Explicit operator delivery; safe metadata only, existing email pause semantics."""
    from django.core.mail import send_mail
    from django.conf import settings
    query=m.SigningInvitationEmail.objects.filter(status__in=('pending','failed'),attempts__lt=5,next_attempt_at__lte=timezone.now())
    if workspace: query=query.filter(handoff__report__workspace_id=workspace)
    result=dict(sent=0,failed=0,cancelled=0)
    for pk in query.order_by('next_attempt_at','pk').values_list('pk',flat=True)[:limit]:
        with transaction.atomic():
            delivery=m.SigningInvitationEmail.objects.select_for_update().select_related('handoff__grant__grantee','handoff__report','handoff__internal_signature__key','handoff__internal_signature__actor').get(pk=pk)
            if delivery.status not in ('pending','failed') or delivery.next_attempt_at>timezone.now() or delivery.attempts>=5: continue
            row=delivery.handoff;grant=row.grant
            if incident_controls.paused('email',row.report.workspace_id): continue
            try:
                if grant.status!='offered' or grant.revoked_at or grant.expires_at<=timezone.now() or not grant.grantee.is_active or not grant.grantee.accountprofile.email_verified:
                    raise service.Conflict('Invitation is no longer available')
                if not m.Membership.objects.filter(workspace_id=grant.workspace_id,user=grant.approved_by,active=True,role__in=('owner','admin'),user__is_active=True).exists():
                    raise service.Conflict('Customer authority changed')
                active_signature(row.internal_signature);checked_pack(row.report)
            except (service.Conflict,service.Missing,service.Gone,PermissionError,Invalid):
                delivery.status='cancelled';delivery.error_code='authority_or_support_changed';result['cancelled']+=1
            else:
                delivery.attempts+=1
                try:
                    from .engagement_context import invitation_url
                    review_url = invitation_url(grant.pk)
                    count=send_mail('CompliAid: external audit review invitation',
                        f'A customer has invited your verified account to review one signed audit pack.\nEngagement reference: {grant.pk}\nExpires: {grant.expires_at.isoformat()}\n'
                        f'Open your engagement: {review_url}\n'
                        'Sign in with MFA and accept the engagement through your CompliAid review client. This link is navigation, not an access credential or an approval.\n'
                        'Review the exact archive and its limitations before countersigning; no regulator acceptance is implied.',
                        settings.DEFAULT_FROM_EMAIL,[grant.grantee.email],fail_silently=False)
                    if count!=1: raise RuntimeError('Delivery was not accepted')
                except Exception:
                    delivery.status='failed';delivery.error_code='mail_delivery_failed';delivery.next_attempt_at=timezone.now()+timedelta(minutes=min(60,5*2**(delivery.attempts-1)));result['failed']+=1
                else: delivery.status='sent';delivery.sent_at=timezone.now();delivery.error_code='';result['sent']+=1
            delivery.save()
            m.AccessEvent.objects.create(workspace=str(row.report.workspace_id),actor='system:signing-invitations',resource='reports/'+str(row.report_id),operation='signing_invitation_'+delivery.status)
    return result
