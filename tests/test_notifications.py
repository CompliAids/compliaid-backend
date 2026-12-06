from .security_support import login as security_login
"""Session/CSRF APIs, lifecycle hooks, deadline jobs and isolated email delivery."""
import io
import json
from datetime import date, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command, CommandError
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import models, notifications, remediation


@override_settings(LOCAL_DEV=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NotificationTests(TestCase):
    def setUp(self):
        self.today = date(2026, 12, 2)
        clock = patch("backend.notifications.timezone.localdate", return_value=self.today)
        clock.start()
        self.addCleanup(clock.stop)
        self.reviewer, self.rc = self.account("reviewer")
        self.owner, self.oc = self.account("contributor")
        self.viewer, self.vc = self.account("viewer")
        self.outsider, self.xc = self.account("outsider")
        self.workspace = models.Workspace.objects.create(name="Notification fixture", created_by=self.reviewer)
        self.other_workspace = models.Workspace.objects.create(name="Other workspace", created_by=self.outsider)
        for user, role in ((self.reviewer, "owner"), (self.owner, "contributor"), (self.viewer, "viewer")):
            models.Membership.objects.create(workspace=self.workspace, user=user, role=role)
        models.Membership.objects.create(workspace=self.other_workspace, user=self.outsider, role="owner")
        self.case = models.Assessment.objects.create(id=uuid4().hex, workspace=str(self.workspace.pk),
            entity="Fictional Bank", application="Test application", environment="test", start="2026-01-01",
            end="2026-12-31", control="C08")
        self.run = models.Run.objects.create(id=uuid4().hex, case=self.case, fingerprint=uuid4().hex,
            snapshot="{}", actor="fixture")
        self.principal = dict(workspace=str(self.workspace.pk), actor="user:"+str(self.reviewer.pk), role="reviewer")

    def account(self, name):
        user = get_user_model().objects.create(username=name+"@example.com", email=name+"@example.com")
        models.AccountProfile.objects.create(user=user, email_verified=True)
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        security_login(client,user)
        return user, client

    def call(self, path="", body=None, method="GET", client=None, status=200, workspace=None):
        client = client or self.oc
        headers = {"HTTP_X_WORKSPACE_ID": str(workspace or self.workspace.pk)}
        if method != "GET":
            headers["HTTP_X_CSRFTOKEN"] = client.get("/v1/auth/csrf").json()["csrfToken"]
        response = client.generic(method, "/v1/notifications"+path, data=json.dumps(body or {}),
            content_type="application/json", **headers)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def task(self, delta=3, status="open", owner=None):
        task = models.RemediationTask.objects.create(source_run=self.run, gap_key=uuid4().hex,
            gap_snapshot=dict(kind="removal", request="Fictional missing effective-access evidence", citations=[]),
            owner=owner or self.owner, due_date=self.today+timedelta(days=delta), status=status,
            created_by=self.principal["actor"])
        remediation.event(task, self.principal, "created", "Assigned fixture task", initial=True)
        return task

    def opt_in(self):
        return self.call("/preferences", {"email_enabled":True}, "PATCH")

    def test_personal_inbox_read_state_pagination_and_no_default_email(self):
        task = self.task()
        inbox = self.call()
        self.assertEqual((inbox["count"], inbox["unread_count"]), (1, 1))
        notice = inbox["notifications"][0]
        self.assertEqual(notice["kind"], "task_assigned")
        self.assertEqual(notice["data"]["task_url"], "/v1/tasks/"+str(task.pk))
        self.assertNotIn("request", notice["data"])
        self.assertIsNone(notice["email_delivery"])
        self.assertEqual(models.NotificationEmail.objects.count(), 0)
        self.assertEqual(self.call(client=self.rc)["count"], 0)
        read = self.call("/"+notice["id"], {"read":True}, "PATCH")
        self.assertIsNotNone(read["read_at"])
        self.assertEqual(self.call("/"+notice["id"], {"read":True}, "PATCH")["read_at"], read["read_at"])
        self.assertEqual(self.call("?unread=true")["count"], 0)
        self.assertEqual(self.call("?unread=false")["count"], 1)
        self.call("/"+notice["id"], {"read":False}, "PATCH")
        self.assertEqual(self.call()["unread_count"], 1)
        for query in ("?limit=0", "?limit=101", "?limit=no", "?offset=-1", "?unread=maybe"):
            self.call(query, status=400)
        self.call("/"+notice["id"], {"read":"true"}, "PATCH", status=400)
        self.assertEqual(self.call("?limit=1&offset=1")["notifications"], [])

    def test_workspace_recipient_permissions_csrf_and_revocation(self):
        task = self.task()
        notice = task.notifications.get()
        self.call("/"+str(notice.pk), client=self.rc, status=404)
        self.call("/"+str(notice.pk), client=self.xc, workspace=self.other_workspace.pk, status=404)
        self.assertEqual(self.call(client=self.xc, workspace=self.other_workspace.pk)["count"], 0)
        self.call("/reminders/run", {}, "POST", client=self.oc, status=403)
        self.call("/reminders/run", {}, "POST", client=self.vc, status=403)
        raw = self.oc.patch("/v1/notifications/"+str(notice.pk), data='{"read":true}',
            content_type="application/json", HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(raw.status_code, 403)
        models.Membership.objects.filter(workspace=self.workspace, user=self.owner).update(active=False)
        self.call(status=404)
        self.call("/preferences", {"email_enabled":True}, "PATCH", status=404)

    def test_personal_preferences_are_workspace_specific_and_viewer_can_mark_own_read(self):
        self.assertEqual(self.call("/preferences"), dict(email_enabled=False, deadline_reminders=True))
        self.assertFalse(models.NotificationPreference.objects.exists())
        self.opt_in()
        self.call("/preferences", {"deadline_reminders":False}, "PATCH")
        self.assertEqual(self.call("/preferences"), dict(email_enabled=True, deadline_reminders=False))
        self.assertEqual(self.call("/preferences", client=self.rc), dict(email_enabled=False, deadline_reminders=True))
        for body in ({}, {"email_enabled":"yes"}, {"user_id":self.reviewer.pk}, {"deadline_reminders":1}):
            self.call("/preferences", body, "PATCH", status=400)
        self.task()
        notice = models.Notification.objects.get(recipient=self.owner)
        models.Membership.objects.filter(workspace=self.workspace, user=self.owner).update(role="viewer")
        self.call("/"+str(notice.pk), {"read":True}, "PATCH")
        self.call("/preferences", {"email_enabled":False}, "PATCH")
        response = self.oc.post("/v1/tasks/"+str(notice.task_id)+"/comments", data="{}",
            content_type="application/json", HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code, 403)

    def test_deadline_stages_skip_closed_far_future_and_dedupe_repeated_sweeps(self):
        soon = self.task(delta=3)
        today = self.task(delta=0)
        overdue = self.task(delta=-1)
        self.task(delta=4)
        self.task(delta=-1, status="closed")
        first = notifications.generate_reminders()
        self.assertEqual(first["created"], 4)  # Overdue: owner plus workspace reviewer.
        self.assertEqual(set(models.Notification.objects.filter(kind__in=notifications.DEADLINES).values_list("kind", flat=True)),
                         {"due_soon", "due_today", "overdue"})
        self.assertEqual(notifications.generate_reminders()["created"], 0)
        with patch("backend.notifications.timezone.localdate", return_value=self.today+timedelta(days=1)):
            second = notifications.generate_reminders()
        self.assertEqual(second["created"], 5)  # Two overdue tasks x2; newly due-soon task x1.
        self.assertEqual(soon.notifications.filter(kind="due_soon").count(), 1)
        self.assertEqual(today.notifications.filter(kind="overdue").count(), 2)
        self.assertEqual(overdue.notifications.filter(kind="overdue", recipient=self.owner).count(), 2)

    def test_review_queue_reminders_go_to_reviewers_and_revoked_owner_does_not_hide_overdue(self):
        waiting = self.task(delta=0, status="awaiting_review")
        notifications.generate_reminders()
        self.assertEqual(list(waiting.notifications.filter(kind="due_today").values_list("recipient_id", flat=True)), [self.reviewer.pk])
        models.Membership.objects.filter(workspace=self.workspace, user=self.owner).update(active=False)
        overdue = self.task(delta=-1)
        self.assertEqual(overdue.notifications.count(), 0)
        notifications.generate_reminders()
        self.assertEqual(list(overdue.notifications.values_list("recipient_id", flat=True)), [self.reviewer.pk])
        models.AccountProfile.objects.filter(user=self.reviewer).update(email_verified=False)
        self.assertEqual(notifications.generate_reminders()["created"], 0)

    def test_dry_run_workspace_api_and_operator_command_are_idempotent(self):
        self.task()
        count = models.Notification.objects.count()
        preview = self.call("/reminders/run", {"dry_run":True}, "POST", self.rc)
        self.assertEqual((preview["eligible"], preview["created"]), (1, 0))
        self.assertEqual(models.Notification.objects.count(), count)
        for body in ({"date":"2030-01-01"}, {"dry_run":"yes"}):
            self.call("/reminders/run", body, "POST", self.rc, status=400)
        self.assertEqual(self.call("/reminders/run", {}, "POST", self.rc)["created"], 1)
        self.assertEqual(self.call("/reminders/run", {}, "POST", self.xc, workspace=self.other_workspace.pk)["created"], 0)
        output = io.StringIO()
        call_command("remind_deadlines", workspace=str(self.workspace.pk), stdout=output)
        self.assertEqual(json.loads(output.getvalue())["created"], 0)
        output = io.StringIO()
        call_command("remind_deadlines", "--dry-run", stdout=output)
        self.assertTrue(json.loads(output.getvalue())["dry_run"])

    def test_events_reassignment_deadline_changes_and_transaction_rollback(self):
        self.opt_in()
        task = self.task()
        self.assertEqual(models.NotificationEmail.objects.count(), 1)
        task_path = "/v1/tasks/"+str(task.pk)
        headers = dict(HTTP_X_WORKSPACE_ID=str(self.workspace.pk),
            HTTP_X_CSRFTOKEN=self.rc.get("/v1/auth/csrf").json()["csrfToken"])
        response = self.rc.patch(task_path, data=json.dumps(dict(base_revision=1,
            owner_user_id=self.reviewer.pk, due_date="2026-12-10")), content_type="application/json", **headers)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(list(models.Notification.objects.filter(recipient=self.owner).values_list("kind", flat=True)),
                         ["task_assigned", "task_unassigned"])
        self.assertEqual(models.Notification.objects.filter(recipient=self.reviewer).count(), 0)  # No self-notice.
        counts = notifications.dispatch_emails()
        self.assertEqual(counts, dict(sent=1, failed=0, cancelled=1))  # Old assignment cancelled; unassignment sent.
        tasks, notices, deliveries = (models.RemediationTask.objects.count(), models.Notification.objects.count(), models.NotificationEmail.objects.count())
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.task()
                raise RuntimeError("Rollback fixture")
        self.assertEqual((models.RemediationTask.objects.count(), models.Notification.objects.count(), models.NotificationEmail.objects.count()),
                         (tasks, notices, deliveries))

    def test_email_opt_in_dispatch_and_sent_rows_are_not_sent_twice(self):
        self.task()
        self.opt_in()
        task = self.task()
        self.assertEqual(models.NotificationEmail.objects.count(), 1)  # No retroactive email for old inbox entries.
        result = notifications.dispatch_emails()
        self.assertEqual(result, dict(sent=1, failed=0, cancelled=0))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.owner.email])
        self.assertIn(str(task.pk), mail.outbox[0].body)
        self.assertNotIn("Fictional missing effective-access evidence", mail.outbox[0].body)
        self.assertEqual(notifications.dispatch_emails()["sent"], 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_email_retries_are_bounded_delayed_and_do_not_store_sensitive_errors(self):
        self.opt_in()
        self.task()
        with patch("backend.notifications.send_mail", side_effect=OSError("secret SMTP credential")):
            self.assertEqual(notifications.dispatch_emails()["failed"], 1)
        delivery = models.NotificationEmail.objects.get()
        self.assertEqual((delivery.status, delivery.attempts, delivery.last_error), ("failed", 1, "OSError"))
        self.assertGreater(delivery.next_attempt_at, timezone.now())
        self.assertEqual(notifications.dispatch_emails(), dict(sent=0, failed=0, cancelled=0))
        models.NotificationEmail.objects.update(next_attempt_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(notifications.dispatch_emails()["sent"], 1)
        delivery.refresh_from_db()
        self.assertEqual((delivery.status, delivery.attempts, delivery.last_error), ("sent", 2, ""))
        self.task()
        models.NotificationEmail.objects.filter(status="pending").update(status="failed", attempts=5,
            next_attempt_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(notifications.dispatch_emails()["sent"], 0)

    def test_pending_emails_are_cancelled_after_opt_out_revocation_closure_or_new_date(self):
        self.opt_in()
        for change in ("opt_out", "revoke", "close", "deadline", "deactivate", "unverified"):
            task = self.task()
            if change == "opt_out":
                self.call("/preferences", {"email_enabled":False}, "PATCH")
            elif change == "revoke":
                models.Membership.objects.filter(workspace=self.workspace, user=self.owner).update(active=False)
            elif change == "close":
                task.status = "closed"
                task.save()
            elif change == "deadline":
                task.due_date += timedelta(days=1)
                task.save()
            elif change == "deactivate":
                self.owner.is_active = False
                self.owner.save()
            else:
                models.AccountProfile.objects.filter(user=self.owner).update(email_verified=False)
            self.assertEqual(notifications.dispatch_emails()["cancelled"], 1, change)
            models.NotificationPreference.objects.filter(user=self.owner).update(email_enabled=True)
            models.Membership.objects.filter(user=self.owner).update(active=True)
            self.owner.is_active = True
            self.owner.save()
            models.AccountProfile.objects.filter(user=self.owner).update(email_verified=True)

    def test_deadline_opt_out_and_stale_daily_email_suppression(self):
        self.opt_in()
        task = self.task(delta=0)
        notifications.generate_reminders()
        self.assertEqual(task.notifications.filter(kind="due_today").count(), 1)
        # Deliver lifecycle assignment now; leave today's reminder pending.
        models.NotificationEmail.objects.filter(notification__kind="task_assigned").update(status="sent")
        with patch("backend.notifications.timezone.localdate", return_value=self.today+timedelta(days=1)):
            self.assertEqual(notifications.dispatch_emails()["cancelled"], 1)
        self.call("/preferences", {"deadline_reminders":False}, "PATCH")
        self.task()
        notifications.generate_reminders()
        self.assertEqual(models.Notification.objects.filter(recipient=self.owner, kind="due_soon").count(), 0)
        self.assertEqual(models.Notification.objects.filter(recipient=self.owner, kind="task_assigned").count(), 2)

    def test_review_notice_is_cancelled_when_fix_returned_and_dispatch_command_validates_limit(self):
        self.call("/preferences", {"email_enabled":True}, "PATCH", self.rc)
        task = self.task(status="awaiting_review")
        remediation.event(task, {**self.principal, "actor":"user:"+str(self.owner.pk)}, "fix_submitted", "Fix fixture")
        notice = models.Notification.objects.get(kind="fix_submitted")
        self.assertEqual(notice.recipient_id, self.reviewer.pk)
        task.status = "open"
        remediation.event(task, self.principal, "fix_returned", "Needs evidence")
        output = io.StringIO()
        call_command("dispatch_notifications", stdout=output)
        self.assertEqual(json.loads(output.getvalue())["cancelled"], 1)
        for limit in (0, 1001):
            with self.assertRaises(CommandError):
                call_command("dispatch_notifications", limit=limit)

    def test_new_deadline_notifies_owner_without_resetting_task_history(self):
        task = self.task()
        headers = dict(HTTP_X_WORKSPACE_ID=str(self.workspace.pk),
            HTTP_X_CSRFTOKEN=self.rc.get("/v1/auth/csrf").json()["csrfToken"])
        response = self.rc.patch("/v1/tasks/"+str(task.pk), data=json.dumps(dict(base_revision=1, due_date="2026-12-12")),
            content_type="application/json", **headers)
        self.assertEqual(response.status_code, 200, response.content)
        notice = models.Notification.objects.get(kind="deadline_changed")
        self.assertEqual((notice.recipient_id, notice.data["due_date"]), (self.owner.pk, "2026-12-12"))
        self.assertEqual(task.events.count(), 2)
        self.assertEqual(notifications.generate_reminders()["created"], 0)

    def test_obsolete_closure_notice_cannot_send_after_reopen_and_second_close(self):
        self.opt_in()
        task = self.task()
        models.NotificationEmail.objects.all().update(status="sent")
        task.status = "closed"
        remediation.event(task, self.principal, "fix_accepted", "First closure")
        task.status = "open"
        remediation.event(task, self.principal, "reopened", "Reopened for correction")
        task.status = "closed"
        remediation.event(task, self.principal, "fix_accepted", "Second closure")
        self.assertEqual(notifications.dispatch_emails(), dict(sent=1, failed=0, cancelled=2))

    def test_mail_backend_returning_zero_is_failed_and_pending_review_reroutes_owner_reminder(self):
        self.opt_in()
        task = self.task(delta=0)
        with patch("backend.notifications.send_mail", return_value=0):
            self.assertEqual(notifications.dispatch_emails()["failed"], 1)
        notifications.generate_reminders()
        task.status = "awaiting_review"
        task.save()
        self.assertEqual(notifications.dispatch_emails()["cancelled"], 1)
        self.assertEqual(notifications.generate_reminders()["created"], 1)
        self.assertEqual(task.notifications.filter(kind="due_today", recipient=self.reviewer).count(), 1)

