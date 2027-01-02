"""Personal inboxes, idempotent reminder generation and an opt-in email outbox."""
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import models, service
from .evidence import Invalid
from .views import api, document

REVIEW_ROLES = ("owner", "admin", "reviewer")
WORK_ROLES = REVIEW_ROLES + ("contributor",)
DEADLINES = {"due_soon", "due_today", "overdue"}
TITLES = {
    "task_assigned": "A remediation task has been assigned to you",
    "task_unassigned": "A remediation task has been reassigned",
    "deadline_changed": "A remediation deadline has changed",
    "fix_submitted": "A remediation fix is ready for review",
    "retested": "A remediation fix has been retested",
    "fix_returned": "A remediation fix needs more work",
    "fix_accepted": "A remediation task has been closed",
    "reopened": "A remediation task has been reopened",
    "due_soon": "A remediation deadline is approaching",
    "due_today": "A remediation task is due today",
    "overdue": "A remediation task is overdue",
}


def members(workspace):
    return models.Membership.objects.select_related("user").filter(workspace_id=workspace,
        workspace__state="active", active=True, user__is_active=True, user__accountprofile__email_verified=True)


def reviewers(task):
    rows = members(task.source_run.case.workspace).filter(role__in=REVIEW_ROLES).exclude(user_id=task.owner_id)
    latest = task.submissions.order_by("-created_at", "-pk").first()
    if latest and latest.submitted_by.startswith("user:"):
        rows = rows.exclude(user_id=latest.submitted_by[5:])
    return rows


def preference(workspace, uid):
    return models.NotificationPreference.objects.filter(workspace_id=workspace, user_id=uid).first()


def eligible(row, task, audience):
    if audience == "reviewer":
        return row.role in REVIEW_ROLES and row.user_id != task.owner_id
    if audience == "unassigned":
        return row.role in WORK_ROLES and row.user_id != task.owner_id
    return row.role in WORK_ROLES and row.user_id == task.owner_id


def create(task, row, kind, key, audience, event=None, day=None):
    """Called inside the same transaction as a task event or reminder sweep."""
    pref = preference(row.workspace_id, row.user_id)
    if kind in DEADLINES and pref and not pref.deadline_reminders:
        return False
    payload = dict(task_id=str(task.pk), task_url="/v1/tasks/"+str(task.pk),
        assessment_id=task.source_run.case_id, due_date=task.due_date.isoformat(),
        status=task.status, audience=audience, event_revision=event.revision if event else None,
        reminder_date=day.isoformat() if day else None)
    notification, created = models.Notification.objects.get_or_create(workspace_id=row.workspace_id,
        recipient_id=row.user_id, dedupe_key=service.digest(key.encode()),
        defaults=dict(task=task, event=event, kind=kind, title=TITLES[kind], data=payload))
    if created and pref and pref.email_enabled:
        models.NotificationEmail.objects.create(notification=notification)
    return created


def on_task_event(task, event, before=None):
    """Create inbox records atomically; never send mail from a request transaction."""
    workspace = task.source_run.case.workspace
    try:
        UUID(workspace)
    except ValueError:
        return  # Legacy shared/token workspaces have no account membership directory.
    action = event.action
    recipients = []
    owner_rows = members(workspace).filter(user_id=task.owner_id, role__in=WORK_ROLES)
    if action == "created":
        recipients += [(r, "task_assigned", "owner") for r in owner_rows]
    elif action == "updated" and before:
        if before["owner_id"] != task.owner_id:
            recipients += [(r, "task_assigned", "owner") for r in owner_rows]
            recipients += [(r, "task_unassigned", "unassigned") for r in
                members(workspace).filter(user_id=before["owner_id"], role__in=WORK_ROLES)]
        if before["due_date"] != task.due_date:
            recipients += [(r, "deadline_changed", "owner") for r in owner_rows]
    elif action == "fix_submitted":
        recipients += [(r, action, "reviewer") for r in reviewers(task)]
    elif action in ("retested", "fix_returned", "fix_accepted", "reopened"):
        recipients += [(r, action, "owner") for r in owner_rows]
    for row, kind, audience in recipients:
        if event.actor != "user:"+str(row.user_id):
            create(task, row, kind, f"event:{event.pk}:{kind}", audience, event=event)


@transaction.atomic
def generate_reminders(workspace=None, dry_run=False):
    today = timezone.localdate()
    tasks = models.RemediationTask.objects.select_related("source_run__case").exclude(status="closed").filter(
        due_date__lte=today+timedelta(days=3))
    if workspace:
        tasks = tasks.filter(source_run__case__workspace=str(workspace))
    counts = dict(eligible=0, created=0, existing=0, dry_run=dry_run, date=today.isoformat())
    for task in tasks.order_by("pk"):
        wid = task.source_run.case.workspace
        try:
            UUID(wid)
        except ValueError:
            continue
        kind = "overdue" if task.due_date < today else "due_today" if task.due_date == today else "due_soon"
        targets = {}
        if task.status == "awaiting_review" or kind == "overdue":
            targets.update({r.user_id: (r, "reviewer") for r in reviewers(task)})
        if task.status != "awaiting_review":
            targets.update({r.user_id: (r, "owner") for r in members(wid).filter(user_id=task.owner_id, role__in=WORK_ROLES)})
        for row, audience in targets.values():
            pref = preference(wid, row.user_id)
            if pref and not pref.deadline_reminders:
                continue
            # Advance notice and due-today are once per deadline/recipient. Overdue repeats daily.
            key = f"reminder:{task.pk}:{task.due_date}:{kind}:{today if kind == 'overdue' else ''}:{audience}"
            exists = models.Notification.objects.filter(workspace_id=wid, recipient_id=row.user_id,
                dedupe_key=service.digest(key.encode())).exists()
            counts["eligible"] += 1
            if exists:
                counts["existing"] += 1
            elif not dry_run:
                counts["created"] += int(create(task, row, kind, key, audience, day=today))
    from .operational_records import generate_reminders as operational_reminders
    counts['operations']=operational_reminders(workspace,dry_run)
    from .auditor import generate_reminders as auditor_reminders
    audit_counts=auditor_reminders(workspace,dry_run)
    if audit_counts['eligible']: counts['auditor_tasks']=audit_counts
    return counts


def personal(request):
    if not request.user.is_authenticated:
        raise PermissionError("Sign in with an account to use personal notifications.")
    return request.principal["workspace"], request.user.pk


def inbox(request):
    wid, uid = personal(request)
    return models.Notification.objects.filter(workspace_id=wid, recipient_id=uid)


def serialise(notification):
    email = models.NotificationEmail.objects.filter(notification=notification).first()
    return dict(id=str(notification.pk), kind=notification.kind, title=notification.title, data=notification.data,
        read_at=notification.read_at, created_at=notification.created_at,
        email_delivery=dict(status=email.status, attempts=email.attempts, sent_at=email.sent_at) if email else None)


@api("GET")
def collection(request):
    rows = inbox(request)
    unread_count = rows.filter(read_at=None).count()
    unread = request.GET.get("unread")
    if unread is not None:
        if unread not in ("true", "false"):
            raise Invalid("unread must be true or false.")
        rows = rows.filter(read_at__isnull=unread == "true")
    try:
        limit, offset = int(request.GET.get("limit", 50)), int(request.GET.get("offset", 0))
    except ValueError as exc:
        raise Invalid("limit and offset must be integers.") from exc
    if not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
        raise Invalid("Use limit 1..100 and offset 0..1000000.")
    return dict(unread_count=unread_count, count=rows.count(), limit=limit, offset=offset,
        notifications=[serialise(n) for n in rows.order_by("-created_at", "-pk")[offset:offset+limit]])


@api("GET", "PATCH")
def detail(request, nid):
    notification = inbox(request).filter(pk=nid).first()
    if not notification:
        raise service.Missing("Notification unavailable")
    if request.method == "PATCH":
        body = document(request)
        if set(body) != {"read"} or type(body["read"]) is not bool:
            raise Invalid("Send only read as a boolean.")
        notification.read_at = (notification.read_at or timezone.now()) if body["read"] else None
        notification.save(update_fields=["read_at"])
    return serialise(notification)


@api("GET", "PATCH")
def preferences(request):
    wid, uid = personal(request)
    row = preference(wid, uid)
    if request.method == "PATCH":
        body = document(request)
        if not body or set(body) - {"email_enabled", "deadline_reminders"} or any(type(v) is not bool for v in body.values()):
            raise Invalid("Send boolean email_enabled and/or deadline_reminders.")
        row, _ = models.NotificationPreference.objects.get_or_create(workspace_id=wid, user_id=uid)
        for key, value in body.items():
            setattr(row, key, value)
        row.save()
        models.AccessEvent.objects.create(workspace=wid, actor=request.principal["actor"],
            resource="notification_preferences", operation="updated")
    return dict(email_enabled=row.email_enabled if row else False,
                deadline_reminders=row.deadline_reminders if row else True)


@api("POST")
def run_reminders(request):
    personal(request)
    service.require_reviewer(request.principal)
    body = document(request)
    if set(body) - {"dry_run"} or type(body.get("dry_run", False)) is not bool:
        raise Invalid("Only an optional boolean dry_run is accepted; the date is server-controlled.")
    result = generate_reminders(request.principal["workspace"], dry_run=body.get("dry_run", False))
    models.AccessEvent.objects.create(workspace=request.principal["workspace"], actor=request.principal["actor"],
        resource="notification_reminders", operation="dry_run" if body.get("dry_run") else "generated")
    return result


def deliverable(notification):
    """Recheck access, opt-in and relevance immediately before external delivery."""
    if notification.provider_run_id:
        return False  # Provider collection alerts are in-app only; never enqueue external email here.
    if notification.auditor_engagement_id:
        from .auditor import notification_deliverable
        return notification_deliverable(notification)
    if notification.operational_record_id:
        from .operational_records import deliverable as operational_deliverable
        return operational_deliverable(notification)
    task = notification.task
    row = members(notification.workspace_id).filter(user_id=notification.recipient_id).first()
    pref = preference(notification.workspace_id, notification.recipient_id)
    if not row or not pref or not pref.email_enabled or not eligible(row, task, notification.data["audience"]):
        return False
    if task.source_run.case.workspace != str(notification.workspace_id):
        return False
    if notification.event_id:
        for later in task.events.filter(revision__gt=notification.data["event_revision"]):
            if notification.kind == "fix_accepted" and later.action == "reopened":
                return False
            if notification.kind in ("fix_returned", "reopened") and later.action in ("fix_submitted", "reopened"):
                return False
            if later.action == "updated":
                changed_owner = later.data.get("owner_user_id")
                if notification.kind == "task_assigned" and changed_owner is not None and changed_owner != notification.recipient_id:
                    return False
                if notification.kind == "task_unassigned" and changed_owner == notification.recipient_id:
                    return False
                if notification.kind in ("task_assigned", "deadline_changed") and later.data.get("due_date", notification.data["due_date"]) != notification.data["due_date"]:
                    return False
    if notification.kind in DEADLINES:
        if not pref.deadline_reminders or task.status == "closed" or task.due_date.isoformat() != notification.data["due_date"]:
            return False
        today = timezone.localdate()
        if notification.data["reminder_date"] != today.isoformat():
            return False  # Don't deliver a stale queued daily reminder on a later day.
        if task.status == "awaiting_review" and notification.data["audience"] != "reviewer":
            return False
        if task.status != "awaiting_review" and notification.data["audience"] == "reviewer" and notification.kind != "overdue":
            return False
    elif notification.kind in ("fix_submitted", "retested"):
        if task.status != "awaiting_review" or not task.events.filter(revision=notification.data["event_revision"]).exists():
            return False
        # A newer submission/return makes an older review notice obsolete.
        if task.events.filter(revision__gt=notification.data["event_revision"],
                action__in=("fix_submitted", "fix_returned", "fix_accepted", "reopened")).exists():
            return False
    elif notification.kind == "fix_accepted":
        if task.status != "closed":
            return False
    elif notification.kind in ("task_assigned", "deadline_changed", "fix_returned", "reopened"):
        if task.status == "closed" or task.due_date.isoformat() != notification.data["due_date"]:
            return False
        if notification.kind in ("fix_returned", "reopened") and task.status == "awaiting_review":
            return False
    return True


def dispatch_emails(limit=100, workspace=None):
    """Bounded operator job. SMTP acceptance is at-least-once if a process crashes after send."""
    now = timezone.now()
    pending = models.NotificationEmail.objects.filter(status__in=("pending", "failed"), attempts__lt=5,
        next_attempt_at__lte=now)
    if workspace:
        pending = pending.filter(notification__workspace_id=workspace)
    ids = list(pending.order_by("next_attempt_at", "pk").values_list("pk", flat=True)[:limit])
    counts = dict(sent=0, failed=0, cancelled=0)
    for pk in ids:
        # SQLite IMMEDIATE transactions serialize workers. Network delivery isn't rolled back by the database.
        with transaction.atomic():
            delivery = models.NotificationEmail.objects.select_related(
                "notification__task__source_run__case", "notification__recipient").get(pk=pk)
            if delivery.status not in ("pending", "failed") or delivery.next_attempt_at > timezone.now() or delivery.attempts >= 5:
                continue
            notification = delivery.notification
            from .incident_controls import paused
            if paused("email",notification.workspace_id):
                continue  # Preserve pending delivery and attempt count for an explicit resume.
            if not deliverable(notification):
                delivery.status = "cancelled"
                counts["cancelled"] += 1
            else:
                delivery.attempts += 1
                try:
                    target_url=notification.data['record_url'] if notification.operational_record_id else notification.data['task_url']
                    sent = send_mail(notification.title,
                        f"{notification.title}.\nReference: {notification.operational_record_id or notification.task_id}\nDeadline: {notification.data['due_date']}\n"
                        f"Sign in to the workspace and request {target_url} to review current details.",
                        settings.DEFAULT_FROM_EMAIL, [notification.recipient.email], fail_silently=False)
                    if sent != 1:
                        raise RuntimeError("Email backend did not accept the message")
                except Exception as exc:
                    delivery.status = "failed"
                    delivery.last_error = type(exc).__name__  # Don't persist SMTP credentials or evidence text.
                    delivery.next_attempt_at = timezone.now()+timedelta(minutes=min(60, 5*2**(delivery.attempts-1)))
                    counts["failed"] += 1
                else:
                    delivery.status = "sent"
                    delivery.sent_at = timezone.now()
                    delivery.last_error = ""
                    counts["sent"] += 1
            delivery.save()
    return counts
