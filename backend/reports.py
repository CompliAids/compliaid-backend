"""Evidence and rule citations for a draft evaluation or a pinned C08 run."""
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES as CATALOGUE_BOUNDARIES
import json
import re

from . import private_storage, rules, service, control_registry as registry
from .evidence import Invalid


_ACCESS = re.compile(r"\b(access|entitlements?|user permissions?)\b", re.I)
_REVIEW = re.compile(r"\b(review(?:s|ed)?|recertif(?:y|ication))\b", re.I)
_CADENCE = re.compile(r"\b(monthly|quarterly|annually|yearly|every (?:month|quarter|year))\b", re.I)


def record_excerpt(locator, body):
    if len(body) <= 32000 and body.startswith("{"):
        try:
            record = json.loads(body)
        except ValueError:
            record = None
        if isinstance(record, dict) and isinstance(record.get("text"), str):
            body = record["text"]
    return {"locator": locator, "excerpt": body[:600], "truncated": len(body) > 600}


def evidence_inventory(db, case_id, versions, facts):
    """Resolve citations against the specific versions used, including replaced uploads."""
    inventory = []
    cited = {}
    for fact in facts:
        cited.setdefault(fact["version"], set()).add(fact["locator"])
    for version in versions:
        eid = version["id"]
        from .shared_evidence import version as linked_version
        linked_version(case_id,eid,historical=True)
        rows=db.execute("SELECT locator,body FROM exhibit WHERE version=? ORDER BY rowid",(eid,))
        preview, citations, leads = [], [], []
        row_count = 0
        for locator, body in rows:
            row_count += 1
            if row_count <= 5 or locator in cited.get(eid, ()):
                excerpt = record_excerpt(locator, body)
                if row_count <= 5:
                    preview.append(excerpt)
                if locator in cited.get(eid, ()):
                    citations.append(excerpt)
            # A text match is a reading aid. Even a negated or historical
            # schedule can contain these words, so it never becomes a fact.
            if len(leads) < 5:
                text = record_excerpt(locator, body)["excerpt"] if body.startswith("{") else body
                for match in _CADENCE.finditer(text):
                    context = text[max(0, match.start()-220):match.end()+220]
                    if _ACCESS.search(context) and _REVIEW.search(context):
                        leads.append({"locator": locator, "topic": "review schedule",
                                      "excerpt": context, "status": "needs_review"})
                        break
        inventory.append({**version, "row_count": row_count, "preview": preview,
                          "passages_to_review": leads, "cited_rows": citations,
                          "rows_url": f"/v1/assessments/{case_id}/evidence/{eid}"})
    return inventory


def evidence_requests(facts, findings, control="C08"):
    if control != "C08":
        return registry.requests(control, facts, findings)
    kinds = {f["kind"] for f in facts}
    requests = []
    for kind, request in (
        ("licence", "Obtain the assessed entity’s dated licence record."),
        ("schedule", "Obtain the access-review schedule applicable during this period."),
        ("full_roster", "Obtain a dated full-population snapshot and reconcile its account-permission count."),
        ("grant", "Obtain the account and permission rows for the assessed application."),
        ("decision", "Obtain dated review decisions with the reviewer, action and business justification."),
    ):
        if kind not in kinds and not (kind == "decision" and "review_skipped" in kinds):
            requests.append({"kind": kind, "request": request, "citations": []})
    for finding in findings:
        check, status = finding["check"], finding["status"]
        if check == "schedule" and status == "conflict":
            requests.append({"kind": "schedule_reconciliation",
                             "request": "Resolve which review schedule applied to the assessed period.",
                             "citations": finding["citations"]})
        if ((check == "decision" and status in ("unknown", "conflict"))
                or (check == "removal" and status in ("unknown", "conflict", "still_present"))
                or (check == "role_change" and status in ("verify_timing", "observed_present"))):
            requests.append({"kind": check, "request": finding["message"], "citations": finding["citations"]})
    rosters = [f for f in facts if f["kind"] == "full_roster"]
    grants = {(f["account"], f["permission"]) for f in facts if f["kind"] == "grant"}
    decisions = {(f["account"], f["permission"]) for f in facts if f["kind"] == "decision"}
    if rosters and ({f["pair_count"] for f in rosters} != {len(grants)} or decisions - grants):
        requests.append({"kind": "population_reconciliation",
                         "request": "Reconcile the full snapshot count, submitted grants and reviewed permissions.",
                         "citations": [{"version": f["version"], "locator": f["locator"]} for f in rosters]})
    return requests


def report(db, snapshot, run_id=None):
    case = snapshot["case"]
    facts = snapshot["facts"]
    findings = snapshot["findings"]
    source_state=None
    register_state=None
    if case["control"] in ("C02","C03","C04"):
        from . import models, document_inputs
        row=models.DocumentInputVersion.objects.select_related("record").filter(pk=case["processing_input_id"]).first()
        register_state=document_inputs.status(row) if row else "unavailable"
    response_state=None
    if case["control"]=="C11":
        from . import models, document_inputs
        row=models.DocumentInputVersion.objects.select_related("record").filter(pk=case["response_input_id"]).first()
        response_state=document_inputs.status(row) if row else "unavailable"
    if case.get("publication_id"):
        from .publications import lookup, status
        source_state=status(lookup(case["publication_id"]))
    return {
        "current_source_publication_state":source_state,
        **({"requirement_key":case["requirement_key"]} if case["control"] in ("C10","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS) else {}),
        **({"current_processing_register_state":register_state,"processing_register":snapshot.get("processing_register"),"requirement_key":case["requirement_key"]} if case["control"] in ("C02","C03","C04") else {}),
        **({"current_response_plan_state":response_state,"response_plan":snapshot.get("response_plan"),"requirement_key":case["requirement_key"]} if case["control"]=="C11" else {}),
        "run_id": run_id, "assessment_id": case["id"], "scope": case,
        "fact_basis": "reviewer_confirmed" if run_id else "unconfirmed_candidates",
        "review_status": snapshot["review_status"], "legal_review": snapshot["legal_review"],
        **({"decision_review":snapshot.get("review_decision"),"human_review_required":True} if case["control"] in ("C03","C04","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS) else {}),
        "applicability": snapshot["applicability"], "fact_revision": snapshot.get("fact_revision"),
        "rule_checked": {"control": case["control"], "version": snapshot["rule_version"],
                         "source": CATALOGUE_BOUNDARIES[case["control"]] if case["control"] in CATALOGUE_REQUIREMENTS else "Voluntary continuity/assurance baseline: ISO/AICPA publisher context, no licensed clause mapping" if case["control"]=="C27" else "NDPA section 39 supporting recovery evidence; CBN branches pending legal review" if case["control"]=="C12" else "Nigeria Data Protection Act 2023 and GAID 2025 (NDPC/NDP ACT-GAID/01/2025)" if case["control"] in ("C02","C03","C04","C06","C07","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS) else "CBN Risk-Based Cybersecurity Framework for DMBs and PSBs (2024)",
                         "passages": snapshot["regulatory_basis"]},
        "documents": evidence_inventory(db, case["id"], snapshot["evidence"], facts),
        "evidence_found": facts,
        "findings": findings,
        "missing_evidence_basis": "Items still unestablished by the facts used in this evaluation.",
        "missing_evidence": evidence_requests(facts, findings, case["control"]),
        "exceptions": [f for f in findings if f["status"] in
                       ("conflict", "documented_missed", "still_present", "observed_present", "observed_gap")],
        "current_evidence_states": private_storage.evidence_states(case["id"], [v["id"] for v in snapshot["evidence"]], case["workspace"]),
    }


def evaluate(db, user, case, body):
    """Confirm and run atomically, reuse a current confirmation, or preview unconfirmed inputs."""
    if body:
        if set(body) != {"base_revision", "versions", "facts"}:
            raise Invalid("Submit base_revision, versions and facts together, or send an empty body for a preview")
        service.confirm(db, user, case, body)
    evidence = service.versions(db, case["id"])
    if not evidence:
        raise service.Conflict("Upload evidence before evaluating this assessment")
    rejected = [item["filename"] for item in evidence if item["status"] == "rejected"]
    if rejected:
        raise service.Conflict("Replace rejected uploads before evaluating: " + ", ".join(rejected))
    if any(item["status"] not in service.PROCESSED or item["storage_state"] not in ("available","clean") for item in evidence):
        raise service.Conflict("Wait for document processing to finish before evaluating.")

    version_ids = [v["id"] for v in evidence]
    confirmation = service.latest_confirmation(db, case["id"])
    from .shared_evidence import confirmation_current
    if confirmation and json.loads(confirmation["versions"]) == version_ids and confirmation_current(confirmation,case["id"]):
        run_id = service.assess(db, user, case)["id"]
        return report(db, service.read_run(db, case, run_id), run_id)

    candidates = service.candidates(db, case)
    facts = candidates["facts"]
    if confirmation:
        retained = [f for f in json.loads(confirmation["facts"]) if f["version"] in version_ids]
        seen = {service.canonical(f) for f in retained}
        facts = retained + [f for f in facts if service.canonical(f) not in seen]
    result = report(db, {
        "case": case, "rule_version": rules.version(case["control"]), "regulatory_basis": service.regulatory_basis(db, case, facts),
        "review_status": "awaiting_fact_confirmation", "legal_review": "pending", "applicability": registry.applicability(case["control"]),
        "facts": facts, "evidence": evidence, "findings": rules.evaluate(facts,case["control"],case),
    })
    result["import_issues"] = candidates["issues"]
    result["fact_proposals"] = candidates["proposals"]
    result["confirmation_input"] = {
        "versions": version_ids, "base_revision": confirmation["rev"] if confirmation else 0, "facts": facts,
    }
    return result
