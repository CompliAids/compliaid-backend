# Operational monitoring and incident controls

This phase provides API-only dependency checks, worker observations, durable operator alerts, structured request/job logs and audited platform/workspace pauses. It uses the existing Django database and worker. Combined manual testing remains deferred.

## Health, readiness and status

| Endpoint | Access | Purpose |
|---|---|---|
| `GET /health/live` | Public | Returns `{"status":"alive"}` when Django can answer |
| `GET /health/ready` | Public | Minimal `ready` (HTTP 200) or `degraded` (HTTP 503) response |
| `GET /v1/operations/status` | Operator | Detailed dependency probes, queue statistics, worker coverage, recovery recency and request error counts |
| `GET /v1/operations/workers` | Operator | Latest 1,000 worker observations, scopes, freshness and lease state |

Operator routes require an active, email-verified Django **superuser**, authenticated through the existing session API. Workspace ownership alone grants no platform access. These routes do not require `X-Workspace-ID`. Writes require the session cookie and `X-CSRFToken`. Responses are private/no-store and include `X-Request-ID`.

Readiness probes the database, temporary private-storage write/read/fsync, free disk space, configured scanner and independent recovery journal. Public responses hide details and tenant identifiers. Database outages return degraded status without claiming an alert row was saved. Expected readiness 503 responses do not count toward application error spikes.

Scanner adapters must explicitly implement `health()` returning `True`. ClamAV performs a bounded scan of a generated probe, exercising the executable and definitions without scanning customer evidence or releasing quarantine. Missing binaries/definitions or an adapter without a health probe are reported unavailable.

Ready queued work requires coverage from a fresh global or matching workspace `--watch` worker. Intentionally paused work is excluded from this demand calculation. An empty queue does not imply a worker is running. Backup-age and processing-history warnings are alerts rather than additional readiness failures.

## Worker monitoring

```powershell
python manage.py process_jobs --watch
python manage.py process_jobs --once --limit 20
```

The commands now register a unique instance, record poll heartbeats/current jobs and mark orderly stops. Existing `--workspace WORKSPACE_UUID` scoping remains supported. Stopped one-shot workers are not reported as continuous consumers.

A busy worker's current **unexpired job lease** supports freshness during long preparation. This does not renew the lease or prove an external process is advancing. Expired leases and missing worker coverage are visible to operators. Monitoring observes failures; ordinary worker recovery, retry limits, permission checks and pinned inputs still govern execution.

## Audited pause and resume

The [security phase](SECURITY_API.md) requires recent session-bound authentication for control changes, in addition to platform-operator authority. Production privileged accounts also require completed MFA enrolment.

Use `GET` or `PUT /v1/operations/controls/{service}?scope=global`, or use `?scope=WORKSPACE_UUID` for one workspace.

| Service | Controlled operations |
|---|---|
| `uploads` | Synchronous/queued evidence intake, development upload form and extraction jobs |
| `assessments` | Assessment/evaluation APIs, deterministic remediation retests and assessment jobs |
| `jobs` | Background submission, claim, retry and publication, including scan/export/purge jobs |
| `email` | Remediation notification outbox delivery |

Global and workspace pauses combine: resuming one scope does not override the other. GET returns the scope's revision, paused flag, combined `effective_paused` and latest 100 history events. Defaults are revision 0 and unpaused.

PUT body:

```json
{
  "base_revision": 0,
  "paused": true,
  "reason": "Investigating a document-processing incident"
}
```

Resume with the latest revision, `paused: false` and a reason. Stale revisions return 409. Only a verified platform operator can change either scope.

Pausing atomically fences affected **running** jobs: leases are revoked, attempts cancelled, applicable scanner tokens invalidated and an `incident_pause` result recorded. Old workers cannot publish even if processing resumes before they return. External calls already in flight may finish; the switch does not kill processes or undo completed email/deletion.

Queued jobs remain queued without consuming attempts and can be claimed after resume. Fenced running jobs require explicit authorised retry under existing budgets and pinned-input checks. Purges retain their per-item journal; interrupted deletion never claims to restore bytes.

Email pauses preserve pending notification deliveries and attempts. Account verification/recovery and invitation email retain their existing account flows. These are targeted controls: authentication, reads, holds, cancellation and operator incident handling remain available subject to normal permissions and workspace lifecycle restrictions.

Each change records operator, reason, scope, revision, request ID, timestamp and fence effects. It is written to the independent recovery journal. Journal failure rolls back both control change and fencing. Restores reconcile later pause/resume decisions and stop copied worker heartbeats.

## Durable alerts

```powershell
python manage.py monitor_operations
```

One cycle probes dependencies and reconciles alerts, returning the observation, persistence outcome and active condition count. Deployments can schedule the command; no scheduler is configured automatically. Reading status does not mutate alert history.

Conditions include unavailable dependencies, uncovered ready queues, excessive queue age, expired leases, recent processing failures, stalled uploads, overdue backups/recovery checks, failed completed recovery checks and application 5xx spikes. Details contain codes, counts and scopes rather than documents or credentials.

| Endpoint | Purpose |
|---|---|
| `GET /v1/operations/alerts` | Latest 100 alerts and total count; optional `?status=open`, `acknowledged` or `resolved` |
| `GET /v1/operations/alerts/{id}` | Details and event history |
| `POST /v1/operations/alerts/{id}` | Acknowledge the current episode |

Acknowledgement body:

```json
{"episode": 1, "reason": "Operator investigating the scanner service"}
```

Acknowledgement records responsibility, not recovery. A successful monitoring cycle resolves a condition that is gone. Recurrence opens a new episode requiring fresh acknowledgement. Repeated observations do not duplicate open events. Stale acknowledgements return 409.

Alerts are stored for the protected API and command output. This phase does not send external Slack/SMS/email alerts. During database outages, health responses/logs remain signals and the monitor reports `persisted: false`.

## Structured logs and correlation

The `compliance.operations` JSON stream records request UTC time, validated/generated UUID request ID, method, resolved route pattern, status and elapsed milliseconds. Job transitions record job/workspace IDs, kind, safe error code and originating request ID when available. Job status includes that request ID.

This stream excludes bodies, query strings, raw URL paths, auth headers, cookies, exception text, document contents and contact details. Unknown routes use `unmatched`. Application 5xx observations retain only safe correlation fields; observation-write failure does not replace the original response. Deployment server/proxy log policies, shipping and retention are configured separately.

## Thresholds

Configure positive deployment values:

| Variable | Default |
|---|---|
| `MONITOR_WORKER_SECONDS` | 90 seconds |
| `MONITOR_QUEUE_SECONDS` | 300 seconds |
| `MONITOR_BACKUP_HOURS` | 24 hours |
| `MONITOR_RECOVERY_DAYS` | 7 days |
| `MONITOR_MIN_FREE_BYTES` | 104857600 (100 MiB) |
| `MONITOR_ERROR_THRESHOLD` | 5 application 5xx responses in five minutes |
| `MONITOR_SCANNER_TIMEOUT` | 5 seconds, clamd total readiness budget (maximum 60) |

Probe intervals should accommodate the selected adapter. Clamd readiness requires both PING/PONG and a harmless streamed scan within one deadline. Standalone clamscan readiness has its own `CLAMSCAN_HEALTH_TIMEOUT` (90 seconds), with a process-local 15-second readiness cache and one cold probe at a time. Upload verdicts are never cached. Use the daemon adapter for short readiness budgets; liveness remains separate. See [scanner configuration](SCANNER_CONFIGURATION.md). Recovery recency reports recorded successful operations; it does not replace fresh [backup/restore integrity checks](RECOVERY_API.md). Migration leaves existing workspaces active and all incident controls unpaused.

## Automated checks

```powershell
python manage.py test tests.test_monitoring tests.test_recovery
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Tests cover operator/CSRF boundaries, dependency failure, isolation, revisions, journal rollback, pauses, late publication, email preservation, heartbeat freshness, scoped coverage, alert episodes, log safety, request correlation and pause preservation through restore. Test scanners and mocked email are explicit fixtures. Combined manual testing remains deferred.
