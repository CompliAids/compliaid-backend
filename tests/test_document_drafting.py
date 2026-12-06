"""Fictional cited statements, reviewed templates and independent final document approvals."""
import copy
import io
import json
import unittest
import zipfile
from unittest.mock import patch
from django.contrib.auth.models import Permission
from django.utils import timezone
from backend import models, service, document_schemas as schemas, privacy_sources, offboarding, retention, private_storage
from . import test_shared_compliance as fixtures


class DocumentDraftingTests(fixtures.SharedComplianceTests):
    def setUp(self):
        super().setUp()
        self.editor.user_permissions.add(Permission.objects.get(codename="add_documenttemplate",content_type__app_label="backend"))
        self.publisher.user_permissions.add(Permission.objects.get(codename="change_documenttemplate",content_type__app_label="backend"))
        self.company=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        self.profile=models.CompanyProfile.objects.create(organisation=self.company,revision=1,legal_name=self.scope["entity"],registration_number="TEST-RC-1",
            country="Nigeria",registered_address="1 Fictional Street",business_activities="Fictional financial services",contact_name="Fictional Owner",
            contact_email="privacy@example.com",representative_authority="Fictional board",created_by="fixture")
        models.VerificationDecision.objects.create(profile=self.profile,outcome="verified",reason="Fictional verification",sources=[],reviewer="fixture")
        self.data={field:"Fictional reviewed statement for "+field for field in schemas.FIELDS}
        self.data.update(policy_review_date="2027-01-05",plan_review_date="2027-01-05",
            notification_rules="Authorised legal reviewer determines recipients, triggers and deadlines; no deadline inferred")
        self.data["processing_activities"]=[{k:"Fictional "+k for k in schemas.ACTIVITY_FIELDS}]
        self.data["processing_activities"][0].update(id="ACT-001",name="Fictional account opening",review_due_on="2027-01-05")
        self.field_order=sorted(self.data)
        content="\n".join(field+": "+json.dumps(self.data[field],ensure_ascii=False) for field in self.field_order).encode()
        self.source=self.call(f"/assessments/{self.a}/evidence?filename=document-statements.txt",content,"POST")
        self.refs=[dict(field=field,assessment_id=self.a,version=self.source["id"],locator="line:"+str(i+1)) for i,field in enumerate(self.field_order)]
        schema=self.call("/library/document-templates/schema")
        self.templates={}
        for kind in schemas.KINDS:
            template=self.call("/library/document-templates",dict(key=kind,base_revision=0,kind=kind,title="Fictional "+kind,
                sections=schema["blueprints"][kind],source_passage_ids=[privacy_sources.P01+"/page:7"],review_basis="Fictional template design; not legal sign-off"),"POST",actor="editor")
            self.templates[kind]=self.review_template(template)

    def review_template(self,row,action="approve",actor="publisher",**kwargs):
        return self.call(f"/library/document-templates/{row['id']}/{action}",dict(sha256=row["sha256"],reason="Independent fictional template review",acknowledge_review=True),"POST",actor=actor,**kwargs)

    def input_body(self,data=None,refs=None,base=0):
        values=self.data if data is None else data
        return dict(base_revision=base,scope={k:self.scope[k] for k in ("application","environment","start","end")},data=values,
            citations=[r for r in (refs if refs is not None else self.refs) if r["field"] in values],reason="Fictional cited customer statements")

    def new_inputs(self,data=None,refs=None,approve=True,**kwargs):
        value=self.call("/document-inputs",dict(organisation_id=str(self.company.pk),title="Fictional approved drafting inputs",version=self.input_body(data,refs)),"POST",**kwargs)
        return self.review_input(value) if approve else value

    def review_input(self,value,action="approve",actor="other",**kwargs):
        return self.call(f"/document-inputs/{value['input_id']}/versions/{value['revision']}/{action}",
            dict(sha256=value["sha256"],reason="Independent cited statement review",acknowledge_review=True),"POST",actor=actor,**kwargs)

    def new_draft(self,values,kind="privacy_policy",**kwargs):
        return self.call("/documents",dict(title="Fictional "+kind,template_id=self.templates[kind]["id"],input_version_id=values["id"],reason="Render only approved supplied statements"),"POST",**kwargs)

    def review_draft(self,value,action="approve",actor="other",**kwargs):
        return self.call(f"/documents/{value['document_id']}/versions/{value['revision']}/{action}",
            dict(sha256=value["sha256"],reason="Independent final document review",acknowledge_review=True),"POST",actor=actor,**kwargs)

    def export(self,value,**kwargs):
        return self.call(f"/documents/{value['document_id']}/versions/{value['revision']}/export",binary=True,**kwargs)

    def test_all_three_kinds_require_review_and_export_cited_manifest(self):
        values=self.new_inputs()
        for kind in schemas.KINDS:
            draft=self.new_draft(values,kind)
            self.assertEqual((draft["status"],draft["payload"]["missing_fields"]),("draft",[]))
            self.export(draft,status=409)
            self.review_draft(draft,actor="owner",status=403)
            approved=self.review_draft(draft)
            self.assertEqual(approved["status"],"approved")
            first=self.export(draft); second=self.export(draft)
            self.assertEqual(first.content,second.content)
            archive=zipfile.ZipFile(io.BytesIO(first.content)); manifest=json.loads(archive.read("manifest.json"))
            for name,meta in manifest.items(): self.assertEqual(service.digest(archive.read(name)),meta["sha256"])
            self.assertIn(self.scope["entity"],archive.read("document.txt").decode())
            provenance=json.loads(archive.read("provenance.json"))
            self.assertEqual(provenance["approved_by_user_id"],self.other.pk)
            self.assertEqual(provenance["input_version"]["payload"]["citations"][0]["sha256"],self.source["digest"] if "digest" in self.source else models.Evidence.objects.get(pk=self.source["id"]).digest)

    def test_template_editor_authority_independence_and_declarative_schema(self):
        schema=self.call("/library/document-templates/schema")
        body=dict(key="another_policy",base_revision=0,kind="privacy_policy",title="Fictional unapproved policy",
            sections=schema["blueprints"]["privacy_policy"],source_passage_ids=[privacy_sources.P01+"/page:7"],review_basis="Fixture")
        self.call("/library/document-templates",body,"POST",status=403)
        template=self.call("/library/document-templates",body,"POST",actor="editor")
        self.editor.user_permissions.add(Permission.objects.get(codename="change_documenttemplate",content_type__app_label="backend"))
        self.review_template(template,actor="editor",status=403)
        self.call("/library/document-templates/"+template["id"],status=404)
        values=self.new_inputs()
        self.call("/documents",dict(title="Blocked",template_id=template["id"],input_version_id=values["id"],reason="Fixture"),"POST",status=404)
        self.review_template(template)
        self.review_template(template,status=409)
        body["key"]="injected"; body["sections"][0]["text"]="{{ organisation_name.__class__ }}"
        self.call("/library/document-templates",body,"POST",actor="editor",status=400)

    def test_missing_fields_remain_missing_and_block_final_approval(self):
        values=self.new_inputs(data={"privacy_contact":"Fictional reviewed statement for privacy_contact"})
        draft=self.new_draft(values)
        self.assertIn("purposes",draft["payload"]["missing_fields"])
        self.assertIn("[MISSING: purposes]",json.dumps(draft["payload"]))
        self.review_draft(draft,status=409); self.export(draft,status=409)

    def test_processing_activity_validation_and_unknown_cells(self):
        data=copy.deepcopy(self.data); data["processing_activities"][0]["retention_period"]=None
        values=self.new_inputs(data=data)
        draft=self.new_draft(values,"processing_register")
        self.assertIn("processing_activities/ACT-001/retention_period",draft["payload"]["missing_fields"])
        self.review_draft(draft,status=409)
        data["processing_activities"][0]["extra"]="invalid"
        self.new_inputs(data=data,approve=False,status=400)

    def test_inputs_require_independent_review_citations_and_verified_profile(self):
        values=self.new_inputs(approve=False)
        self.review_input(values,actor="owner",status=403)
        self.new_draft(values,status=409)
        uncited=self.new_inputs(refs=[],approve=False)
        self.review_input(uncited,status=400)
        models.VerificationDecision.objects.filter(profile=self.profile).update(outcome="returned")
        self.new_inputs(approve=False,status=409)

    def test_new_inputs_and_new_drafts_preserve_versions_and_require_new_review(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        newer=self.call(f"/document-inputs/{values['input_id']}/versions",self.input_body(base=1),"POST")
        self.export(draft,status=409)
        self.call(f"/document-inputs/{values['input_id']}/versions",self.input_body(base=1),"POST",status=409)
        newer=self.review_input(newer)
        body=dict(base_revision=1,template_id=self.templates["privacy_policy"]["id"],input_version_id=newer["id"],reason="Refresh from independently approved inputs")
        v2=self.call(f"/documents/{draft['document_id']}/versions",body,"POST")
        self.assertEqual((v2["revision"],v2["status"]),(2,"draft"))
        self.export(v2,status=409); self.review_draft(v2)
        self.export(v2)
        self.assertEqual(models.WorkspaceDocumentVersion.objects.filter(document_id=draft["document_id"]).count(),2)
        self.call(f"/documents/{draft['document_id']}/versions",body,"POST",status=409)

    def test_template_input_and_document_withdrawals_stop_exports(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        self.review_draft(draft,"withdraw")
        self.export(draft,status=409)
        self.review_draft(draft,status=409)
        second=self.new_draft(values); self.review_draft(second)
        self.review_input(values,"withdraw"); self.export(second,status=409)

    def test_template_withdrawal_and_source_change_invalidate_support(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        self.review_template(self.templates["privacy_policy"],"withdraw")
        self.export(draft,status=409)
        other=self.new_draft(values,"breach_response_plan"); self.review_draft(other)
        models.Passage.objects.filter(pk=privacy_sources.P01+"/page:7").update(text="Fictional changed transcription")
        self.export(other,status=409)

    def test_source_replacement_quarantine_purge_and_profile_changes_block_exports(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        source=models.Evidence.objects.select_related("blob").get(pk=self.source["id"])
        source.blob.state="held"; source.blob.save(); self.export(draft,status=409)
        source.blob.state="clean"; source.blob.save()
        source.status="purged"; source.save(); self.export(draft,status=409)
        source.status="ready_for_review"; source.save()
        self.profile.legal_name="Changed fictional company"; self.profile.save(); self.export(draft,status=409)

    def test_tampered_original_blocks_final_export_but_history_is_retained(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        source=models.Evidence.objects.select_related("blob").get(pk=self.source["id"])
        private_storage.path_for(source.blob).write_bytes(b"Fictional tampering")
        self.export(draft,status=409)
        history=self.call("/documents/"+draft["document_id"])
        self.assertEqual(history["versions"][0]["status"],"stale")
        self.assertTrue(history["versions"][0]["payload"]["sections"])

    def test_field_values_are_not_executable_template_code(self):
        data=copy.deepcopy(self.data); data["privacy_contact"]="{{ response_owner }}"
        # The caller's value is explicit source-backed text and is substituted once.
        source=self.call(f"/assessments/{self.a}/evidence?filename=literal-value.txt",b"privacy_contact: {{ response_owner }}","POST")
        refs=[r for r in self.refs if r["field"]!="privacy_contact"]+[dict(field="privacy_contact",assessment_id=self.a,version=source["id"],locator="line:1")]
        values=self.new_inputs(data=data,refs=refs); draft=self.new_draft(values)
        self.assertIn("{{ response_owner }}",json.dumps(draft["payload"]["sections"]))

    def test_roles_csrf_recent_auth_and_cross_workspace_denial(self):
        values=self.new_inputs(); draft=self.new_draft(values)
        self.call("/documents/"+draft["document_id"],actor="viewer")
        self.new_draft(values,actor="viewer",status=403)
        self.review_draft(draft,actor="contributor",status=403)
        self.call("/documents/"+draft["document_id"],actor="outsider",wid=self.foreign.pk,status=404)
        path=f"/v1/documents/{draft['document_id']}/versions/1/approve"
        response=self.other_client.post(path,data="{}",content_type="application/json",HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)
        session=self.other_client.session; session.pop("recent_auth",None); session.save()
        self.review_draft(draft,status=403)

    def test_scoped_partner_access_requires_new_caps_and_source_cases(self):
        self.link(self.get(self.rb),self.source)
        refs=[{**r,"assessment_id":self.b} for r in self.refs]
        values=self.new_inputs(refs=refs); draft=self.new_draft(values); self.review_draft(draft)
        grant=self.grant([self.b],["documents.read","documents.download","evidence.read","assessments.read"])
        self.call("/documents/"+draft["document_id"],actor="partner",grant=grant,status=404)
        self.assertEqual(self.call("/documents",actor="partner",grant=grant),[])
        grant.scope={"assessment_ids":[self.a,self.b]}; grant.save()
        self.export(draft,actor="partner",grant=grant)
        self.review_draft(self.new_draft(values),actor="partner",grant=grant,status=403)
        grant.expires_at=timezone.now(); grant.save()
        self.export(draft,actor="partner",grant=grant,status=403)

    def test_retention_and_offboarding_disclose_retained_document_copies(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        graph,_,_=retention.graph(self.workspace.pk)
        node=graph[self.source["id"]]
        self.assertTrue(node["document_inputs"]); self.assertTrue(node["document_drafts"])
        preview=retention.manifest(self.workspace.pk,dict(evidence_ids=[self.source["id"]],export_ids=[]))
        self.assertIn("document_inputs_and_drafts",preview["effects"])
        self.assertNotIn("Fictional reviewed statement",json.dumps(preview))
        out,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(len(out["tables"]["workspace_documents"]),1)
        self.assertEqual(len(out["tables"]["workspace_document_versions"]),1)
        self.assertEqual(len(out["tables"]["document_templates"]),1)

    def test_changed_support_rolls_back_final_review(self):
        from backend import drafting
        values=self.new_inputs(); draft=self.new_draft(values)
        original=drafting.basis; calls=0
        def changed(v):
            nonlocal calls
            result=original(v); calls+=1
            if calls>1: result["review_epoch"]=99
            return result
        with patch("backend.drafting.basis",side_effect=changed): self.review_draft(draft,status=409)
        self.assertFalse(models.DocumentReview.objects.filter(draft_id=draft["id"]).exists())

    def test_source_scope_bad_locator_and_unknown_fields_are_rejected(self):
        bad=copy.deepcopy(self.refs); bad[0]["locator"]="line:9999"
        self.new_inputs(refs=bad,approve=False,status=400)
        body=self.input_body(); body["scope"]["application"]="Another application"
        self.call("/document-inputs",dict(organisation_id=str(self.company.pk),title="Wrong scope",version=body),"POST",status=400)
        self.assertEqual(models.DocumentInput.objects.count(),0)
        self.new_inputs(data={"invented_field":"no"},approve=False,status=400)

    def test_template_versions_are_pinned_and_returned_drafts_need_new_versions(self):
        values=self.new_inputs(); draft=self.new_draft(values)
        self.review_draft(draft,"return")
        self.review_draft(draft,status=409)
        schema=self.call("/library/document-templates/schema")
        body=dict(key="privacy_policy",base_revision=1,kind="privacy_policy",title="Fictional revised template",
            sections=schema["blueprints"]["privacy_policy"],source_passage_ids=[privacy_sources.P01+"/page:7"],review_basis="Fixture revised template")
        v2=self.call("/library/document-templates",body,"POST",actor="editor"); self.review_template(v2)
        self.call("/library/document-templates",body,"POST",actor="editor",status=409)
        next_draft=self.call(f"/documents/{draft['document_id']}/versions",dict(base_revision=1,template_id=v2["id"],input_version_id=values["id"],reason="Use independently reviewed template edition 2"),"POST")
        self.review_draft(next_draft)
        self.assertEqual(next_draft["payload"]["template"]["revision"],2)
        old=models.WorkspaceDocumentVersion.objects.get(pk=draft["id"])
        self.assertEqual(str(old.template_id),self.templates["privacy_policy"]["id"])

    def test_final_export_rechecks_support_and_does_not_persist_a_public_file(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        before=models.PrivateBlob.objects.count()
        with patch("backend.drafting.status",side_effect=["approved","stale"]): self.export(draft,status=409)
        self.assertEqual(models.PrivateBlob.objects.count(),before)
        self.assertFalse(models.AccessEvent.objects.filter(resource=draft["id"],operation="document_final_exported").exists())

    def test_payload_hash_tampering_is_rejected(self):
        values=self.new_inputs(); draft=self.new_draft(values)
        row=models.WorkspaceDocumentVersion.objects.get(pk=draft["id"])
        row.payload["title"]="Fictional tampering"; row.save()
        self.review_draft(draft,status=409)
        self.call("/documents/"+draft["document_id"],status=409)

    def test_recovery_epoch_and_rescan_revision_prevent_approval_revival(self):
        values=self.new_inputs(); draft=self.new_draft(values); self.review_draft(draft)
        models.WorkspaceDocument.objects.filter(pk=draft["document_id"]).update(review_epoch=1)
        self.export(draft,status=409)
        models.WorkspaceDocument.objects.filter(pk=draft["document_id"]).update(review_epoch=0)
        source=models.Evidence.objects.select_related("blob").get(pk=self.source["id"])
        source.blob.scan_revision+=1; source.blob.save()
        self.export(draft,status=409)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(DocumentDraftingTests(name) for name in DocumentDraftingTests.__dict__ if name.startswith("test_"))
