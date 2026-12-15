"""Bounded upload sessions: each file uses the existing quarantine and durable queue."""
from collections import Counter
from datetime import datetime
from functools import wraps
import json
from pathlib import PurePath
import re

from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse, HttpResponse

from . import audit_cycles, delegation, jobs, models as m, planning, private_storage, service
from .db import queries
from .evidence import LIMIT, EXTENSIONS, Invalid, iso_day, string
from .views import api, document

MAX_ITEMS = 50
MAX_TOTAL_BYTES = 100 * 1024 * 1024


def writes(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        with private_storage.write_batch():
            return view(*args, **kwargs)
    return wrapped


def member(request, write=False, review=False):
    if delegation.current() is not None:
        raise PermissionError("Bulk intake requires native workspace membership.")
    return jobs.member(request, write=write, review=review)


def get_intake(request, sid, write=False, review=False):
    row = member(request, write, review)
    intake = m.EvidenceIntake.objects.filter(pk=sid, workspace=row.workspace).first()
    if intake is None:
        raise service.Missing("Evidence intake unavailable.")
    if write and row.role not in ("owner", "admin", "reviewer") and intake.created_by_id != request.user.pk:
        raise PermissionError("Only this intake's creator or a reviewer may change it.")
    return intake


def get_item(intake, iid):
    item = intake.items.select_related("assessment", "evidence__blob", "job").defer("evidence__original").filter(pk=iid).first()
    if item is None or item.assessment.workspace != str(intake.workspace_id):
        raise service.Missing("Intake item unavailable.")
    return item


def audit(request, intake, action, item=None, **data):
    m.EvidenceIntakeEvent.objects.create(intake=intake, item=item, action=action, actor=request.user, data=planning.freeze(data))
    m.AccessEvent.objects.create(workspace=str(intake.workspace_id), actor=request.principal["actor"],
        case_id=item.assessment_id if item else None, resource="evidence-intakes/"+str(intake.pk), operation=action)


def observation(code, status, **extra):
    return dict(code=code, status=status, **extra)


def safe_filename(value):
    name = string(value, "filename", 200)
    if name in (".", "..") or any(c in name for c in '/\\:') or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise Invalid("Use a plain filename without paths or control characters.")
    return name


def proposed_name(item):
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", PurePath(item.filename).stem).strip("_")[:90] or "evidence"
    control = re.sub(r"[^A-Za-z0-9_-]", "_", item.assessment.control)[:20]
    return f"{item.period_start}_{item.period_end}_{control}_{stem}{PurePath(item.filename).suffix.lower()}"


def current_state(item):
    if not item.evidence_id:
        return item.state
    v = item.evidence
    if v.purged_at or v.status in ("purging", "purged"):
        return "content_unavailable"
    if item.job and item.job.status in jobs.ACTIVE:
        return "processing"
    if (not private_storage.released(v) or v.digest != item.sha256 or v.status not in service.PROCESSED
            or item.job and item.job.status != "succeeded"):
        return "attention_required"
    return "ready_for_review"


def review_data(review):
    return dict(revision=review.revision, evidence_id=review.evidence_id, sha256=review.sha256,
        observation_hash=review.observation_hash, outcome=review.outcome, reason=review.reason,
        display_name=review.display_name, reviewer_user_id=review.reviewer_id, created_at=review.created_at)


def item_data(item):
    review = item.reviews.order_by("-revision").first()
    extracted = m.EvidenceExtraction.objects.filter(evidence_id=item.evidence_id,sha256=item.sha256).first() if item.evidence_id else None
    extraction = dict(version=extracted.metadata.get("version"), methods=sorted({v["method"] for v in extracted.metadata.get("locators",{}).values()}),
        warnings=extracted.metadata.get("warnings",[]), requires_human_review=True) if extracted else None
    return dict(id=str(item.pk), client_ref=item.client_ref, assessment_id=item.assessment_id, control_id=item.control_id,
        filename=item.filename, sha256=item.sha256, size=item.size, period_start=item.period_start, period_end=item.period_end,
        scope_snapshot=item.scope_snapshot, state=current_state(item), revision=item.revision,
        evidence_id=item.evidence_id, job_id=str(item.job_id) if item.job_id else None,
        evidence_status=item.evidence.status if item.evidence_id else None,
        storage_state=item.evidence.blob.state if item.evidence_id and item.evidence.blob_id else None,
        job_status=item.job.status if item.job else None, job_error_code=item.job.error_code if item.job else None,
        job_status_url="/v1/jobs/"+str(item.job_id) if item.job_id else None,
        upload_url=f"/v1/evidence-intakes/{item.intake_id}/items/{item.pk}/content",
        receipt=item.receipt, observations=item.observations, observation_hash=item.observation_hash,
        proposed_display_name=proposed_name(item), latest_review=review_data(review) if review else None,
        extraction=extraction, requires_fact_confirmation=True)


def serialise(intake):
    items = [item_data(item) for item in intake.items.select_related("assessment", "evidence__blob", "job").defer("evidence__original").order_by("created_at", "pk")]
    counts = Counter(i["state"] for i in items)
    return dict(id=str(intake.pk), title=intake.title, created_by_user_id=intake.created_by_id,
        created_at=intake.created_at, items=items, counts=dict(counts),
        accepted=sum(i["evidence_id"] is not None for i in items), total=len(items),
        upload_complete=not counts["waiting_upload"],
        limitation="Intake observations and naming reviews do not confirm facts, prove complete populations or approve compliance.")


def persist(item, observations, **changes):
    digest = service.digest(service.canonical(planning.freeze(observations)).encode())
    base = item.revision
    if not m.EvidenceIntakeItem.objects.filter(pk=item.pk, revision=base).update(
            observations=planning.freeze(observations), observation_hash=digest, revision=F("revision")+1, **changes):
        raise service.Conflict("Intake item changed. Refresh before continuing.")
    item.refresh_from_db()


@api("GET", "POST")
def collection(request):
    row = member(request, request.method == "POST")
    if request.method == "GET":
        limit, offset = audit_cycles.page(request)
        rows = m.EvidenceIntake.objects.filter(workspace=row.workspace).order_by("-created_at", "pk")
        return dict(count=rows.count(), limit=limit, offset=offset, intakes=[dict(id=str(r.pk), title=r.title,
            created_by_user_id=r.created_by_id, created_at=r.created_at, total=r.items.count()) for r in rows[offset:offset+limit]])
    body = document(request)
    if set(body) != {"title", "items"}:
        raise Invalid("Send title and items.")
    title = string(body["title"], "title", 200)
    key = string(request.headers.get("Idempotency-Key"), "Idempotency-Key", 100)
    signature = service.digest(service.canonical(body).encode())
    previous = m.EvidenceIntake.objects.filter(workspace=row.workspace, request_key=key).first()
    if previous:
        if previous.request_hash != signature or previous.created_by_id != request.user.pk:
            raise service.Conflict("Idempotency-Key belongs to another intake request or account.")
        return serialise(previous)
    raw = body["items"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ITEMS:
        raise Invalid("Supply 1 to 50 manifest items; upload their bytes separately.")
    prepared, refs, total = [], set(), 0
    for value in raw:
        if not isinstance(value, dict) or set(value) != {"client_ref", "assessment_id", "filename", "sha256", "size", "control_id", "period_start", "period_end"}:
            raise Invalid("Each item needs client_ref, assessment_id, filename, sha256, size, control_id, period_start and period_end.")
        ref = string(value["client_ref"], "client_ref", 60)
        if ref in refs:
            raise Invalid("client_ref must be unique within an intake.")
        refs.add(ref)
        cid = string(value["assessment_id"], "assessment_id", 100)
        case = service.get_case(queries, request.principal, cid)
        name = safe_filename(value["filename"])
        sha = value["sha256"]
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise Invalid("sha256 must be a lowercase SHA-256 hex digest.")
        size = value["size"]
        if type(size) is not int or not 1 <= size <= LIMIT:
            raise Invalid("Each size must be an integer from 1 byte to 5 MiB.")
        total += size
        start, end = iso_day(value["period_start"]), iso_day(value["period_end"])
        if end < start:
            raise Invalid("Invalid item period.")
        control = string(value["control_id"], "control_id", 20)
        observations = [observation("declared_integrity", "pending", sha256=sha, size=size),
            observation("content_review", "required")]
        rejected = False
        if PurePath(name).suffix.lower() not in EXTENSIONS:
            observations.append(observation("unsupported_format", "failed")); rejected = True
        else:
            observations.append(observation("accepted_extension", "passed"))
        if control != case["control"]:
            observations.append(observation("target_control_mismatch", "failed")); rejected = True
        observations.append(observation("declared_period", "matched" if (start, end) == (case["start"], case["end"]) else "needs_review",
            note="A declared reporting period is metadata; historical supporting evidence may legitimately predate the assessment."))
        prepared.append(dict(client_ref=ref, assessment_id=cid, filename=name, sha256=sha, size=size,
            control_id=control, period_start=start, period_end=end, scope_snapshot={k:case[k] for k in
                ("entity", "application", "environment", "start", "end", "control")},
            state="rejected" if rejected else "waiting_upload", observations=observations))
    if total > MAX_TOTAL_BYTES:
        raise Invalid("Declared batch data must not exceed 100 MiB.")
    try:
        with transaction.atomic():
            intake = m.EvidenceIntake.objects.create(workspace=row.workspace, title=title, request_key=key,
                request_hash=signature, created_by=request.user)
    except IntegrityError as exc:
        raise service.Conflict("An intake with this idempotency key already exists. Retry the exact request.") from exc
    for values in prepared:
        values["observation_hash"] = service.digest(service.canonical(values["observations"]).encode())
        m.EvidenceIntakeItem.objects.create(intake=intake, **values)
    audit(request, intake, "created", count=len(prepared))
    return serialise(intake)


@api("GET")
def detail(request, sid):
    return serialise(get_intake(request, sid))


@writes
@api("PUT")
def upload(request, sid, iid):
    intake = get_intake(request, sid, write=True)
    item = get_item(intake, iid)
    raw = request.body
    digest = service.digest(raw)
    if item.state == "rejected":
        raise service.Conflict("This manifest item was rejected; correct its declaration in a new intake.")
    if len(raw) != item.size or digest != item.sha256:
        persist(item, [o for o in item.observations if o["code"] != "upload_integrity_mismatch"]+
            [observation("upload_integrity_mismatch", "failed")])
        audit(request, intake, "upload_rejected", item, code="upload_integrity_mismatch")
        return JsonResponse(dict(error="Bytes do not match the declared size and SHA-256.", item=item_data(item)), status=400)
    if item.evidence_id:
        # A fixed receipt never recreates deleted evidence or silently retries a failed job.
        return item_data(item)
    case = service.get_case(queries, request.principal, item.assessment_id)
    if any(case[k] != v for k, v in item.scope_snapshot.items()):
        raise service.Conflict("Assessment scope changed; create a newly reviewed intake.")
    previous = m.Evidence.objects.filter(case_id=item.assessment_id, filename=item.filename).order_by("-seq").first()
    try:
        with transaction.atomic():
            response = jobs.submit_upload(request, case, item.filename, raw, use_request_key=False)
    except service.Conflict as exc:
        persist(item, [o for o in item.observations if o["code"] != "upload_blocked"]+
            [observation("upload_blocked", "needs_attention")])
        audit(request, intake, "upload_rejected", item, code="upload_blocked")
        return JsonResponse(dict(error=str(exc), item=item_data(item)), status=409)
    job_data = json.loads(response.content)
    job = m.BackgroundJob.objects.select_related("evidence").get(pk=job_data["id"], workspace=intake.workspace)
    receipt = dict(evidence_id=job.evidence_id, job_id=str(job.pk), sha256=digest,
        original_filename=item.filename, version=job.evidence.seq, duplicate=bool(previous and previous.pk == job.evidence_id))
    persist(item, item.observations+[observation("uploaded_integrity", "passed", sha256=digest, size=len(raw)),
        observation("duplicate_identity", "reused" if receipt["duplicate"] else "new_version"), observation("processing", "queued")],
        state="accepted", evidence=job.evidence, job=job, uploaded_by=request.user, receipt=receipt)
    audit(request, intake, "upload_accepted", item, **receipt)
    return JsonResponse(item_data(item), status=202 if job.status in jobs.ACTIVE else 200)


def observe(item):
    """Bounded, typed observations; prose and declared periods are never compliance facts."""
    base = [o for o in item.observations if o["code"] not in {"processing", "scan", "extraction", "typed_scope", "typed_period", "inspection_limit"}]
    if not item.evidence_id:
        return base
    v = item.evidence
    base += [observation("processing", item.job.status if item.job else "unknown", error_code=item.job.error_code if item.job else ""),
        observation("scan", v.blob.state if v.blob_id else "unavailable"), observation("extraction", v.status)]
    if v.status not in service.PROCESSED or not private_storage.released(v) or v.digest != item.sha256 or v.purged_at:
        return base
    mismatches, dates, inspected = [], [], 0
    for loc, body in m.Exhibit.objects.filter(version=v).order_by("locator").values_list("locator", "body")[:251]:
        if inspected == 250:
            base.append(observation("inspection_limit", "needs_review", maximum_rows=250)); break
        inspected += 1
        if not loc.startswith("record:") or len(body) > 100000:
            continue
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError):
            continue
        if not isinstance(raw, dict) or "kind" not in raw:
            continue
        for field in ("entity", "application", "environment"):
            value = raw.get(field)
            if not isinstance(value, str) or " ".join(value.split()).casefold() != " ".join(item.scope_snapshot[field].split()).casefold():
                mismatches.append(dict(locator=loc, field=field))
        stamp = raw.get("at")
        if isinstance(stamp, str):
            try:
                day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).date().isoformat()
                if not item.scope_snapshot["start"] <= day <= item.scope_snapshot["end"]:
                    dates.append(loc)
            except ValueError:
                dates.append(loc)
    base += [observation("typed_scope", "needs_review" if mismatches else "not_determined", mismatches=mismatches),
        observation("typed_period", "needs_review" if dates else "not_determined", locators=dates,
            note="Rule-specific chronology and legitimate pre-period exceptions still require fact confirmation.")]
    return base


@api("POST")
def refresh(request, sid, iid):
    intake = get_intake(request, sid, write=True)
    if document(request):
        raise Invalid("Send an empty object; observations come from stored processing records.")
    item = get_item(intake, iid)
    observations = observe(item)
    if observations != item.observations:
        persist(item, observations)
        audit(request, intake, "precheck_refreshed", item, observation_hash=item.observation_hash, observations=observations)
    return item_data(item)


@api("POST")
def review(request, sid, iid):
    intake = get_intake(request, sid, write=True, review=True)
    item = get_item(intake, iid)
    body = document(request)
    if set(body) != {"base_revision", "observation_hash", "evidence_id", "sha256", "outcome", "reason", "approve_display_name"}:
        raise Invalid("Send base_revision, observation_hash, evidence_id, sha256, outcome, reason and approve_display_name.")
    if type(body["base_revision"]) is not int or body["base_revision"] != item.revision:
        raise service.Conflict("Intake item revision changed.")
    if not item.evidence_id or body["evidence_id"] != item.evidence_id or body["sha256"] != item.sha256:
        raise service.Conflict("Review must bind the exact uploaded evidence version and digest.")
    if request.user.pk in (intake.created_by_id, item.uploaded_by_id) or item.evidence.actor == request.principal["actor"]:
        raise PermissionError("An independent reviewer must review the intake and naming.")
    observations = observe(item)
    if observations != item.observations or body["observation_hash"] != item.observation_hash:
        raise service.Conflict("Refresh and inspect the latest pre-check observations before reviewing.")
    outcome = body["outcome"]
    if outcome not in ("acknowledged", "needs_clarification") or type(body["approve_display_name"]) is not bool:
        raise Invalid("Use acknowledged or needs_clarification and a boolean approve_display_name.")
    if outcome == "acknowledged" and current_state(item) != "ready_for_review":
        raise service.Conflict("Resolve document processing and quarantine before acknowledging content.")
    if outcome == "acknowledged":
        private_storage.evidence_bytes(item.evidence, str(intake.workspace_id))
    reason = string(body["reason"], "reason", 2000)
    display = proposed_name(item) if body["approve_display_name"] and outcome == "acknowledged" else ""
    persist(item, observations)
    result = m.EvidenceIntakeReview.objects.create(item=item, revision=item.revision, evidence=item.evidence,
        sha256=item.sha256, observation_hash=item.observation_hash, outcome=outcome, reason=reason,
        display_name=display, reviewer=request.user)
    audit(request, intake, "content_reviewed", item, **review_data(result))
    return item_data(item)


@api("GET")
def history(request, sid):
    intake = get_intake(request, sid)
    limit, offset = audit_cycles.page(request)
    rows = intake.events.order_by("pk")
    return dict(count=rows.count(), limit=limit, offset=offset,
        events=list(rows.values("item_id", "action", "actor_id", "data", "created_at")[offset:offset+limit]))


@api("GET")
def download(request, sid, iid):
    intake = get_intake(request, sid)
    item = get_item(intake, iid)
    review = item.reviews.order_by("-revision").first()
    if (not review or not review.display_name or review.outcome != "acknowledged" or review.sha256 != item.sha256
            or review.evidence_id != item.evidence_id or item.evidence.digest != item.sha256):
        raise service.Conflict("An independent reviewer must approve the display name first.")
    raw = private_storage.evidence_bytes(item.evidence, str(intake.workspace_id))
    if service.digest(raw) != item.sha256:
        raise service.Conflict("Reviewed evidence integrity check failed.")
    response = HttpResponse(raw, content_type="application/octet-stream")
    response["Content-Disposition"] = 'attachment; filename="'+review.display_name+'"'
    response["X-Content-SHA256"] = item.sha256
    audit(request, intake, "named_download", item)
    return response
