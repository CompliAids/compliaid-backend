"""Pinned approved register references. Proposals are never confirmed automatically."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta, timezone
from . import models, service, document_inputs, shared_evidence
from .planning import uid
from .evidence import Invalid, string

REQUIREMENTS={"processing_records","retention_schedule","retention_disposal"}
BOUND=ContextVar("c02_approved_register",default=None)


def eligible(case):
    from .rules import instant
    control=case.get("control","C02")
    from .dpia_rules import REQUIREMENTS as DPIA_REQUIREMENTS
    from .processor_rules import REQUIREMENTS as PROCESSOR_REQUIREMENTS
    requirements=PROCESSOR_REQUIREMENTS if control=="C04" else DPIA_REQUIREMENTS if control=="C03" else REQUIREMENTS
    if case.get("publication_id"):
        from .publications import eligible as publication_eligible
        publication_eligible(case["publication_id"],control,case["start"],case["end"])
    if case.get("requirement_key") not in requirements: raise Invalid("Select a "+control+" requirement_key: "+", ".join(sorted(requirements)))
    row=models.DocumentInputVersion.objects.select_related("record").filter(pk=uid(case.get("processing_input_id")),record__workspace_id=uid(case["workspace"])).first()
    if not row: raise service.Missing("Approved processing-register input unavailable")
    document_inputs.require_access(document_inputs.record_cases(row.record))
    document_inputs.eligible(row)
    scope=row.payload["scope"]
    if (" ".join(row.payload["profile"]["legal_name"].split()).casefold()!=" ".join(case["entity"].split()).casefold()
            or any(scope[k]!=case[k] for k in ("application","environment")) or scope["start"]>case["start"] or scope["end"]<case["end"]):
        raise Invalid("Register entity, application, environment or period differs from the assessment")
    at=string(case.get("register_observed_at"),"reviewer-supplied register observation timestamp",100)
    day=instant(at).astimezone(timezone(timedelta(hours=1))).date().isoformat()
    if not case["start"]<=day<=case["end"]: raise Invalid("Register observation must be in the assessment period")
    rows=row.payload["data"].get("processing_activities")
    if not rows: raise Invalid("Select approved processing-register data containing activities")
    return dict(case_id=case.get("id"),input=row,rows={r["id"]:r for r in rows})


@contextmanager
def bound(case):
    token=BOUND.set(eligible(case))
    try: yield BOUND.get()
    finally: BOUND.reset(token)


def current(case):
    value=BOUND.get()
    return value if value and value["case_id"]==case.get("id") else eligible(case)


def snapshot(case):
    value=current(case); row=value["input"]
    review=row.reviews.get(outcome="approved")
    return dict(input_version_id=str(row.pk),input_sha256=row.sha256,input_revision=row.revision,record_id=str(row.record_id),
        registered_activity_count=len(value["rows"]),scope=row.payload["scope"],register_observed_at=case["register_observed_at"],
        input_reviewed_by_user_id=review.actor_id,input_review_id=str(review.pk),input_reviewed_at=review.created_at.isoformat())


def proposals(db,case,current_versions):
    from . import rules, processing_rules
    value=current(case); row=value["input"]
    refs=[r for r in row.payload["citations"] if r["field"]=="processing_activities"]
    facts=[]; details=[]; issues=[]
    available={(v["id"],r[0]) for v in current_versions for r in db.execute("SELECT locator FROM exhibit WHERE version=?",(v["id"],))}
    ref=next((r for r in refs if (r["version"],r["locator"]) in available),None)
    if not ref:
        return [],[],[dict(issue="Link an original cited by the approved processing_activities field before confirming register facts",input_version_id=str(row.pk))]
    body=db.execute("SELECT body FROM exhibit WHERE version=? AND locator=?",(ref["version"],ref["locator"])).fetchone()[0]
    for activity in value["rows"].values():
        raw=dict(kind="processing_activity",activity=activity["id"],version=ref["version"],locator=ref["locator"],at=case["register_observed_at"],
            **{k:activity[k] if activity[k] is not None else "not_stated" for k in processing_rules.ACTIVITY_FIELDS})
        fact=rules.validate_fact(raw,case,available)
        facts.append(fact)
        details.append(dict(fact=fact,status="needs_review",method="approved_processing_register",extractor_version="c02-register/1",
            input_version_id=str(row.pk),citation=dict(version=ref["version"],locator=ref["locator"],excerpt=body),
            uncertainty=["Observation time was supplied by the reviewer, not inferred from upload time.","Register rows do not establish a complete activity or copy population, disposal or legal applicability."]))
    return facts,details,issues
