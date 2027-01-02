"""Workspace-scoped gap tasks, immutable fix submissions and deterministic retests."""
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES as CATALOGUE_BOUNDARIES
import json
from datetime import date

from django.utils import timezone

from . import models, notifications, planning, reports, rules, service
from .db import queries
from .evidence import Invalid, iso_day, string
from .views import api, document


def task_for(user, tid):
    task = models.RemediationTask.objects.select_related("source_run__case", "owner").filter(
        pk=tid, source_run__case__workspace=user["workspace"]).first()
    if not task:
        raise service.Missing("Remediation task unavailable")
    from .delegation import require_cases,task_cases
    require_cases(task_cases(task))
    return task


def check_revision(task, body):
    if type(body.get("base_revision")) is not int or body["base_revision"] != task.revision:
        raise service.Conflict("Task changed. Refresh its revision before continuing.")


def event(task, user, action, note, data=None, initial=False):
    before = None if initial else models.RemediationTask.objects.filter(pk=task.pk).values("owner_id", "due_date").get()
    if not initial:
        task.revision += 1
    task.save()
    record = models.RemediationEvent.objects.create(task=task, revision=task.revision, action=action,
        actor=user["actor"], note=note, data=data or {})
    models.AccessEvent.objects.create(workspace=user["workspace"], actor=user["actor"],
        case_id=task.source_run.case_id, resource="remediation/"+str(task.pk), operation=action)
    notifications.on_task_event(task, record, before)


def owner(user, raw):
    value = planning.owner_for(user, raw)
    if value is None:
        raise Invalid("A remediation task requires owner_user_id.")
    return value


def versions(task, submission=None):
    return service.versions(queries, submission.case_id if submission else task.source_run.case_id)


def same_evidence(task, submission):
    if [v["id"] for v in versions(task, submission)] != submission.evidence_versions:
        raise service.Conflict("Evidence changed after submission. Return the fix and submit the current evidence.")


def current_submission(task, sid):
    submission = task.submissions.order_by("-created_at", "-pk").first()
    if task.status != "awaiting_review" or not submission or str(submission.pk) != str(sid):
        raise service.Conflict("Use the current submission of an awaiting_review task.")
    return submission


def task_json(task, history=False):
    result = dict(id=str(task.pk), assessment_id=task.source_run.case_id,
        source_run_id=task.source_run_id, gap=task.gap_snapshot, owner_user_id=task.owner_id,
        due_date=task.due_date.isoformat(), status=task.status, revision=task.revision,
        overdue=task.status != "closed" and task.due_date < timezone.localdate(),
        created_by=task.created_by, created_at=task.created_at.isoformat())
    result["submissions"] = [dict(id=str(s.pk), assessment_id=s.case_id, note=s.note, evidence_versions=s.evidence_versions,
        submitted_by=s.submitted_by, created_at=s.created_at.isoformat(),
        retest=next(iter(models.RemediationRetest.objects.filter(submission=s).values(
            "run_id", "resolved", "explanation", "performed_by", "created_at")), None),
        review=next(iter(models.FixReview.objects.filter(submission=s).values(
            "outcome", "reason", "reviewed_by", "created_at")), None))
        for s in task.submissions.order_by("created_at", "pk")]
    if history:
        result["history"] = list(task.events.order_by("revision").values(
            "revision", "action", "actor", "note", "data", "created_at"))
    return result


@api("POST")
def generate(request, case, rid):
    user, body = request.principal, document(request)
    service.require_reviewer(user)
    snapshot = service.read_run(queries, case, rid)
    gaps = reports.evidence_requests(snapshot["facts"], snapshot["findings"], snapshot["case"]["control"])
    indices = body.get("gap_indices", list(range(len(gaps))))
    if (not isinstance(indices, list) or len(indices) != len(set(i for i in indices if type(i) is int))
            or any(type(i) is not int or i < 0 or i >= len(gaps) for i in indices)):
        raise Invalid("gap_indices must be unique zero-based indices from the run's missing_evidence.")
    assigned = owner(user, body.get("owner_user_id"))
    due = date.fromisoformat(iso_day(body.get("due_date")))
    tasks = []
    for index in indices:
        gap = gaps[index]
        key = service.digest(service.canonical(gap).encode())
        task, created = models.RemediationTask.objects.get_or_create(source_run_id=rid, gap_key=key,
            defaults=dict(gap_snapshot=gap, owner=assigned, due_date=due, created_by=user["actor"]))
        if created:
            event(task, user, "created", gap["request"], {"gap_index": index,
                "owner_user_id": assigned.pk, "due_date": due.isoformat(), "status": "open"}, initial=True)
        tasks.append(task_json(task))
    return {"tasks": tasks}


@api("GET")
def collection(request):
    tasks = models.RemediationTask.objects.select_related("source_run__case", "owner").filter(
        source_run__case__workspace=request.principal["workspace"])
    from .delegation import task_query
    tasks=task_query(tasks)
    from .audit_cycles import filter_ids
    year_cases = filter_ids(request, "assessment")
    if year_cases is not None:
        tasks = tasks.filter(source_run__case_id__in=year_cases)
    for field, lookup in (("assessment_id", "source_run__case_id"), ("owner_user_id", "owner_id"), ("status", "status")):
        if request.GET.get(field):
            value = request.GET[field]
            if field == "owner_user_id":
                if not value.isdecimal():
                    raise Invalid("owner_user_id must be an integer")
                value = int(value)
            tasks = tasks.filter(**{lookup: value})
    if request.GET.get("overdue") == "true":
        tasks = tasks.exclude(status="closed").filter(due_date__lt=timezone.localdate())
    return {"tasks": [task_json(t) for t in tasks.order_by("due_date", "created_at", "pk")]}


@api("GET", "PATCH")
def detail(request, tid):
    user = request.principal
    task = task_for(user, tid)
    if request.method == "PATCH":
        body = document(request)
        check_revision(task, body)
        if set(body) - {"base_revision", "owner_user_id", "due_date", "status"}:
            raise Invalid("Only owner_user_id, due_date and open/in_progress status can be updated.")
        if task.status not in ("open", "in_progress"):
            raise service.Conflict("Return or reopen this task before changing it.")
        if "owner_user_id" in body or "due_date" in body:
            service.require_reviewer(user)
        elif user["actor"] != "user:"+str(task.owner_id):
            service.require_reviewer(user)
        if "owner_user_id" in body:
            task.owner = owner(user, body["owner_user_id"])
        if "due_date" in body:
            task.due_date = date.fromisoformat(iso_day(body["due_date"]))
        if "status" in body:
            if body["status"] not in ("open", "in_progress"):
                raise Invalid("Use submissions and reviews to close a task.")
            task.status = body["status"]
        event(task, user, "updated", "Task assignment, deadline or progress updated.", body)
    return task_json(task, history=True)


@api("POST")
def submit(request, tid):
    user, body = request.principal, document(request)
    task = task_for(user, tid)
    check_revision(task, body)
    if user["actor"] != "user:"+str(task.owner_id):
        raise PermissionError("Only the assigned owner can submit the fix.")
    owner(user, task.owner_id)  # Recheck active membership, role and account.
    if task.status not in ("open", "in_progress"):
        raise service.Conflict("The task must be open or in_progress.")
    case_id = body.get("assessment_id", task.source_run.case_id)
    if not isinstance(case_id, str):
        raise Invalid("assessment_id must be a string.")
    case = service.get_case(queries, user, case_id)
    baseline_case = json.loads(task.source_run.snapshot)["case"]
    if any(case[k] != baseline_case[k] for k in ("entity", "application", "environment", "control")) or case["start"] < baseline_case["start"]:
        raise Invalid("Retest assessment must have the same entity, application, environment and control, with an equal or later start date.")
    evidence = service.versions(queries, case_id)
    ids = [v["id"] for v in evidence]
    if body.get("evidence_versions") != ids or any(v["status"] not in service.PROCESSED or v["storage_state"] not in ("available","clean") for v in evidence):
        raise service.Conflict("Submit the exact current evidence_versions, wait for processing and replace rejected uploads first.")
    baseline = {v["id"] for v in json.loads(task.source_run.snapshot)["evidence"]}
    if not set(ids) - baseline:
        raise service.Conflict("Upload new or revised evidence before submitting a fix.")
    submission = models.FixSubmission.objects.create(task=task, case_id=case_id, evidence_versions=ids,
        note=string(body.get("note"), "fix note", 4000), submitted_by=user["actor"])
    task.status = "awaiting_review"
    event(task, user, "fix_submitted", submission.note, {"submission_id": str(submission.pk)})
    return task_json(task, history=True)


def pair(fact):
    return (fact.get("account"), fact.get("permission"))


def resolution(task, snapshot):
    """Keep the baseline population and target pair even if replacement evidence drops it."""
    baseline = json.loads(task.source_run.snapshot)
    facts, findings = snapshot["facts"], snapshot["findings"]
    kind = task.gap_snapshot["kind"]
    old_grants = {pair(f) for f in baseline["facts"] if f["kind"] == "grant"}
    grants = {pair(f) for f in facts if f["kind"] == "grant"}
    cites = {(c["version"], c["locator"]) for c in task.gap_snapshot["citations"]}
    targets = {pair(f) for f in baseline["facts"] if f.get("account")
               and (f["version"], f["locator"]) in cites}
    if kind == "licence":
        return any(f["kind"] == "licence" for f in facts), "Licence evidence checked; legal applicability remains pending."
    if baseline["case"]["control"] != "C08":
        from .control_registry import resolution as control_resolution
        return control_resolution(task, baseline, snapshot)
    if kind in ("schedule", "schedule_reconciliation"):
        return any(f["check"] == "schedule" and f["status"] == "evidenced" for f in findings), "Applicable schedule must be unambiguous."
    if kind in ("full_roster", "grant", "population_reconciliation") or kind == "decision" and not targets:
        rosters = [f for f in facts if f["kind"] == "full_roster"]
        complete = bool(grants) and bool(rosters) and {f["pair_count"] for f in rosters} == {len(grants)}
        complete = complete and old_grants <= grants
        if kind in ("decision", "population_reconciliation"):
            complete = complete and any(f["check"] == "operation" and f["status"] == "evidenced" for f in findings)
        return complete, "Require a reconciled population retaining the baseline account-permission pairs; decision gaps also require supported decisions."
    if kind == "decision":
        for target in targets:
            matching = [f for f in facts if f["kind"] == "grant" and pair(f) == target]
            if not matching:
                return False, "A baseline account-permission pair is missing."
            after = max(rules.instant(f["at"]) for f in matching + [f for f in baseline["facts"] if f["kind"] == "grant" and pair(f) == target])
            decisions = [f for f in facts if f["kind"] == "decision" and pair(f) == target and rules.instant(f["at"]) >= after]
            if not decisions or len({f["action"] for f in decisions}) != 1 or any(f["kind"] == "review_skipped" for f in facts):
                return False, "The target still lacks a consistent, supported review decision."
        return bool(targets), "Baseline pairs have supported review decisions."
    if kind in ("removal", "role_change"):
        trigger = "decision" if kind == "removal" else "role_ended"
        for target in targets:
            starts = [rules.instant(f["at"]) for f in baseline["facts"] if f["kind"] == trigger
                      and pair(f) == target and (trigger != "decision" or f["action"] == "remove")]
            states = [f for f in baseline["facts"] + facts if f["kind"] == "effective_state" and pair(f) == target
                      and starts and rules.instant(f["at"]) >= max(starts)]
            if not states:
                return False, "Effective absence after the original event has not been evidenced."
            newest = max(rules.instant(f["at"]) for f in states)
            if {f["state"] for f in states if rules.instant(f["at"]) == newest} != {"absent"}:
                return False, "The latest effective access is present or conflicting; ticket closure is insufficient."
        return bool(targets), "Effective absence evidenced. Historical delays and the original findings remain recorded."
    return False, "This gap requires a supported deterministic retest; it cannot be automatically resolved."


@api("POST")
def retest(request, tid, sid):
    user, body = request.principal, document(request)
    service.require_reviewer(user)
    task = task_for(user, tid)
    check_revision(task, body)
    submission = current_submission(task, sid)
    same_evidence(task, submission)
    existing = models.RemediationRetest.objects.filter(submission=submission).first()
    if existing:
        return task_json(task, history=True)
    case = service.get_case(queries, user, submission.case_id)
    confirmation = body.get("confirmation", {})
    if not isinstance(confirmation, dict):
        raise Invalid("confirmation must be the reviewed confirmation_input object or an empty object.")
    result = reports.evaluate(queries, user, case, confirmation)
    if not result["run_id"]:
        raise service.Conflict("Confirm the current facts before retesting. Review the assessment evaluate preview first.")
    snapshot = service.read_run(queries, case, result["run_id"])
    if snapshot["rule_version"] != json.loads(task.source_run.snapshot)["rule_version"]:
        raise service.Conflict("The rule edition changed; this task needs an explicit rule migration before retesting.")
    resolved, explanation = resolution(task, snapshot)
    models.RemediationRetest.objects.create(submission=submission, run_id=result["run_id"], resolved=resolved,
        explanation=explanation, performed_by=user["actor"])
    event(task, user, "retested", explanation, {"run_id": result["run_id"], "resolved": resolved})
    return task_json(task, history=True)


@api("POST")
def review(request, tid, sid):
    user, body = request.principal, document(request)
    service.require_reviewer(user)
    task = task_for(user, tid)
    check_revision(task, body)
    submission = current_submission(task, sid)
    outcome = body.get("outcome")
    if outcome not in ("accept", "return"):
        raise Invalid("Use accept or return.")
    reason = string(body.get("reason"), "review reason", 4000)
    if task.source_run.case.control in CATALOGUE_REQUIREMENTS:
        if not request.user.is_authenticated or body.get("acknowledge_catalogue_review") is not True:
            raise Invalid("Catalogue fix review requires a named human and acknowledge_catalogue_review")
        reason="[Human catalogue fix reviewed] "+reason
    if task.source_run.case.control in ("C12","C27"):
        if not request.user.is_authenticated or body.get("acknowledge_continuity_review") is not True:
            raise Invalid("Continuity fix review requires a named human and acknowledge_continuity_review")
        reason="[Human continuity fix reviewed] "+reason
    if task.source_run.case.control in ("C10","C26"):
        if not request.user.is_authenticated or body.get("acknowledge_security_review") is not True:
            raise Invalid("C10/C26 fix review requires a named human and acknowledge_security_review")
        reason="[Human security measure/risk fix reviewed] "+reason
    if task.source_run.case.control=="C11":
        if not request.user.is_authenticated or body.get("acknowledge_notification_triggers") is not True or body.get("acknowledge_notification_deadlines") is not True:
            raise Invalid("C11 fix reviews require named human trigger and deadline review acknowledgements")
        reason="[Human C11 notification triggers and deadlines reviewed] "+reason
    if task.source_run.case.control=="C04":
        if not request.user.is_authenticated or body.get("acknowledge_processor_review") is not True:
            raise Invalid("C04 fix reviews require a named human and acknowledge_processor_review")
        reason="[Human C04 contract/review fix evidence acknowledged] "+reason
    if task.source_run.case.control=="C03":
        if not request.user.is_authenticated or body.get("acknowledge_trigger_review") is not True or (task.source_run.case.requirement_key=="dpia_risk" and body.get("acknowledge_risk_review") is not True):
            raise Invalid("C03 fixes require named human trigger review and, for risk requirements, acknowledge_risk_review")
        reason="[Human C03 trigger/risk fix review acknowledged] "+reason
    owner_review = request.user.is_authenticated and models.Membership.objects.filter(
        workspace_id=user["workspace"], user=request.user, role="owner", active=True).exists()
    if user["actor"] == submission.submitted_by and not owner_review:
        raise PermissionError("A different reviewer must review the owner's fix.")
    if outcome == "accept":
        same_evidence(task, submission)
        baseline = {v["id"] for v in json.loads(task.source_run.snapshot)["evidence"]}
        if not owner_review and any(v["actor"] == user["actor"] for v in versions(task, submission) if v["id"] not in baseline):
            raise PermissionError("The fix evidence uploader cannot approve their own evidence.")
        result = models.RemediationRetest.objects.select_related("run").filter(submission=submission).first()
        if not result or not result.resolved:
            raise service.Conflict("A successful retest is required before accepting the fix.")
        if task.source_run.case.control in ("C02","C03","C04","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
            current_case=service.get_case(queries,user,submission.case_id)
            service.regulatory_basis(queries,current_case,json.loads(result.run.snapshot)["facts"])
        confirmation = service.latest_confirmation(queries, submission.case_id)
        if not confirmation or confirmation["rev"] != json.loads(result.run.snapshot)["fact_revision"]:
            raise service.Conflict("Confirmed facts changed after retesting. Return and resubmit the fix.")
    models.FixReview.objects.create(submission=submission, outcome=outcome, reason=reason, reviewed_by=user["actor"])
    task.status = "closed" if outcome == "accept" else "open"
    event(task, user, "fix_accepted" if outcome == "accept" else "fix_returned", reason,
          {"submission_id": str(submission.pk)})
    return task_json(task, history=True)


@api("POST")
def reopen(request, tid):
    user, body = request.principal, document(request)
    service.require_reviewer(user)
    task = task_for(user, tid)
    check_revision(task, body)
    if task.status != "closed":
        raise service.Conflict("Only a closed task can be reopened.")
    task.status = "open"
    event(task, user, "reopened", string(body.get("reason"), "reopen reason", 4000))
    return task_json(task, history=True)


@api("POST")
def comment(request, tid):
    task = task_for(request.principal, tid)
    body = document(request)
    check_revision(task, body)
    event(task, request.principal, "commented", string(body.get("note"), "comment", 4000))
    return task_json(task, history=True)
