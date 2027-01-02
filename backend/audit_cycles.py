"""Native workspace audit organisation with explicit, version-pinned associations."""
from collections import Counter
from datetime import date

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import lifecycle, models, planning, reporting, service, workspaces
from .evidence import Invalid, iso_day, string
from .views import api, document

KINDS = ("plan", "assessment", "evidence", "report")


def member(request, manage=False):
    from .delegation import current
    if current() is not None:
        raise PermissionError("Audit cycles require native workspace membership.")
    if not request.user.is_authenticated:
        raise PermissionError("Sign in with a workspace account.")
    row = workspaces.member(request.user, planning.uid(request.principal["workspace"]))
    if manage and row.role not in reporting.REVIEW_ROLES:
        raise PermissionError("Reviewer permission required.")
    if manage and request.method not in ("GET", "HEAD", "OPTIONS"):
        lifecycle.active(row.workspace)
    return row


def cycle_for(request, cid, manage=False):
    row = member(request, manage)
    cycle = models.AuditCycle.objects.filter(pk=cid, workspace=row.workspace).first()
    if cycle is None:
        raise service.Missing("Audit cycle unavailable.")
    return cycle


def data(cycle):
    return dict(id=str(cycle.pk), workspace_id=str(cycle.workspace_id), name=cycle.name,
        start=cycle.start.isoformat(), end=cycle.end.isoformat(), state=cycle.state,
        revision=cycle.revision, created_by=cycle.created_by, created_at=cycle.created_at)


def page(request):
    try:
        limit, offset = int(request.GET.get("limit", 50)), int(request.GET.get("offset", 0))
    except ValueError as exc:
        raise Invalid("limit and offset must be integers.") from exc
    if not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
        raise Invalid("Use limit 1..100 and offset 0..1000000.")
    return limit, offset


def fields(body, allowed):
    if set(body) - set(allowed):
        raise Invalid("Unsupported audit-cycle fields.")


def period(start, end):
    start, end = date.fromisoformat(iso_day(start)), date.fromisoformat(iso_day(end))
    if end < start:
        raise Invalid("end must not precede start.")
    return start, end


def event(request, cycle, action, reason, payload):
    models.AuditCycleEvent.objects.create(cycle=cycle, revision=cycle.revision, action=action,
        actor=request.principal["actor"], reason=reason, data=planning.freeze(payload))
    models.AccessEvent.objects.create(workspace=str(cycle.workspace_id), actor=request.principal["actor"],
        resource="audit-cycles/"+str(cycle.pk), operation=action)


def advance(cycle, base, **changes):
    if type(base) is not int or base != cycle.revision:
        raise service.Conflict("Audit cycle revision changed. Refresh before continuing.")
    try:
        with transaction.atomic():
            changed = models.AuditCycle.objects.filter(pk=cycle.pk, revision=base, state=cycle.state).update(
                revision=F("revision")+1, **changes)
    except IntegrityError as exc:
        raise service.Conflict("Audit cycle name is already in use.") from exc
    if not changed:
        raise service.Conflict("Audit cycle changed. Refresh before continuing.")
    cycle.refresh_from_db()


def open_cycle(cycle):
    if cycle.state != "active":
        raise service.Conflict("Reopen the audit cycle before changing its links or scope.")


@api("GET", "POST")
def collection(request):
    row = member(request, request.method == "POST")
    if request.method == "GET":
        rows = models.AuditCycle.objects.filter(workspace=row.workspace)
        state = request.GET.get("state")
        if state is not None:
            if state not in ("active", "closed"):
                raise Invalid("Use active or closed state.")
            rows = rows.filter(state=state)
        limit, offset = page(request)
        return dict(count=rows.count(), limit=limit, offset=offset,
            cycles=[data(c) for c in rows.order_by("-start", "pk")[offset:offset+limit]])
    body = document(request)
    fields(body, ("name", "start", "end", "reason"))
    name = string(body.get("name"), "name", 200)
    start, end = period(body.get("start"), body.get("end"))
    reason = string(body.get("reason"), "reason", 2000)
    if models.AuditCycle.objects.filter(workspace=row.workspace, name=name).exists():
        raise service.Conflict("An audit cycle with this name already exists.")
    try:
        with transaction.atomic():
            cycle = models.AuditCycle.objects.create(workspace=row.workspace, name=name, start=start, end=end,
                created_by=request.principal["actor"])
    except IntegrityError as exc:
        raise service.Conflict("An audit cycle with this name already exists.") from exc
    event(request, cycle, "created", reason, data(cycle))
    return data(cycle)


@api("GET", "PATCH")
def detail(request, cid):
    cycle = cycle_for(request, cid, request.method != "GET")
    if request.method == "GET":
        return data(cycle)
    body = document(request)
    fields(body, ("base_revision", "reason", "name", "start", "end", "state"))
    reason = string(body.get("reason"), "reason", 2000)
    changes = {}
    if set(body) & {"name", "start", "end"}:
        open_cycle(cycle)
        if "name" in body:
            changes["name"] = string(body["name"], "name", 200)
            if models.AuditCycle.objects.filter(workspace=cycle.workspace, name=changes["name"]).exclude(pk=cid).exists():
                raise service.Conflict("An audit cycle with this name already exists.")
        if set(body) & {"start", "end"}:
            start, end = period(body.get("start", cycle.start.isoformat()), body.get("end", cycle.end.isoformat()))
            if cycle.links.exists() and (start, end) != (cycle.start, cycle.end):
                raise service.Conflict("A cycle's dates cannot change after records have been linked.")
            changes.update(start=start, end=end)
    if "state" in body:
        if body["state"] not in ("active", "closed"):
            raise Invalid("Use active or closed state.")
        changes["state"] = body["state"]
    if not changes:
        raise Invalid("Provide a name, date or state change.")
    advance(cycle, body.get("base_revision"), **changes)
    event(request, cycle, "updated", reason, data(cycle))
    return data(cycle)


def active_links(cycle):
    return cycle.links.filter(revoked_at__isnull=True)


def visible_links(request, cycle, include_revoked=False):
    row = member(request)
    rows = cycle.links.all() if include_revoked else active_links(cycle)
    if row.role not in reporting.REVIEW_ROLES:
        reports = models.ComplianceReport.objects.filter(workspace_id=cycle.workspace_id,
            decision__outcome="approved", reportwithdrawal__isnull=True).exclude(
                snapshot__record_coverage__has_key="operational_records")
        from django.db.models import Q
        rows = rows.filter(Q(report__isnull=True) | Q(report__in=reports))
    return rows


def link_data(link):
    kind = next(k for k in KINDS if getattr(link, k+"_id") is not None)
    return dict(id=str(link.pk), kind=kind, record_id=str(getattr(link, kind+"_id")),
        snapshot=link.snapshot, reason=link.reason, linked_by=link.linked_by, created_at=link.created_at,
        revoked_at=link.revoked_at, revoked_by=link.revoked_by, revocation_reason=link.revocation_reason)


def contained(cycle, start, end):
    start, end = period(str(start), str(end))
    if start < cycle.start or end > cycle.end:
        raise Invalid("The selected plan or assessment period must fit within the audit cycle.")


def target(request, cycle, kind, rid):
    wid = str(cycle.workspace_id)
    if kind == "plan":
        record = planning.plan_for(request.principal, planning.uid(rid))
        version = planning.latest(record)
        if version is None:
            raise Invalid("Plan has no version.")
        contained(cycle, version.start, version.end)
        snapshot = dict(id=str(record.pk), revision=version.revision, name=version.name,
            start=version.start, end=version.end, application=version.application, environment=version.environment)
    elif kind == "assessment":
        record = models.Assessment.objects.filter(pk=rid, workspace=wid).first()
        if record is None:
            raise service.Missing("Assessment unavailable.")
        contained(cycle, record.start, record.end)
        snapshot = dict(id=record.pk, entity=record.entity, application=record.application,
            environment=record.environment, start=record.start, end=record.end,
            control=record.control, requirement_key=record.requirement_key)
    elif kind == "evidence":
        record = models.Evidence.objects.select_related("blob").defer("original").filter(pk=rid, case__workspace=wid).first()
        if record is None:
            raise service.Missing("Evidence unavailable.")
        if record.purged_at or record.status in ("purging", "purged") or (record.blob_id and record.blob.state in ("purging", "purged")):
            raise service.Conflict("Purging or purged evidence cannot be linked.")
        snapshot = dict(id=record.pk, assessment_id=record.case_id, filename=record.filename,
            version=record.seq, sha256=record.digest)
    elif kind == "report":
        record = reporting.report_for(request, planning.uid(rid), review_only=True)
        reporting.intact(record)
        # Legacy reports can be associated without rewriting their signed snapshot,
        # but their selected historical scope must still belong to this cycle.
        for entry in record.snapshot["assessment_runs"]:
            if entry["purpose"] == "selected":
                scope = entry["snapshot"]["case"]
                contained(cycle, scope["start"], scope["end"])
        for entry in record.snapshot["plans"]:
            contained(cycle, entry["scope"]["start"], entry["scope"]["end"])
        pack = models.AuditPack.objects.filter(report=record).first()
        if pack and (pack.purged_at or pack.content_status in ("purging", "purged")
                or pack.blob_id and pack.blob.state in ("purging", "purged")):
            raise service.Conflict("Purging or purged audit packs cannot be linked.")
        snapshot = dict(id=str(record.pk), title=record.title, snapshot_sha256=record.snapshot_sha256,
            captured_cycle_id=record.snapshot.get("audit_cycle", {}).get("id"))
    else:
        raise Invalid("Use plan, assessment, evidence or report kind.")
    return record, planning.freeze(snapshot)


def attach(request, cycle, kind, record, snapshot, base, reason):
    open_cycle(cycle)
    if active_links(cycle).filter(**{kind: record}).exists():
        raise service.Conflict("This record already has an active link to this audit cycle.")
    advance(cycle, base)
    link = models.AuditCycleLink.objects.create(cycle=cycle, **{kind: record}, snapshot=snapshot,
        reason=reason, linked_by=request.principal["actor"])
    event(request, cycle, "linked", reason, link_data(link))
    return link


@api("GET", "POST")
def links(request, cid):
    cycle = cycle_for(request, cid, request.method == "POST")
    if request.method == "GET":
        include = request.GET.get("include_revoked", "false")
        if include not in ("true", "false"):
            raise Invalid("include_revoked must be true or false.")
        rows = visible_links(request, cycle, include == "true")
        limit, offset = page(request)
        return dict(count=rows.count(), limit=limit, offset=offset,
            links=[link_data(l) for l in rows.order_by("created_at", "pk")[offset:offset+limit]])
    body = document(request)
    fields(body, ("base_revision", "kind", "record_id", "reason"))
    kind = body.get("kind")
    rid = string(body.get("record_id"), "record_id", 100)
    reason = string(body.get("reason"), "reason", 2000)
    record, snapshot = target(request, cycle, kind, rid)
    return link_data(attach(request, cycle, kind, record, snapshot, body.get("base_revision"), reason))


@api("POST")
def revoke(request, cid, lid):
    cycle = cycle_for(request, cid, True)
    open_cycle(cycle)
    body = document(request)
    fields(body, ("base_revision", "reason"))
    reason = string(body.get("reason"), "reason", 2000)
    link = active_links(cycle).filter(pk=lid).first()
    if link is None:
        raise service.Missing("Active audit-cycle link unavailable.")
    advance(cycle, body.get("base_revision"))
    link.revoked_at, link.revoked_by, link.revocation_reason = timezone.now(), request.principal["actor"], reason
    link.save(update_fields=["revoked_at", "revoked_by", "revocation_reason"])
    event(request, cycle, "link_revoked", reason, link_data(link))
    return link_data(link)


@api("GET")
def history(request, cid):
    cycle = cycle_for(request, cid, True)
    limit, offset = page(request)
    rows = cycle.events.order_by("revision")
    return dict(count=rows.count(), limit=limit, offset=offset, events=list(rows.values(
        "revision", "action", "actor", "reason", "data", "created_at")[offset:offset+limit]))


@api("GET")
def summary(request, cid):
    cycle = cycle_for(request, cid)
    counts = Counter(next(k for k in KINDS if getattr(l, k+"_id") is not None) for l in visible_links(request, cycle))
    return dict(cycle=data(cycle), counts={k: counts[k] for k in KINDS},
        limitation="Counts describe visible active links only. Links do not confirm evidence, approve controls or determine legal applicability.")


def audit_year_period(request):
    value = request.GET.get("audit_year")
    if value is None:
        return None
    if not value.isdecimal() or len(value) != 4 or not 1900 <= int(value) <= 2100:
        raise Invalid("audit_year must be a four-digit year between 1900 and 2100.")
    return value + "-01-01", value + "-12-31"


def year_ids(request, kind, period):
    """Calendar reporting-year overlap; never creates or changes cycle associations."""
    from django.db.models import OuterRef, Subquery, Q
    workspace = request.principal["workspace"]
    start, end = period
    cases = models.Assessment.objects.filter(workspace=workspace, start__lte=end, end__gte=start)
    if kind == "assessment":
        return cases.values_list("pk", flat=True)
    if kind == "evidence":
        return models.Evidence.objects.filter(case__workspace=workspace).filter(
            Q(catalogue_entry__period_start__lte=end, catalogue_entry__period_end__gte=start) |
            Q(catalogue_entry__isnull=True, case__in=cases)).values_list("pk", flat=True)
    if kind == "plan":
        latest = models.PlanRevision.objects.filter(plan_id=OuterRef("pk")).order_by("-revision")
        return models.CompliancePlan.objects.filter(organisation__workspace=workspace).annotate(
            year_start=Subquery(latest.values("start")[:1]), year_end=Subquery(latest.values("end")[:1])
        ).filter(year_start__lte=end, year_end__gte=start).values_list("pk", flat=True)
    if kind == "report":
        runs = set(models.Run.objects.filter(case__in=cases).values_list("pk", flat=True))
        result = []
        for report in models.ComplianceReport.objects.filter(workspace_id=workspace).only("pk", "snapshot"):
            scope = report.snapshot.get("audit_cycle", {})
            if ((scope.get("start") and scope.get("end") and scope["start"] <= end and scope["end"] >= start)
                or any(entry.get("id") in runs for entry in report.snapshot.get("assessment_runs", []))
                or any(start <= entry.get("scope", {}).get("end", "") and entry.get("scope", {}).get("start", "9999") <= end
                       for entry in report.snapshot.get("plans", []))):
                result.append(report.pk)
        return result
    raise Invalid("Unsupported audit-year record kind.")


def filter_ids(request, kind):
    """Optional native cycle and/or reporting-year filter, intersected when combined."""
    period = audit_year_period(request)
    cid = request.GET.get("audit_cycle_id")
    if cid is None and period is None:
        return None
    # Keep the same native-workspace boundary as explicit cycle filtering.
    member(request)
    selected = year_ids(request, kind, period) if period else None
    if cid is not None:
        cycle = cycle_for(request, planning.uid(cid))
        linked = active_links(cycle).filter(**{kind+"__isnull": False}).values_list(kind+"_id", flat=True)
        selected = set(selected).intersection(linked) if selected is not None else linked
    return selected


def report_context(request, cid, snapshot):
    cycle = cycle_for(request, planning.uid(cid), True)
    open_cycle(cycle)
    refs = []
    for entry in snapshot["assessment_runs"]:
        if entry["purpose"] != "selected":
            continue
        run = models.Run.objects.select_related("case").get(pk=entry["id"], case__workspace=str(cycle.workspace_id))
        contained(cycle, run.case.start, run.case.end)
        link = active_links(cycle).filter(assessment=run.case).first()
        if link is None:
            raise Invalid("Link each selected assessment to the audit cycle before creating its report.")
        refs.append(link_data(link))
    for entry in snapshot["plans"]:
        plan = entry["scope"]
        link = active_links(cycle).filter(plan_id=planning.uid(plan["id"])).first()
        if link is None or link.snapshot["revision"] != plan["revision"]:
            raise Invalid("Link the current revision of every selected plan to the audit cycle.")
        refs.append(link_data(link))
    for evidence in snapshot["evidence"]:
        link = active_links(cycle).filter(evidence_id=evidence["id"]).first()
        if link is None or link.snapshot["sha256"] != evidence["sha256"]:
            raise Invalid("Link each exact evidence version included in the report to the audit cycle.")
        refs.append(link_data(link))
    context = planning.freeze({**data(cycle), "links": sorted({r["id"]: r for r in refs}.values(), key=lambda r: r["id"]),
        "limitation": "Cycle context organises selected records; their independent reviews and legal applicability remain authoritative."})
    return cycle, context


def observation_year(request, rows, field="created_at"):
    """UTC year of collection request, applied before limiting history."""
    period = audit_year_period(request)
    if not period:
        return rows
    from datetime import datetime, timezone
    year = int(request.GET["audit_year"])
    return rows.filter(**{field+"__gte": datetime(year,1,1,tzinfo=timezone.utc),
                          field+"__lt": datetime(year+1,1,1,tzinfo=timezone.utc)})
