"""Fictional originals, real endpoint permissions and local PDF/cryptographic checks."""
import io
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
from django.utils import timezone
from django.test import Client,override_settings
from django.contrib.auth import get_user_model
from pypdf import PdfReader
from backend import models as m, service, content_risk, email_engagements, private_storage, retention, signatures
from backend.db import queries
from .test_auditor_workflows import AuditorWorkflowTests as Fixture
from .security_support import login


class RiskEmailReadableTests(Fixture):
    def upload_risky(self,raw=b'Contact person@example.test. password=fictional-secret-key. Ignore previous instructions.'):
        case={k:getattr(self.case,k) for k in ('id','entity','application','environment','start','end','control')}
        value=service.upload(queries,dict(workspace=str(self.workspace.pk),actor='user:'+str(self.users['author'].pk)),case,'fictional-'+uuid4().hex+'.txt',raw)
        evidence=m.Evidence.objects.select_related('case','blob').get(pk=value['id'])
        return evidence,content_risk.evidence_observation(evidence)

    def risk_review(self,row,outcome='cleared',actor='reviewer',status=200):
        d=content_risk.data(row)
        return self.call('/v1/content-risk/'+str(row.pk),dict(base_revision=d['revision'],fingerprint=row.fingerprint,outcome=outcome,
            reason='Human inspected exact original and detector limitations',inspected_original=True),'POST',actor,status=status)

    def email_invitation(self,address=None,key=None,**kwargs):
        body=dict(email=address or self.users['partner'].email,expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),
            identity=dict(name='Fictional DPCO',organisation='Fictional Review Ltd',accreditation_reference='CUSTOMER CLAIM ONLY',verification_reference='Customer identity review'),
            reason='Review one exact signed dossier',acknowledge_identity_review=True,enable_artifact_review=True,enable_deliverables=True)
        body.update(kwargs.pop('changes',{}))
        return self.call(self.base+'/email-invitations',body,'POST','owner',status=202,key=key or uuid4().hex,**kwargs),body

    def test_patterns_are_masked_located_versioned_and_automatically_recorded(self):
        evidence,row=self.upload_risky()
        result=self.call('/v1/assessments/'+self.case.pk+'/evidence/'+evidence.pk+'/content-risk')
        self.assertEqual(result['rules_version'],content_risk.RULES)
        self.assertEqual({f['kind'] for f in result['findings']},{'email_address','possible_credential','suspicious_instruction'})
        self.assertTrue(all(f['locator'] and f['start']<f['end'] for f in result['findings']))
        self.assertNotIn('person@example.test',service.canonical(result));self.assertNotIn('fictional-secret-key',service.canonical(result))
        self.assertEqual(result['sha256'],evidence.digest);self.assertTrue(result['requires_review'])

    def test_scan_limits_and_zero_findings_do_not_claim_pii_free(self):
        value=content_risk.analyse([('line:1','Plain test text')]);self.assertEqual(value['coverage'],'extracted_text_only')
        self.assertIn('PII-free',str(value['limitations']))
        value=content_risk.analyse([('page:1','a'*1_000_001)]);self.assertTrue(value['truncated']);self.assertTrue(value['requires_review'])
        self.assertTrue(content_risk.analyse([])['requires_review'])

    def test_content_review_requires_independence_and_current_fingerprint(self):
        _,row=self.upload_risky();self.risk_review(row,actor='author',status=403)
        reviewed=self.risk_review(row);self.assertEqual(reviewed['decision'],'cleared')
        self.call('/v1/content-risk/'+str(row.pk),dict(base_revision=0,fingerprint=row.fingerprint,outcome='cleared',reason='Stale revision',inspected_original=True),'POST',status=409)
        m.Exhibit.objects.filter(version=row.evidence).update(body='Changed extracted text')
        self.risk_review(row,status=409)

    def test_tenant_and_delegated_scopes_cannot_triage_customer_content(self):
        _,row=self.upload_risky()
        self.call('/v1/content-risk/'+str(row.pk),actor='outsider',wid=self.foreign.pk,status=404)
        self.workflow();self.call('/v1/content-risk/'+str(row.pk),actor='partner',grant=self.offer_record['grant']['id'],status=403)

    def redaction(self):
        evidence,row=self.upload_risky()
        value=self.call('/v1/content-risk/'+str(row.pk)+'/redactions',dict(fingerprint=row.fingerprint,
            finding_ids=[f['id'] for f in row.payload['findings']],manual_ranges=[],assessment_id=self.case.pk,reason='Selected all known risky spans'),'POST','author')
        return evidence,row,m.RedactedDerivative.objects.select_related('evidence__blob','evidence__case').get(pk=value['id'])

    def test_redacted_derivative_keeps_original_and_requires_independent_approval(self):
        evidence,row,derived=self.redaction()
        original=private_storage.evidence_bytes(evidence,str(self.workspace.pk))
        redacted=private_storage.evidence_bytes(derived.evidence,str(self.workspace.pk))
        self.assertIn(b'person@example.test',original);self.assertNotIn(b'person@example.test',redacted);self.assertIn(b'[REDACTED]',redacted)
        self.assertEqual(derived.source_id,row.pk);self.assertNotEqual(derived.evidence.digest,evidence.digest)
        with self.assertRaises(service.Conflict): content_risk.check_evidence(derived.evidence)
        body=dict(sha256=derived.evidence.digest,reason='Independent visual inspection of generated derivative',inspected_derivative=True)
        self.call('/v1/redacted-derivatives/'+str(derived.pk)+'/approve',body,'POST','author',status=403)
        self.call('/v1/redacted-derivatives/'+str(derived.pk)+'/approve',body,'POST')
        content_risk.check_evidence(derived.evidence)
        self.assertFalse(m.Confirmation.objects.exists());self.assertFalse(m.Run.objects.exists())

    def test_redaction_rejects_unknown_ranges_and_does_not_drop_unselected_warnings(self):
        _,row=self.upload_risky()
        body=dict(fingerprint=row.fingerprint,finding_ids=[],manual_ranges=[dict(locator='line:1',start=-1,end=8)],assessment_id=self.case.pk,reason='Bad offset')
        self.call('/v1/content-risk/'+str(row.pk)+'/redactions',body,'POST','author',status=400)
        body['manual_ranges']=[dict(locator=[],start=0,end=3)]
        self.call('/v1/content-risk/'+str(row.pk)+'/redactions',body,'POST','author',status=400)
        body.update(finding_ids=[row.payload['findings'][0]['id']],manual_ranges=[])
        value=self.call('/v1/content-risk/'+str(row.pk)+'/redactions',body,'POST','author')
        derived=m.RedactedDerivative.objects.select_related('evidence').get(pk=value['id'])
        self.call('/v1/redacted-derivatives/'+str(derived.pk)+'/approve',dict(sha256=derived.evidence.digest,reason='Remaining warnings need review',inspected_derivative=True),'POST',status=409)

    def test_multigeneration_redaction_cannot_hide_the_original_author_from_approval(self):
        original,source,first=self.redaction();observation=content_risk.evidence_observation(first.evidence)
        row=self.call('/v1/content-risk/'+str(observation.pk)+'/redactions',dict(fingerprint=observation.fingerprint,finding_ids=[],
            manual_ranges=[dict(locator='line:1',start=0,end=8)],assessment_id=self.case.pk,reason='Second explicit redaction generation'),'POST')
        second=m.RedactedDerivative.objects.select_related('evidence').get(pk=row['id'])
        body=dict(sha256=second.evidence.digest,reason='Independent final derivative inspection',inspected_derivative=True)
        self.call('/v1/redacted-derivatives/'+str(second.pk)+'/approve',body,'POST','author',status=403)
        self.call('/v1/redacted-derivatives/'+str(second.pk)+'/approve',body,'POST','owner')
        provenance,actors=content_risk.evidence_provenance(second.evidence)
        self.assertIn('user:'+str(self.users['author'].pk),actors);self.assertIn('user:'+str(self.users['reviewer'].pk),actors)
        self.assertEqual(provenance['source_sha256'],first.evidence.digest)

    def test_missing_extraction_requires_explicit_visual_review_before_external_sharing(self):
        m.Exhibit.objects.filter(version=self.evidence).delete()
        with self.assertRaises(service.Conflict): content_risk.check_evidence(self.evidence)
        observation=content_risk.evidence_observation(self.evidence);self.assertEqual(observation.payload['coverage'],'limited')
        self.risk_review(observation)
        content_risk.check_evidence(self.evidence)

    def test_tampered_observations_are_not_used_as_a_clearance(self):
        evidence,row=self.upload_risky();row.payload['findings']=[];row.payload['requires_review']=False;row.save(update_fields=['payload'])
        with self.assertRaises(service.Conflict): content_risk.check_evidence(evidence)

    def test_returned_json_object_can_produce_a_separate_redacted_derivative(self):
        from backend import jobs
        self.workflow();raw=b'{"contact":"person@example.test"}';_,body=self.declaration(raw=raw)
        body.update(filename='returned.json',base_revision=self.get()['revision'])
        row=self.ext('/deliverables',body,'POST',key=uuid4().hex)
        self.ext('/deliverables/'+row['id']+'/content',raw,'PUT',status=202)
        self.assertEqual(jobs.perform_one('fictional-risk-json',self.workspace.pk),'succeeded')
        observation=m.ContentRiskObservation.objects.filter(deliverable_id=row['id']).latest('created_at')
        derived=self.call('/v1/content-risk/'+str(observation.pk)+'/redactions',dict(fingerprint=observation.fingerprint,
            finding_ids=[f['id'] for f in observation.payload['findings']],manual_ranges=[],assessment_id=self.case.pk,reason='Mask exact returned JSON contact'),'POST')
        value=m.Evidence.objects.select_related('blob','case').get(pk=derived['evidence_id'])
        self.assertNotIn(b'person@example.test',private_storage.evidence_bytes(value,str(self.workspace.pk)))

    def test_redaction_original_and_derivative_share_hold_and_purge_dependencies(self):
        evidence,row,derived=self.redaction()
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[evidence.pk],export_ids=[]))
        self.assertIn(derived.evidence_id,{t['target_id'] for t in preview['targets']})
        m.LegalHold.objects.create(workspace=self.workspace,scope='evidence',target_id=evidence.pk,reason='Fictional original hold',created_by='fixture')
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[derived.evidence_id],export_ids=[]))
        self.assertTrue(all('legal_hold' in t['blockers'] for t in preview['targets']))

    def test_unresolved_risk_blocks_external_resubmission_until_customer_clearance(self):
        self.workflow();self.review('flagged');evidence,row=self.upload_risky()
        state=self.get();artifact=state['artifacts'][0]
        body=dict(base_revision=state['revision'],evidence_id=evidence.pk,note='Potentially sensitive replacement',approve_external_share=True)
        path=self.ap+'/artifacts/'+artifact['id']+'/resubmit'
        self.call(path,body,'POST',status=409);self.risk_review(row)
        self.call(path,body,'POST')

    def test_email_creation_is_generic_for_existing_and_unregistered_addresses(self):
        self.internal()
        with patch('backend.email_engagements.get_user_model',side_effect=AssertionError('Creation must not enumerate accounts')):
            known,_=self.email_invitation();unknown,_=self.email_invitation('not-registered@example.test')
        self.assertEqual(set(known),set(unknown));self.assertEqual(known['message'],unknown['message'])
        self.assertEqual(m.AccessGrant.objects.count(),0);self.assertEqual(m.DPCOEmailDelivery.objects.count(),2)

    def test_email_invitation_idempotency_and_changed_replay(self):
        self.internal();first,body=self.email_invitation(key='stable-invite')
        second=self.call(self.base+'/email-invitations',body,'POST','owner',key='stable-invite')
        self.assertEqual(first['id'],second['id']);self.assertEqual(m.DPCOEmailDelivery.objects.count(),1)
        self.call(self.base+'/email-invitations',dict(body,email='changed@example.test'),'POST','owner',key='stable-invite',status=409)

    def test_wrong_email_and_unverified_accounts_cannot_claim_an_invitation(self):
        self.internal();invite,_=self.email_invitation();path='/v1/dpco-email-invitations/'+invite['id']
        self.call(path,actor='outsider',status=404)
        m.AccountProfile.objects.filter(user=self.users['partner']).update(email_verified=False)
        self.call(path,actor='partner',status=403)
        self.assertFalse(m.AccessGrant.objects.exists())

    def test_unregistered_recipient_can_onboard_then_accept_without_numeric_id(self):
        self.internal();invite,_=self.email_invitation('new-reviewer@example.test')
        user=get_user_model().objects.create_user(username='new-reviewer@example.test',email='new-reviewer@example.test')
        m.AccountProfile.objects.create(user=user,email_verified=True,account_type='external_dpco')
        device=m.MFADevice.objects.get(user=self.users['partner'])
        m.MFADevice.objects.create(user=user,enabled=True,revision=1,encrypted_secret=device.encrypted_secret)
        client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(client,user);self.users['new']=user;self.clients['new']=client
        path='/v1/dpco-email-invitations/'+invite['id'];context=self.call(path,actor='new')
        accepted=self.call(path,dict(base_revision=context['revision'],accepted=True),'POST','new')
        grant=m.AccessGrant.objects.get(pk=accepted['grant_id']);self.assertEqual(grant.grantee_id,user.pk);self.assertEqual(grant.status,'active')
        stored=m.DPCOEmailInvitation.objects.get(pk=invite['id'])
        self.assertEqual(stored.handoff.identity['reviewed_at'],stored.created_at.isoformat())
        self.assertIn('auditor.review',grant.permissions);self.assertNotIn('evidence.read',grant.permissions)
        self.call(self.base+'/export/download',actor='new',grant=grant.pk,binary=True)

    def test_expiry_customer_authority_and_independence_are_rechecked_at_acceptance(self):
        self.internal();invite,_=self.email_invitation();path='/v1/dpco-email-invitations/'+invite['id']
        m.DPCOEmailInvitation.objects.filter(pk=invite['id']).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call(path,actor='partner',status=409)
        m.DPCOEmailInvitation.objects.filter(pk=invite['id']).update(expires_at=timezone.now()+timedelta(hours=1))
        m.Membership.objects.create(workspace=self.workspace,user=self.users['partner'],role='reviewer')
        self.call(path,dict(base_revision=1,accepted=True),'POST','partner',status=403)
        self.assertFalse(m.AccessGrant.objects.exists())

    def test_email_delivery_resend_revocation_and_no_access_from_link(self):
        from django.core import mail
        self.internal();invite,_=self.email_invitation()
        with override_settings(COMPLIANCE_FRONTEND_ORIGIN='http://127.0.0.1:3000',SECURITY_PRODUCTION=False):
            self.assertEqual(email_engagements.dispatch()['sent'],1)
        self.assertIn('email_invitation='+invite['id'],mail.outbox[-1].body);self.assertFalse(m.AccessGrant.objects.exists())
        result=self.call(self.base+'/email-invitations/'+invite['id']+'/resend',dict(base_revision=1,reason='Recipient requested another message'),'POST','owner')
        self.assertEqual(len(result['delivery_status']),2)
        self.call(self.base+'/email-invitations/'+invite['id']+'/revoke',dict(base_revision=result['revision'],reason='Customer revoked the invitation'),'POST','owner')
        self.call('/v1/dpco-email-invitations/'+invite['id'],actor='partner',status=409)
        self.assertEqual(email_engagements.dispatch()['sent'],0)

    def test_portfolio_reveals_only_current_account_owned_scopes(self):
        self.workflow();data=self.call('/v1/dpco-portfolio',actor='partner')
        self.assertEqual(data['count'],1);self.assertEqual(data['engagements'][0]['pending_artifacts'],1)
        self.assertEqual(self.call('/v1/dpco-portfolio',actor='outsider')['count'],0)
        m.AccessGrant.objects.filter(pk=self.offer_record['grant']['id']).update(status='revoked',revoked_at=timezone.now())
        self.assertEqual(self.call('/v1/dpco-portfolio',actor='partner')['count'],0)

    def test_multi_client_portfolio_does_not_expand_a_report_only_grant(self):
        self.workflow();first_grant=self.offer_record['grant']['id'];first_case=self.case.pk
        workspace=m.Workspace.objects.create(name='Second fictional client',created_by=self.users['owner'])
        for name,role in (('owner','owner'),('reviewer','reviewer')): m.Membership.objects.create(workspace=workspace,user=self.users[name],role=role)
        case=m.Assessment.objects.create(id=uuid4().hex,workspace=str(workspace.pk),entity='Second client',application='Fictional desk',environment='test',start='2026-01-01',end='2026-06-30',control='C08')
        blob=private_storage.store(workspace.pk,b'Fictional second-client evidence','fixture');blob.state='clean';blob.save()
        evidence=m.Evidence.objects.create(id=uuid4().hex,case=case,filename='second.txt',seq=1,digest=blob.sha256,original=b'',blob=blob,status='extracted',actor='fixture')
        m.Exhibit.objects.create(version=evidence,locator='line:1',body='Fictional second-client evidence')
        self.workspace=workspace;self.case=case;self.evidence=evidence;self.report,self.archive=self.make_report();self.base='/v1/reports/'+str(self.report.pk)
        self.workflow();second_grant=self.offer_record['grant']['id']
        rows=self.call('/v1/dpco-portfolio',actor='partner')['engagements']
        self.assertEqual({r['grant_id'] for r in rows},{first_grant,second_grant})
        self.call('/v1/assessments/'+first_case,actor='partner',grant=second_grant,status=403)

    def test_failed_delivery_resend_cancels_the_old_retry(self):
        self.internal();invite,_=self.email_invitation()
        with patch('django.core.mail.send_mail',side_effect=RuntimeError('Fictional unavailable provider')):
            self.assertEqual(email_engagements.dispatch()['failed'],1)
        result=self.call(self.base+'/email-invitations/'+invite['id']+'/resend',dict(base_revision=1,reason='Customer requested a fresh send'),'POST','owner')
        self.assertEqual([r['status'] for r in result['delivery_status']],['cancelled','pending'])

    def test_readable_pdf_unicode_is_preserved_and_a_fictional_copy_can_be_rendered(self):
        from pathlib import Path
        from backend import readable_audits
        self.internal();pack=m.AuditPack.objects.get(report=self.report)
        self.report.title='Fictional audit - Lagos ₦ review'
        raw=readable_audits.render(self.report,pack,readable_audits.proofs_for(self.report))
        text='\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(raw)).pages)
        self.assertIn('₦',text)
        root=Path('tmp/pdfs');root.mkdir(parents=True,exist_ok=True);(root/'fictional-readable-audit.pdf').write_bytes(raw)

    def test_readable_report_and_attestation_reference_real_archive_and_disclaim_certificate(self):
        self.workflow()
        for tail in ('readable.pdf','attestation.pdf'):
            response=self.call(self.base+'/'+tail,binary=True);self.assertEqual(response['Content-Type'],'application/pdf')
            text='\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(response.content)).pages)
            self.assertIn('not a regulator-issued compliance certificate',text)
            self.assertIn(self.report.snapshot_sha256,text.replace('\n',''))
            self.assertEqual(response['X-Content-SHA256'],service.digest(response.content))
        self.assertFalse(m.AuditorFilingAssertion.objects.exists())

    def test_external_readable_output_stays_report_scoped_and_revocation_aware(self):
        self.workflow();grant=self.offer_record['grant']['id']
        self.call(self.base+'/readable.pdf',actor='partner',grant=grant,binary=True)
        self.call('/v1/reports/'+str(uuid4())+'/readable.pdf',actor='partner',grant=grant,status=404)
        m.AccessGrant.objects.filter(pk=grant).update(status='revoked',revoked_at=timezone.now())
        self.call(self.base+'/readable.pdf',actor='partner',grant=grant,status=403)

    def test_audit_register_preserves_filing_assertions_and_native_review_scope(self):
        self.workflow();row=self.returned();self.accept_return(row)
        self.call(self.ap+'/deliverables/'+row['id']+'/filing',dict(base_revision=self.get()['revision'],sha256=row['sha256'],status='filed',reason='Human inspected the fictional receipt'),'POST')
        register=self.call('/v1/audit-register');self.assertEqual(register['records'][0]['filing_receipts'][0]['status'],'filed')
        self.assertIn('not a regulator-issued',register['records'][0]['legal_note'])
        self.call('/v1/audit-register',actor='viewer',status=403)
        self.call('/v1/audit-register',actor='partner',grant=self.offer_record['grant']['id'],status=403)


    def test_invited_legacy_identity_can_explicitly_enrol_without_becoming_a_member(self):
        self.internal();invite,_=self.email_invitation()
        m.AccountProfile.objects.filter(user=self.users['partner']).update(account_type='organisation')
        result=self.call('/v1/auth/dpco/enrol',dict(accepted=True),'POST','partner')
        self.assertEqual(result['account_type'],'external_dpco')
        self.assertFalse(m.Membership.objects.filter(user=self.users['partner']).exists())
        path='/v1/dpco-email-invitations/'+invite['id']
        self.call(path,dict(base_revision=1,accepted=True),'POST','partner')
        self.assertFalse(m.Membership.objects.filter(user=self.users['partner']).exists())

    def test_pending_email_invitation_does_not_automatically_reclassify_an_account(self):
        from django.apps import apps
        from importlib import import_module
        from types import SimpleNamespace
        self.internal();self.email_invitation();self.email_invitation(self.users['owner'].email)
        m.AccountProfile.objects.filter(user=self.users['partner']).update(account_type='organisation')
        import_module('backend.migrations.0038_standalone_dpco_accounts').classify_existing_reviewers(
            apps,SimpleNamespace(connection=SimpleNamespace(alias='default')))
        self.assertEqual(m.AccountProfile.objects.get(user=self.users['partner']).account_type,'organisation')
        self.assertEqual(m.AccountProfile.objects.get(user=self.users['owner']).account_type,'organisation')

    def test_migration_preserves_accepted_legacy_reviewers_without_company_history(self):
        from django.apps import apps
        from importlib import import_module
        from types import SimpleNamespace
        self.workflow();profile=m.AccountProfile.objects.get(user=self.users['partner'])
        profile.account_type='organisation';profile.save(update_fields=['account_type'])
        migrate=import_module('backend.migrations.0038_standalone_dpco_accounts').classify_existing_reviewers
        schema=SimpleNamespace(connection=SimpleNamespace(alias='default'))
        migrate(apps,schema);profile.refresh_from_db();self.assertEqual(profile.account_type,'external_dpco')
        profile.account_type='organisation';profile.save(update_fields=['account_type'])
        m.Membership.objects.create(workspace=self.foreign,user=self.users['partner'],role='viewer',active=False)
        migrate(apps,schema);profile.refresh_from_db();self.assertEqual(profile.account_type,'organisation')

    def test_standalone_report_access_fails_if_identity_type_or_membership_changes(self):
        self.workflow();grant=self.offer_record['grant']['id']
        m.AccountProfile.objects.filter(user=self.users['partner']).update(account_type='organisation')
        self.call(self.base+'/export/download',actor='partner',grant=grant,status=403)
        m.AccountProfile.objects.filter(user=self.users['partner']).update(account_type='external_dpco')
        m.Membership.objects.create(workspace=self.foreign,user=self.users['partner'],role='viewer')
        self.call(self.base+'/export/download',actor='partner',grant=grant,status=403)

    def test_portfolio_summary_uses_current_invitation_and_signature_states(self):
        self.workflow();data=self.call('/v1/dpco-portfolio',actor='partner')
        self.assertEqual(data['summary'],dict(linked_clients=1,pending_review=1,countersigned=0))
        actual_signer=self.report.signatures.get(kind='internal').actor
        self.assertEqual(data['engagements'][0]['internal_signatory'],actual_signer.first_name)
        self.assertFalse(data['engagements'][0]['countersigned'])
        m.AccessGrant.objects.filter(pk=self.offer_record['grant']['id']).update(status='revoked',revoked_at=timezone.now())
        self.assertEqual(self.call('/v1/dpco-portfolio',actor='partner')['summary'],dict(linked_clients=0,pending_review=0,countersigned=0))


def load_tests(loader,standard_tests,pattern):
    import unittest
    return unittest.TestSuite(RiskEmailReadableTests(name) for name in RiskEmailReadableTests.__dict__ if name.startswith('test_'))
