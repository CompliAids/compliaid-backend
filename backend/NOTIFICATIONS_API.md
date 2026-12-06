# Notifications and remediation deadline reminders

The [operations API](OPERATIONS_API.md) can pause notification email globally or per workspace. Dispatch preserves pending deliveries and attempt counts during a pause. Account/invitation email retains its existing flows.

This feature provides personal JSON inboxes, remediation lifecycle notifications, deadline sweeps and an opt-in email outbox. It uses the existing Django sessions, verified accounts, active workspace memberships and CSRF checks. There are no new pages or external queue dependencies.

## Start and test

Run from `D:\cyber` with the virtual environment already active:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

```powershell
python manage.py test tests.test_notifications
python manage.py test
```

Clients retain their session cookies, send `X-Workspace-ID`, and fetch a CSRF value from `GET /v1/auth/csrf` before writes. API tokens are not required. Personal notification APIs require a signed-in account; the earlier anonymous development and legacy token contexts do not provide a personal inbox.

## Endpoints

| Method and path | Purpose |
|---|---|
| GET /v1/notifications | List the current user's notifications in the selected workspace. |
| GET /v1/notifications/{id} | Read one of those notifications. |
| PATCH /v1/notifications/{id} | Mark that notification read or unread. |
| GET /v1/notifications/preferences | Read the current user's workspace-specific preferences. |
| PATCH /v1/notifications/preferences | Change personal email and deadline-reminder preferences. |
| POST /v1/notifications/reminders/run | Reviewer runs a reminder sweep for the selected workspace, optionally as a dry run. |

No endpoint lists another user's notifications, even for a workspace owner or administrator. Inactive members lose API access. Viewers may read their own notifications, change their own notification preferences and mark their own inbox items read; business records remain read-only for them. All writes still require CSRF protection.

## Inbox

Optional query parameters:

```text
?unread=true&limit=50&offset=0
```

`unread` accepts `true` or `false`; omit it for both. `limit` is 1–100 (default 50), and `offset` is 0–1,000,000. Results are newest first, with UUID ordering as a timestamp tie-breaker. `count` is the filtered result count; `unread_count` is the total unread count in the user's selected-workspace inbox. Reading an item with GET does not mark it read.

An item contains:

```json
{
  "id": "NOTIFICATION_UUID",
  "kind": "due_today",
  "title": "A remediation task is due today",
  "data": {
    "task_id": "TASK_UUID",
    "task_url": "/v1/tasks/TASK_UUID",
    "assessment_id": "ASSESSMENT_ID",
    "due_date": "2026-12-02",
    "status": "open",
    "audience": "owner",
    "event_revision": null,
    "reminder_date": "2026-12-02"
  },
  "read_at": null,
  "created_at": "2026-12-02T08:00:00Z",
  "email_delivery": null
}
```

Notification data is a historical snapshot, not a claim about the task's current state. Follow `task_url` to read the current task. Notification and email content omit evidence excerpts, account-permission details and attachments. When an email delivery exists, its public status includes `status`, `attempts` and `sent_at`. Backend acceptance of an email does not establish that a person received or read it.

Mark read or unread:

```json
{"read": true}
```

Use `false` to mark unread. Repeating a read update preserves its original read timestamp.

## Preferences

Defaults for each user/workspace pair:

```json
{"email_enabled": false, "deadline_reminders": true}
```

PATCH accepts either or both fields as booleans. For example:

```json
{"email_enabled": true}
```

Email is opt-in and applies to future notifications; enabling it does not email an existing inbox backlog. Disabling email prevents unsent queued messages from being delivered. `deadline_reminders: false` suppresses new deadline inbox entries and queued deadline emails, while task lifecycle notifications continue. Preferences in one workspace do not change those in another.

## Lifecycle routing

Notifications are stored atomically with successful remediation events. Failed or rolled-back task changes leave no notification or email-outbox entry. Repeating idempotent task generation does not repeat its assignment notification. Users are not notified of actions they themselves performed.

| Event | Recipients |
|---|---|
| Task created | Assigned owner |
| Owner changed | New owner and previous owner, if still eligible workspace members |
| Deadline changed | Current owner |
| Fix submitted | Active owner/admin/reviewer members other than the assigned owner and submitter |
| Fix retested | Assigned owner |
| Fix returned | Assigned owner |
| Fix accepted and task closed | Assigned owner |
| Closed task reopened | Assigned owner |

Progress-only updates and comments do not create notifications in this release. Review notifications invite operational review; receiving one does not override the independent-approval rules in the remediation API. Recipients must have an active account, verified email and active membership. Owner notifications require a contributing role rather than viewer access.

## Deadline rules

The generator uses the server's **Africa/Lagos** date:

- **Due soon:** the deadline is 1–3 calendar days away. One notice per recipient/deadline/audience, created on the first sweep in that window.
- **Due today:** one notice per recipient/deadline/audience.
- **Overdue:** one notice per recipient/deadline/audience per local calendar day.
- **Open or in progress:** remind the assigned owner. Overdue tasks also notify the workspace's active reviewers.
- **Awaiting review:** remind active reviewers instead of asking the owner to resubmit a fix already delivered.
- **Closed:** no deadline reminders.

The owner and submitter are excluded from the reviewer audience. If an overdue task's owner is revoked or inactive, active reviewers can still receive the overdue notice. A new owner or deadline is evaluated using its new reminder key. Reopening or returning a task creates its lifecycle notice; it does not repeat an already-generated deadline-stage notice for the same recipient/deadline/audience.

Repeated and overlapping sweeps are deduplicated by a database uniqueness constraint. Reminder generation does not change a task's status, deadline, revision, assessment findings or legal-review state. Missed past reminder days are not backfilled. Existing tasks are eligible for the next sweep, but historical lifecycle events are not backfilled by migration.

Reviewer trigger using the server-controlled date:

```json
{}
```

Or preview without creating notification/outbox records:

```json
{"dry_run": true}
```

The response contains `date`, `eligible`, `created`, `existing` and `dry_run`. `eligible` counts recipient/task combinations after access and preference checks, including existing notices. Dry runs return `created: 0`; the number of new candidates is `eligible - existing`. The API records a reviewer audit event even for a dry run. Callers cannot supply an arbitrary date or another workspace through the request body.

## Scheduled jobs and email delivery

Generate reminders once or repeatedly:

```powershell
python manage.py remind_deadlines --dry-run
python manage.py remind_deadlines
```

Restrict an operator run to a workspace:

```powershell
python manage.py remind_deadlines --workspace YOUR_WORKSPACE_UUID
```

Deliver opted-in emails from the durable outbox:

```powershell
python manage.py dispatch_notifications --limit 100
```

The dispatch command also accepts `--workspace`. `--limit` is 1–1,000, default 100. It reports sent, failed and cancelled counts. Commands are operator functions and do not use browser sessions.

The default Django console email backend prints messages in the command's terminal. Tests use Django's in-memory backend. A hosted deployment must configure its Django email backend and credentials. `DJANGO_EMAIL_TIMEOUT` sets the backend timeout in seconds, default 15. Generating reminders or changing tasks never sends email directly.

Run the reminder command at least daily and the email dispatch command periodically through your deployment scheduler. The scheduler must invoke the project's configured Python interpreter from `D:\cyber` (or the deployed project directory). **No scheduler, service or recurring job is installed or running automatically by this feature.**

Before each delivery, the worker rechecks opt-in, active account/membership, role and task relevance. It cancels obsolete assignments, changed deadlines, closed-task reminders, superseded review notices and old daily reminders. Cancellation affects queued email; historical inbox entries remain available to authorised recipients.

Failures retain the inbox item and outbox row. Delivery retries have delays of 5, 10, 20 and 40 minutes before the fifth attempt; processing stops after five failed attempts. A backend return of zero accepted messages is treated as failure. Stored errors contain an exception class rather than raw SMTP credentials or evidence text. Sent and cancelled rows are not retried. On the current SQLite backend, IMMEDIATE transactions serialize dispatchers. Delivery is at-least-once: a process crash after SMTP acceptance but before the database commit can cause a repeated email.

Notifications currently cover remediation tasks. Compliance-plan deadline notifications, push/SMS delivery, configurable organisation-wide reminder policies and external scheduling infrastructure remain future work.
