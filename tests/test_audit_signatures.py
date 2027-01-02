"""Fictional signer-owned keys, exact archive chains and report-only external authority."""
import base64
from datetime import timedelta
import io
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch
from uuid import uuid4
import zipfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client,TestCase,override_settings
from django.utils import timezone
from backend import models as m, signatures, signature_format as fmt, security, private_storage, reporting, service, offboarding
from .private_support import PrivateStorageTestMixin
from .security_support import login


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AuditSigningTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp();self.users={};self.clients={};self.private={};self.keys={}
        for name in ('owner','reviewer','partner','author','outsider','viewer'):
            user=get_user_model().objects.create(username=name+'@example.test',email=name+'@example.test',first_name='Fictional '+name)
            m.AccountProfile.objects.create(user=user,email_verified=True,account_type='external_dpco' if name=='partner' else 'organisation')
            m.MFADevice.objects.create(user=user,enabled=True,revision=1,encrypted_secret=security.encrypt(base64.b32encode(b'fictional-mfa-test!!').decode()))
            client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(client,user)
            self.users[name]=user;self.clients[name]=client
        self.workspace=m.Workspace.objects.create(name='Fictional signing customer',created_by=self.users['owner'])
        self.foreign=m.Workspace.objects.create(name='Another customer',created_by=self.users['outsider'])
        for name,role in (('owner','owner'),('reviewer','reviewer'),('author','contributor'),('viewer','viewer')):
            m.Membership.objects.create(workspace=self.workspace,user=self.users[name],role=role)
        m.Membership.objects.create(workspace=self.foreign,user=self.users['outsider'],role='owner')
        self.case=m.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity='Fictional Bank',application='Portal',environment='test',start='2026-01-01',end='2026-06-30',control='C08')
        data=b'Fictional reviewed evidence';blob=private_storage.store(str(self.workspace.pk),data,'fixture');private_storage.verify_available(blob,'fixture')
        self.evidence=m.Evidence.objects.create(id=uuid4().hex,case=self.case,filename='fictional.txt',seq=1,digest=blob.sha256,original=b'',blob=blob,status='ready_for_review',actor='user:'+str(self.users['author'].pk))
        m.Exhibit.objects.create(version=self.evidence,locator='line:1',body=data.decode())
        self.report,self.archive=self.make_report();self.base='/v1/reports/'+str(self.report.pk)

    def make_report(self,sources=None,coverage=None):
        snapshot=dict(title='Fictional signed pack',workspace_id=str(self.workspace.pk),evidence=[dict(id=self.evidence.pk,assessment_id=self.case.pk)],
            assessment_runs=[],plans=[],sources=sources or [],summary=dict(selected_runs=0),approval_excluded_actors=['user:'+str(self.users['owner'].pk),'user:'+str(self.users['author'].pk)],limitations=['Legal applicability pending; fictional evidence only'])
        report=m.ComplianceReport.objects.create(workspace=self.workspace,title=snapshot['title'],snapshot=snapshot,snapshot_sha256=fmt.digest(fmt.encoded(snapshot)),request_hash=uuid4().hex,created_by='user:'+str(self.users['owner'].pk))
        if coverage:
            snapshot['record_coverage']=coverage;report.snapshot=snapshot;report.snapshot_sha256=fmt.digest(fmt.encoded(snapshot));report.save(update_fields=['snapshot','snapshot_sha256'])
        m.ReportDecision.objects.create(report=report,outcome='approved',snapshot_sha256=report.snapshot_sha256,reason='Independent fictional review',acknowledged_limitations=True,reviewed_by='user:'+str(self.users['reviewer'].pk))
        manifest=dict(schema='audit-pack/1',report_id=str(report.pk),snapshot_sha256=report.snapshot_sha256,files=[])
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as archive:
            archive.writestr('manifest.json',fmt.encoded(manifest));archive.writestr('evidence.txt',b'Fictional original packet')
        data=out.getvalue();blob=private_storage.store(str(self.workspace.pk),data,'fixture',purpose='audit_pack')
        m.AuditPack.objects.create(report=report,manifest=manifest,archive=b'',blob=blob,sha256=blob.sha256,size=blob.size,created_by='fixture')
        return report,data

    def call(self,path,body=None,method='GET',actor='reviewer',grant=None,status=200,wid=None,binary=False):
        client=self.clients[actor];headers={'HTTP_X_WORKSPACE_ID':str(wid or self.workspace.pk)}
        if grant: headers['HTTP_X_ACCESS_GRANT_ID']=str(grant)
        if method!='GET':headers['HTTP_X_CSRFTOKEN']=client.get('/v1/auth/csrf').json()['csrfToken']
        response=client.generic(method,path,data=json.dumps(body or {}),content_type='application/json',**headers)
        self.assertEqual(response.status_code,status,response.content[:1500])
        return response if binary else response.json()

    def signed(self,challenge,actor):
        return dict(challenge_id=challenge['challenge_id'],signature=fmt.b64(self.private[actor].sign(base64.b64decode(challenge['signing_bytes_base64']))),acknowledge_signing=True)

    def enrol(self,actor='reviewer'):
        private=Ed25519PrivateKey.generate();self.private[actor]=private
        challenge=self.call('/v1/auth/signing-keys/challenges',dict(public_key=fmt.b64(private.public_key().public_bytes_raw()),label='Fictional local key'),'POST',actor)
        key=self.call('/v1/auth/signing-keys',self.signed(challenge,actor),'POST',actor);self.keys[actor]=key
        return key

    def challenge(self,actor='reviewer',handoff=None,status=200):
        if actor not in self.keys:self.enrol(actor)
        body=dict(key_id=self.keys[actor]['id'],reason='I inspected this exact fictional pack and its limitations',acknowledge_limits=True)
        if handoff:body['handoff_id']=handoff['id']
        return self.call(self.base+'/signatures/challenges',body,'POST',actor,grant=handoff['grant']['id'] if handoff else None,status=status)

    def internal(self):
        return self.call(self.base+'/signatures',self.signed(self.challenge(),'reviewer'),'POST')

    def offer(self,actor='partner',status=200,identity=None):
        return self.call(self.base+'/dpco-handoffs',dict(grantee_user_id=self.users[actor].pk,expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),
            identity=identity or dict(name='Fictional DPCO',organisation='Fictional Review Ltd',accreditation_reference='UNVERIFIED-TEST-001',verification_reference='Customer checked fictional registry receipt'),
            reason='Customer authorised one exact pack for external review',acknowledge_identity_review=True),'POST','owner',status=status)

    def accept(self,offer):
        self.call('/v1/access-grants/'+offer['grant']['id']+'/accept',dict(base_revision=1),'POST','partner')

    def handoff(self,download=True):
        self.internal();offer=self.offer();self.accept(offer)
        if download:self.call(self.base+'/export/download',actor='partner',grant=offer['grant']['id'],binary=True)
        return offer

    def counter(self,offer):
        challenge=self.challenge('partner',offer)
        return self.call(self.base+'/signatures',self.signed(challenge,'partner'),'POST','partner',grant=offer['grant']['id'])

    def test_complete_two_stage_chain_verifies_offline_against_trusted_keys_and_original_zip(self):
        original=self.archive;offer=self.handoff();counter=self.counter(offer)
        response=self.call(self.base+'/signatures/export',binary=True)
        package=json.loads(response.content)
        keys={self.keys[a]['fingerprint'] for a in ('reviewer','partner')}
        self.assertEqual(fmt.verify_package(package,keys,original)['countersignatures'],1)
        self.assertEqual(counter['payload']['parent_signature_sha256'],package['signatures'][0]['sha256'])
        self.assertEqual(private_storage.pack_bytes(m.AuditPack.objects.get(report=self.report)),original)
        self.assertFalse(m.Membership.objects.filter(workspace=self.workspace,user=self.users['partner']).exists())
        self.assertEqual(m.WorkspaceRequirement.objects.count(),0)
        self.assertEqual(counter['legal_acceptance'],'pending_professional_review')

    def test_enrolment_requires_possession_no_duplicate_keys_or_replayed_challenges(self):
        key=self.enrol();challenge=m.SigningChallenge.objects.get(purpose='enrol')
        self.call('/v1/auth/signing-keys',dict(challenge_id=str(challenge.pk),signature=fmt.b64(b'x'*64),acknowledge_signing=True),'POST',status=409)
        other=self.call('/v1/auth/signing-keys/challenges',dict(public_key=key['public_key'],label='Duplicate'),'POST')
        self.call('/v1/auth/signing-keys',self.signed(other,'reviewer'),'POST',status=409)
        self.assertNotIn('private',json.dumps(self.call('/v1/auth/signing-keys')).lower())

    def test_wrong_signature_changed_statement_and_missing_consent_are_rejected(self):
        challenge=self.challenge();body=self.signed(challenge,'reviewer')
        self.call(self.base+'/signatures',{**body,'signature':fmt.b64(b'x'*64)},'POST',status=400)
        self.call(self.base+'/signatures',{**body,'acknowledge_signing':False},'POST',status=400)
        self.call(self.base+'/signatures',{**body,'extra':'cannot inject payload'},'POST',status=400)
        self.assertEqual(m.AuditSignature.objects.count(),0)
        m.SigningChallenge.objects.filter(pk=challenge['challenge_id']).update(payload={**challenge['payload'],'reason':'altered after issue'})
        self.call(self.base+'/signatures',body,'POST',status=409)

    def test_single_use_expiry_session_and_actor_binding(self):
        challenge=self.challenge();body=self.signed(challenge,'reviewer')
        self.call(self.base+'/signatures',body,'POST','owner',status=404)
        m.SigningChallenge.objects.filter(pk=challenge['challenge_id']).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call(self.base+'/signatures',body,'POST',status=409)
        fresh=self.challenge()
        replacement=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(replacement,self.users['reviewer'])
        self.clients['reviewer']=replacement
        # A different session can never consume the old challenge, even with the same user/key.
        self.call(self.base+'/signatures',self.signed(fresh,'reviewer'),'POST',status=409)

    def test_only_independent_report_approver_can_supply_internal_signature(self):
        self.enrol('owner');self.challenge('owner',status=403)
        self.enrol('author');self.challenge('author',status=403)
        self.enrol('viewer');self.challenge('viewer',status=403)

    def test_report_must_be_approved_and_exact_archive_must_remain_intact(self):
        self.enrol();m.ReportDecision.objects.filter(report=self.report).update(outcome='returned')
        self.challenge(status=409)
        m.ReportDecision.objects.filter(report=self.report).update(outcome='approved')
        challenge=self.challenge();m.AuditPack.objects.filter(report=self.report).update(manifest={'altered':True})
        self.call(self.base+'/signatures',self.signed(challenge,'reviewer'),'POST',status=409)

    def test_counter_invitation_requires_internal_signature_identity_ack_and_independence(self):
        self.offer(status=409);self.internal()
        self.offer('owner',status=403);self.offer('reviewer',status=403);self.offer('author',status=403)
        self.offer(identity={'name':'Incomplete'},status=400)
        self.assertEqual(m.DPCOHandoff.objects.count(),0)

    def test_report_only_grant_cannot_read_other_reports_cases_or_jobs(self):
        offer=self.handoff();grant=offer['grant']['id'];other,_=self.make_report()
        self.call('/v1/reports/'+str(other.pk),actor='partner',grant=grant,status=404)
        listing=self.call('/v1/reports',actor='partner',grant=grant)
        self.assertEqual([r['id'] for r in listing['reports']],[str(self.report.pk)])
        for route in ('/v1/assessments','/v1/jobs','/v1/evidence-catalogue','/v1/library/controls'):
            self.call(route,actor='partner',grant=grant,status=403)
        self.call(self.base+'/signatures',actor='outsider',wid=self.foreign.pk,status=404)

    def test_external_requires_acceptance_mfa_and_current_pack_download(self):
        self.internal();offer=self.offer();self.enrol('partner')
        self.call(self.base,actor='partner',grant=offer['grant']['id'],status=403)
        self.accept(offer);self.challenge('partner',offer,status=409)
        self.call(self.base+'/export/download',actor='partner',grant=offer['grant']['id'],binary=True)
        challenge=self.challenge('partner',offer)
        m.MFADevice.objects.filter(user=self.users['partner']).update(enabled=False)
        self.call(self.base+'/signatures',self.signed(challenge,'partner'),'POST','partner',grant=offer['grant']['id'],status=403)

    def test_handoff_revocation_and_expiry_fence_pending_countersignatures(self):
        offer=self.handoff();challenge=self.challenge('partner',offer);grant=m.AccessGrant.objects.get(pk=offer['grant']['id'])
        self.call('/v1/workspaces/'+str(self.workspace.pk)+'/access-grants/'+str(grant.pk)+'/revoke',dict(base_revision=2,reason='Customer revoked exact scope'),'POST','owner')
        self.call(self.base+'/signatures',self.signed(challenge,'partner'),'POST','partner',grant=str(grant.pk),status=403)
        self.assertEqual(m.AuditSignature.objects.filter(kind='counter').count(),0)

    def test_withdrawal_quarantine_and_workspace_closure_block_signing(self):
        challenge=self.challenge();blob=self.evidence.blob;blob.state='held';blob.save(update_fields=['state'])
        self.call(self.base+'/signatures',self.signed(challenge,'reviewer'),'POST',status=409)
        blob.state='clean';blob.save(update_fields=['state'])
        m.Workspace.objects.filter(pk=self.workspace.pk).update(state='closing')
        self.call(self.base+'/signatures',self.signed(challenge,'reviewer'),'POST',status=409)

    def test_key_revocation_preserves_math_but_disables_chain_and_external_access(self):
        offer=self.handoff();self.counter(offer)
        self.call('/v1/auth/signing-keys/'+self.keys['reviewer']['id']+'/revoke',dict(reason='Fictional key compromise'),'POST')
        status=self.call(self.base+'/signatures')
        self.assertTrue(all(r['cryptographic_valid'] for r in status['signatures']))
        self.assertTrue(all(not r['current_key_and_chain_usable'] for r in status['signatures']))
        self.call(self.base+'/export/download',actor='partner',grant=offer['grant']['id'],status=403)
        self.call(self.base+'/signatures/export',status=409)

    def test_signature_revocation_is_customer_controlled_and_closure_is_not_reusable(self):
        row=self.internal()
        self.call(self.base+'/signatures/'+row['id']+'/revoke',dict(reason='Withdrawn attestation'),'POST','owner')
        self.challenge(status=409)
        self.assertEqual(m.AuditSignature.objects.count(),1);self.assertEqual(m.AuditSignatureRevocation.objects.count(),1)

    def test_old_mfa_assurance_or_missing_csrf_cannot_enrol_or_sign(self):
        session=self.clients['reviewer'].session;session['recent_auth']['at']=0;session.save()
        self.call('/v1/auth/signing-keys/challenges',{},'POST',status=403)
        client=self.clients['owner']
        response=client.post(self.base+'/dpco-handoffs',data='{}',content_type='application/json',HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)

    def test_detached_verification_rejects_untrusted_keys_tampering_and_wrong_archive(self):
        self.internal();package=json.loads(self.call(self.base+'/signatures/export',binary=True).content)
        trusted={self.keys['reviewer']['fingerprint']}
        self.assertTrue(fmt.verify_package(package,trusted,self.archive)['cryptographic_valid'])
        for keys,data in ((set(),self.archive),({'wrong-key'},self.archive),(trusted,b'changed ZIP')):
            with self.assertRaises(ValueError):fmt.verify_package(package,keys,data)
        package['signatures'][0]['payload']['reason']='changed statement'
        with self.assertRaises(ValueError):fmt.verify_package(package,trusted,self.archive)

    def test_invitation_outbox_sends_reference_only_and_rechecks_authority(self):
        self.internal();offer=self.offer()
        self.assertEqual(len(mail.outbox),0)
        self.assertEqual(signatures.dispatch_invitations()['sent'],1)
        self.assertEqual(len(mail.outbox),1);self.assertNotIn('Fictional reviewed evidence',mail.outbox[0].body)
        self.assertEqual(signatures.dispatch_invitations()['sent'],0)

    def test_revoked_and_paused_invitation_delivery_never_sends_private_content(self):
        self.internal();offer=self.offer();grant=m.AccessGrant.objects.get(pk=offer['grant']['id'])
        m.OperationalControl.objects.create(scope=str(self.workspace.pk),service='email',paused=True,revision=1)
        self.assertEqual(signatures.dispatch_invitations()['sent'],0)
        m.OperationalControl.objects.all().delete();grant.status='revoked';grant.save(update_fields=['status'])
        self.assertEqual(signatures.dispatch_invitations()['cancelled'],1)
        self.assertEqual(len(mail.outbox),0)

    def test_workspace_export_includes_public_proof_not_challenge_session_bindings(self):
        self.internal();rows=offboarding.scoped_rows(self.workspace.pk,10**9,10**9,10**9)
        self.assertEqual(rows['audit_signatures'].count(),1);self.assertEqual(rows['signing_public_keys'].count(),1)
        self.assertNotIn('signing_challenges',rows)
        self.assertTrue(m.AccessEvent.objects.filter(operation='signing_internal_signed').exists())

    def test_public_key_cannot_be_registered_to_two_accounts(self):
        row=self.enrol();self.private['partner']=self.private['reviewer']
        challenge=self.call('/v1/auth/signing-keys/challenges',dict(public_key=row['public_key'],label='Shared key rejected'),'POST','partner')
        self.call('/v1/auth/signing-keys',self.signed(challenge,'partner'),'POST','partner',status=409)

    def test_original_source_tampering_blocks_new_signature_challenges(self):
        original=b'Fictional archived regulatory source';sha=fmt.digest(original)
        m.Edition.objects.create(hash=sha,title='Fictional source',ids='TEST',format='.txt',quality='fixture',original=original)
        self.report,self.archive=self.make_report([dict(sha256=sha)]);self.base='/v1/reports/'+str(self.report.pk)
        self.enrol();self.challenge()
        m.Edition.objects.filter(pk=sha).update(original=b'Changed archived source')
        result=self.challenge(status=409);self.assertIn('source integrity',result['error'])

    def test_report_withdrawal_blocks_external_access_and_prevents_late_acceptance(self):
        self.internal();offer=self.offer()
        m.ReportWithdrawal.objects.create(report=self.report,reason='Withdrawn release',withdrawn_by='user:'+str(self.users['owner'].pk))
        self.call('/v1/access-grants/'+offer['grant']['id']+'/accept',dict(base_revision=1),'POST','partner',status=403)
        self.assertEqual(m.AccessGrant.objects.get(pk=offer['grant']['id']).status,'offered')

    def test_expired_engagement_and_changed_identity_fence_the_challenge(self):
        offer=self.handoff();challenge=self.challenge('partner',offer)
        row=m.DPCOHandoff.objects.get(pk=offer['id']);row.identity={**row.identity,'accreditation_reference':'altered'};row.save(update_fields=['identity'])
        self.call(self.base+'/signatures',self.signed(challenge,'partner'),'POST','partner',grant=offer['grant']['id'],status=409)
        m.AccessGrant.objects.filter(pk=offer['grant']['id']).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call(self.base,actor='partner',grant=offer['grant']['id'],status=403)

    def test_sensitive_operational_annex_is_not_silently_shared_with_external_signer(self):
        self.internal()
        # Add a sensitive flag without pretending to have re-signed the report: exact-snapshot checks stop it first.
        snapshot={**self.report.snapshot,'record_coverage':{'operational_records':[{'id':'sensitive'}]}}
        m.ComplianceReport.objects.filter(pk=self.report.pk).update(snapshot=snapshot)
        self.offer(status=409)

    def test_two_external_engagements_do_not_leak_each_others_signer_metadata(self):
        offer=self.handoff();self.counter(offer)
        # Separate reviewer identity, rather than switching an existing company owner.
        user=get_user_model().objects.create(username='second-dpco@example.test',email='second-dpco@example.test')
        m.AccountProfile.objects.create(user=user,email_verified=True,account_type='external_dpco')
        m.MFADevice.objects.create(user=user,enabled=True,revision=1,encrypted_secret=m.MFADevice.objects.get(user=self.users['partner']).encrypted_secret)
        client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(client,user)
        self.users['second_dpco']=user;self.clients['second_dpco']=client
        other=self.offer('second_dpco')
        self.call('/v1/access-grants/'+other['grant']['id']+'/accept',dict(base_revision=1),'POST','second_dpco')
        data=self.call(self.base+'/signatures',actor='second_dpco',grant=other['grant']['id'])
        self.assertEqual(len(data['signatures']),1)
        self.assertEqual(data['signatures'][0]['kind'],'internal')

    def test_invitation_delivery_retries_safely_and_cancels_after_issuer_loses_authority(self):
        self.internal();offer=self.offer()
        with patch('django.core.mail.send_mail',side_effect=OSError('secret delivery detail')):
            self.assertEqual(signatures.dispatch_invitations()['failed'],1)
        delivery=m.SigningInvitationEmail.objects.get();self.assertEqual(delivery.error_code,'mail_delivery_failed')
        delivery.next_attempt_at=timezone.now();delivery.save(update_fields=['next_attempt_at'])
        m.Membership.objects.filter(workspace=self.workspace,user=self.users['owner']).update(active=False)
        self.assertEqual(signatures.dispatch_invitations()['cancelled'],1)
        self.assertEqual(len(mail.outbox),0)

    def test_annex_read_permissions_do_not_expand_report_only_handoff_scope(self):
        coverage=dict(required_permissions=['documents.read','evidence.read','assessments.read','audit.read'],export_permissions=['documents.download'])
        self.report,self.archive=self.make_report(coverage=coverage);self.base='/v1/reports/'+str(self.report.pk)
        offer=self.handoff()
        self.assertIn('documents.download',offer['grant']['permissions'])
        self.call(self.base,actor='partner',grant=offer['grant']['id'])
        for route in ('/v1/documents','/v1/assessments/'+self.case.pk,'/v1/records/input/'+str(uuid4())+'/audit'):
            self.call(route,actor='partner',grant=offer['grant']['id'],status=403)

    def test_mfa_revision_change_and_parent_signature_tampering_are_rejected(self):
        offer=self.handoff();row=m.AuditSignature.objects.get(kind='internal')
        original=row.signature;row.signature=fmt.b64(b'x'*64);row.save(update_fields=['signature'])
        self.call(self.base,actor='partner',grant=offer['grant']['id'],status=403)
        row.signature=original;row.save(update_fields=['signature'])
        m.MFADevice.objects.filter(user=self.users['reviewer']).update(revision=2)
        self.call(self.base,actor='partner',grant=offer['grant']['id'],status=403)

    def test_malformed_and_duplicate_detached_envelopes_are_rejected(self):
        self.internal();package=json.loads(self.call(self.base+'/signatures/export',binary=True).content)
        trusted={self.keys['reviewer']['fingerprint']}
        for bad in (None,[],{},dict(schema='signed-audit-pack/1',signatures=[None]),dict(schema='signed-audit-pack/1',signatures=package['signatures']*2)):
            with self.assertRaises(ValueError):fmt.verify_package(bad,trusted,self.archive)

    def test_local_signing_client_uses_encrypted_private_key_and_submits_verifiable_bytes(self):
        import importlib.util
        import tempfile
        from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,BestAvailableEncryption
        source=Path(__file__).resolve().parents[1]/'scripts'/'audit_signing_client.py'
        spec=importlib.util.spec_from_file_location('local_signing_client_fixture',source);client=importlib.util.module_from_spec(spec);spec.loader.exec_module(client)
        self.enrol();challenge=self.challenge()
        with tempfile.TemporaryDirectory(dir=source.parent.parent/'var') as directory:
            key=Path(directory)/'signer.pem';challenge_file=Path(directory)/'challenge.json';output=Path(directory)/'signature.json'
            key.write_bytes(self.private['reviewer'].private_bytes(Encoding.PEM,PrivateFormat.PKCS8,BestAvailableEncryption(b'Fictional passphrase 123!')))
            self.assertIn(b'ENCRYPTED PRIVATE KEY',key.read_bytes())
            challenge_file.write_text(json.dumps(challenge),encoding='utf-8')
            with patch('sys.argv',['audit_signing_client.py','sign','--key',str(key),'--challenge',str(challenge_file),'--output',str(output)]),patch('builtins.input',return_value='SIGN'),patch('getpass.getpass',return_value='Fictional passphrase 123!'),patch('sys.stdout',new=io.StringIO()):
                client.main()
            value=json.loads(output.read_text())
            signed=self.call(self.base+'/signatures',value,'POST')
            self.assertEqual(signed['payload']['archive_sha256'],fmt.digest(self.archive))

    def context_url(self, offer):
        return '/v1/access-grants/'+offer['grant']['id']+'/engagement'

    def test_engagement_discovery_and_context_resolve_the_dossier_without_reference_parsing(self):
        self.internal();offer=self.offer();gid=offer['grant']['id']
        m.AccessGrant.objects.filter(pk=gid).update(reference='A human label containing no report ID')
        listed=self.call('/v1/access-grants',actor='partner')['grants'][0]
        self.assertEqual(listed['engagement_context_url'],self.context_url(offer))
        self.assertEqual(listed['review_url'],'/dpco?engagement='+gid)
        own=self.call('/v1/access-grants/'+gid,actor='partner')
        self.assertEqual(own['engagement_context_url'],listed['engagement_context_url'])
        before=m.AccessGrantEvent.objects.filter(grant_id=gid).count()
        response=self.call(listed['engagement_context_url'],actor='partner',binary=True)
        ctx=response.json()
        self.assertEqual(response['Cache-Control'],'private, no-store')
        self.assertEqual(ctx['report'],dict(id=str(self.report.pk),title=self.report.title))
        self.assertEqual(ctx['handoff_id'],offer['id'])
        self.assertEqual(ctx['workspace'],dict(id=str(self.workspace.pk),name=self.workspace.name))
        self.assertEqual(ctx['actions'],dict(accept=True,open_dossier=False))
        self.assertEqual(ctx['internal_signature']['sha256'],offer['internal_signature_sha256'])
        self.assertNotIn('snapshot',ctx);self.assertNotIn('Fictional reviewed evidence',response.content.decode())
        self.assertNotIn('accreditation_reference',response.content.decode())
        self.assertEqual(m.AccessGrantEvent.objects.filter(grant_id=gid).count(),before)
        self.assertTrue(m.AccessEvent.objects.filter(operation='signing_engagement_context_read',resource='access-grants/'+gid).exists())
        self.call(ctx['endpoints']['report'],actor='partner',grant=gid,status=403)

    def test_accepted_context_drives_report_download_and_actual_countersignature(self):
        self.internal();offer=self.offer()
        ctx=self.call(self.context_url(offer),actor='partner')
        self.call(ctx['endpoints']['accept'],dict(base_revision=ctx['grant']['revision']),'POST','partner')
        ctx=self.call(self.context_url(offer),actor='partner')
        self.assertEqual(ctx['actions'],dict(accept=False,open_dossier=True))
        self.call(ctx['endpoints']['report'],actor='partner',grant=ctx['grant']['id'])
        self.call(ctx['endpoints']['report']+'/export/download',actor='partner',grant=ctx['grant']['id'],binary=True)
        # All IDs below came from the actual API, not fixture reference text or a manual field.
        handoff=dict(id=ctx['handoff_id'],grant=ctx['grant'])
        proof=self.counter(handoff)
        self.assertEqual(proof['payload']['handoff_id'],ctx['handoff_id'])
        self.assertEqual(proof['payload']['report_id'],ctx['report']['id'])
        self.assertEqual(proof['legal_acceptance'],'pending_professional_review')

    def test_engagement_context_requires_the_exact_grantee_and_authentication(self):
        self.internal();offer=self.offer();url=self.context_url(offer)
        response=Client(HTTP_HOST='localhost').get(url)
        self.assertEqual(response.status_code,401)
        for actor in ('outsider','owner','reviewer','viewer'):
            response=self.call(url,actor=actor,status=404,binary=True)
            self.assertNotIn(str(self.report.pk),response.content.decode())
            self.assertNotIn(self.workspace.name,response.content.decode())
        self.call('/v1/access-grants/'+str(uuid4())+'/engagement',actor='partner',status=404)

    def test_regular_partner_and_support_grants_do_not_gain_a_signing_context(self):
        # Generic partners retain their separate identity; standalone DPCOs use report invitations.
        grant=m.AccessGrant.objects.create(workspace=self.workspace,grantee=self.users['outsider'],kind='partner',status='offered',
            permissions=['reports.read'],scope={'assessment_ids':[self.case.pk]},starts_at=timezone.now(),
            expires_at=timezone.now()+timedelta(hours=1),reason='Unrelated engagement',reference='Not signing',created_by=self.users['owner'],approved_by=self.users['owner'])
        self.assertNotIn('engagement_context_url',self.call('/v1/access-grants',actor='outsider')['grants'][0])
        url='/v1/access-grants/'+str(grant.pk)+'/engagement'
        self.call(url,actor='outsider',status=404)
        grant.kind='support';grant.save(update_fields=['kind'])
        self.call(url,actor='outsider',status=404)

    def test_engagement_context_requires_mfa_recent_auth_and_verified_account(self):
        self.internal();offer=self.offer();url=self.context_url(offer)
        device=m.MFADevice.objects.get(user=self.users['partner'])
        device.enabled=False;device.save(update_fields=['enabled'])
        self.call(url,actor='partner',status=403)
        device.enabled=True;device.save(update_fields=['enabled'])
        session=self.clients['partner'].session;session.pop('recent_auth');session.save()
        self.call(url,actor='partner',status=403)
        login(self.clients['partner'],self.users['partner'])
        m.AccountProfile.objects.filter(user=self.users['partner']).update(email_verified=False)
        self.call(url,actor='partner',status=403)

    def test_engagement_context_rechecks_expiry_revocation_and_workspace_shutdown(self):
        self.internal();offer=self.offer();url=self.context_url(offer);grant=m.AccessGrant.objects.get(pk=offer['grant']['id'])
        for state in ('offered','active'):
            m.AccessGrant.objects.filter(pk=grant.pk).update(status=state,expires_at=timezone.now()-timedelta(seconds=1))
            self.call(url,actor='partner',status=403)
        m.AccessGrant.objects.filter(pk=grant.pk).update(status='revoked',expires_at=timezone.now()+timedelta(hours=1),revoked_at=timezone.now())
        self.call(url,actor='partner',status=403)
        m.AccessGrant.objects.filter(pk=grant.pk).update(status='offered',revoked_at=None)
        for state in ('closing','closed'):
            m.Workspace.objects.filter(pk=self.workspace.pk).update(state=state)
            self.call(url,actor='partner',status=409)

    def test_engagement_context_rechecks_customer_authority_and_parent_signature(self):
        offer=self.handoff();url=self.context_url(offer)
        m.Membership.objects.filter(workspace=self.workspace,user=self.users['owner']).update(active=False)
        self.call(url,actor='partner',status=403)
        m.Membership.objects.filter(workspace=self.workspace,user=self.users['owner']).update(active=True)
        self.call('/v1/auth/signing-keys/'+self.keys['reviewer']['id']+'/revoke',dict(reason='Fictional compromised key'),'POST')
        self.call(url,actor='partner',status=409)

    def test_engagement_context_does_not_widen_scope_or_other_report_access(self):
        offer=self.handoff();url=self.context_url(offer)
        other,_=self.make_report()
        ctx=self.call(url+'?report_id='+str(other.pk)+'&workspace_id='+str(self.foreign.pk),actor='partner',wid=self.foreign.pk)
        self.assertEqual(ctx['report']['id'],str(self.report.pk))
        self.assertEqual(ctx['workspace']['id'],str(self.workspace.pk))
        self.call('/v1/reports/'+str(other.pk),actor='partner',grant=ctx['grant']['id'],status=404)
        self.call('/v1/assessments/'+self.case.pk,actor='partner',grant=ctx['grant']['id'],status=403)
        grant=m.AccessGrant.objects.get(pk=offer['grant']['id']);grant.scope={'assessment_ids':[]};grant.save(update_fields=['scope'])
        self.call(url,actor='partner',status=404)

    def test_engagement_context_does_not_allow_downloads_or_signatures_to_bypass_quarantine(self):
        offer=self.handoff();url=self.context_url(offer)
        m.PrivateBlob.objects.filter(pk=self.evidence.blob_id).update(state='held')
        ctx=self.call(url,actor='partner')  # The historical metadata is still readable.
        self.call(ctx['endpoints']['report']+'/export/download',actor='partner',grant=ctx['grant']['id'],status=409)
        self.challenge('partner',dict(id=ctx['handoff_id'],grant=ctx['grant']),status=409)
        self.assertEqual(m.AuditSignature.objects.filter(kind='counter').count(),0)

    @override_settings(COMPLIANCE_FRONTEND_ORIGIN='https://review.example.test')
    def test_email_link_to_context_completes_actual_acceptance_without_manual_ids(self):
        from urllib.parse import urlsplit,parse_qs
        self.internal();offer=self.offer()
        self.assertEqual(signatures.dispatch_invitations()['sent'],1)
        body=mail.outbox[-1].body
        link=next(line.split('Open your engagement: ',1)[1] for line in body.splitlines() if line.startswith('Open your engagement: '))
        parsed=urlsplit(link)
        self.assertEqual(parsed.netloc,'review.example.test');self.assertEqual(parsed.path,'/dpco')
        gid=parse_qs(parsed.query)['engagement'][0]
        self.assertEqual(gid,offer['grant']['id'])
        ctx=self.call('/v1/access-grants/'+gid+'/engagement',actor='partner')
        self.call(ctx['endpoints']['accept'],dict(base_revision=ctx['grant']['revision']),'POST','partner')
        ctx=self.call('/v1/access-grants/'+gid+'/engagement',actor='partner')
        self.call(ctx['endpoints']['report'],actor='partner',grant=ctx['grant']['id'])
        self.call(ctx['endpoints']['report']+'/export/download',actor='partner',grant=ctx['grant']['id'],binary=True)
        proof=self.counter(dict(id=ctx['handoff_id'],grant=ctx['grant']))
        self.assertEqual(proof['payload']['report_id'],ctx['report']['id'])
        self.assertNotIn('Fictional reviewed evidence',body);self.assertNotIn('signing_bytes_base64',body)

    def test_engagement_context_blocks_withdrawn_reports_and_removed_read_capability(self):
        offer=self.handoff();url=self.context_url(offer)
        grant=m.AccessGrant.objects.get(pk=offer['grant']['id']);permissions=grant.permissions
        grant.permissions=[p for p in permissions if p!='reports.read'];grant.save(update_fields=['permissions'])
        self.call(url,actor='partner',status=403)
        grant.permissions=permissions;grant.save(update_fields=['permissions'])
        self.call(self.base+'/withdraw',dict(reason='Customer withdrew the historical pack'),'POST','owner')
        self.call(url,actor='partner',status=403)

    @override_settings(COMPLIANCE_FRONTEND_ORIGIN='https://user:secret@example.test')
    def test_bad_frontend_link_configuration_does_not_send_an_invitation(self):
        self.internal();self.offer()
        self.assertEqual(signatures.dispatch_invitations()['failed'],1)
        self.assertEqual(len(mail.outbox),0)
