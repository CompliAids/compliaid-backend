"""C11 adapter over existing approved document inputs and immutable assessment bindings."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta, timezone
from . import models, document_inputs, service, document_schemas
from .planning import uid
from .evidence import Invalid, string
from .incident_rules import REQUIREMENTS

FIELDS=document_schemas.KINDS["breach_response_plan"]
BOUND=ContextVar("approved_response_plan",default=None)


def eligible(case):
    from .rules import instant
    from .publications import eligible as publication_eligible
    if case.get("publication_id"): publication_eligible(case["publication_id"],"C11",case["start"],case["end"])
    if case.get("requirement_key") not in REQUIREMENTS: raise Invalid("Select a C11 requirement_key: "+", ".join(sorted(REQUIREMENTS)))
    row=models.DocumentInputVersion.objects.select_related("record").filter(pk=uid(case.get("response_input_id")),record__workspace_id=uid(case["workspace"])).first()
    if not row: raise service.Missing("Approved response-plan input unavailable")
    document_inputs.require_access(document_inputs.record_cases(row.record)); document_inputs.eligible(row)
    scope=row.payload["scope"]
    if (" ".join(row.payload["profile"]["legal_name"].split()).casefold()!=" ".join(case["entity"].split()).casefold()
            or any(scope[k]!=case[k] for k in ("application","environment")) or scope["start"]>case["start"] or scope["end"]<case["end"]):
        raise Invalid("Response-plan entity, application, environment or period differs from the assessment")
    at=string(case.get("response_observed_at"),"reviewer-supplied response-plan observation timestamp",100)
    day=instant(at).astimezone(timezone(timedelta(hours=1))).date().isoformat()
    if not case["start"]<=day<=case["end"]: raise Invalid("Response-plan observation must be in the assessment period")
    if not set(row.payload["data"])&set(FIELDS): raise Invalid("Select approved breach-response plan data; processing-register data alone is insufficient")
    return dict(case_id=case.get("id"),input=row)


@contextmanager
def bound(case):
    token=BOUND.set(eligible(case))
    try: yield BOUND.get()
    finally: BOUND.reset(token)


def current(case):
    value=BOUND.get()
    return value if value and value["case_id"]==case.get("id") else eligible(case)


def snapshot(case):
    row=current(case)["input"]; review=row.reviews.get(outcome="approved")
    return dict(input_version_id=str(row.pk),input_sha256=row.sha256,input_revision=row.revision,record_id=str(row.record_id),
        scope=row.payload["scope"],response_observed_at=case["response_observed_at"],available_plan_fields=sorted(set(row.payload["data"])&set(FIELDS)),
        input_reviewed_by_user_id=review.actor_id,input_review_id=str(review.pk),input_reviewed_at=review.created_at.isoformat())


def proposals(db,case,current_versions):
    from . import rules
    row=current(case)["input"]; facts=[]; details=[]; issues=[]
    available={(v["id"],r[0]) for v in current_versions for r in db.execute("SELECT locator FROM exhibit WHERE version=?",(v["id"],))}
    for field in FIELDS:
        if row.payload["data"].get(field) is None: continue
        ref=next((r for r in row.payload["citations"] if r["field"]==field and (r["version"],r["locator"]) in available),None)
        if not ref:
            issues.append(dict(issue="Link an original cited by the approved response-plan field: "+field,input_version_id=str(row.pk))); continue
        fact=rules.validate_fact(dict(kind="response_plan_field",field=field,value=row.payload["data"][field],version=ref["version"],locator=ref["locator"],at=case["response_observed_at"]),case,available)
        body=db.execute("SELECT body FROM exhibit WHERE version=? AND locator=?",(ref["version"],ref["locator"])).fetchone()[0]
        facts.append(fact); details.append(dict(fact=fact,status="needs_review",method="approved_response_plan",extractor_version="c11-plan/1",input_version_id=str(row.pk),
            citation=dict(version=ref["version"],locator=ref["locator"],excerpt=body),uncertainty=["Observation was supplied by the reviewer, not inferred from upload time.","A response plan does not establish an exercise, actual breach, notification trigger or delivery."]))
    return facts,details,issues
