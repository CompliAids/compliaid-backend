"""Bundle copy deletion survives a real coordinated SQLite/file restore."""
import unittest
from uuid import uuid4
from django.utils import timezone
from backend import models, private_storage, jobs, recovery
from .test_recovery import RecoveryTests


class CollectorRecoveryTests(RecoveryTests):
    def test_bundle_family_tombstones_survive_older_backup(self):
        blob=private_storage.store(self.workspace.pk,b"Fictional child copy","fixture")
        blob.state="clean"; blob.save()
        child=models.Evidence.objects.create(id=uuid4().hex,case=self.case,filename="child.txt",seq=1,
            digest=blob.sha256,original=b"",blob=blob,status="extracted",actor="fixture",created=self.evidence.created)
        parent_job=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.owner,execution_user=self.owner,
            kind="collector_intake",fingerprint="1"*64,payload={},evidence=self.evidence,status="succeeded")
        bundle=models.CollectorBundle.objects.create(workspace=self.workspace,case=self.case,external_id=uuid4(),archive=self.evidence,
            job=parent_job,approved_by=self.owner,validated_at=timezone.now(),manifest_sha256="2"*64,preview_sha256="3"*64,scope_sha256="4"*64)
        models.CollectorMember.objects.create(bundle=bundle,file_id="child",path="files/child.txt",evidence_kind="other",
            captured_at=timezone.now(),evidence=child)
        backup=self.backup()
        self.queue_purge()
        self.assertEqual(jobs.perform_one("family-purge",self.workspace.pk),"succeeded")
        row,root=self.prepared(backup)
        for original in (self.blob,blob):
            self.assertFalse((root/"private-documents"/original.object_key).exists())
        with recovery.db_open(root/"database.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM evidence WHERE status='purged'").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM backend_collectorbundle").fetchone()[0],1)
        self.assertEqual(recovery.check_restore(row.pk)["status"],"verified")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([CollectorRecoveryTests("test_bundle_family_tombstones_survive_older_backup")])
