"""Reusable originals, separate requirement reviews, reconciled summaries and tenant boundaries."""
import base64
import copy
import io
import json
import zipfile
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from backend import models, service, library, jobs, retention, offboarding, security
from backend.db import queries
from .private_support import PrivateStorageTestMixin
from .security_support import login
from . import test_privacy_milestone as privacy_tests


@override_settings(LOCAL_DEV=False)
class SharedComplianceTests(PrivateStorageTestMixin,TestCase):
    @classmethod
    def setUpTestData(cls):
        privacy_tests.PrivacyMilestoneTests.setUpTestData.__func__(cls)
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        url,meta=next((u,m) for u,m in manifest.items() if m.get("sha256")==library.B02)
        queries.execute("DELETE FROM search")
        library.index_edition(queries,library.B02,meta,(library.ROOT/"library"/meta["file"]).read_bytes(),".pdf")
        library.seed_history(queries)
        models.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=library.B02)
        for control in ("C08","C09"):
            models.Control.objects.create(id=control,title=control,mapping="B02",owner_evidence="",procedure="")

    def account(self,name,staff=False):
        user=get_user_model().objects.create(username=name+"@example.com",email=name+"@example.com",is_staff=staff)
        models.AccountProfile.objects.create(user=user,email_verified=True)
        models.MFADevice.objects.create(user=user,enabled=True,revision=1,
            encrypted_secret=security.encrypt(base64.b32encode(b"fictional-test-seed!!").decode()))
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost"); login(client,user)
        return user,client

    def setUp(self):
        super().setUp()
        self.owner,self.client=self.account("shared-owner")
        self.other,self.other_client=self.account("shared-reviewer")
        self.contributor,self.contributor_client=self.account("shared-contributor")
        self.viewer,self.viewer_client=self.account("shared-viewer")
        self.partner,self.partner_client=self.account("shared-partner")
        self.outsider,self.outsider_client=self.account("shared-outsider")
        self.editor,self.editor_client=self.account("source-editor",True)
        self.publisher,self.publisher_client=self.account("source-reviewer",True)
        self.editor.user_permissions.add(*Permission.objects.filter(content_type__app_label="backend",codename__in=["add_librarypublication","change_librarypublication"]))
        self.publisher.user_permissions.add(Permission.objects.get(content_type__app_label="backend",codename="change_librarypublication"))
        self.workspace=models.Workspace.objects.create(name="Shared compliance fixture",created_by=self.owner)
        self.foreign=models.Workspace.objects.create(name="Foreign",created_by=self.outsider)
        for user,role in ((self.owner,"owner"),(self.other,"reviewer"),(self.contributor,"contributor"),(self.viewer,"viewer")):
            models.Membership.objects.create(workspace=self.workspace,user=user,role=role)
        models.Membership.objects.create(workspace=self.foreign,user=self.outsider,role="owner")
        self.scope=dict(entity="Fictional Shared Bank",application="Identity Desk",environment="production",start="2026-04-01",end="2026-06-30")
        self.a=self.case("C08"); self.b=self.case("C09")
        self.ra=self.new_requirement(self.a,library.B02+"/III.1.1.b")
        self.rb=self.new_requirement(self.b,library.B02+"/III.1.1.d")
        common={k:self.scope[k] for k in ("entity","application","environment")}
        def fact(kind,**fields): return dict(common,kind=kind,at="2026-06-20T09:00:00+01:00",**fields)
        self.rows=[fact("licence",**{"class":"payment service bank"}),fact("schedule",cadence="quarterly"),
            fact("auth_population",path_count=1),fact("auth_path",path="admin",audience="employees",criticality="critical",sensitivity="Restricted"),
            fact("auth_config",path="admin",mfa="enforced",rbac="implemented",layered="implemented"),fact("auth_test",path="admin",outcome="mfa_required")]
        self.file=self.upload(self.a,self.rows)
        self.counts=self.file_counts()
        self.ra=self.link(self.ra,self.file)
        self.rb=self.link(self.rb,self.file)

    def call(self,path,body=None,method="GET",status=200,actor="owner",wid=None,grant=None,binary=False):
        client={"owner":self.client,"other":self.other_client,"contributor":self.contributor_client,"viewer":self.viewer_client,
            "partner":self.partner_client,"outsider":self.outsider_client,"editor":self.editor_client,"publisher":self.publisher_client}[actor]
        headers={"HTTP_X_WORKSPACE_ID":str(wid or self.workspace.pk)}
        if grant: headers["HTTP_X_ACCESS_GRANT_ID"]=str(grant.pk)
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,"/v1"+path,data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1800])
        return response if binary else response.json()

    def case(self,control,**changes):
        return self.call("/assessments",{**self.scope,"control":control,**changes},"POST")["id"]

    def new_requirement(self,cid,pid,**changes):
        return self.call("/compliance/requirements",dict(assessment_id=cid,source_passage_id=pid,title="Fictional separate requirement",
            owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=2)).isoformat(),reason="Fictional mapped requirement",**changes),"POST")

    def upload(self,cid,rows,name="shared.json",**kwargs):
        return self.call(f"/assessments/{cid}/evidence?filename={name}",json.dumps(rows).encode(),"POST",**kwargs)

    def get(self,row,**kwargs): return self.call("/compliance/requirements/"+row["id"],**kwargs)

    def link(self,row,evidence,**kwargs):
        return self.call(f"/compliance/requirements/{row['id']}/evidence-links",
            dict(base_revision=row["revision"],evidence_id=evidence["id"],reason="Review the same original for this requirement"),"POST",**kwargs)

    def unlink(self,row,**kwargs):
        links=self.call(f"/compliance/requirements/{row['id']}/evidence-links")
        active=next(l for l in links if not l["revoked_at"])
        return self.call(f"/compliance/requirements/{row['id']}/evidence-links/{active['id']}/revoke",
            dict(base_revision=row["revision"],reason="Detach only this association"),"POST",**kwargs)

    def review(self,row,outcome="supported",run=None,**kwargs):
        scope=("The policy states a quarterly access review; operating completion is not established."
               if row["assessment_id"]==self.a else "The supplied snapshot documents MFA, RBAC and layered configuration.")
        return self.call(f"/compliance/requirements/{row['id']}/reviews",
            dict(base_revision=row["revision"],assertion=scope,outcome=outcome,reason="Fictional evidence sufficiency review, not legal compliance",
                 citations=[dict(version=self.file["id"],locator="record:2" if row["assessment_id"]==self.a else "record:5")],run_id=run),"POST",actor=kwargs.pop("actor","other"),**kwargs)

    def assess(self,cid,**kwargs):
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST",**kwargs)
        return self.call(f"/assessments/{cid}/evaluate",preview["confirmation_input"],"POST",**kwargs)

    def file_counts(self):
        return (models.Evidence.objects.count(),models.Exhibit.objects.count(),models.PrivateBlob.objects.count())

    def grant(self,ids,permissions,**changes):
        return models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.partner,created_by=self.owner,approved_by=self.owner,
            kind="partner",status="active",permissions=permissions,scope={"assessment_ids":ids},
            starts_at=timezone.now()-timedelta(minutes=1),expires_at=timezone.now()+timedelta(hours=1),reason="Fictional consent",
            accepted_at=timezone.now(),**changes)

    def test_one_version_and_excerpt_support_two_requirements_without_copies(self):
        self.assertEqual(self.file_counts(),self.counts)
        self.assertEqual(models.RequirementEvidenceLink.objects.count(),2)
        for cid in (self.a,self.b):
            evidence=self.call(f"/assessments/{cid}/evidence")
            self.assertEqual([e["id"] for e in evidence],[self.file["id"]])
            rows=self.call(f"/assessments/{cid}/evidence/{self.file['id']}")
            self.assertEqual(rows["rows"][0]["locator"],"record:1")
        self.assertEqual(self.file_counts(),self.counts)

    def test_separate_reviews_do_not_merge_or_mark_met(self):
        a=self.review(self.ra); b=self.review(self.rb,"insufficient_evidence")
        self.assertEqual(a["review_status"],"supported")
        self.assertEqual(b["review_status"],"insufficient_evidence")
        self.assertEqual(self.get(self.ra)["review_status"],"supported")
        self.assertEqual(a["legal_review"],"pending")
        history=self.call(f"/compliance/requirements/{self.ra['id']}/reviews")
        self.assertNotIn("excerpt",history[0]["snapshot"]["citations"][0])
        self.assertNotIn("Met",json.dumps(a))
        summary=self.call("/compliance/summary")
        self.assertEqual(summary["review_status_counts"],dict(supported=1,insufficient_evidence=1))
        self.assertEqual(summary["active_evidence_links"],2)
        self.assertEqual(summary["distinct_linked_evidence_versions"],1)

    def test_cited_linked_facts_are_confirmed_separately_and_reports_use_same_original(self):
        before=models.Confirmation.objects.filter(case_id=self.a).count()
        result=self.assess(self.b)
        self.assertEqual(models.Confirmation.objects.filter(case_id=self.a).count(),before)
        self.assertEqual(next(f for f in result["findings"] if f["check"]=="operation")["status"],"evidenced")
        self.assertEqual(result["documents"][0]["id"],self.file["id"])
        self.assertEqual(result["documents"][0]["cited_rows"][0]["locator"],"record:1")
        stored=json.loads(models.Run.objects.get(pk=result["run_id"]).snapshot)
        self.assertEqual(stored["evidence_links"][0]["source_assessment_id"],self.a)
        self.assertEqual(self.call(f"/assessments/{self.b}/evidence/{self.file['id']}/original",binary=True).content,
            json.dumps(self.rows).encode())
        self.assertEqual(self.file_counts(),self.counts)

    def test_relinking_same_version_requires_new_confirmation_and_fences_job(self):
        result=self.assess(self.b)
        job=self.call(f"/assessments/{self.b}/runs/jobs",dict(fact_revision=1,evidence_versions=[self.file["id"]]),"POST",status=202)
        claimed=jobs.claim("shared-stale")
        row=self.unlink(self.get(self.rb)); row=self.link(row,self.file)
        self.assertFalse(self.get(row)["assessment"]["facts_current"])
        self.review(row,run=result["run_id"],status=409)
        self.call(f"/assessments/{self.b}/runs",{},"POST",status=409)
        preview=self.call(f"/assessments/{self.b}/evaluate",{},"POST")
        self.assertIsNone(preview["run_id"])
        self.assertEqual(jobs.perform_claimed(claimed),"failed")
        old=self.call(f"/assessments/{self.b}/runs/{result['run_id']}/report")
        self.assertEqual(old["evidence_found"],result["evidence_found"])
        self.call(f"/assessments/{self.b}/evaluate",preview["confirmation_input"],"POST")

    def test_detach_is_local_and_preserves_review_and_run_history(self):
        a=self.review(self.ra); b=self.review(self.rb)
        result=self.assess(self.b); before=models.Run.objects.get(pk=result["run_id"]).snapshot
        self.unlink(self.get(self.rb))
        self.assertEqual(self.get(self.ra)["review_status"],a["review_status"])
        self.assertEqual(self.get(self.rb)["review_status"],"review_stale")
        self.assertEqual(len(self.call(f"/compliance/requirements/{self.rb['id']}/reviews")),1)
        self.assertEqual(self.call(f"/assessments/{self.b}/evidence"),[])
        self.assertEqual(self.call(f"/assessments/{self.b}/runs/{result['run_id']}/report")["evidence_found"],result["evidence_found"])
        self.assertEqual(models.Run.objects.get(pk=result["run_id"]).snapshot,before)
        self.assertEqual(self.file_counts(),self.counts)

    def test_source_replacement_stales_links_without_auto_advancing(self):
        self.review(self.ra); self.review(self.rb); self.assess(self.b)
        replacement=self.upload(self.a,[*self.rows,{**self.rows[0],"class":"commercial bank"}])
        for r in (self.ra,self.rb):
            state=self.get(r)
            self.assertEqual(state["review_status"],"review_stale")
            self.assertEqual(state["evidence_status"],"source_superseded")
        self.assertEqual(self.call(f"/assessments/{self.b}/evidence")[0]["id"],self.file["id"])
        self.assertEqual(self.call(f"/assessments/{self.a}/evidence")[0]["id"],replacement["id"])
        self.call(f"/assessments/{self.b}/runs",{},"POST",status=409)
        self.review(self.get(self.rb),status=409)

    def test_quarantine_blocks_shared_reads_and_new_support(self):
        self.review(self.rb)
        self.call(f"/assessments/{self.a}/evidence/{self.file['id']}/quarantine",dict(reason="Fictional hold"),"POST")
        state=self.get(self.rb)
        self.assertEqual(state["evidence_status"],"blocked")
        self.assertEqual(state["review_status"],"review_stale")
        self.call(f"/assessments/{self.b}/evidence/{self.file['id']}/original",binary=True,status=409)
        self.review(state,status=409)

    def test_tampered_shared_original_cannot_be_downloaded_or_supported(self):
        from backend import private_storage
        row=models.Evidence.objects.select_related("blob").get(pk=self.file["id"])
        private_storage.path_for(row.blob).write_bytes(b"Fictional tampering")
        self.call(f"/assessments/{self.b}/evidence/{self.file['id']}/original",binary=True,status=409)
        self.review(self.rb,status=409)

    def test_foreign_blob_reference_blocks_shared_storage_metadata(self):
        row=models.Evidence.objects.get(pk=self.file["id"])
        models.PrivateBlob.objects.filter(pk=row.blob_id).update(workspace=str(self.foreign.pk))
        for cid in (self.a,self.b):
            self.call(f"/assessments/{cid}/evidence/{row.pk}/storage",status=404)
            self.call(f"/assessments/{cid}/evidence/{row.pk}/original",binary=True,status=404)

    def test_requirement_review_does_not_replace_assessment_acceptance(self):
        result=self.assess(self.b)
        reviewed=self.review(self.rb,run=result["run_id"])
        self.assertEqual(reviewed["review_status"],"supported")
        self.assertEqual(reviewed["assessment"]["review_status"],"awaiting_review")
        snapshot=self.call(f"/compliance/requirements/{self.rb['id']}/reviews")[0]["snapshot"]
        self.assertEqual(snapshot["run"]["id"],result["run_id"])
        self.assertNotIn("facts",snapshot["run"])
        self.assertEqual(self.call(f"/assessments/{self.b}/runs/{result['run_id']}")["review_status"],"awaiting_review")

    def test_revoked_link_history_does_not_leak_through_target_only_grant(self):
        result=self.assess(self.b)
        self.unlink(self.get(self.rb))
        grant=self.grant([self.b],["compliance.read","assessments.read","evidence.read","evidence.download"])
        self.call(f"/assessments/{self.b}/runs/{result['run_id']}/report",actor="partner",grant=grant,status=404)
        self.call(f"/assessments/{self.b}/evidence/{self.file['id']}/original",actor="partner",grant=grant,binary=True,status=404)

    def test_write_grants_cannot_read_response_metadata_without_read_capabilities(self):
        grant=self.grant([self.a,self.b],["compliance.manage"])
        self.call("/compliance/requirements/"+self.ra["id"],dict(base_revision=self.ra["revision"],title="Denied",reason="Test"),
            "PATCH",actor="partner",grant=grant,status=403)
        allowed=self.grant([self.a,self.b],["compliance.manage","compliance.read","assessments.read","evidence.read"])
        changed=self.call("/compliance/requirements/"+self.ra["id"],dict(base_revision=self.ra["revision"],title="Scoped metadata",reason="Fictional consent"),
            "PATCH",actor="partner",grant=allowed)
        self.assertEqual(changed["title"],"Scoped metadata")

    def test_bad_requirement_source_and_empty_supported_review_are_rejected(self):
        cid=self.case("C08")
        self.call("/compliance/requirements",dict(assessment_id=cid,source_passage_id=library.B02+"/III.1.1.d",
            title="Wrong control source",owner_user_id=None,due_date=None,reason="Test"),"POST",status=400)
        self.call(f"/compliance/requirements/{self.ra['id']}/reviews",dict(base_revision=self.ra["revision"],outcome="supported",
            assertion="Fictional assertion",reason="No citations",citations=[],run_id=None),"POST",actor="other",status=409)

    def test_foreign_workspace_cannot_link_read_count_or_assign(self):
        foreign_case=self.call("/assessments",dict(self.scope,control="C08"),"POST",actor="outsider",wid=self.foreign.pk)["id"]
        foreign_file=self.upload(foreign_case,self.rows,actor="outsider",wid=self.foreign.pk)
        self.link(self.ra,foreign_file,status=404)
        self.call("/compliance/requirements/"+self.ra["id"],actor="outsider",wid=self.foreign.pk,status=404)
        self.assertEqual(self.call("/compliance/summary",actor="outsider",wid=self.foreign.pk)["requirements"],0)
        self.call("/compliance/requirements/"+self.ra["id"],dict(base_revision=self.ra["revision"],owner_user_id=self.outsider.pk,reason="Foreign owner"),
            "PATCH",status=400)

    def test_partner_requires_explicit_new_capabilities_and_both_case_scopes(self):
        old=self.grant([self.a,self.b],["assessments.read","evidence.read"])
        self.call("/compliance/summary",actor="partner",grant=old,status=403)
        scoped=self.grant([self.b],["compliance.read","assessments.read","evidence.read"])
        self.assertEqual(self.call("/compliance/summary",actor="partner",grant=scoped)["requirements"],0)
        self.assertEqual(self.call("/compliance/requirements",actor="partner",grant=scoped)["count"],0)
        self.call("/compliance/requirements/"+self.rb["id"],actor="partner",grant=scoped,status=404)
        self.call(f"/assessments/{self.b}/evidence",actor="partner",grant=scoped,status=404)
        wide=self.grant([self.a,self.b],["compliance.read","assessments.read","evidence.read"])
        self.assertEqual(self.call("/compliance/summary",actor="partner",grant=wide)["requirements"],2)
        self.call(f"/assessments/{self.b}/evidence/{self.file['id']}/original",actor="partner",grant=wide,binary=True,status=403)
        wide.expires_at=timezone.now()-timedelta(seconds=1); wide.save()
        self.call("/compliance/summary",actor="partner",grant=wide,status=403)

    def test_grant_revocation_and_no_native_rights_augmentation(self):
        grant=models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.owner,created_by=self.other,approved_by=self.other,
            kind="partner",status="active",permissions=["compliance.read"],scope={"assessment_ids":[self.a,self.b]},starts_at=timezone.now()-timedelta(seconds=1),
            expires_at=timezone.now()+timedelta(hours=1),reason="Fictional restricted own context",accepted_at=timezone.now())
        self.call("/compliance/requirements/"+self.ra["id"],dict(base_revision=self.ra["revision"],title="Cannot augment",reason="Test"),
            "PATCH",grant=grant,status=403)
        grant.status="revoked"; grant.revoked_at=timezone.now(); grant.save()
        self.call("/compliance/summary",grant=grant,status=403)

    def test_native_roles_csrf_and_independent_review_are_enforced(self):
        self.review(self.ra,actor="owner",status=403)
        self.review(self.ra,actor="contributor",status=403)
        self.call("/compliance/requirements/"+self.ra["id"],dict(base_revision=self.ra["revision"],title="Denied",reason="Test"),
            "PATCH",actor="viewer",status=403)
        response=self.client.post("/v1/compliance/requirements/"+self.ra["id"]+"/reviews",data=json.dumps({}),
            content_type="application/json",HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)

    def test_revision_duplicate_bad_citation_and_wrong_run_rejected(self):
        self.link(self.ra,self.file,status=409)
        self.call(f"/compliance/requirements/{self.ra['id']}/reviews",dict(base_revision=self.ra["revision"],outcome="supported",
            assertion="Fictional assertion",reason="Invalid locator",citations=[dict(version=self.file["id"],locator="absent")],run_id=None),"POST",actor="other",status=400)
        self.review(self.ra)
        self.review(self.ra,status=409)
        run=self.assess(self.b)
        self.review(self.get(self.ra),run=run["run_id"],status=404)
        self.call("/compliance/requirements",dict(assessment_id=self.a,source_passage_id=library.B02+"/III.1.1.b",
            title="Duplicate",owner_user_id=None,due_date=None,reason="Test"),"POST",status=409)

    def test_metadata_changes_stale_one_review_only_and_preserve_history(self):
        self.review(self.ra); self.review(self.rb)
        a=self.get(self.ra)
        changed=self.call("/compliance/requirements/"+a["id"],dict(base_revision=a["revision"],title="Revised requirement",
            due_date=timezone.localdate().isoformat(),owner_user_id=self.other.pk,reason="New accountable owner"),"PATCH")
        self.assertEqual(changed["review_status"],"review_stale")
        self.assertEqual(self.get(self.rb)["review_status"],"supported")
        history=self.call(f"/compliance/requirements/{a['id']}/history")
        self.assertEqual([r["revision"] for r in history],list(range(1,changed["revision"]+1)))

    def test_summary_filters_and_pagination_reconcile_with_same_collection(self):
        self.review(self.ra); self.review(self.rb,"insufficient_evidence")
        a=self.get(self.ra)
        self.call("/compliance/requirements/"+a["id"],dict(base_revision=a["revision"],owner_user_id=None,
            due_date=(timezone.localdate()-timedelta(days=1)).isoformat(),reason="Fictional past review date"),"PATCH")
        for suffix,expected in (("",2),("?control=C08",1),("?status=insufficient_evidence",1),
                ("?owner_user_id=unassigned",1),("?overdue=true",1),("?regulation=CBN",2),("?regulation=NDPA",0)):
            summary=self.call("/compliance/summary"+suffix)
            listing=self.call("/compliance/requirements"+suffix)
            self.assertEqual(summary["requirements"],expected)
            self.assertEqual(summary["requirements"],listing["count"])
            self.assertEqual(sum(summary["review_status_counts"].values()),expected)
            self.assertEqual(sum(summary["due"].values()),expected)
            self.assertEqual(summary["as_of_date"],listing["as_of_date"])
        page=self.call("/compliance/requirements?limit=1&offset=1")
        self.assertEqual((page["count"],len(page["requirements"])),(2,1))

    def test_invalid_filters_and_scoped_decision_types_fail_cleanly(self):
        for suffix in ("?status=Met","?regulation=unknown","?owner_user_id=-1","?due_before=invalid","?overdue=1","?typo=value"):
            self.call("/compliance/summary"+suffix,status=400)
        self.call("/compliance/requirements?limit=0",status=400)
        self.call("/compliance/summary?limit=1",status=400)
        self.call(f"/compliance/requirements/{self.ra['id']}/reviews",dict(base_revision=self.ra["revision"],outcome=[],
            assertion="Fictional assertion",reason="Invalid",citations=[],run_id=None),"POST",status=400)

    def test_linked_case_hold_protects_original_in_retention_preview_graph(self):
        graph,_,_=retention.graph(self.workspace.pk)
        self.assertIn(self.b,graph[self.file["id"]]["case_ids"])
        self.assertEqual(len(graph[self.file["id"]]["requirement_links"]),2)
        self.call("/retention/holds",dict(scope="assessment",target_id=self.b,reason="Fictional preservation",reference="TEST"),"POST")
        # The existing blockers routine must see the recipient assessment's hold.
        active=list(models.LegalHold.objects.filter(workspace=self.workspace))
        reasons,holds,_,_=retention.blockers(graph[self.file["id"]],dict(enabled=True,evidence_days=0,export_days=0),
            active,{})
        self.assertTrue(holds)
        self.assertIn("legal_hold",reasons)

    def test_link_added_after_hold_preserves_source_and_journal_failure_rolls_back(self):
        c=self.case("C09")
        row=self.new_requirement(c,library.B02+"/III.1.1.d")
        hold=self.call("/retention/holds",dict(scope="assessment",target_id=c,reason="Fictional preservation",reference="TEST"),"POST")
        with patch("backend.recovery_journal.record",side_effect=service.Conflict("Fixture journal unavailable")):
            self.link(row,self.file,status=409)
        self.assertFalse(models.RequirementEvidenceLink.objects.filter(requirement_id=row["id"]).exists())
        self.assertEqual(self.get(row)["revision"],row["revision"])
        self.link(row,self.file)
        kept=models.LegalHold.objects.get(pk=hold["id"])
        self.assertIn(self.file["id"],kept.preserved_evidence_ids)

    def test_workspace_export_includes_links_reviews_and_no_private_excerpt_copies(self):
        self.review(self.ra); self.review(self.rb,"insufficient_evidence")
        data,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(len(data["tables"]["requirements"]),2)
        self.assertEqual(len(data["tables"]["requirement_evidence_links"]),2)
        self.assertEqual(len(data["tables"]["requirement_reviews"]),2)
        self.assertEqual(len(data["tables"]["evidence"]),1)
        for review in data["tables"]["requirement_reviews"]:
            self.assertNotIn("excerpt",review["snapshot"]["citations"][0])

    def test_report_pack_has_one_original_and_separate_requirement_reviews(self):
        self.review(self.ra); self.review(self.rb,"insufficient_evidence")
        a=self.assess(self.a); b=self.assess(self.b)
        report=self.call("/reports",dict(title="Fictional shared-evidence pack",run_ids=[a["run_id"],b["run_id"]]),"POST")
        self.assertEqual(len(report["snapshot"]["evidence"]),1)
        self.assertEqual(len(report["snapshot"]["requirements"]),2)
        report=self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
            reason="Independent release review",acknowledge_limitations=True),"POST",actor="other")
        pack=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(pack["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(len([n for n in archive.namelist() if n.startswith("evidence/") and n!="evidence/index.json"]),1)
        reqs=json.loads(archive.read("requirements.json"))
        self.assertEqual({r["last_review"]["outcome"] for r in reqs},{"supported","insufficient_evidence"})
        self.assertEqual(service.digest(response.content),pack["sha256"])

    def test_privacy_sources_stay_publication_gated_and_filter_separately(self):
        # Reuse the existing real-source publication helpers, not another approval mechanism.
        self.draft=privacy_tests.PrivacyMilestoneTests.draft.__get__(self)
        self.publish=privacy_tests.PrivacyMilestoneTests.publish.__get__(self)
        pub=self.publish()
        c=self.call("/assessments",dict(privacy_tests.case_scope("C06"),publication_id=pub["id"]),"POST")["id"]
        d=self.call("/assessments",dict(privacy_tests.case_scope("C07"),publication_id=pub["id"]),"POST")["id"]
        self.new_requirement(c,privacy_tests.sources.P01+"/page:29")
        self.new_requirement(d,privacy_tests.sources.P02+"/page:17")
        self.assertEqual(self.call("/compliance/summary?regulation=NDPA")["requirements"],1)
        self.assertEqual(self.call("/compliance/summary?regulation=GAID")["requirements"],1)
        self.call(f"/library/publications/{pub['id']}/withdraw",dict(sha256=pub["sha256"],reason="Fictional source withdrawal"),"POST",actor="editor")
        self.assertEqual(self.call("/compliance/summary?regulation=GAID")["source_counts"]["not_current"],1)
