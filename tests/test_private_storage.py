from .security_support import login as security_login
"""Private file boundaries and fail-closed quarantine through the real workspace APIs."""
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from backend import jobs, models, private_storage, service
from .private_support import PrivateStorageTestMixin, evidence_path






@override_settings(LOCAL_DEV=False)
class PrivateStorageTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.manager,self.mc=self.account("manager")
        self.contributor,self.cc=self.account("contributor")
        self.reviewer,self.rc=self.account("reviewer")
        self.viewer,self.vc=self.account("viewer")
        self.other,self.oc=self.account("other")
        self.workspace=models.Workspace.objects.create(name="Private storage fixture",created_by=self.manager)
        self.foreign=models.Workspace.objects.create(name="Other workspace",created_by=self.other)
        for user,role in ((self.manager,"owner"),(self.contributor,"contributor"),(self.reviewer,"reviewer"),(self.viewer,"viewer")):
            models.Membership.objects.create(workspace=self.workspace,user=user,role=role)
        models.Membership.objects.create(workspace=self.foreign,user=self.other,role="owner")
        models.Control.objects.create(id="C08",title="Access review",mapping="B02",owner_evidence="",procedure="")
        self.scope=dict(entity="Fictional Storage Bank",application="Settlement Desk",environment="production",start="2026-04-01",end="2026-06-30")
        self.case=self.call("/assessments",self.scope,"POST")["id"]
        self.path="/assessments/"+self.case+"/evidence"
        self.rows=[dict(kind="schedule",cadence="quarterly",at="2026-06-20T09:00:00+01:00",
            **{k:self.scope[k] for k in ("entity","application","environment")})]
        self.data=json.dumps(self.rows).encode()

    def account(self,name):
        user=get_user_model().objects.create(username=name+"@example.com",email=name+"@example.com")
        models.AccountProfile.objects.create(user=user,email_verified=True)
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(client,user)
        return user,client

    def call(self,path,body=None,method="GET",client=None,status=200,workspace=None,binary=False,key=None):
        client=client or self.mc
        headers={"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"]=key
        raw=body if isinstance(body,bytes) else json.dumps(body or {})
        response=client.generic(method,"/v1"+path,data=raw,
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:800])
        return response if binary else response.json()

    def upload(self,async_job=False,name="fixture.json",**kwargs):
        return self.call(self.path+("/jobs" if async_job else "")+"?filename="+name,self.data,"POST",
            kwargs.pop("client",self.cc),status=202 if async_job else 200,**kwargs)

    def test_private_original_download_has_auth_scope_integrity_and_safe_headers(self):
        uploaded=self.upload()
        version=models.Evidence.objects.select_related("blob").get(pk=uploaded["id"])
        self.assertEqual(bytes(version.original),b"")
        self.assertEqual(version.blob.state,"available")
        self.assertEqual(version.blob.workspace,str(self.workspace.pk))
        self.assertNotIn("fixture",version.blob.object_key)
        self.assertEqual(evidence_path(version.pk).read_bytes(),self.data)
        response=self.call(self.path+"/"+version.pk+"/original",client=self.vc,binary=True)
        self.assertEqual(response.content,self.data)
        self.assertEqual(response["X-Content-SHA256"],service.digest(self.data))
        self.assertEqual(response["Cache-Control"],"private, no-store")
        self.assertEqual(response["X-Content-Type-Options"],"nosniff")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        metadata=self.call(self.path+"/"+version.pk+"/storage")
        self.assertNotIn("object_key",json.dumps(metadata))
        self.assertNotIn("private-documents",json.dumps(metadata))

    def test_foreign_workspace_is_rejected_before_reading_any_file(self):
        uploaded=self.upload()
        with patch("backend.private_storage.read",side_effect=AssertionError("Must not read foreign files")):
            self.call(self.path+"/"+uploaded["id"]+"/original",client=self.oc,workspace=self.foreign.pk,status=404)
        self.call(self.path+"/"+uploaded["id"]+"/storage",client=self.oc,workspace=self.foreign.pk,status=404)
        models.Membership.objects.filter(user=self.viewer,workspace=self.workspace).update(active=False)
        self.call(self.path+"/"+uploaded["id"]+"/original",client=self.vc,status=404)








    def test_bad_object_keys_and_tampered_files_are_blocked(self):
        eid=self.upload()["id"]
        version=models.Evidence.objects.select_related("blob").get(pk=eid)
        real_key=version.blob.object_key
        models.PrivateBlob.objects.filter(pk=version.blob_id).update(object_key="../outside")
        self.call(self.path+"/"+eid+"/original",status=409)
        models.PrivateBlob.objects.filter(pk=version.blob_id).update(object_key=real_key)
        evidence_path(eid).write_bytes(b"tampered")
        self.call(self.path+"/"+eid+"/original",status=409)

    def test_identical_documents_in_different_workspaces_have_separate_objects(self):
        first=self.upload()
        case=self.call("/assessments",self.scope,"POST",self.oc,workspace=self.foreign.pk)["id"]
        second=self.call("/assessments/"+case+"/evidence?filename=fixture.json",self.data,"POST",self.oc,workspace=self.foreign.pk)
        a=models.Evidence.objects.select_related("blob").get(pk=first["id"]).blob
        b=models.Evidence.objects.select_related("blob").get(pk=second["id"]).blob
        self.assertEqual(a.sha256,b.sha256)
        self.assertNotEqual(a.object_key,b.object_key)
        self.assertNotEqual(private_storage.path_for(a),private_storage.path_for(b))
        with self.assertRaises(service.Missing):
            private_storage.read(a,str(self.foreign.pk))

    def test_legacy_copy_preserves_original_bytes_and_rows_but_requires_private_storage(self):
        eid=uuid4().hex
        version=models.Evidence.objects.create(id=eid,case_id=self.case,filename="legacy.json",seq=1,digest=service.digest(self.data),
            original=self.data,status="ready_for_review",actor="user:"+str(self.contributor.pk))
        models.Exhibit.objects.create(version=version,locator="record:1",body=json.dumps(self.rows[0]))
        self.call(self.path+"/"+eid+"/original",status=409)
        output=io.StringIO()
        call_command("migrate_private_documents",workspace=str(self.workspace.pk),stdout=output)
        self.assertEqual(json.loads(output.getvalue())["evidence"],1)
        version.refresh_from_db()
        self.assertEqual(bytes(version.original),self.data)
        self.assertEqual(version.blob.state,"available")
        self.assertEqual(self.call(self.path+"/"+eid+"/original",binary=True).content,self.data)
        self.assertEqual(self.call(self.path+"/"+eid)["rows"][0]["locator"],"record:1")


    def test_storage_failures_do_not_leak_paths_or_commit_partial_metadata(self):
        with patch("backend.storage_backends.os.open",side_effect=PermissionError("private-host-path-secret")):
            response=self.call(self.path+"?filename=fixture.json",self.data,"POST",self.cc,status=409)
        self.assertNotIn("private-host-path-secret",json.dumps(response))
        self.assertEqual((models.Evidence.objects.count(),models.PrivateBlob.objects.count()),(0,0))

    def test_missing_file_and_cross_workspace_blob_reference_fail_closed(self):
        uploaded=self.upload()
        version=models.Evidence.objects.select_related("blob").get(pk=uploaded["id"])
        path=evidence_path(version.pk)
        path.unlink()
        result=self.call(self.path+"/"+version.pk+"/original",status=409)
        self.assertNotIn(str(path),json.dumps(result))
        path.write_bytes(self.data)
        models.PrivateBlob.objects.filter(pk=version.blob_id).update(workspace=str(self.foreign.pk))
        self.call(self.path+"/"+version.pk+"/original",status=404)
        self.call(self.path+"/"+version.pk+"/storage",status=404)

    def test_upload_and_worker_need_no_antivirus_configuration(self):
        with override_settings(DOCUMENT_SCANNER="nonexistent.removed.Scanner"):
            result=self.upload(async_job=True)
            self.assertEqual(jobs.perform_one("no-antivirus"),"succeeded")
        version=models.Evidence.objects.select_related("blob").get(pk=result["input"]["evidence_id"])
        self.assertEqual(version.blob.state,"available")
        self.assertEqual(version.status,"ready_for_review")
        self.assertEqual(models.BlobScan.objects.count(),0)
        self.assertEqual(self.call(self.path+"/"+version.pk+"/original",binary=True).content,self.data)
        self.assertNotIn("scan_required",self.call(self.path+"/"+version.pk+"/storage")["storage"])

    def test_manual_hold_and_explicit_release_preserve_original_and_rows(self):
        uploaded=self.upload();eid=uploaded["id"]
        rows=self.call(self.path+"/"+eid)["rows"]
        self.call(self.path+"/"+eid+"/quarantine",{"reason":"Manual investigation"},"POST")
        self.call(self.path+"/"+eid+"/original",status=409)
        self.call(self.path+"/"+eid+"/release",{"reason":"Investigation complete"},"POST",self.cc,status=403)
        self.call(self.path+"/"+eid+"/release",{"reason":"Investigation complete"},"POST",self.mc)
        self.assertEqual(self.call(self.path+"/"+eid)["rows"],rows)
        self.assertEqual(self.call(self.path+"/"+eid+"/original",binary=True).content,self.data)

    def test_removal_migration_releases_pending_storage_and_retires_only_scanner_work(self):
        from importlib import import_module
        from django.apps import apps
        pending=private_storage.store(self.workspace.pk,b"pending","fixture")
        held=private_storage.store(self.workspace.pk,b"held","fixture")
        models.PrivateBlob.objects.filter(pk=pending.pk).update(state="quarantined")
        models.PrivateBlob.objects.filter(pk=held.pk).update(state="held")
        def job(kind,status,error):
            return models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.manager,execution_user=self.manager,kind=kind,status=status,error_code=error,fingerprint=uuid4().hex,payload={})
        scan=job("scan_evidence","queued","")
        extraction=job("extract_evidence","failed","scanner_unavailable")
        invalid=job("extract_evidence","failed","invalid_document")
        import_module("backend.migrations.0044_remove_antivirus_dependency").retire_antivirus(apps,None)
        pending.refresh_from_db();held.refresh_from_db();scan.refresh_from_db();extraction.refresh_from_db();invalid.refresh_from_db()
        self.assertEqual((pending.state,held.state),("available","held"))
        self.assertEqual((scan.status,extraction.status,invalid.status),("cancelled","queued","failed"))
