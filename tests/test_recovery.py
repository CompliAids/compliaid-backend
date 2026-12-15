from .security_support import login as security_login
"""Real SQLite snapshots, isolated restores and independent protection-journal failures."""
from datetime import timedelta
import io
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.db import transaction
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone

from backend import jobs, models, offboarding, private_storage, recovery, retention, service
from backend import recovery_journal as journal
from .private_support import PrivateStorageTestMixin


@override_settings(LOCAL_DEV=False, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RecoveryTests(PrivateStorageTestMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.owner=get_user_model().objects.create_user(username="owner@example.com",email="owner@example.com",password="Fixture password 39!")
        self.operator=get_user_model().objects.create_user(username="operator@example.com",email="operator@example.com",password="Fixture password 39!",is_superuser=True,is_staff=True)
        for user in (self.owner,self.operator): models.AccountProfile.objects.create(user=user,email_verified=True)
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(self.client,self.owner)
        self.operator_client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(self.operator_client,self.operator)
        self.workspace=models.Workspace.objects.create(name="Fictional recovery workspace",created_by=self.owner)
        models.Membership.objects.create(workspace=self.workspace,user=self.owner,role="owner")
        self.case=models.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity="Fictional Bank",
            application="Settlement",environment="test",start="2026-04-01",end="2026-06-30",control="C08")
        self.data=b"Fictional account roster and reviewer decisions"
        self.blob=private_storage.store(self.workspace.pk,self.data,"fixture")
        self.blob.state="clean"; self.blob.save()
        self.evidence=models.Evidence.objects.create(id=uuid4().hex,case=self.case,filename="fixture.txt",seq=1,
            digest=self.blob.sha256,original=b"",blob=self.blob,status="extracted",actor="fixture",
            created=(timezone.now()-timedelta(days=8)).isoformat())
        models.Exhibit.objects.create(version=self.evidence,locator="line:1",body=self.data.decode())

    def call(self,path,body=None,method="GET",status=200,client=None):
        client=client or self.client
        headers={"HTTP_X_WORKSPACE_ID":str(self.workspace.pk)}
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,path,data=json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1000])
        return response.json()

    def backup(self):
        return recovery.backup_platform("Fictional recovery drill","test-operator")

    def test_audit_cycle_history_restores_without_resurrecting_deleted_evidence(self):
        cycle=models.AuditCycle.objects.create(workspace=self.workspace,name="Historical audit",start="2026-01-01",
            end="2026-12-31",state="closed",revision=2,created_by="fixture")
        link=models.AuditCycleLink.objects.create(cycle=cycle,evidence=self.evidence,
            snapshot=dict(id=self.evidence.pk,sha256=self.evidence.digest,version=1),reason="Historical selection",linked_by="fixture")
        models.AuditCycleEvent.objects.create(cycle=cycle,revision=2,action="closed",actor="fixture",reason="Reviewed closure",data={})
        backup=self.backup()
        self.queue_purge()
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT state,revision FROM backend_auditcycle WHERE id=?",(cycle.pk.hex,)).fetchone(),("closed",2))
            stored=db.execute("SELECT evidence_id,snapshot FROM backend_auditcyclelink WHERE id=?",(link.pk.hex,)).fetchone()
            self.assertEqual(stored[0],self.evidence.pk)
            self.assertEqual(json.loads(stored[1])["sha256"],self.evidence.digest)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_auditcycleevent WHERE cycle_id=?",(cycle.pk.hex,)).fetchone()[0],1)
            self.assertEqual(db.execute("SELECT status,length(original) FROM evidence WHERE id=?",(self.evidence.pk,)).fetchone(),("purged",0))
        self.assertFalse((root/"private-documents"/self.blob.object_key).exists())
        self.assertEqual(recovery.check_restore(row.pk)["status"],"verified")

    def test_intake_receipts_restore_without_resurrecting_deleted_content(self):
        intake=models.EvidenceIntake.objects.create(workspace=self.workspace,title="Historical intake",request_key="recovery-intake",
            request_hash="a"*64,created_by=self.owner)
        item=models.EvidenceIntakeItem.objects.create(intake=intake,client_ref="file1",assessment=self.case,
            filename=self.evidence.filename,sha256=self.evidence.digest,size=len(self.data),control_id="C08",
            period_start="2026-04-01",period_end="2026-06-30",scope_snapshot={},state="accepted",evidence=self.evidence,
            receipt=dict(evidence_id=self.evidence.pk,sha256=self.evidence.digest),uploaded_by=self.owner)
        models.EvidenceIntakeEvent.objects.create(intake=intake,item=item,action="upload_accepted",actor=self.owner,data={})
        models.EvidenceIntakeReview.objects.create(item=item,revision=1,evidence=self.evidence,sha256=self.evidence.digest,
            observation_hash="b"*64,outcome="needs_clarification",reason="Historical pending review",reviewer=self.operator)
        backup=self.backup()
        self.queue_purge();self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT evidence_id FROM backend_evidenceintakeitem WHERE id=?",(item.pk.hex,)).fetchone()[0],self.evidence.pk)
            self.assertEqual(db.execute("SELECT outcome FROM backend_evidenceintakereview WHERE item_id=?",(item.pk.hex,)).fetchone()[0],"needs_clarification")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_evidenceintakeevent WHERE intake_id=?",(intake.pk.hex,)).fetchone()[0],1)
            self.assertEqual(db.execute("SELECT status,length(original) FROM evidence WHERE id=?",(self.evidence.pk,)).fetchone(),("purged",0))
        self.assertFalse((root/"private-documents"/self.blob.object_key).exists())
        self.assertEqual(recovery.check_restore(row.pk)["status"],"verified")

    def test_restored_operations_require_fresh_review_and_polling_stays_disabled(self):
        today=timezone.localdate()
        record=models.OperationalRecord.objects.create(workspace=self.workspace,kind='consent',reference='fictional-restore-consent',
            owner=self.owner,created_by=self.owner,due_date=today,revision=1,status='closed')
        payload=dict(data={},citations=[],reason='Fictional closed metadata for restore reset')
        models.OperationalRecordVersion.objects.create(record=record,revision=1,payload=payload,sha256=service.digest(service.canonical(payload).encode()),actor=self.owner)
        watch=models.RegulatoryWatch.objects.create(workspace=self.workspace,owner=self.owner,created_by=self.owner,url='https://ndpc.gov.ng/test.pdf',title='Fictional watch')
        result,root=self.prepared(self.backup())
        from contextlib import closing
        with closing(sqlite3.connect(root/'database.sqlite3')) as db:
            state,revision=db.execute('SELECT status,revision FROM backend_operationalrecord WHERE id=?',(record.pk.hex,)).fetchone()
            self.assertEqual((state,revision),('open',2))
            self.assertEqual(db.execute('SELECT count(*) FROM backend_operationalrecordversion WHERE record_id=?',(record.pk.hex,)).fetchone()[0],2)
            self.assertEqual(db.execute('SELECT active FROM backend_regulatorywatch WHERE id=?',(watch.pk.hex,)).fetchone()[0],0)
        record.refresh_from_db();watch.refresh_from_db()
        self.assertEqual(record.status,'closed');self.assertTrue(watch.active)

    def prepared(self,backup):
        row=recovery.check_backup(backup.pk,prepare=True,reason="Fictional recovery drill")
        self.assertEqual(row.status,"prepared")
        return row,recovery.folder("RECOVERY_RESTORE_ROOT",row.pk)

    def test_restore_revokes_signing_keys_signatures_challenges_and_invitation_outbox(self):
        from backend import signature_format as fmt
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        private=Ed25519PrivateKey.generate();public=fmt.b64(private.public_key().public_bytes_raw())
        key=models.SigningKey.objects.create(user=self.owner,label='Fictional backup signer',public_key=public,fingerprint=fmt.digest(private.public_key().public_bytes_raw()),mfa_revision=1)
        payload=dict(schema='compliaid-signature/1',algorithm='Ed25519',purpose='internal',key_fingerprint=key.fingerprint)
        report=models.ComplianceReport.objects.create(workspace=self.workspace,title='Fictional restore signing metadata',request_hash=uuid4().hex,snapshot={},snapshot_sha256='a'*64,created_by='fixture')
        challenge=models.SigningChallenge.objects.create(actor=self.owner,purpose='internal',key=key,report=report,payload=payload,payload_sha256=fmt.digest(fmt.encoded(payload)),session_binding='fictional-session-hash',expires_at=timezone.now()+timedelta(minutes=5))
        proof=fmt.envelope(payload,public,fmt.b64(private.sign(fmt.encoded(payload))))
        signature=models.AuditSignature.objects.create(report=report,actor=self.owner,key=key,challenge=challenge,kind='internal',payload=payload,signature=proof['signature'],public_key=public,sha256=proof['sha256'])
        grant=models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.operator,kind='partner',status='offered',permissions=['signatures.read'],scope={'assessment_ids':[self.case.pk]},starts_at=timezone.now(),expires_at=timezone.now()+timedelta(hours=1),reason='Fictional restore-only engagement',reference='fixture',created_by=self.owner,approved_by=self.owner)
        handoff=models.DPCOHandoff.objects.create(report=report,internal_signature=signature,grant=grant,identity={},created_by=self.owner)
        email=models.SigningInvitationEmail.objects.create(handoff=handoff)
        backup=self.backup()
        # A later revocation cannot be undone by restoring the earlier coordinated backup.
        key.revoked_at=timezone.now();key.save(update_fields=['revoked_at'])
        result,root=self.prepared(backup)
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertIsNotNone(db.execute('SELECT revoked_at FROM backend_signingkey WHERE id=?',(key.pk.hex,)).fetchone()[0])
            self.assertIsNotNone(db.execute('SELECT used_at FROM backend_signingchallenge WHERE id=?',(challenge.pk.hex,)).fetchone()[0])
            self.assertEqual(db.execute('SELECT count(*) FROM backend_auditsignaturerevocation WHERE signature_id=?',(signature.pk.hex,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT status FROM backend_signinginvitationemail WHERE id=?',(email.pk,)).fetchone()[0],'cancelled')
            self.assertEqual(db.execute('SELECT status FROM backend_accessgrant WHERE id=?',(grant.pk.hex,)).fetchone()[0],'revoked')
        self.assertFalse(models.AuditSignatureRevocation.objects.exists())
        email.refresh_from_db();self.assertEqual(email.status,'pending')

    def returned_document_fixture(self):
        from backend import signature_format as fmt
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        private=Ed25519PrivateKey.generate();public=fmt.b64(private.public_key().public_bytes_raw())
        key=models.SigningKey.objects.create(user=self.owner,label='Fictional return recovery signer',public_key=public,fingerprint=fmt.digest(private.public_key().public_bytes_raw()),mfa_revision=1)
        payload=dict(schema='compliaid-signature/1',algorithm='Ed25519',purpose='internal',key_fingerprint=key.fingerprint)
        snapshot=dict(evidence=[],assessment_runs=[])
        report=models.ComplianceReport.objects.create(workspace=self.workspace,title='Fictional returned-document recovery metadata',request_hash=uuid4().hex,
            snapshot=snapshot,snapshot_sha256=service.digest(service.canonical(snapshot).encode()),created_by='fixture')
        challenge=models.SigningChallenge.objects.create(actor=self.owner,purpose='internal',key=key,report=report,payload=payload,payload_sha256=fmt.digest(fmt.encoded(payload)),session_binding='fixture',expires_at=timezone.now()+timedelta(minutes=5))
        proof=fmt.envelope(payload,public,fmt.b64(private.sign(fmt.encoded(payload))))
        signature=models.AuditSignature.objects.create(report=report,actor=self.owner,key=key,challenge=challenge,kind='internal',payload=payload,signature=proof['signature'],public_key=public,sha256=proof['sha256'])
        grant=models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.operator,kind='partner',status='offered',permissions=['reports.read'],scope={},starts_at=timezone.now(),expires_at=timezone.now()+timedelta(hours=1),reason='Fictional recovery fixture',reference='fixture',created_by=self.owner,approved_by=self.owner)
        handoff=models.DPCOHandoff.objects.create(report=report,internal_signature=signature,grant=grant,identity={},created_by=self.owner)
        engagement=models.AuditorEngagement.objects.create(handoff=handoff)
        raw=b'Fictional returned audit report';blob=private_storage.store(self.workspace.pk,raw,'fixture',purpose='dpco_deliverable')
        blob.state='clean';blob.save()
        row=models.AuditorDeliverable.objects.create(engagement=engagement,kind='final_audit_report',version=1,filename='returned.txt',sha256=blob.sha256,size=blob.size,
            request_key='fixture',request_hash='a'*64,blob=blob,content_status='available',uploaded_by=self.operator,metadata={})
        models.AuditorDeliverableReview.objects.create(deliverable=row,outcome='accepted',sha256=row.sha256,reason='Fictional historical review',actor=self.owner)
        models.AuditorDeliverable.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(days=8))
        return row,blob

    def test_returned_original_restore_requires_quarantine_and_fresh_review(self):
        returned,blob=self.returned_document_fixture()
        row,root=self.prepared(self.backup())
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertEqual(db.execute('SELECT content_status FROM backend_auditordeliverable WHERE id=?',(returned.pk.hex,)).fetchone()[0],'recovery_review')
            self.assertEqual(db.execute('SELECT state FROM backend_privateblob WHERE id=?',(blob.pk.hex,)).fetchone()[0],'quarantined')
            self.assertEqual(db.execute('SELECT outcome FROM backend_auditordeliverablereview WHERE deliverable_id=?',(returned.pk.hex,)).fetchone()[0],'accepted')
        returned.refresh_from_db();self.assertEqual(returned.content_status,'available')
        self.assertEqual(recovery.check_restore(row.pk)['status'],'verified')

    def test_old_backup_cannot_resurrect_purged_returned_document(self):
        returned,blob=self.returned_document_fixture()
        snapshot=dict(evidence=[],assessment_runs=[],record_coverage=dict(auditor_records=[dict(files=[dict(id=str(returned.pk))])]))
        report=models.ComplianceReport.objects.create(workspace=self.workspace,title='Fictional returned archive copy',request_hash=uuid4().hex,
            snapshot=snapshot,snapshot_sha256=service.digest(service.canonical(snapshot).encode()),created_by='fixture')
        copy_blob=private_storage.store(self.workspace.pk,b'Fictional cached returned archive','fixture',purpose='audit_pack')
        pack=models.AuditPack.objects.create(report=report,manifest={},archive=b'',blob=copy_blob,sha256=copy_blob.sha256,size=copy_blob.size,created_by='fixture')
        models.AuditPack.objects.filter(pk=pack.pk).update(created_at=timezone.now()-timedelta(days=8))
        job=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.owner,execution_user=self.owner,
            kind='workspace_export',fingerprint=uuid4().hex,payload={},status='succeeded')
        export_blob=private_storage.store(self.workspace.pk,b'Fictional copied workspace export','fixture',purpose='workspace_export')
        export=models.WorkspaceExport.objects.create(workspace=self.workspace,job=job,lifecycle_revision=1,source_fingerprint='a'*64,
            inventory=dict(evidence_ids=[],case_ids=[],report_ids=[str(report.pk)],included_audit_pack_ids=[str(pack.pk)]),
            blob=export_blob,sha256=export_blob.sha256,size=export_blob.size,content_status='available',created_by='fixture')
        models.WorkspaceExport.objects.filter(pk=export.pk).update(created_at=timezone.now()-timedelta(days=8))
        backup=self.backup();self.policy()
        preview=self.call('/v1/retention/previews',dict(export_ids=[str(returned.pk)],reason='Fictional returned original purge'),'POST')
        self.call('/v1/retention/previews/'+preview['id']+'/purge/jobs',dict(preview_sha256=preview['snapshot_sha256'],acknowledge_scope=True),'POST',status=202)
        self.assertEqual(jobs.perform_one('fixture',self.workspace.pk),'succeeded')
        row,root=self.prepared(backup)
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertEqual(db.execute('SELECT content_status FROM backend_auditordeliverable WHERE id=?',(returned.pk.hex,)).fetchone()[0],'purged')
            self.assertEqual(db.execute('SELECT count(*) FROM backend_auditordeliverablereview WHERE deliverable_id=?',(returned.pk.hex,)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT content_status FROM backend_auditpack WHERE id=?',(pack.pk.hex,)).fetchone()[0],'purged')
            self.assertEqual(db.execute('SELECT content_status FROM backend_workspaceexport WHERE id=?',(export.pk.hex,)).fetchone()[0],'purged')
        for item in (blob,copy_blob,export_blob): self.assertFalse((root/'private-documents'/item.object_key).exists())
        self.assertEqual(recovery.check_restore(row.pk)['status'],'verified')

    def risk_derivative_fixture(self):
        from backend import content_risk
        observation=content_risk.evidence_observation(self.evidence)
        models.ContentRiskDecision.objects.create(observation=observation,revision=1,outcome='cleared',reason='Fictional historical clearance',reviewer=self.owner)
        raw=b'Fictional redacted derivative';blob=private_storage.store(self.workspace.pk,raw,'fixture')
        blob.state='clean';blob.save()
        child=models.Evidence.objects.create(id=uuid4().hex,case=self.case,filename='redacted.txt',seq=1,digest=blob.sha256,
            original=b'',blob=blob,status='extracted',actor='user:'+str(self.operator.pk),created=(timezone.now()-timedelta(days=8)).isoformat())
        models.Exhibit.objects.create(version=child,locator='line:1',body=raw.decode())
        derivative=models.RedactedDerivative.objects.create(source=observation,evidence=child,ranges={},created_by=self.operator,
            approved_by=self.owner,approved_at=timezone.now(),approval_reason='Fictional historical approval')
        return observation,derivative,blob

    def test_restore_revokes_email_invitations_and_requires_new_redaction_review(self):
        returned,_=self.returned_document_fixture();handoff=returned.engagement.handoff
        observation,derivative,_=self.risk_derivative_fixture()
        invite=models.DPCOEmailInvitation.objects.create(report=handoff.report,internal_signature=handoff.internal_signature,email='fictional@example.test',identity={},
            capabilities={},reason='Fictional restore metadata',expires_at=timezone.now()+timedelta(hours=1),request_key='restore-email',request_hash='a'*64,created_by=self.owner)
        delivery=models.DPCOEmailDelivery.objects.create(invitation=invite,generation=1)
        check,root=self.prepared(self.backup())
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertEqual(db.execute('SELECT status FROM backend_dpcoemailinvitation WHERE id=?',(invite.pk.hex,)).fetchone()[0],'revoked')
            self.assertEqual(db.execute('SELECT status FROM backend_dpcoemaildelivery WHERE id=?',(delivery.pk,)).fetchone()[0],'cancelled')
            self.assertEqual(db.execute('SELECT rules_version FROM backend_contentriskobservation WHERE id=?',(observation.pk.hex,)).fetchone()[0],'recovery-review-required')
            self.assertEqual(db.execute('SELECT approved_by_id,approved_at FROM backend_redactedderivative WHERE id=?',(derivative.pk.hex,)).fetchone(),(None,None))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM backend_contentriskdecision WHERE observation_id=?',(observation.pk.hex,)).fetchone()[0],1)
        self.assertEqual(recovery.check_restore(check.pk)['status'],'verified')

    def test_old_backup_cannot_resurrect_a_redacted_derivative_of_purged_evidence(self):
        observation,derivative,blob=self.risk_derivative_fixture();backup=self.backup();self.queue_purge()
        self.assertEqual(jobs.perform_one('fixture',self.workspace.pk),'succeeded')
        check,root=self.prepared(backup)
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertEqual(db.execute('SELECT status FROM evidence WHERE id=?',(derivative.evidence_id,)).fetchone()[0],'purged')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM backend_redactedderivative WHERE id=?',(derivative.pk.hex,)).fetchone()[0],1)
        self.assertFalse((root/'private-documents'/blob.object_key).exists())
        self.assertEqual(recovery.check_restore(check.pk)['status'],'verified')

    def test_restore_cancels_pending_cycle_preparations_and_retains_proposal_history(self):
        from backend import audit_cycles,cycle_preparation
        cycle=models.AuditCycle.objects.create(workspace=self.workspace,name='Fictional setup cycle',start='2026-01-01',end='2026-12-31',created_by='fixture')
        cycle.refresh_from_db()
        payload=dict(schema='cycle-preparation/1',workspace_id=str(self.workspace.pk),cycle=audit_cycles.data(cycle),source_cycle=None,
            proposed_by_user_id=self.owner.pk,kind='owner_assignment',command={'items':[]},preview={'items':[]})
        from backend.planning import freeze
        payload=freeze(payload)
        proposal=models.CyclePreparation.objects.create(workspace=self.workspace,cycle=cycle,kind='owner_assignment',payload=payload,sha256=cycle_preparation.fp(payload),
            request_key='fictional-restored-preparation',request_hash='a'*64,created_by=self.owner,expires_at=timezone.now()+timedelta(hours=24))
        models.CyclePreparationEvent.objects.create(preparation=proposal,revision=1,action='proposed',actor=self.owner,reason='Fictional historical proposal',data={})
        result,root=self.prepared(self.backup())
        with recovery.db_open(root/'database.sqlite3') as db:
            self.assertEqual(db.execute('SELECT status,revision,sha256 FROM backend_cyclepreparation WHERE id=?',(proposal.pk.hex,)).fetchone(),('cancelled',2,proposal.sha256))
            self.assertEqual(db.execute('SELECT action FROM backend_cyclepreparationevent WHERE preparation_id=? ORDER BY revision',(proposal.pk.hex,)).fetchall(),[('proposed',),('recovery_cancelled',)])
        proposal.refresh_from_db();self.assertEqual(proposal.status,'proposed')
        self.assertEqual(recovery.check_restore(result.pk)['status'],'verified')

    def policy(self):
        self.call("/v1/retention/policy",dict(base_revision=0,enabled=True,evidence_days=1,export_days=1,rationale="Fictional policy"),"PUT")

    def queue_purge(self):
        self.policy()
        preview=self.call("/v1/retention/previews",dict(evidence_ids=[self.evidence.pk],reason="Fictional deletion"),"POST")
        job=self.call(f"/v1/retention/previews/{preview['id']}/purge/jobs",dict(preview_sha256=preview["snapshot_sha256"],acknowledge_scope=True),"POST",status=202)
        return models.BackgroundJob.objects.get(pk=job["id"])

    def test_backup_command_copies_exact_database_and_private_files(self):
        output=io.StringIO()
        call_command("backup_platform",reason="Fictional backup",stdout=output)
        result=json.loads(output.getvalue())
        self.assertEqual(result["status"],"ready")
        manifest,head,events=recovery.verify_backup(result["id"])
        self.assertEqual(len(manifest["objects"]),1)
        self.assertEqual(manifest["objects"][0]["sha256"],self.blob.sha256)
        root=Path(result["directory"])
        self.assertEqual((root/self.blob.object_key).read_bytes(),self.data)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT filename FROM evidence").fetchone()[0],"fixture.txt")
        self.assertEqual(head["journal_id"],manifest["journal"]["journal_id"])

    def test_backup_holds_writer_during_database_and_file_copy(self):
        original=recovery.object_inventory
        def locked(*args,**kwargs):
            from django.db import connection
            name=str(connection.settings_dict["NAME"])
            with sqlite3.connect(name,uri=name.startswith("file:"),timeout=0) as other:
                with self.assertRaises(sqlite3.OperationalError):
                    other.execute("UPDATE backend_workspace SET name='racing update'")
            return original(*args,**kwargs)
        with patch("backend.recovery.object_inventory",side_effect=locked):
            self.assertEqual(self.backup().status,"ready")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.name,"Fictional recovery workspace")

    def test_missing_or_corrupt_file_fails_backup_and_records_failure(self):
        private_storage.path_for(self.blob).write_bytes(b"CORRUPT")
        with self.assertRaisesMessage(service.Conflict,"recovery_object_integrity"):
            self.backup()
        row=models.RecoveryBackup.objects.get()
        self.assertEqual((row.status,row.error_code),("failed","recovery_object_integrity"))
        self.assertFalse((recovery.folder("RECOVERY_BACKUP_ROOT",row.pk)/"manifest.json").exists())

    def test_modified_database_and_object_are_rejected_and_checks_record_failure(self):
        backup=self.backup()
        path=recovery.folder("RECOVERY_BACKUP_ROOT",backup.pk)/"database.sqlite3"
        old=path.read_bytes(); path.write_bytes(b"corrupt")
        with self.assertRaisesMessage(service.Conflict,"recovery_database_hash"):
            recovery.check_backup(backup.pk,prepare=True)
        self.assertEqual(models.RecoveryCheck.objects.get().status,"failed")
        path.write_bytes(old)
        (path.parent/self.blob.object_key).write_bytes(b"corrupt")
        with self.assertRaisesMessage(service.Conflict,"recovery_object_integrity"):
            recovery.check_backup(backup.pk)

    def test_manifest_tampering_and_extra_files_are_rejected(self):
        backup=self.backup(); root=recovery.folder("RECOVERY_BACKUP_ROOT",backup.pk)
        path=root/"manifest.json"; original=path.read_bytes()
        value=json.loads(original); value["created_at"]="invented"; path.write_text(json.dumps(value))
        with self.assertRaisesMessage(service.Conflict,"recovery_manifest_not_attested"):
            recovery.verify_backup(backup.pk)
        path.write_bytes(original)
        (root/"unexpected-secret.txt").write_text("must not be copied")
        with self.assertRaisesMessage(service.Conflict,"recovery_unexpected_backup_file"):
            recovery.verify_backup(backup.pk)

    def test_restore_preserves_later_deletion_and_does_not_change_live_files(self):
        backup=self.backup()
        self.queue_purge()
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        row,root=self.prepared(backup)
        self.assertGreaterEqual(row.report["reconciliation"]["purged_payloads"],1)
        self.assertFalse((root/"private-documents"/self.blob.object_key).exists())
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status,length(original) FROM evidence WHERE id=?",(self.evidence.pk,)).fetchone(),("purged",0))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM exhibit").fetchone()[0],0)
        self.assertEqual(recovery.check_restore(row.pk)["status"],"verified")
        self.evidence.refresh_from_db()
        self.assertEqual(self.evidence.status,"purged")

    def test_pending_purge_restores_as_unavailable_without_claiming_deletion(self):
        backup=self.backup(); self.queue_purge()
        job=jobs.claim("interrupted",self.workspace.pk); retention.begin(job)
        row,root=self.prepared(backup)
        self.assertEqual(row.report["reconciliation"]["pending_purges"],1)
        self.assertTrue((root/"private-documents"/self.blob.object_key).exists())
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status FROM evidence").fetchone()[0],"purging")
            self.assertEqual(db.execute("SELECT state FROM backend_privateblob").fetchone()[0],"purging")

    def test_closed_state_after_backup_is_preserved_and_old_access_disabled(self):
        backup=self.backup()
        with transaction.atomic():
            offboarding.shutdown(self.workspace)
            offboarding.transition(self.workspace,"closing","fixture","Fictional closure",{})
            offboarding.transition(self.workspace,"closed","fixture","Fictional closure complete",{})
        row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT state,lifecycle_revision FROM backend_workspace").fetchone(),("closed",3))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM auth_user WHERE is_active=1").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_membership WHERE active=1").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM django_session").fetchone()[0],0)
        self.assertTrue(get_user_model().objects.get(pk=self.owner.pk).is_active)

    def test_legal_hold_created_after_backup_is_reinstated_conservatively(self):
        backup=self.backup()
        hold=self.call("/v1/retention/holds",dict(scope="workspace",reason="Preserve fixture records"),"POST")
        self.call(f"/v1/retention/holds/{hold['id']}/release",dict(reason="Fixture release"),"POST")
        row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT reason FROM backend_legalhold").fetchone()[0],"Preserve fixture records")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_holdrelease").fetchone()[0],0)

    def test_restore_cancels_interrupted_jobs_and_requires_rescanning(self):
        job=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.owner,execution_user=self.owner,
            kind="assessment",fingerprint="fixture",payload={})
        jobs.claim("fixture",self.workspace.pk)
        backup=self.backup(); row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status,retryable,lease_token FROM backend_backgroundjob").fetchone(),("cancelled",0,None))
            self.assertEqual(db.execute("SELECT state,scan_token FROM backend_privateblob").fetchone(),("quarantined",None))
        job.refresh_from_db()
        self.assertEqual(job.status,"running")
        self.assertTrue(private_storage.path_for(self.blob).exists())

    def test_candidate_freshness_and_post_prepare_corruption(self):
        backup=self.backup(); row,root=self.prepared(backup)
        path=root/"database.sqlite3"; original=path.read_bytes(); path.write_bytes(b"corrupt")
        with self.assertRaisesMessage(service.Conflict,"recovery_candidate_integrity"):
            recovery.check_restore(row.pk)
        path.write_bytes(original)
        self.call("/v1/retention/holds",dict(scope="workspace",reason="New hold"),"POST")
        with self.assertRaisesMessage(service.Conflict,"recovery_candidate_stale"):
            recovery.check_restore(row.pk)

    def test_journal_loss_corruption_and_truncation_block_restore(self):
        backup=self.backup()
        path=Path(settings.RECOVERY_JOURNAL_ROOT)/"head.json"; original=path.read_bytes(); path.unlink()
        with self.assertRaisesMessage(service.Conflict,"recovery_journal_missing"):
            recovery.verify_backup(backup.pk)
        path.write_bytes(original)
        event=Path(settings.RECOVERY_JOURNAL_ROOT)/"events/000000000001.json"
        value=json.loads(event.read_bytes()); value["payload"]["holds"]=["tamper"]; event.write_text(json.dumps(value))
        with self.assertRaisesMessage(service.Conflict,"recovery_journal_corrupt"):
            recovery.verify_backup(backup.pk)

    def test_unavailable_journal_blocks_purge_before_unlink_and_closure_commit(self):
        journal.initialise()
        with patch("backend.recovery_journal.append_raw",side_effect=OSError("private error")):
            self.call(f"/v1/workspaces/{self.workspace.pk}/offboarding/start",dict(base_revision=1,reason="Blocked closure"),"POST",status=409)
            self.workspace.refresh_from_db()
            self.assertEqual(self.workspace.state,"active")
            self.queue_purge()
            self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"failed")
        self.evidence.refresh_from_db()
        self.assertEqual(self.evidence.status,"extracted")
        self.assertTrue(private_storage.path_for(self.blob).exists())

    def test_backup_api_restricted_to_verified_platform_operator(self):
        backup=self.backup()
        self.call("/v1/recovery/backups",status=403)
        self.assertEqual(Client(HTTP_HOST="localhost").get("/v1/recovery/backups").status_code,401)
        listing=self.call("/v1/recovery/backups",client=self.operator_client)
        self.assertEqual(listing["backups"][0]["id"],str(backup.pk))
        detail=self.call(f"/v1/recovery/backups/{backup.pk}",client=self.operator_client)
        self.assertNotIn("object_key",json.dumps(detail))
        self.call(f"/v1/recovery/backups/{uuid4()}",client=self.operator_client,status=404)
        models.AccountProfile.objects.filter(user=self.operator).update(email_verified=False)
        self.call("/v1/recovery/backups",client=self.operator_client,status=403)

    def test_commands_prepare_and_recheck_without_live_replacement(self):
        backup=self.backup(); output=io.StringIO()
        call_command("check_backup",str(backup.pk),stdout=output)
        self.assertEqual(json.loads(output.getvalue())["status"],"verified")
        output=io.StringIO()
        call_command("prepare_restore",str(backup.pk),reason="Fictional drill",stdout=output)
        result=json.loads(output.getvalue())
        output=io.StringIO(); call_command("check_restore",result["id"],stdout=output)
        self.assertFalse(json.loads(output.getvalue())["live_data_replaced"])
        with self.assertRaises(CommandError):
            call_command("check_backup",str(uuid4()),stdout=io.StringIO())

    def test_roots_and_manifest_object_keys_cannot_escape_storage(self):
        with override_settings(RECOVERY_BACKUP_ROOT=settings.PRIVATE_DOCUMENT_ROOT):
            with self.assertRaisesMessage(service.Conflict,"recovery_roots_must_be_separate"):
                self.backup()
        for key in ("../escape","C:/escape","objects/../../escape",self.blob.object_key+"/extra"):
            with self.assertRaises(service.Conflict):
                recovery.key_for((self.blob.pk.hex,str(self.workspace.pk),key,self.blob.sha256,self.blob.size,"clean"))

    def test_later_deletion_removes_dependent_cached_exports_from_old_backup(self):
        snapshot=dict(evidence=[dict(id=self.evidence.pk)],assessment_runs=[dict(snapshot=dict(case=dict(id=self.case.pk)))])
        report=models.ComplianceReport.objects.create(workspace=self.workspace,title="Fictional report",request_hash="fixture",
            snapshot=snapshot,snapshot_sha256="fixture",created_by="fixture")
        data=b"Fictional old audit pack"; blob=private_storage.store(self.workspace.pk,data,"fixture",purpose="audit_pack")
        pack=models.AuditPack.objects.create(report=report,manifest={},archive=b"",blob=blob,sha256=blob.sha256,size=blob.size,
            created_by="fixture",created_at=timezone.now()-timedelta(days=8))
        models.AuditPack.objects.filter(pk=pack.pk).update(created_at=timezone.now()-timedelta(days=8))
        job=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.owner,execution_user=self.owner,
            kind="workspace_export",fingerprint="fixture",payload={},status="succeeded")
        data=b"Fictional workspace copy"; wb=private_storage.store(self.workspace.pk,data,"fixture",purpose="workspace_export")
        export=models.WorkspaceExport.objects.create(workspace=self.workspace,job=job,lifecycle_revision=1,source_fingerprint="fixture",
            inventory=dict(evidence_ids=[self.evidence.pk],case_ids=[self.case.pk],report_ids=[str(report.pk)],included_audit_pack_ids=[str(pack.pk)]),
            blob=wb,sha256=wb.sha256,size=wb.size,content_status="available",created_by="fixture")
        models.WorkspaceExport.objects.filter(pk=export.pk).update(created_at=timezone.now()-timedelta(days=8))
        backup=self.backup(); self.queue_purge()
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        row,root=self.prepared(backup)
        for b in (self.blob,blob,wb): self.assertFalse((root/"private-documents"/b.object_key).exists())
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT content_status FROM backend_auditpack").fetchone()[0],"purged")
            self.assertEqual(db.execute("SELECT content_status FROM backend_workspaceexport").fetchone()[0],"purged")

    def test_valid_but_older_journal_cannot_override_live_high_watermark(self):
        backup=self.backup()
        head_path=Path(settings.RECOVERY_JOURNAL_ROOT)/"head.json"; old=head_path.read_bytes()
        self.call("/v1/retention/holds",dict(scope="workspace",reason="Later hold"),"POST")
        new=json.loads(head_path.read_bytes())
        path=journal.child(settings.RECOVERY_JOURNAL_ROOT,f"events/{new['sequence']:012d}.json")
        path.unlink(); head_path.write_bytes(old)
        with self.assertRaisesMessage(service.Conflict,"recovery_journal_rollback_or_identity_mismatch"):
            recovery.verify_backup(backup.pk)

    def test_interrupted_head_publication_is_not_silently_discarded(self):
        backup=self.backup()
        with patch("backend.recovery_journal.os.replace",side_effect=OSError("interrupted")):
            self.call(f"/v1/workspaces/{self.workspace.pk}/offboarding/start",dict(base_revision=1,reason="Interrupted closure"),"POST",status=409)
        self.workspace.refresh_from_db(); self.assertEqual(self.workspace.state,"active")
        with self.assertRaisesMessage(service.Conflict,"recovery_journal_uncommitted_head"):
            recovery.verify_backup(backup.pk)

    def test_deletion_intent_survives_crash_after_unlink_before_database_commit(self):
        backup=self.backup(); self.queue_purge()
        original=models.Evidence.save
        def interrupted(row,*args,**kwargs):
            if row.status=="purged": raise RuntimeError("simulated crash after unlink")
            return original(row,*args,**kwargs)
        with patch.object(models.Evidence,"save",interrupted):
            self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"retry_wait")
        self.assertFalse(private_storage.path_for(self.blob).exists())
        self.evidence.refresh_from_db(); self.assertEqual(self.evidence.status,"purging")
        row,root=self.prepared(backup)
        self.assertFalse((root/"private-documents"/self.blob.object_key).exists())
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status FROM evidence").fetchone()[0],"purged")

    def test_authenticated_artifact_can_rebuild_a_lost_backup_registry_entry(self):
        backup=self.backup()
        models.RecoveryBackup.objects.filter(pk=backup.pk).delete()
        result=recovery.check_backup(backup.pk)
        self.assertEqual(result.status,"verified")
        self.assertTrue(models.RecoveryBackup.objects.filter(pk=backup.pk,status="ready").exists())

    def test_prepare_failure_never_publishes_a_receipt_or_replaces_live_database(self):
        backup=self.backup()
        with patch("backend.recovery.reconcile",side_effect=RuntimeError("interrupted preparation")):
            with self.assertRaises(RuntimeError): recovery.check_backup(backup.pk,prepare=True)
        row=models.RecoveryCheck.objects.get()
        self.assertEqual(row.status,"failed")
        self.assertFalse((recovery.folder("RECOVERY_RESTORE_ROOT",row.pk)/"receipt.json").exists())
        self.assertEqual(models.Evidence.objects.get(pk=self.evidence.pk).status,"extracted")
        self.assertEqual(private_storage.path_for(self.blob).read_bytes(),self.data)

    def test_restoration_preserves_new_incident_pause_and_stops_old_workers(self):
        from backend import monitoring
        monitoring.worker_start("pre-backup-worker",mode="watch")
        backup=self.backup()
        with transaction.atomic():
            models.OperationalControl.objects.create(scope="global",service="jobs",revision=1,paused=True)
            journal.record("operation_control",dict(scope="global",service="jobs",revision=1,paused=True,
                actor="operator",reason="Incident after backup",effects={},created_at=timezone.now().isoformat()))
        row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT service,revision,paused FROM backend_operationalcontrol").fetchone(),("jobs",1,1))
            self.assertEqual(db.execute("SELECT state,current_job_id FROM backend_workerheartbeat").fetchone(),("stopped",None))

    def test_restore_retires_mfa_secrets_and_recovery_codes(self):
        from backend import security
        import base64
        encrypted=security.encrypt(base64.b32encode(b"fictional-mfa-secret!").decode())
        models.MFADevice.objects.create(user=self.owner,enabled=True,revision=2,encrypted_secret=encrypted)
        models.MFARecoveryCode.objects.create(user=self.owner,revision=2,digest="a"*64)
        backup=self.backup(); row,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT enabled,encrypted_secret,revision FROM backend_mfadevice").fetchone(),(0,"",3))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_mfarecoverycode").fetchone()[0],0)

    def test_restore_requires_fresh_customer_consent_for_delegated_access(self):
        grant=models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.operator,kind="support",status="active",
            permissions=["assessments.read"],scope=dict(assessment_ids=[self.case.pk]),starts_at=timezone.now(),
            expires_at=timezone.now()+timedelta(hours=1),reason="Fictional support consent",reference="TEST",
            created_by=self.operator,approved_by=self.owner,accepted_at=timezone.now())
        models.AccessGrantEvent.objects.create(grant=grant,revision=1,action="approved",actor=self.owner,reason="Fixture approval")
        backup=self.backup(); row,root=self.prepared(backup)
        self.assertEqual(row.report["reconciliation"]["access_grants_revoked"],1)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status,revision FROM backend_accessgrant").fetchone(),("revoked",2))
            self.assertEqual(db.execute("SELECT action FROM backend_accessgrantevent ORDER BY revision DESC LIMIT 1").fetchone()[0],"recovery_revoked")
        grant.refresh_from_db(); self.assertEqual(grant.status,"active")

    def test_restore_requires_fresh_source_publication_review(self):
        payload=dict(controls=["C06"],effective_from="2025-09-19",effective_until=None,passages={},legal_review="pending")
        publication=models.LibraryPublication.objects.create(payload=payload,sha256=service.digest(service.canonical(payload).encode()),created_by=self.operator)
        models.LibraryPublicationEvent.objects.create(publication=publication,action="created",actor=self.operator,reason="Fixture draft")
        models.LibraryPublicationEvent.objects.create(publication=publication,action="published",actor=self.owner,reason="Fixture approval")
        backup=self.backup(); row,root=self.prepared(backup)
        self.assertEqual(row.report["reconciliation"]["library_publications_withdrawn"],1)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT action,actor_id FROM backend_librarypublicationevent ORDER BY id DESC LIMIT 1").fetchone(),("withdrawn",None))
        self.assertFalse(publication.events.filter(action="withdrawn").exists())

    def shared_requirement(self):
        from backend import library
        from backend.db import queries
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        url,meta=next((u,m) for u,m in manifest.items() if m.get("sha256")==library.B02)
        queries.execute("DELETE FROM search")
        library.index_edition(queries,library.B02,meta,(library.ROOT/"library"/meta["file"]).read_bytes(),".pdf")
        library.seed_history(queries)
        models.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=library.B02)
        case=models.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity=self.case.entity,
            application=self.case.application,environment=self.case.environment,start=self.case.start,end=self.case.end,control="C08")
        basis=service.regulatory_basis(queries,service.get_case(queries,dict(workspace=str(self.workspace.pk)),case.pk),[])["periodic_review"]
        row=models.WorkspaceRequirement.objects.create(workspace=self.workspace,case=case,source_id=basis["id"],source_snapshot=basis,
            title="Fictional restore review",owner=self.owner,created_by="fixture")
        models.RequirementEvent.objects.create(requirement=row,revision=1,action="created",actor="fixture",reason="Fictional fixture")
        self.evidence.status="ready_for_review"; self.evidence.save()
        return row

    def test_restore_retains_requirement_reviews_but_requires_fresh_review(self):
        row=self.shared_requirement()
        linked=self.call(f"/v1/compliance/requirements/{row.pk}/evidence-links",
            dict(base_revision=1,evidence_id=self.evidence.pk,reason="Fictional referenced original"),"POST")
        reviewed=self.call(f"/v1/compliance/requirements/{row.pk}/reviews",dict(base_revision=linked["revision"],assertion="The fictional source packet is present",
            outcome="supported",reason="Fixture evidence presence review, not compliance",citations=[dict(version=self.evidence.pk,locator="line:1")],run_id=None),"POST")
        self.assertEqual(reviewed["review_status"],"supported")
        backup=self.backup(); result,root=self.prepared(backup)
        self.assertEqual(result.report["reconciliation"]["requirement_reviews_reset"],1)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT review_epoch,revision FROM backend_workspacerequirement").fetchone(),(1,reviewed["revision"]+1))
            self.assertEqual(db.execute("SELECT outcome FROM backend_requirementreview").fetchone()[0],"supported")
            self.assertEqual(db.execute("SELECT action,actor FROM backend_requirementevent ORDER BY revision DESC LIMIT 1").fetchone(),
                ("recovery_review_reset","system:recovery"))
        self.assertEqual(self.call(f"/v1/compliance/requirements/{row.pk}")["review_status"],"supported")

    def test_post_backup_link_and_recipient_hold_preserve_the_shared_original(self):
        row=self.shared_requirement()
        backup=self.backup()
        hold=self.call("/v1/retention/holds",dict(scope="assessment",target_id=row.case_id,reason="Fictional recipient hold",reference="TEST"),"POST")
        self.call(f"/v1/compliance/requirements/{row.pk}/evidence-links",
            dict(base_revision=1,evidence_id=self.evidence.pk,reason="Fictional post-backup association"),"POST")
        result,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            protected=db.execute("SELECT preserved_evidence_ids FROM backend_legalhold").fetchone()[0]
            self.assertIn(self.evidence.pk,json.loads(protected))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_requirementevidencelink").fetchone()[0],0)
        self.assertTrue(models.RequirementEvidenceLink.objects.filter(requirement=row).exists())

    def test_restore_keeps_human_lifecycle_history_and_changes_support_epoch(self):
        row=self.shared_requirement()
        linked=self.call(f"/v1/compliance/requirements/{row.pk}/evidence-links",
            dict(base_revision=1,evidence_id=self.evidence.pk,reason="Fictional lifecycle original"),"POST")
        decided=self.call(f"/v1/compliance/requirements/{row.pk}/lifecycle",dict(base_revision=linked["revision"],
            status="evidence_submitted",reason="Human acknowledged supplied evidence",run_id=None,review_due_on=None,
            review_basis="",acknowledge_scope=True),"POST")
        backup=self.backup(); result,root=self.prepared(backup)
        with recovery.db_open(root/"database.sqlite3") as db:
            state,actor,snapshot=db.execute("SELECT status,actor_id,snapshot FROM backend_requirementlifecycledecision").fetchone()
            self.assertEqual((state,actor),("evidence_submitted",self.owner.pk))
            old=json.loads(snapshot)["inputs"]["review_epoch"]
            epoch,revision=db.execute("SELECT review_epoch,revision FROM backend_workspacerequirement").fetchone()
            self.assertGreater(epoch,old)
            self.assertEqual(revision,decided["revision"]+1)
        self.assertEqual(models.WorkspaceRequirement.objects.get(pk=row.pk).review_epoch,0)

    def test_restore_withdraws_document_approvals_without_mutating_source(self):
        # Synthetic historical records isolate restore behavior; document API tests cover approval gates.
        company=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        profile=models.CompanyProfile.objects.create(organisation=company,revision=1,legal_name=self.case.entity,
            registration_number="TEST-RC",country="Nigeria",registered_address="Fictional address",business_activities="Fictional",
            contact_name="Fixture",contact_email="fixture@example.com",representative_authority="Fixture",created_by="fixture")
        facts=models.DocumentInput.objects.create(workspace=self.workspace,organisation=company,title="Fixture",revision=1,created_by=self.owner)
        payload=dict(data={},citations=[],scope={},profile={})
        version=models.DocumentInputVersion.objects.create(record=facts,revision=1,profile=profile,payload=payload,
            sha256=service.digest(service.canonical(payload).encode()),support_sha256="fixture",created_by=self.owner)
        template=models.DocumentTemplate.objects.create(key="fixture",revision=1,kind="privacy_policy",payload={},
            sha256=service.digest(b"{}"),created_by=self.owner)
        doc=models.WorkspaceDocument.objects.create(workspace=self.workspace,organisation=company,title="Fixture",kind="privacy_policy",revision=1,created_by=self.owner)
        draft=models.WorkspaceDocumentVersion.objects.create(document=doc,revision=1,template=template,inputs=version,payload={},sha256=service.digest(b"{}"),support_sha256="fixture",created_by=self.owner)
        for target,row in (("template",template),("inputs",version),("draft",draft)):
            models.DocumentReview.objects.create(**{target:row},outcome="approved",reason="Synthetic historical fixture",payload_sha256=row.sha256,support_sha256="fixture",actor=self.operator)
        backup=self.backup()
        models.DocumentReview.objects.create(draft=draft,outcome="withdrawn",reason="Fixture post-backup withdrawal",payload_sha256=draft.sha256,support_sha256="",actor=self.operator)
        result,root=self.prepared(backup)
        self.assertEqual(result.report["reconciliation"]["document_approvals_withdrawn"],3)
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_documentreview WHERE outcome='withdrawn' AND actor_id IS NULL").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT review_epoch FROM backend_workspacedocument").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT review_epoch FROM backend_documentinput").fetchone()[0],1)
        self.assertEqual(models.DocumentReview.objects.filter(outcome="withdrawn").count(),1)
        doc.refresh_from_db(); self.assertEqual(doc.review_epoch,0)
