# Background jobs and reliable document processing

The Django backend has a durable database queue for evidence extraction, explicit security scans, confirmed-fact assessments and approved audit-pack generation. Job state, pinned inputs, attempts and results survive worker/server restarts. It uses the existing SQLite database and IMMEDIATE transactions; no additional broker or Python dependency is required.

The [private-storage quarantine gate](PRIVATE_STORAGE_API.md) now applies before extraction/publication and downloads. Configure the scanner in both API and worker environments; no scanner means no release. Explicit scan jobs use `scan_evidence`, and scanner outages report `scanner_unavailable`. New evidence originals and generated ZIPs are stored privately rather than in database binary columns.

This release is API-only. Existing synchronous APIs remain available, and the combined manual testing round remains deferred.

The [retention API](RETENTION_API.md) adds `purge_content` jobs. Those jobs require owner/admin authority and use durable per-item deletion journals because filesystem unlink cannot be rolled back with a database transaction. Policy/hold blockers require explicit retry, and purged content cannot be resurrected by old worker attempts.

The [offboarding API](OFFBOARDING_API.md) adds owner-only `workspace_export` jobs with pinned lifecycle/data fingerprints, private ZIPs and explicit omission manifests. Closing/closed workspaces reject ordinary work; owner/admin security scans and purge recovery remain permitted. Closure cancels existing active jobs and fences leases. Cancelled purge jobs preserve their journals and manual recovery eligibility.

## Run the API and worker

The [delegated-access phase](ACCESS_GRANTS_API.md) pins partner jobs to their grant/revision and rechecks resource scope at execution/publication. Revocation fences active jobs; expiry prevents further authorised work. Idempotency and retries cannot adopt another grant's job authority. Support access remains read-only.

The [operations API](OPERATIONS_API.md) adds worker heartbeats, request correlation, operator alerts and platform/workspace pauses. Queued work is preserved; pausing running work revokes leases and requires explicit retry after resume. Claim, execution, publication and purge steps observe current controls.

From `D:\cyber`, with the virtual environment already active:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

In another terminal, start a foreground worker:

```powershell
python manage.py process_jobs --watch
```

Or process a bounded batch and exit:

```powershell
python manage.py process_jobs --once --limit 20
```

The default invocation also processes one batch and exits. Options:

| Option | Meaning |
|---|---|
| --limit | Maximum claimed attempts per batch, 1–100; default 20 |
| --workspace UUID | Process/recover only this workspace's jobs |
| --lease-seconds | Lease duration, 30–3,600 seconds; default 120 |
| --poll-seconds | Watch-mode polling interval, 1–30 seconds; default 2 |

The worker prints aggregate outcome counts and its generated worker ID. Watch mode tolerates transient database outages and resumes polling. A one-shot database outage returns a command error while retaining queued work and running leases. Stopping a worker does not delete uploaded originals; interrupted attempts can be recovered after lease expiry. No worker service or OS scheduler is installed or started automatically.

## Authentication and endpoints

Use Django sessions, a verified account, an active membership and `X-Workspace-ID`. Writes require the CSRF cookie and `X-CSRFToken`. These account-scoped endpoints do not use the earlier anonymous/shared development context or require API tokens.

| Method and path | Purpose |
|---|---|
| POST /v1/assessments/{id}/evidence/jobs?filename=file.pdf | Store original bytes and queue extraction |
| POST /v1/assessments/{id}/runs/jobs | Queue a run against an exact confirmed fact revision and evidence set |
| POST /v1/reports/{id}/export/jobs | Queue an approved report's audit pack |
| GET /v1/jobs | List workspace jobs |
| GET /v1/jobs/{id} | Inspect status, inputs, result and attempt history |
| POST /v1/jobs/{id}/cancel | Cancel unfinished work and invalidate its lease |
| POST /v1/jobs/{id}/retry | Explicitly retry an eligible failed/cancelled job |
| GET /v1/jobs/health | Reviewer reads queue counts, ready work, expired leases and oldest-ready age |

Contributors can queue evidence. Assessment/export jobs require owner/admin/reviewer permission. Current workspace members can inspect job metadata, which contains references rather than document excerpts or confirmed fact bodies. Viewers cannot enqueue, cancel or retry. An upload requester can control their own extraction jobs; reviewers can control workspace jobs. All resources remain workspace-scoped. Artifact download permissions still apply to result URLs.

## Queue a document

Send original PDF, TXT, CSV or JSON bytes as `application/octet-stream` to the evidence-jobs endpoint, using a plain filename. The upload limit remains 5 MiB. Intake stores the original file, content hash, filename and version, plus the job, in one transaction. It does not parse the document inside the HTTP request.

An active job returns HTTP **202** with its ID, `status_url`, kind, status, input references and attempt count. Replaying a terminal job returns HTTP **200** and its existing result/error state.

```json
{
  "id": "JOB_UUID",
  "kind": "extract_evidence",
  "status": "queued",
  "attempts": 0,
  "max_attempts": 3,
  "input": {
    "case_id": "ASSESSMENT_ID",
    "evidence_id": "EVIDENCE_VERSION_ID",
    "digest": "ORIGINAL_SHA256",
    "extractor_version": "intake/1"
  },
  "result": {},
  "error_code": null,
  "status_url": "/v1/jobs/JOB_UUID"
}
```

The complete response also includes requester/execution user IDs, scheduling/lease timestamps and attempt history. Lease tokens are internal and are not exposed by the API.

On successful extraction, `result` includes the evidence version, sequence number, row/page count, processing status, evidence URL and `requires_fact_review: true`. The worker never confirms facts or assesses compliance automatically. Normal document processing can finish with `needs_page_review`, which still requires human inspection of the original and supported facts.

Current evidence in `queued`, `processing`, `processing_failed`, `processing_cancelled` or `rejected` states cannot be confirmed, assessed or submitted as a completed fix. Candidate lookup identifies incomplete processing without offering partial rows. Successful extraction publishes all rows and the final status atomically.

An identical latest upload for the same case/filename reuses its evidence version and processing job. Changed bytes create a new version/job. If an older version finishes after a replacement was uploaded, it remains archived under its original ID; current candidates still use the latest version. Already-processed evidence is reused without re-extraction or changes to previously confirmed facts.

## Queue an assessment

Read the current confirmed facts and evidence IDs first. Submit:

```json
{
  "fact_revision": 1,
  "evidence_versions": ["EVIDENCE_VERSION_ID"]
}
```

Evidence IDs must match the exact current ordering returned by the evidence API. The queue pins the fact revision, evidence IDs, rule version and regulatory basis. It checks these at enqueue and execution. New uploads, changed confirmations or a different rule/source basis cause failure instead of silently evaluating different inputs. Queueing does not confirm proposed facts.

Success returns the saved `run_id` and assessment report URL. The existing run fingerprint also prevents duplicate saved results. Legal applicability remains pending exactly as in the synchronous assessment engine.

## Queue an audit pack

Send `{}` to `/v1/reports/{id}/export/jobs`. The report must already be approved and non-withdrawn. The job pins its report ID and snapshot hash.

The worker builds the archive outside its publication transaction, then rechecks current authority, report approval/hash and lease before saving it. Withdrawal during archive preparation prevents publication. If a synchronous request or another worker already created the report's one audit pack, the queued job reuses that artifact.

Success returns `export_id`, ZIP `sha256`, `size` and `download_url`. Completion grants no new download rights. Existing report-role checks, expiring grants and withdrawal rules still control downloads.

## State transitions, retries and cancellation

```text
queued → running → succeeded
            ├──→ retry_wait → running
            └──→ failed

queued/running/retry_wait → cancelled
eligible failed/cancelled → queued (explicit retry)
```

Each attempt has a unique lease token, attempt number, execution user, worker ID, timestamps and outcome. Jobs use three automatic attempts by default. Transient extraction/processing failures wait 10 seconds before attempt two and 20 seconds before attempt three. The worker only claims attempts whose `available_at` has arrived; one-shot execution does not sleep waiting for them.

Malformed/unreadable documents and invalid/stale inputs fail without automatic retries. PDF process startup failures and timeouts are transient; encrypted, malformed, oversized or unreadable PDFs are invalid documents. Existing PDF bounds remain 200 pages, 2,000,000 extracted characters and a 20-second extraction subprocess timeout.

After transient attempts are exhausted, an authorised explicit retry can add one attempt at a time, up to five total attempts. Attempt history is never reset. Invalid documents must be corrected and uploaded as new content; stale assessment/report inputs require a new valid request. Exhausted jobs remain visible for operator investigation rather than retrying forever. `retryable` describes failure classification; actual retry eligibility also depends on state, attempt budget and current permissions.

Cancellation and retry accept an empty JSON object. Cancellation invalidates a running lease and prevents later publication, but does not forcibly kill an extraction subprocess already running. Completed jobs cannot be cancelled. A successful result is not deleted to simulate cancellation.

Worker authorization is checked before preparation and again before publication. Account deactivation, email-verification changes, membership revocation or role demotion stop the work. Authorization failures require an explicit retry after correction. A reviewer may explicitly adopt an eligible retry: `requested_by_user_id` remains unchanged, `execution_user_id` becomes that reviewer, and each attempt preserves its own executor. The original evidence uploader remains unchanged.

## Duplicate prevention and interruption recovery

Optional `Idempotency-Key` headers (up to 100 characters) are scoped to the workspace across job endpoints. Reusing a key with the same request returns its original job, even if newer uploads now exist. Reusing it for different bytes, scope or operation returns HTTP 409. Several keys can safely refer to one deduplicated job; all keys remain reserved to their original request hashes.

Database constraints deduplicate jobs by workspace, operation and pinned-input fingerprint. Evidence versions have one processing job. Attempts have unique job/number and lease-token constraints. Existing assessment and audit-pack idempotency remains in force as a second protection.

Claims commit quickly. Heavy extraction/archive preparation runs outside the database write transaction. Result publication checks the current lease, executor permissions and pinned inputs inside an atomic transaction. If the lease expires during publication, the transaction rolls back. A stale worker cannot commit results after cancellation, expiry or reassignment to another attempt.

Every worker poll recovers expired leases before claiming ready jobs. Recovery records `lease_expired` in the interrupted attempt and makes another attempt eligible, or marks the job failed when its budget is exhausted. Recovery/claiming are scoped when `--workspace` is supplied. Workers do not heartbeat/extend leases in this release; choose a lease long enough for the bounded work. For `extract_evidence`, `scan_evidence` and `collector_intake`, the claim uses at least `DOCUMENT_SCAN_TIMEOUT + 60` seconds (180 seconds with defaults), or the requested lease if longer. The extra minute allows parsing/publication after scanning; expensive processing may require a longer operator-selected lease. A too-short lease causes safe retries/discarded results, not partial publication.

## Status, health and compatibility

Job listing supports `status`, `kind`, `limit=1..100` (default 50) and `offset=0..1000000`. Each status detail includes attempt history. Health counts show queued/running/retry-wait/succeeded/failed/cancelled work present in the selected workspace, plus expired running leases and the age of the oldest ready job. These are queue diagnostics, not a claim that a worker process or external monitoring service is alive.

Machine-readable error codes include `invalid_document`, `extractor_unavailable`, `processing_error`, `authorization_changed`, `stale_inputs`, `stale_rule`, `resource_unavailable`, `evidence_integrity`, `lease_expired` and `cancelled`. Job errors omit raw exception messages, document text and private connection paths. Document-level structural issues remain available on the evidence record. Enqueue, claim, completion, failure, recovery, cancellation and manual retry are recorded in workspace access events.

Existing synchronous upload, run, evaluate and export endpoints remain available for earlier clients. A synchronous request that encounters an identical queued upload returns that evidence's incomplete status; it cannot bypass confirmation gates. Reminder generation and opt-in email delivery retain their separate management commands from `NOTIFICATIONS_API.md`; this release does not silently enable their scheduling or send email from document jobs.

For periodic execution, a deployment scheduler may invoke `process_jobs --once`; for continuous execution, explicitly run/manage `--watch`. Automatic service installation, queue scheduling policies, process sandbox hardening, malware scanning and storage/retention controls remain later operations work.
