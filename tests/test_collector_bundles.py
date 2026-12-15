"""Provider-neutral intake, native evidence reuse and preservation boundaries."""
import copy
import io
import json
import stat
import unittest
import zipfile
from uuid import uuid4
from unittest.mock import patch
from pathlib import Path
from django.conf import settings
from django.utils import timezone
from django.test import override_settings
from backend import collector_format as fmt, models, jobs, service, private_storage, retention, offboarding
from .test_shared_compliance import SharedComplianceTests


class CollectorBundleTests(SharedComplianceTests):
    def bundle(self, change=None):
        data=json.dumps(self.rows).encode()
        manifest=dict(schema_version=fmt.VERSION,bundle_id=str(uuid4()),workspace_id=str(self.workspace.pk),
            collector=dict(name="fictional",version="0.1",provider="unselected",mode="read_only",permissions=["read:accounts"]),
            scope=self.scope.copy(),capture=dict(started_at="2026-06-20T08:00:00Z",completed_at="2026-06-20T09:00:00Z"),
            files=[dict(file_id="accounts",path="files/accounts.json",sha256=service.digest(data),size=len(data),
                media_type="application/json",evidence_kind="account_roster",captured_at="2026-06-20T08:30:00Z")],warnings=[])
        if change: change(manifest)
        return manifest,fmt.build(manifest,{"accounts":data})

    @property
    def path(self): return f"/assessments/{self.a}/collector-bundles"

    def submit(self, manifest=None, data=None, actor="owner", status=202, headers=None):
        if manifest is None: manifest,data=self.bundle()
        receipt=self.call(self.path+"/preview",dict(manifest=manifest,archive_sha256=service.digest(data),archive_size=len(data)),"POST")
        client=getattr(self,"client" if actor=="owner" else actor+"_client")
        values=dict(HTTP_X_WORKSPACE_ID=str(self.workspace.pk),HTTP_X_CSRFTOKEN=client.get("/v1/auth/csrf").json()["csrfToken"],
            HTTP_X_CUSTOMER_UPLOAD_APPROVED="true",HTTP_X_COLLECTOR_BUNDLE_ID=manifest["bundle_id"],
            HTTP_X_BUNDLE_SHA256=receipt["archive_sha256"],HTTP_X_MANIFEST_SHA256=receipt["manifest_sha256"],
            HTTP_X_PREVIEW_SHA256=receipt["preview_sha256"])
        values.update(headers or {})
        response=client.generic("POST","/v1"+self.path,data=data,content_type="application/zip",**values)
        self.assertEqual(response.status_code,status,response.content[:1600])
        return response.json()

    def finish(self):
        self.assertEqual(jobs.perform_one("collector-test",str(self.workspace.pk)),"succeeded")
        self.assertEqual(jobs.perform_one("collector-test",str(self.workspace.pk)),"succeeded")

    def case_dict(self): return dict(self.scope,workspace=str(self.workspace.pk),id=self.a)

    def test_intake_reuses_quarantine_extraction_and_requirement_links(self):
        result=self.submit(actor="contributor")
        archive=models.Evidence.objects.get(pk=result["archive_evidence_id"])
        self.assertFalse(private_storage.released(archive))
        self.assertEqual(models.CollectorMember.objects.count(),0)
        self.assertEqual(jobs.perform_one("parent",str(self.workspace.pk)),"succeeded")
        archive.refresh_from_db(); self.assertFalse(private_storage.released(archive))
        self.assertEqual(jobs.perform_one("child",str(self.workspace.pk)),"succeeded")
        archive.refresh_from_db(); self.assertTrue(private_storage.released(archive))
        current=self.call(self.path+"/"+result["id"])
        self.assertEqual(current["status"],"ready_for_review")
        member=current["members"][0]
        rows=self.call(f"/assessments/{self.a}/evidence/{member['evidence_id']}")
        self.assertTrue(rows["rows"])
        self.link(self.rb,dict(id=member["evidence_id"]))
        self.assertFalse(models.Confirmation.objects.exists())
        self.assertFalse(models.Run.objects.exists())
        self.assertFalse(current["source_claims_verified"])
        exported,_=offboarding.collect(self.workspace.pk,0,timezone.now().isoformat())
        self.assertEqual(len(exported["tables"]["collector_bundles"]),1)
        self.assertEqual(len(exported["tables"]["collector_members"]),1)
        self.assertFalse(offboarding.collect(self.foreign.pk,0,timezone.now().isoformat())[0]["tables"]["collector_bundles"])

    def test_preview_is_stateless_and_duplicates_reuse_one_job(self):
        manifest,data=self.bundle(); counts=self.file_counts()
        self.call(self.path+"/preview",dict(manifest=manifest,archive_sha256=service.digest(data),archive_size=len(data)),"POST")
        self.assertEqual(counts,self.file_counts())
        first=self.submit(manifest,data)
        again=self.submit(manifest,data,status=200)
        self.assertEqual(first["id"],again["id"])
        self.assertEqual(models.CollectorBundle.objects.count(),1)
        self.assertEqual(models.BackgroundJob.objects.filter(kind="collector_intake").count(),1)
        changed=copy.deepcopy(manifest); changed["collector"]["version"]="0.2"
        self.submit(changed,fmt.build(changed,{"accounts":json.dumps(self.rows).encode()}),status=409)

    def test_docx_collector_member_uses_quarantine_and_records_paragraph_provenance(self):
        from .test_document_formats import docx
        raw=docx();manifest,_=self.bundle()
        manifest["files"][0].update(path="files/accounts.docx",sha256=service.digest(raw),size=len(raw),
            media_type=fmt.MEDIA[".docx"])
        receipt=self.submit(manifest,fmt.build(manifest,{"accounts":raw}),actor="contributor")
        self.finish()
        member=models.CollectorMember.objects.get(bundle_id=receipt["id"])
        v=models.Evidence.objects.select_related("blob","case").get(pk=member.evidence_id)
        self.assertTrue(private_storage.released(v))
        self.assertEqual(v.extraction.metadata["locators"]["paragraph:1"]["method"],"docx_text")
        self.assertEqual(private_storage.evidence_bytes(v,str(self.workspace.pk)),raw)
        self.assertFalse(models.Confirmation.objects.exists())

    def test_bulk_intake_duplicate_keeps_collector_child_job_and_parent_fence(self):
        bundle=self.submit(actor="contributor")
        self.finish()
        member=models.CollectorMember.objects.select_related("evidence__blob").get(bundle_id=bundle["id"])
        v=member.evidence
        job=models.BackgroundJob.objects.get(evidence=v)
        before=dict(job.payload)
        raw=json.dumps(self.rows).encode()
        body=dict(title="Collected file review",items=[dict(client_ref="accounts",assessment_id=self.a,
            filename=v.filename,sha256=v.digest,size=len(raw),control_id="C08",
            period_start=self.scope["start"],period_end=self.scope["end"])])
        headers=dict(HTTP_X_WORKSPACE_ID=str(self.workspace.pk),HTTP_IDEMPOTENCY_KEY="collector-duplicate",
            HTTP_X_CSRFTOKEN=self.contributor_client.get("/v1/auth/csrf").json()["csrfToken"])
        response=self.contributor_client.post("/v1/evidence-intakes",data=json.dumps(body),content_type="application/json",**headers)
        self.assertEqual(response.status_code,200,response.content)
        item=response.json()["items"][0]
        response=self.contributor_client.put(item["upload_url"],data=raw,content_type="application/octet-stream",**headers)
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(response.json()["job_id"],str(job.pk))
        self.assertTrue(response.json()["receipt"]["duplicate"])
        job.refresh_from_db();self.assertEqual(job.payload,before)
        self.assertEqual(models.BackgroundJob.objects.filter(evidence=v).count(),1)
        self.call(f"/assessments/{self.a}/evidence/{bundle['archive_evidence_id']}/quarantine",dict(reason="Fictional archive hold"),"POST")
        intake=models.EvidenceIntakeItem.objects.get(pk=item["id"]).intake
        response=self.client.get("/v1/evidence-intakes/"+str(intake.pk),HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(response.json()["items"][0]["state"],"attention_required")

    def test_approval_hash_and_csrf_are_required(self):
        for headers,status in [({"HTTP_X_CUSTOMER_UPLOAD_APPROVED":"false"},400),
            ({"HTTP_X_BUNDLE_SHA256":"0"*64},400),({"HTTP_X_PREVIEW_SHA256":"0"*64},409),
            ({"HTTP_X_CSRFTOKEN":""},403)]:
            self.submit(status=status,headers=headers)
        self.assertFalse(models.CollectorBundle.objects.exists())

    def test_role_and_workspace_boundaries(self):
        self.call(self.path+"/preview",{},"POST",actor="viewer",status=403)
        self.call(self.path,actor="outsider",wid=self.foreign.pk,status=404)
        grant=self.grant([self.a],["assessments.read","evidence.read"])
        self.call(self.path,actor="partner",grant=grant,status=403)
        grant.permissions.append("collectors.read"); grant.save()
        self.call(self.path,actor="partner",grant=grant)
        self.call(self.path+"/preview",{},"POST",actor="partner",grant=grant,status=403)

    def test_invalid_scope_and_manifest_never_enter_queue(self):
        for mutate in [lambda m:m["scope"].update(entity="Different"),lambda m:m.update(workspace_id=str(self.foreign.pk)),
            lambda m:m["collector"].update(token="secret"),lambda m:m["collector"].update(mode="write"),
            lambda m:m["capture"].update(started_at="2026-06-20T08:00:00"),
            lambda m:m["files"][0].update(path="../accounts.json")]:
            manifest,data=self.bundle(mutate)
            self.call(self.path+"/preview",dict(manifest=manifest,archive_sha256=service.digest(data),archive_size=len(data)),"POST",status=400)
        self.assertFalse(models.CollectorBundle.objects.exists())

    def test_inner_hash_failure_publishes_no_members(self):
        manifest,data=self.bundle(lambda m:m["files"][0].update(sha256="0"*64))
        result=self.submit(manifest,data)
        self.assertEqual(jobs.perform_one("bad",str(self.workspace.pk)),"failed")
        self.assertEqual(models.BackgroundJob.objects.get(pk=result["job_id"]).error_code,"bundle_file_integrity")
        self.assertFalse(models.CollectorMember.objects.exists())

    def test_archive_scanner_failure_publishes_no_members(self):
        self.submit()
        with override_settings(DOCUMENT_SCANNER="tests.test_private_storage.InfectedScanner"):
            self.assertEqual(jobs.perform_one("infected",str(self.workspace.pk)),"failed")
        self.assertFalse(models.CollectorMember.objects.exists())

    def test_child_hold_blocks_archive_and_parent_hold_blocks_child(self):
        result=self.submit(); self.finish()
        bundle=models.CollectorBundle.objects.select_related("archive__blob").get(pk=result["id"])
        child=bundle.members.get().evidence
        models.PrivateBlob.objects.filter(pk=child.blob_id).update(state="held")
        self.assertFalse(private_storage.released(bundle.archive))
        models.PrivateBlob.objects.filter(pk=child.blob_id).update(state="clean")
        models.PrivateBlob.objects.filter(pk=bundle.archive.blob_id).update(state="held")
        child.refresh_from_db(); self.assertFalse(private_storage.released(child))

    def test_legal_hold_and_deletion_expand_to_archive_and_members(self):
        result=self.submit(); self.finish()
        bundle=models.CollectorBundle.objects.get(pk=result["id"]); child=bundle.members.get().evidence
        family={bundle.archive_id,child.pk}
        selected=dict(evidence_ids=[child.pk],export_ids=[])
        self.call("/retention/holds",dict(scope="evidence",target_id=child.pk,reason="Fictional preservation",reference="TEST"),"POST")
        snapshot=retention.manifest(self.workspace.pk,selected)
        self.assertEqual({t["target_id"] for t in snapshot["targets"]},family)
        for target in snapshot["targets"]: self.assertIn("legal_hold",target["blockers"])
        self.assertEqual(selected["evidence_ids"],[child.pk])

    def test_permission_removed_before_worker_prevents_publication(self):
        self.submit(actor="contributor")
        models.Membership.objects.filter(workspace=self.workspace,user=self.contributor).delete()
        self.assertEqual(jobs.perform_one("revoked",str(self.workspace.pk)),"failed")
        self.assertFalse(models.CollectorMember.objects.exists())

    def test_unsafe_zip_members_and_duplicate_json_are_rejected(self):
        manifest,data=self.bundle()
        for name in ("../escape.txt","files/nested.zip","C:/escape.txt","files\\escape.txt"):
            buffer=io.BytesIO(data)
            with zipfile.ZipFile(buffer,"a") as archive: archive.writestr(name,b"bad")
            with self.assertRaises(fmt.BundleInvalid): fmt.parse(buffer.getvalue(),self.case_dict())
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as archive:
            archive.writestr("manifest.json",'{"schema_version":1,"schema_version":2}')
            archive.writestr("files/accounts.json",b"[]")
        with self.assertRaises(fmt.BundleInvalid): fmt.parse(buffer.getvalue(),self.case_dict())

    def test_publication_rollback_removes_uncommitted_member_files(self):
        self.submit()
        job=jobs.claim("rollback",str(self.workspace.pk)); prepared=jobs.prepare(job)
        before={p for p in Path(settings.PRIVATE_DOCUMENT_ROOT).rglob("*") if p.is_file()}
        real=jobs.principal; calls=[]
        def revoked_after_publish(current):
            calls.append(current.pk)
            if len(calls)>1: raise PermissionError("Membership changed")
            return real(current)
        with patch("backend.jobs.principal",side_effect=revoked_after_publish):
            with self.assertRaises(PermissionError): jobs.complete(job.pk,job.lease_token,prepared)
        self.assertFalse(models.CollectorMember.objects.exists())
        self.assertEqual(before,{p for p in Path(settings.PRIVATE_DOCUMENT_ROOT).rglob("*") if p.is_file()})

    def test_upload_pause_blocks_http_and_worker_claim(self):
        self.submit()
        models.OperationalControl.objects.create(scope=str(self.workspace.pk),service="uploads",paused=True)
        self.call(self.path+"/preview",{},"POST",status=409)
        self.assertIsNone(jobs.claim("paused",str(self.workspace.pk)))
        self.assertFalse(models.CollectorMember.objects.exists())

    def test_scanner_outage_is_retryable_and_creates_no_partial_evidence(self):
        result=self.submit()
        with override_settings(DOCUMENT_SCANNER="tests.test_private_storage.UnavailableScanner"):
            self.assertEqual(jobs.perform_one("outage",str(self.workspace.pk)),"retry_wait")
        self.assertFalse(models.CollectorMember.objects.exists())
        models.BackgroundJob.objects.filter(pk=result["job_id"]).update(available_at=timezone.now())
        self.finish()
        self.assertEqual(models.CollectorMember.objects.count(),1)

    def test_purge_removes_archive_copies_and_duplicate_cannot_resurrect(self):
        manifest,data=self.bundle(); result=self.submit(manifest,data); self.finish()
        bundle=models.CollectorBundle.objects.get(pk=result["id"]); child=bundle.members.get().evidence
        family=[bundle.archive_id,child.pk]
        paths=[private_storage.path_for(models.Evidence.objects.get(pk=eid).blob) for eid in family]
        models.Evidence.objects.filter(pk__in=family).update(created="2026-01-01T00:00:00+00:00")
        self.call("/retention/policy",dict(base_revision=0,enabled=True,evidence_days=1,export_days=1,rationale="Fictional retention"),"PUT")
        preview=self.call("/retention/previews",dict(evidence_ids=[child.pk],export_ids=[],reason="Fictional deletion"),"POST")
        self.assertTrue(preview["snapshot"]["eligible"])
        self.call(f"/retention/previews/{preview['id']}/purge/jobs",dict(preview_sha256=preview["snapshot_sha256"],acknowledge_scope=True),"POST",status=202)
        self.assertEqual(jobs.perform_one("purge",str(self.workspace.pk)),"succeeded")
        self.assertFalse(any(p.exists() for p in paths))
        self.assertEqual(set(models.Evidence.objects.filter(pk__in=family).values_list("status",flat=True)),{"purged"})
        self.submit(manifest,data,status=410)

    def test_symlink_member_is_rejected(self):
        manifest,data=self.bundle()
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,"w") as archive:
            archive.writestr("manifest.json",json.dumps(manifest))
            entry=zipfile.ZipInfo("files/accounts.json"); entry.external_attr=(stat.S_IFLNK|0o777)<<16
            archive.writestr(entry,b"target")
        with self.assertRaises(fmt.BundleInvalid): fmt.parse(buffer.getvalue(),self.case_dict())

    def test_multiple_files_create_independent_quarantined_evidence_jobs(self):
        manifest,data=self.bundle(); text=b"Fictional reviewer note: confirm completeness manually."
        item=dict(manifest["files"][0],file_id="review",path="files/review.txt",size=len(text),sha256=service.digest(text),
            media_type="text/plain",evidence_kind="access_review")
        manifest["files"].append(item)
        result=self.submit(manifest,fmt.build(manifest,{"accounts":json.dumps(self.rows).encode(),"review":text}))
        self.assertEqual(jobs.perform_one("multi",str(self.workspace.pk)),"succeeded")
        members=list(models.CollectorMember.objects.filter(bundle_id=result["id"]).select_related("evidence__blob"))
        self.assertEqual(len(members),2)
        self.assertTrue(all(v.evidence.blob.state=="quarantined" for v in members))
        self.assertEqual(jobs.perform_one("multi",str(self.workspace.pk)),"succeeded")
        self.assertEqual(jobs.perform_one("multi",str(self.workspace.pk)),"succeeded")
        self.assertEqual(self.call(self.path+"/"+result["id"])["status"],"ready_for_review")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(CollectorBundleTests(name) for name in CollectorBundleTests.__dict__ if name.startswith("test_"))
