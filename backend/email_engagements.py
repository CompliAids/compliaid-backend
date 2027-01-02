"""Email-first invitations: navigation IDs never confer authority."""
from datetime import timedelta
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from django.contrib.auth import get_user_model
from . import models as m, accounts, signatures, access_grants, reporting, delegation, service, lifecycle, incident_controls
from .accounts import account_api
from .views import api, document
from .evidence import Invalid, string


def authority(invite):
    lifecycle.active(invite.report.workspace)
    if invite.status!='offered' or invite.expires_at<=timezone.now(): raise service.Conflict('Invitation is unavailable, expired or revoked')
    if not m.Membership.objects.filter(workspace=invite.report.workspace,user=invite.created_by,active=True,role__in=('owner','admin'),user__is_active=True,user__accountprofile__email_verified=True).exists(): raise service.Conflict('Customer approval authority changed')
    signatures.active_signature(invite.internal_signature);signatures.checked_pack(invite.report)
    from .content_risk import check_report
    check_report(invite.report)


def summary(row,customer=False):
    result=dict(id=str(row.pk),revision=row.revision,status=row.status,expires_at=row.expires_at,
        message='Invitation recorded. The recipient must verify their email, meet security requirements and accept before access is granted.',
        accept_url='/dpco?email_invitation='+str(row.pk))
    if customer:
        result.update(email=row.email,identity=row.identity,delivery_status=list(row.deliveries.order_by('generation').values('generation','status','attempts','sent_at','error_code')),
            history=list(row.events.order_by('revision').values('revision','action','actor_id','reason','created_at')))
    return result


def record(row,action,actor,reason):
    m.DPCOEmailInvitationEvent.objects.create(invitation=row,revision=row.revision,action=action,actor=actor,reason=reason)
    m.AccessEvent.objects.create(workspace=str(row.report.workspace_id),actor='user:'+str(actor.pk) if actor else 'system:email-invitations',resource='dpco-email-invitations/'+str(row.pk),operation=action)


@api('GET','POST')
def collection(request,rid):
    if delegation.current(): raise PermissionError('Native customer authority required')
    report=reporting.report_for(request,rid,review_only=True);signatures.assurance(request)
    access_grants.customer(request,report.workspace_id)
    if request.method=='GET': return dict(invitations=[summary(r,True) for r in m.DPCOEmailInvitation.objects.filter(report=report).order_by('-created_at')[:100]])
    body=document(request)
    if set(body)!={'email','expires_at','identity','reason','acknowledge_identity_review','enable_artifact_review','enable_deliverables'} or body['acknowledge_identity_review'] is not True: raise Invalid('Send email, expiry, reviewed identity, reason, explicit capability flags and identity acknowledgement')
    if any(type(body[k]) is not bool for k in ('enable_artifact_review','enable_deliverables')): raise Invalid('Capability flags must be booleans')
    address=accounts.email(body['email']);_,expires=access_grants.period(body,'partner')
    identity=body['identity']
    if not isinstance(identity,dict) or set(identity)!={'name','organisation','accreditation_reference','verification_reference'}: raise Invalid('Supply the reviewed external identity fields')
    identity={k:string(v,k,300) for k,v in identity.items()};reason=string(body['reason'],'invitation reason',2000)
    key=string(request.headers.get('Idempotency-Key'),'Idempotency-Key',100);digest=service.digest(service.canonical(body).encode())
    previous=m.DPCOEmailInvitation.objects.filter(report=report,request_key=key).first()
    if previous:
        if previous.request_hash!=digest: raise service.Conflict('Idempotency key already used for another invitation')
        return summary(previous)
    parent=report.signatures.select_related('key','actor').filter(kind='internal').first()
    if not parent: raise service.Conflict('Sign the approved archive before inviting a reviewer')
    if report.snapshot.get('record_coverage',{}).get('operational_records') or report.snapshot.get('record_coverage',{}).get('auditor_records'): raise service.Conflict('Sensitive annexes require a separate sharing scope')
    signatures.active_signature(parent);signatures.checked_pack(report)
    from .content_risk import check_report
    check_report(report)
    if m.DPCOEmailInvitation.objects.filter(report=report).count()>=100: raise service.Conflict('Invitation limit reached')
    from django.db import transaction, IntegrityError
    try:
        with transaction.atomic():
            row=m.DPCOEmailInvitation.objects.create(report=report,internal_signature=parent,email=address,identity=identity,
                capabilities={k:body[k] for k in ('enable_artifact_review','enable_deliverables')},reason=reason,expires_at=expires,
                request_key=key,request_hash=digest,created_by=request.user)
            m.DPCOEmailDelivery.objects.create(invitation=row,generation=1);record(row,'offered',request.user,reason)
    except IntegrityError:
        previous=m.DPCOEmailInvitation.objects.filter(report=report,request_key=key).first()
        if not previous: raise
        if previous.request_hash!=digest: raise service.Conflict('Idempotency key already used for another invitation')
        return JsonResponse(summary(previous),status=202)
    # No account lookup or existing/nonexistent account branch occurs here.
    return JsonResponse(summary(row),status=202)


@api('POST')
def manage(request,rid,iid,action):
    report=reporting.report_for(request,rid,review_only=True);access_grants.customer(request,report.workspace_id);signatures.assurance(request)
    row=m.DPCOEmailInvitation.objects.select_related('report__workspace','internal_signature__key','internal_signature__actor').filter(pk=iid,report=report).first()
    if not row: raise service.Missing('Invitation unavailable')
    body=document(request)
    if set(body)!={'base_revision','reason'} or type(body['base_revision']) is not int or body['base_revision']!=row.revision: raise service.Conflict('Send the current invitation base_revision and reason')
    reason=string(body['reason'],'invitation decision reason',2000)
    if action=='resend':
        authority(row)
        if row.deliveries.count()>=5: raise service.Conflict('Resend limit reached; create a newly reviewed invitation if needed')
        if row.deliveries.filter(status='pending').exists(): return summary(row,True)
    if not m.DPCOEmailInvitation.objects.filter(pk=row.pk,revision=row.revision).update(revision=F('revision')+1): raise service.Conflict('Invitation changed')
    row.refresh_from_db()
    if action=='revoke':
        row.status='revoked';row.save(update_fields=['status'])
        if row.handoff_id: access_grants.revoke(row.handoff.grant,request.user,reason,request)
        row.deliveries.filter(status__in=('pending','failed')).update(status='cancelled',error_code='invitation_revoked')
    else:
        row.deliveries.filter(status='failed').update(status='cancelled',error_code='superseded_by_resend')
        m.DPCOEmailDelivery.objects.create(invitation=row,generation=row.deliveries.count()+1)
    record(row,action,request.user,reason);return summary(row,True)


@account_api('GET','POST')
def own(request,iid):
    signatures.assurance(request)
    row=m.DPCOEmailInvitation.objects.select_related('report__workspace','internal_signature__key','internal_signature__actor','created_by').filter(pk=iid,email=accounts.email(request.user.email)).first()
    if not row or request.user.is_staff or request.user.is_superuser: raise service.Missing('Invitation unavailable')
    if row.status=='accepted' and row.handoff_id:
        grant=row.handoff.grant
        with delegation.using(delegation.live(grant.pk,request.user)): signatures.validate_handoff(grant,row.report)
        return dict(**summary(row),grant_id=str(grant.pk),review_url='/dpco?engagement='+str(grant.pk))
    authority(row)
    result=dict(**summary(row),workspace=dict(id=str(row.report.workspace_id),name=row.report.workspace.name),report=dict(id=str(row.report_id),title=row.report.title),identity=row.identity,
        permissions_requested=row.capabilities,requires_acceptance=True)
    if request.method=='GET': return result
    body=document(request)
    if set(body)!={'base_revision','accepted'} or body['accepted'] is not True or type(body['base_revision']) is not int or body['base_revision']!=row.revision: raise service.Conflict('Explicitly accept the current invitation revision')
    if not m.DPCOEmailInvitation.objects.filter(pk=row.pk,revision=row.revision,status='offered').update(revision=F('revision')+1): raise service.Conflict('Invitation changed')
    request.principal=dict(workspace=str(row.report.workspace_id),actor='user:'+str(request.user.pk),role='reviewer',can_review_applicability=False)
    handoff=signatures.offer_handoff(request,row.report,request.user,dict(identity=row.identity,expires_at=row.expires_at.isoformat(),reason=row.reason,**row.capabilities),approver=row.created_by,enqueue_email=False,identity_reviewed_at=row.created_at)
    linked=m.DPCOHandoff.objects.get(pk=handoff['id'])
    if linked.internal_signature_id!=row.internal_signature_id: raise service.Conflict('The signed source changed; a new customer invitation is required')
    grant=linked.grant;signatures.validate_handoff(grant,row.report)
    grant.status='active';grant.accepted_at=timezone.now();grant.revision+=1;grant.save()
    access_grants.history_event(grant,'accepted',request.user,'Verified recipient accepted email-first engagement',request)
    row.refresh_from_db();row.status='accepted';row.handoff=linked;row.save(update_fields=['status','handoff'])
    row.deliveries.filter(status__in=('pending','failed')).update(status='cancelled',error_code='invitation_accepted')
    record(row,'accepted',request.user,'Verified email owner accepted the customer-approved scope')
    return dict(**summary(row),grant_id=str(grant.pk),review_url='/dpco?engagement='+str(grant.pk))


@account_api('GET')
def portfolio(request):
    signatures.assurance(request)
    if request.user.is_staff or request.user.is_superuser: raise PermissionError('Platform staff require approved support access')
    from .audit_cycles import page
    limit,offset=page(request);items=[]
    grants=m.AccessGrant.objects.select_related('workspace').filter(grantee=request.user,kind='partner',status__in=('offered','active'),revoked_at=None,starts_at__lte=timezone.now(),expires_at__gt=timezone.now(),workspace__state='active').order_by('expires_at','pk')
    for grant in grants:
        try:
            handoff=signatures.validate_handoff(grant)
            if not handoff or not {'reports.read','signatures.read'}<=set(grant.permissions): continue
            if grant.status=='active':
                with delegation.using(delegation.live(grant.pk,request.user)): delegation.check_report(handoff.report)
        except (PermissionError,service.Conflict,service.Missing,service.Gone,Invalid): continue
        item=dict(grant_id=str(grant.pk),workspace=dict(id=str(grant.workspace_id),name=grant.workspace.name),report=dict(id=str(handoff.report_id),title=handoff.report.title),
            cycle=handoff.report.snapshot.get('audit_cycle'),status=grant.status,expires_at=grant.expires_at,review_url='/dpco?engagement='+str(grant.pk))
        if grant.status=='active':
            eng=m.AuditorEngagement.objects.filter(pk=handoff.pk).first()
            item.update(review_state=eng.state if eng else 'not_enabled',pending_artifacts=eng.artifacts.exclude(status='verified').count() if eng else 0,
                returned_documents=eng.deliverables.count() if eng else 0,recommendations=eng.recommendations.count() if eng else 0)
            item.update(internal_signatory=handoff.internal_signature.actor.first_name or handoff.internal_signature.actor.email,
                signed_documents=len(handoff.report.snapshot.get('evidence',[])),countersigned=False)
            for proof in handoff.report.signatures.filter(kind='counter',handoff=handoff).select_related('key','actor','parent__key','parent__actor'):
                try: signatures.active_signature(proof)
                except (PermissionError,service.Conflict,Invalid): continue
                item['countersigned']=True;break
        items.append(item)
    invitations=m.DPCOEmailInvitation.objects.filter(email=accounts.email(request.user.email),status='offered',expires_at__gt=timezone.now(),report__workspace__state='active').order_by('expires_at')
    pending=[]
    for row in invitations:
        try: authority(row)
        except (service.Conflict,service.Missing,service.Gone,PermissionError,Invalid): continue
        pending.append(dict(**summary(row),workspace_name=row.report.workspace.name,report_title=row.report.title))
    return dict(count=len(items),engagements=items[offset:offset+limit],pending_invitations=pending[:100],
        summary=dict(linked_clients=len({i['workspace']['id'] for i in items if i['status']=='active'}),
            pending_review=sum(not i.get('countersigned',False) for i in items)+len(pending),
            countersigned=sum(i.get('countersigned',False) for i in items)),
        note='Only current account-owned report scopes; no cross-client documents or compliance percentage is inferred.')


def dispatch(limit=100,workspace=None):
    from django.core.mail import send_mail
    from django.conf import settings
    query=m.DPCOEmailDelivery.objects.filter(status__in=('pending','failed'),attempts__lt=5,next_attempt_at__lte=timezone.now())
    if workspace: query=query.filter(invitation__report__workspace_id=workspace)
    result=dict(sent=0,failed=0,cancelled=0)
    from django.db import transaction
    for pk in query.order_by('pk').values_list('pk',flat=True)[:limit]:
        with transaction.atomic():
            delivery=m.DPCOEmailDelivery.objects.select_for_update().select_related('invitation__report__workspace','invitation__internal_signature__key','invitation__internal_signature__actor','invitation__created_by').get(pk=pk)
            if delivery.status not in ('pending','failed') or delivery.attempts>=5 or delivery.next_attempt_at>timezone.now(): continue
            row=delivery.invitation
            if incident_controls.paused('email',row.report.workspace_id): continue
            try: authority(row)
            except (PermissionError,service.Conflict,service.Missing,service.Gone,Invalid):
                delivery.status='cancelled';delivery.error_code='authority_changed';result['cancelled']+=1
            else:
                delivery.attempts+=1
                try:
                    from .engagement_context import invitation_url
                    origin=invitation_url(row.pk).split('/dpco?',1)[0]
                    from .dpco_setup import issue
                    setup_code=issue(row)
                    count=send_mail('CompliAid: customer-approved DPCO invitation',
                        'A customer invited this email address to review a signed audit dossier. Create an account or sign in, verify this email address, enable MFA and accept the exact scope.\n'
                        +'Account setup code: '+setup_code+'\nUse this code and your work email at '+origin+'/dpco to set your password. Existing users should sign in with their existing password.\n'
                        +'Open: '+origin+'/dpco?email_invitation='+str(row.pk)+'\nExpires: '+row.expires_at.isoformat()+'\nThis navigation link grants no access and is not an approval or regulator certificate.',settings.DEFAULT_FROM_EMAIL,[row.email],fail_silently=False)
                    if count!=1: raise RuntimeError()
                except Exception:
                    delivery.status='failed';delivery.error_code='mail_delivery_failed';delivery.next_attempt_at=timezone.now()+timedelta(minutes=min(60,5*2**(delivery.attempts-1)));result['failed']+=1
                else: delivery.status='sent';delivery.sent_at=timezone.now();delivery.error_code='';result['sent']+=1
            delivery.save()
            m.AccessEvent.objects.create(workspace=str(row.report.workspace_id),actor='system:email-invitations',resource='dpco-email-invitations/'+str(row.pk),operation='email_invitation_'+delivery.status)
    return result
