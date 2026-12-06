"""Fictional C11 API evidence and human trigger/deadline decisions."""
import copy
import io
import json
import unittest
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from pypdf import PdfReader
from django.utils import timezone
from backend import models, service, privacy_sources, incident_rules, response_inputs, jobs, offboarding
from . import test_document_drafting as fixtures


class C11IncidentTests(fixtures.DocumentDraftingTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for sha,pages in ((privacy_sources.P01,[25,26,27]),(privacy_sources.P02,[37,38])):
            edition=models.Edition.objects.get(pk=sha); reader=PdfReader(io.BytesIO(bytes(edition.original)))
            for page in pages:
                models.Passage.objects.get_or_create(pk=sha+"/page:"+str(page),defaults=dict(edition=edition,page=page,locator="page:"+str(page),text=reader.pages[page-1].extract_text(),quality="extracted"))
        models.Control.objects.create(id="C11",title="Privacy incident readiness",mapping="P01 P02",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        self.plan_source=self.source
        self.plan=self.new_inputs(data={k:self.data[k] for k in response_inputs.FIELDS})
        self.observed="2026-06-20T09:00:00+01:00"
        package=self.call("/library/publications",dict(controls=["C11"],effective_from="2025-09-19",effective_until=None,date_basis="Fictional reviewed NDPA/GAID scope",reason="Fictional C11 source mapping",source_passage_ids=privacy_sources.required(["C11"])),"POST",actor="editor")
        self.publication=self.call(f"/library/publications/{package['id']}/publish",dict(sha256=package["sha256"],reason="Independent fictional source review",acknowledge_source_review=True),"POST",actor="publisher")

    def c11_body(self,focus):
        return dict(**self.scope,control="C11",publication_id=self.publication["id"],requirement_key=focus,response_input_id=self.plan["id"],response_observed_at=self.observed)

    def c11(self,focus="privacy_readiness",link=True):
        cid=self.call("/assessments",self.c11_body(focus),"POST")["id"]
        row=self.new_requirement(cid,self.publication["payload"]["passages"][focus]["id"])
        if link: row=self.link(row,self.plan_source)
        return cid,row

    def fact(self,kind,**fields):
        return dict(kind=kind,entity=self.scope["entity"],application=self.scope["application"],environment=self.scope["environment"],at=fields.pop("at",self.observed),**fields)

    def packet(self,focus="privacy_readiness",issue=False,resolved=False,role="controller",subjects=False,authority=False):
        if focus=="privacy_readiness":
            rows=[self.fact("response_plan_approval",plan_ref="PLAN-1",valid_from="2026-01-01",valid_until="2026-12-31",reviewed_by="Fictional response owner",reviewed_on="2026-03-20",review_due_on="2027-01-05")]
            for route in sorted(incident_rules.ROUTES):
                rows.append(self.fact("response_notification_rule",route=route,processing_role="controller",applicability="not_applicable" if route=="upstream" else "applicable",scope_basis="Fictional human-reviewed conditional role scope",trigger_basis="Reviewed NDPA40 and full GAID33 interpretation",recipient_basis="Reviewed recipients and exceptions",clock_basis="Human-established awareness, not upload time",timing_basis="72h only for qualified NDPC route; human immediacy assessment otherwise",decision_owner="Fictional legal/DPO lead",reviewed_by="Fictional reviewer",reviewed_on="2026-06-10"))
            return rows
        if focus=="privacy_exercise":
            rows=[self.fact("response_exercise_population",exercise_count=1,scope_basis="Fictional selected exercise population"),self.fact("response_exercise",exercise="EX-1",event_kind="tabletop",plan_ref="PLAN-1",occurred_on="2026-06-10",participants="Fictional security/legal/DPO participants",scenario="Fictional disclosure",detection_ref="Fictional exercise detection",containment_ref="Fictional simulated containment",recovery_ref="Fictional simulated recovery",trigger_review_ref="Fictional human trigger review",deadline_review_ref="Fictional human clock checks",evidence_ref="Fictional signed exercise record",outcome="completed",reviewed_by="Fictional exercise reviewer",reviewed_on="2026-06-11",issue_count=1 if issue else 0)]
            if issue:
                rows.append(self.fact("response_exercise_issue",exercise="EX-1",issue="ISSUE-1",description="Fictional escalation gap",owner="Fictional incident owner",due_on="2026-06-25",disposition="resolved" if resolved else "open",action_ref="Fictional corrected escalation" if resolved else "not_stated",verification_ref="Fictional independent verification" if resolved else "not_stated",resolved_on="2026-06-22" if resolved else "not_stated",at="2026-06-23T09:00:00+01:00" if resolved else self.observed))
            return rows
        rows=[self.fact("privacy_incident_population",incident_count=1,scope_basis="Fictional actual-incident population"),self.fact("privacy_incident",incident="INC-1",event_kind="actual",processing_role=role,breach_status="confirmed",record_ref="BREACH-1",affected_scope="Fictional population MAP-1",categories="Fictional contact details",subject_estimate="Approximately 100 fictional subjects",record_estimate="Approximately 120 fictional records",effects="Fictional confidentiality impact",remedial_action="Fictional containment record",detected_at="2026-06-10T08:00:00+01:00",aware_at="2026-06-10T09:00:00+01:00",awareness_basis="Fictional human awareness decision, distinct from detection",reviewed_by="Fictional DPO",reviewed_on="2026-06-11")]
        required={"regulator"} if role=="controller" else {"upstream"}
        if subjects: required.add("data_subject")
        if authority: required.add("authority_escalation")
        for route in sorted(incident_rules.ROUTES):
            recipient="Fictional reviewed recipient set "+route
            rows.append(self.fact("privacy_notification_trigger",incident="INC-1",route=route,decision="required" if route in required else "not_required",risk_level="high" if subjects else "risk",trigger_basis="Fictional explicit human NDPA40/GAID33 interpretation; no exemption inferred from risk label",recipient_set=recipient,recipient_basis="Fictional scope and route applicability rationale",reviewed_by="Fictional DPO",reviewed_on="2026-06-11"))
            if route not in required: continue
            rows.append(self.fact("privacy_notification_clock",incident="INC-1",route=route,timing_basis="ndpa_40_2_72h" if route=="regulator" else "human_interpretation",deadline_at="2026-06-13T09:00:00+01:00" if route=="regulator" else "2026-06-10T10:00:00+01:00",as_of=self.observed,deadline_rationale="Fictional reviewed timing; this is not an automatic one-hour immediacy allowance",timing_judgment="supported",reviewed_by="Fictional DPO",reviewed_on="2026-06-20"))
            rows.append(self.fact("privacy_notification_receipt",incident="INC-1",route=route,phase="initial",recipient_set=recipient,coverage="full",sent_at="2026-06-12T10:00:00+01:00" if route=="regulator" else "2026-06-10T09:30:00+01:00",delivery_ref="Fictional acknowledgement "+route,content_ref="CONTENT-"+route,delivery_status="acknowledged",channel={"regulator":"regulator","data_subject":"direct","upstream":"upstream","authority_escalation":"authority"}[route],public_basis="not_applicable"))
            rows.append(self.fact("privacy_notification_content",incident="INC-1",route=route,content_ref="CONTENT-"+route,nature="Fictional scoped breach",contact="Fictional response contact",consequences="Fictional consequences",measures="Fictional mitigation",recipient_advice="Fictional mitigation advice" if route=="data_subject" else "not_applicable",plain_language="confirmed" if route=="data_subject" else "not_applicable",additional_content_basis="Fictional human checklist review of applicable NDPA40/GAID33 content, estimates, period, risks and communication steps",assessment="supported",reviewed_by="Fictional content reviewer",reviewed_on="2026-06-13"))
        return rows

    def run_packet(self,focus="privacy_readiness",rows=None):
        cid,row=self.c11(focus); evidence=self.upload(cid,self.packet(focus) if rows is None else rows,name="c11-evidence.json")
        return cid,row,self.assess(cid),evidence

    def review_run(self,cid,result,status=200,actor="other",**changes):
        body=dict(outcome="accepted",reason="Independent C11 trigger/deadline evidence review; legal applicability pending",acknowledge_notification_triggers=True,acknowledge_notification_deadlines=True);body.update(changes)
        return self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",body,"POST",actor=actor,status=status)

    def status(self,result,check,route=None):
        return next(f["status"] for f in result["findings"] if f["check"]==check and (route is None or f.get("target",{}).get("route")==route))

    def test_sources_and_three_separate_contracts(self):
        payload=self.publication["payload"]
        self.assertEqual(set(payload["requirement_contracts"]),incident_rules.REQUIREMENTS)
        self.assertIn("72 hours",payload["passages"]["privacy_notification"]["text"])
        self.assertIn("phases",payload["passages"]["breach_records"]["text"])
        self.assertIn("Article 33",payload["passages"]["gaid_notification_start"]["text"])
        self.assertEqual(payload["legal_review"],"pending")

    def test_response_binding_scope_and_workspace_guards(self):
        for field,value in (("response_input_id",None),("response_observed_at",None),("requirement_key","processor_review"),("application","Wrong")):
            body=self.c11_body("privacy_readiness");body[field]=value
            self.call("/assessments",body,"POST",status=400)
        body=self.c11_body("privacy_readiness");body["processing_input_id"]=self.plan["id"]
        self.call("/assessments",body,"POST",status=400)
        self.call("/assessments",self.c11_body("privacy_readiness"),"POST",actor="outsider",wid=self.foreign.pk,status=404)
        cid,_=self.c11();case=self.call(f"/assessments/{cid}")
        self.assertEqual(case["response_input_id"].replace("-",""),self.plan["id"].replace("-",""))
        self.assertNotIn("processing_input_id",case)

    def test_original_proposals_need_links_and_do_not_copy_or_confirm(self):
        cid,row=self.c11(link=False);before=self.file_counts()
        self.assertFalse(self.call(f"/assessments/{cid}/facts/candidates")["facts"])
        self.link(row,self.plan_source)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertEqual(len(preview["facts"]),len(response_inputs.FIELDS))
        self.assertTrue(all(f["version"]==self.plan_source["id"] for f in preview["facts"]))
        self.assertTrue(all(p["status"]=="needs_review" for p in preview["proposals"]))
        self.assertEqual(self.file_counts(),before)
        self.assertFalse(models.Confirmation.objects.filter(case_id=cid).exists())

    def test_readiness_does_not_prove_exercise_or_notification(self):
        cid,row,result,_=self.run_packet()
        self.assertEqual(self.status(result,"operation"),"evidenced")
        self.assertFalse(any(f["check"] in ("exercise_performance","notification_delivery") for f in result["findings"]))
        other,other_row=self.c11("privacy_exercise")
        self.assertEqual(self.status(self.assess(other),"exercise_population"),"unknown")
        for r in (row,other_row):self.assertEqual(self.get(r)["lifecycle"]["status"],"not_assessed")

    def test_unknown_plan_fields_and_route_rules_stay_unknown(self):
        values={k:self.data[k] for k in response_inputs.FIELDS};values["notification_rules"]=None
        self.plan=self.new_inputs(data=values)
        _,_,result,_=self.run_packet()
        self.assertEqual(next(f["status"] for f in result["findings"] if f.get("target",{}).get("field")=="notification_rules"),"unknown")
        _,_,result,_=self.run_packet(rows=[f for f in self.packet() if f.get("route")!="upstream"])
        self.assertEqual(self.status(result,"notification_rule","upstream"),"unknown")

    def test_performed_exercise_and_verified_followup(self):
        for resolved in (False,True):
            _,_,result,_=self.run_packet("privacy_exercise",self.packet("privacy_exercise",issue=True,resolved=resolved))
            self.assertEqual(self.status(result,"exercise_performance"),"evidenced")
            self.assertEqual(self.status(result,"exercise_followup"),"evidenced" if resolved else "observed_gap")
        rows=self.packet("privacy_exercise",issue=True,resolved=True);rows[-1]["verification_ref"]="not_stated"
        _,_,result,_=self.run_packet("privacy_exercise",rows)
        self.assertEqual(self.status(result,"exercise_followup"),"unknown")

    def test_tabletop_and_cross_requirement_facts_cannot_establish_notifications(self):
        rows=self.packet("privacy_notification");next(f for f in rows if f["kind"]=="privacy_incident")["event_kind"]="tabletop"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"breach_record"),"unknown")
        self.assertFalse(any(f["check"]=="notification_delivery" for f in result["findings"]))
        cid,_=self.c11("privacy_exercise");self.upload(cid,self.packet("privacy_notification"),name="wrong.json")
        self.assertTrue(any("different C11 requirement" in i["issue"] for i in self.call(f"/assessments/{cid}/facts/candidates")["issues"]))

    def test_controller_qualified_72h_route(self):
        _,_,result,_=self.run_packet("privacy_notification")
        for check in ("notification_deadline","notification_delivery"):self.assertEqual(self.status(result,check,"regulator"),"evidenced")
        self.assertEqual(self.status(result,"operation"),"evidenced")
        self.assertEqual(result["review_status"],"awaiting_review")
        self.assertEqual(result["legal_review"],"pending")

    def test_72h_boundary_offsets_and_one_second_late(self):
        for late in (False,True):
            rows=self.packet("privacy_notification")
            next(f for f in rows if f["kind"]=="privacy_notification_clock")["deadline_at"]="2026-06-13T08:00:00+00:00"
            next(f for f in rows if f["kind"]=="privacy_notification_receipt")["sent_at"]="2026-06-13T08:00:01+00:00" if late else "2026-06-13T08:00:00+00:00"
            _,_,result,_=self.run_packet("privacy_notification",rows)
            self.assertEqual(self.status(result,"notification_delivery","regulator"),"documented_late" if late else "evidenced")

    def test_incorrect_deadline_stays_conflicting_after_human_acceptance(self):
        rows=self.packet("privacy_notification");next(f for f in rows if f["kind"]=="privacy_notification_clock")["deadline_at"]="2026-06-14T09:00:00+01:00"
        cid,row,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_deadline","regulator"),"conflict")
        self.review_run(cid,result)
        self.assertNotEqual(self.status(result,"operation"),"evidenced")
        self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_processor_escalation_has_no_72h_or_risk_exemption(self):
        rows=self.packet("privacy_notification",role="processor")
        for f in rows:
            if f["kind"]=="privacy_notification_trigger":f["risk_level"]="no_risk"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_deadline","upstream"),"evidenced")
        self.assertFalse(any(f["check"]=="notification_deadline" and f.get("target",{}).get("route")=="regulator" for f in result["findings"]))
        next(f for f in rows if f["kind"]=="privacy_notification_trigger" and f["route"]=="upstream")["decision"]="not_required"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_trigger","upstream"),"conflict")

    def test_subject_and_containment_routes_need_human_timing(self):
        _,_,result,_=self.run_packet("privacy_notification",self.packet("privacy_notification",subjects=True,authority=True))
        self.assertEqual(self.status(result,"operation"),"evidenced")
        rows=self.packet("privacy_notification",subjects=True)
        next(f for f in rows if f["kind"]=="privacy_notification_clock" and f["route"]=="data_subject")["timing_basis"]="ndpa_40_2_72h"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_deadline","data_subject"),"conflict")

    def test_unknown_and_conflicting_awareness_cannot_choose_clock(self):
        for mode in ("unknown","conflict","premature_review"):
            rows=self.packet("privacy_notification");incident=next(f for f in rows if f["kind"]=="privacy_incident")
            if mode=="unknown":incident["aware_at"]="not_stated"
            elif mode=="premature_review":incident["reviewed_on"]="2026-06-09"
            else:rows.append({**incident,"aware_at":"2026-06-11T09:00:00+01:00"})
            _,_,result,_=self.run_packet("privacy_notification",rows)
            self.assertEqual(self.status(result,"breach_record"),"conflict" if mode=="conflict" else "unknown")
            self.assertFalse(any(f["check"]=="notification_deadline" for f in result["findings"]))

    def test_missing_estimates_do_not_postpone_qualified_clock(self):
        rows=self.packet("privacy_notification");next(f for f in rows if f["kind"]=="privacy_incident")["subject_estimate"]="not_stated"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"breach_record"),"unknown")
        self.assertEqual(self.status(result,"notification_deadline","regulator"),"evidenced")

    def test_pending_overdue_failed_partial_and_update_only_receipts(self):
        for mode in ("pending","overdue","failed","partial","update_only"):
            rows=self.packet("privacy_notification")
            if mode in ("pending","overdue"):rows=[f for f in rows if f["kind"]!="privacy_notification_receipt"]
            if mode=="pending":next(f for f in rows if f["kind"]=="privacy_notification_clock")["as_of"]="2026-06-11T09:00:00+01:00"
            if mode=="failed":next(f for f in rows if f["kind"]=="privacy_notification_receipt")["delivery_status"]="failed"
            if mode=="partial":next(f for f in rows if f["kind"]=="privacy_notification_receipt")["coverage"]="partial"
            if mode=="update_only":next(f for f in rows if f["kind"]=="privacy_notification_receipt")["phase"]="update"
            _,_,result,_=self.run_packet("privacy_notification",rows)
            self.assertEqual(self.status(result,"notification_delivery","regulator"),"pending" if mode=="pending" else "observed_gap")

    def test_public_subject_notice_needs_basis_and_clear_language(self):
        rows=self.packet("privacy_notification",subjects=True)
        receipt=next(f for f in rows if f["kind"]=="privacy_notification_receipt" and f["route"]=="data_subject")
        receipt.update(channel="public",public_basis="Fictional reviewed feasibility and likely reach basis")
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_delivery","data_subject"),"evidenced")
        receipt["public_basis"]="not_stated"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_delivery","data_subject"),"observed_gap")
        receipt["public_basis"]="Fictional reviewed basis"
        next(f for f in rows if f["kind"]=="privacy_notification_content" and f["route"]=="data_subject")["plain_language"]="uncertain"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_content","data_subject"),"unknown")

    def test_phased_information_needs_update_and_never_resets_initial_clock(self):
        rows=self.packet("privacy_notification");content=next(f for f in rows if f["kind"]=="privacy_notification_content");content["assessment"]="phased"
        rows.append(self.fact("privacy_notification_phase",incident="INC-1",route="regulator",content_ref=content["content_ref"],unavailable_information="Fictional final estimates",rationale="Fictional section40(9) rationale",owner="Fictional owner",followup_due_at="2026-06-16T12:00:00+01:00",disposition="completed",completion_ref="CONTENT-UPDATE",completed_at="2026-06-15T12:00:00+01:00",delay_review="supported"))
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_phase_followup","regulator"),"needs_review")
        initial=next(f for f in rows if f["kind"]=="privacy_notification_receipt")
        rows.extend([{**initial,"phase":"update","content_ref":"CONTENT-UPDATE","sent_at":"2026-06-15T10:00:00+01:00"},{**content,"content_ref":"CONTENT-UPDATE","assessment":"supported"}])
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_phase_followup","regulator"),"evidenced")
        initial["sent_at"]="2026-06-14T10:00:00+01:00"
        _,_,result,_=self.run_packet("privacy_notification",rows)
        self.assertEqual(self.status(result,"notification_delivery","regulator"),"documented_late")

    def test_independent_human_trigger_and_deadline_acknowledgements(self):
        cid,row,result,_=self.run_packet()
        self.review_run(cid,result,actor="owner",status=403)
        self.review_run(cid,result,acknowledge_notification_triggers=False,status=400)
        self.review_run(cid,result,acknowledge_notification_deadlines=False,status=400)
        self.review_run(cid,result)
        report=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertIn("notification triggers and deadlines",report["decision_review"]["reason"])
        self.assertEqual(report["review_status"],"accepted")
        self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_forged_plan_future_awareness_and_boolean_counts_rejected(self):
        cid,_,result,_=self.run_packet("privacy_notification")
        from backend.db import queries
        conf=service.latest_confirmation(queries,cid)
        original=dict(base_revision=conf["rev"],versions=json.loads(conf["versions"]),facts=json.loads(conf["facts"]))
        for kind,field,value in (("response_plan_field","value","Invented"),("privacy_incident","aware_at","2026-06-22T09:00:00+01:00"),("privacy_incident_population","incident_count",True),("privacy_incident","aware_at","2026-03-31T09:00:00+01:00"),("privacy_notification_clock","as_of","2026-03-31T09:00:00+01:00")):
            body=copy.deepcopy(original);next(f for f in body["facts"] if f["kind"]==kind)[field]=value
            self.call(f"/assessments/{cid}/evaluate",body,"POST",status=400)

    def test_stale_upload_and_input_withdrawal_preserve_historical_report(self):
        cid,_,result,_=self.run_packet()
        self.upload(cid,self.packet(),name="additional.json");self.review_run(cid,result,status=409)
        self.review_input(self.plan,"withdraw")
        self.call(f"/assessments/{cid}/facts/candidates",status=409)
        history=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(history["current_response_plan_state"],"withdrawn")
        self.assertEqual(history["findings"],result["findings"])

    def test_source_withdrawal_blocks_new_work(self):
        cid,_,result,_=self.run_packet()
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional reopened mapping"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409);self.review_run(cid,result,status=409)
        self.assertEqual(self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")["current_source_publication_state"],"withdrawn")

    def test_jobs_recheck_response_input_approval(self):
        cid,_,result,_=self.run_packet();conf=models.Confirmation.objects.get(case_id=cid)
        self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=conf.rev,evidence_versions=json.loads(conf.versions)),"POST",status=202)
        job=jobs.claim("c11-input-check");self.review_input(self.plan,"withdraw")
        self.assertEqual(jobs.perform_claimed(job),"failed")

    def test_grants_and_workspace_permissions_cover_original_sources(self):
        cid,_,result,_=self.run_packet()
        grant=self.grant([cid],["assessments.read","evidence.read"])
        self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant,status=404)
        grant.scope={"assessment_ids":[cid,self.a]};grant.save()
        self.assertTrue(self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant)["facts"])
        grant.expires_at=timezone.now()-timedelta(seconds=1);grant.save()
        self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant,status=403)
        self.review_run(cid,result,actor="contributor",status=403)
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="outsider",wid=self.foreign.pk,status=404)

    def test_hold_protects_response_original_before_link(self):
        cid,_=self.c11(link=False)
        hold=self.call("/retention/holds",dict(scope="assessment",target_id=cid,reason="Fictional response-plan hold",reference="TEST"),"POST")
        self.assertIn(self.plan_source["id"],models.LegalHold.objects.get(pk=hold["id"]).preserved_evidence_ids)
        from backend import retention
        graph,_,_=retention.graph(self.workspace.pk)
        self.assertIn(cid,graph[self.plan_source["id"]]["case_ids"])
        self.assertTrue(graph[self.plan_source["id"]]["response_plan_assessments"])

    def test_remediation_retests_fix_and_requires_independent_review(self):
        cid,_,baseline,_=self.run_packet("privacy_exercise",self.packet("privacy_exercise",issue=True))
        index=next(i for i,g in enumerate(baseline["missing_evidence"]) if g["kind"]=="exercise_followup")
        task=self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/tasks",dict(gap_indices=[index],owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=4)).isoformat()),"POST")["tasks"][0]
        self.upload(cid,self.packet("privacy_exercise",issue=True,resolved=True),name="c11-evidence.json")
        versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],evidence_versions=versions,note="Fictional independently verified fix"),"POST")
        sid=task["submissions"][-1]["id"];preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=preview["confirmation_input"]),"POST")
        self.assertTrue(models.RemediationRetest.objects.get(submission_id=sid).resolved)
        body=dict(base_revision=task["revision"],outcome="accept",reason="Independent C11 fix review")
        self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other",status=400)
        body.update(acknowledge_notification_triggers=True,acknowledge_notification_deadlines=True)
        self.assertEqual(self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other")["status"],"closed")

    def test_retest_cannot_move_awareness_deadlines_or_downgrade_duties(self):
        cid,_,result,_=self.run_packet("privacy_notification")
        snapshot=json.loads(models.Run.objects.get(pk=result["run_id"]).snapshot)
        task=SimpleNamespace(gap_snapshot=dict(kind="notification_delivery",target=dict(incident="INC-1",route="regulator")))
        self.assertTrue(incident_rules.resolution(task,snapshot,snapshot)[0])
        equivalent=copy.deepcopy(snapshot)
        next(f for f in equivalent["facts"] if f["kind"]=="privacy_incident")["aware_at"]="2026-06-10T08:00:00+00:00"
        next(f for f in equivalent["facts"] if f["kind"]=="privacy_notification_clock")["deadline_at"]="2026-06-13T08:00:00+00:00"
        self.assertTrue(incident_rules.resolution(task,snapshot,equivalent)[0])
        for kind,key,value in (("privacy_incident","aware_at","2026-06-11T09:00:00+01:00"),("privacy_notification_clock","deadline_at","2026-06-14T09:00:00+01:00"),("privacy_notification_trigger","decision","not_required"),("privacy_incident_population","incident_count",0)):
            bad=copy.deepcopy(snapshot);next(f for f in bad["facts"] if f["kind"]==kind and (kind!="privacy_notification_trigger" or f["route"]=="regulator"))[key]=value
            self.assertFalse(incident_rules.resolution(task,snapshot,bad)[0],(kind,key,value))
        phased=copy.deepcopy(snapshot)
        phased["facts"].append(self.fact("privacy_notification_phase",incident="INC-1",route="regulator",content_ref="CONTENT-regulator",unavailable_information="Fictional estimates",rationale="Fictional phased rationale",owner="Fictional owner",followup_due_at="2026-06-16T12:00:00+01:00",disposition="open",completion_ref="not_stated",completed_at="not_stated",delay_review="uncertain"))
        hidden=copy.deepcopy(phased)
        next(f for f in hidden["facts"] if f["kind"]=="privacy_notification_phase")["followup_due_at"]="2026-06-30T12:00:00+01:00"
        self.assertFalse(incident_rules.resolution(task,phased,hidden)[0])

    def test_audit_and_workspace_exports_keep_three_decisions(self):
        cases=[self.run_packet(focus) for focus in sorted(incident_rules.REQUIREMENTS)]
        for cid,row,result,evidence in cases:self.review_run(cid,result)
        report=self.call("/reports",dict(title="Fictional C11 pack",run_ids=[v[2]["run_id"] for v in cases]),"POST")
        self.assertEqual({r["requirement_key"] for r in report["snapshot"]["requirements"]},incident_rules.REQUIREMENTS)
        self.assertEqual(sum(e["id"]==self.plan_source["id"] for e in report["snapshot"]["evidence"]),1)
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent release",acknowledge_limitations=True),"POST",actor="other")
        exported=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(exported["download_url"].removeprefix("/v1"),binary=True)
        self.assertEqual(len(json.loads(zipfile.ZipFile(io.BytesIO(response.content)).read("requirements.json"))),3)
        data,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(sum(r["control"]=="C11" for r in data["tables"]["assessments"]),3)

    def test_met_is_human_and_does_not_approve_other_requirements(self):
        cid,row=self.c11();_,other=self.c11("privacy_notification")
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",dict(base_revision=row["revision"],status="evidence_submitted",reason="Human readiness submission",run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        evidence=self.upload(cid,self.packet(),name="c11-evidence.json");result=self.assess(cid);self.review_run(cid,result)
        row=self.link(self.get(row),evidence)
        reviewed=self.call(f"/compliance/requirements/{row['id']}/reviews",dict(base_revision=row["revision"],assertion="Selected readiness design supported; not a notification decision",outcome="supported",reason="Independent cited review",citations=[dict(version=self.plan_source["id"],locator=self.refs[0]["locator"]),dict(version=evidence["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        body=dict(base_revision=reviewed["revision"],status="met",reason="Human readiness-only approval",run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional customer review cycle",acknowledge_scope=True)
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="owner",status=403)
        self.assertEqual(self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="other")["status"],"met")
        self.assertEqual(self.get(other)["lifecycle"]["status"],"not_assessed")
        models.DocumentInput.objects.filter(pk=self.plan["input_id"]).update(review_epoch=1)
        self.assertEqual(self.get(row)["lifecycle"]["status"],"expired")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(C11IncidentTests(name) for name in C11IncidentTests.__dict__ if name.startswith("test_"))
