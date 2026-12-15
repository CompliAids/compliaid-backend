# Bulk evidence intake

API-only milestone, 14 December 2026; migration `0032_bulk_evidence_intake`.

Create one manifest for a batch, then upload each file independently. A rejected file or interrupted upload does not roll back accepted siblings. The session is resumable through its durable per-file receipts. There is no new ZIP extraction path or single oversized multipart request. Each accepted upload uses the same private storage, quarantine, scanner, extract-evidence job, permission rechecks and retry controls as single-file uploads.

## Access and limits

Use existing verified account sessions, `X-Workspace-ID` and CSRF protection. Native workspace members can read intake metadata and history. Contributors can create sessions and upload/refresh their own session; owners, administrators and reviewers can manage sessions across their workspace. Viewers cannot write. Intake/naming review requires an independent native owner, administrator or reviewer; the session creator, uploader and original evidence author cannot approve their own intake. Existing delegated grants do not expose batch discovery, history, uploads or named downloads. Authorised report recipients can receive selected intake provenance already frozen into their report.

Workspace shutdown still fences writes. A closed workspace is hidden from non-owners under the existing closure policy. Upload/create/refresh requests use the existing upload rate category; named downloads use the existing download category.

- At most 50 items per manifest.
- At most 5 MiB per file, and at most 100 MiB declared data per batch.
- PDF, TXT, CSV, JSON, DOCX, XLSX, PNG and JPEG. See [format/OCR limits and review requirements](DOCUMENT_FORMATS_API.md), including values-only workbooks and English OCR.
- A plain filename, exact lowercase SHA-256 digest and integer size are required for each item.
- Batch creation requires `Idempotency-Key` (up to 100 characters). The key is workspace-scoped and bound to its creating account and exact request body.
- Unsupported extensions and target-control mismatches create rejected item receipts. Invalid manifest structure, unsafe names, invalid dates, duplicate client references, invalid sizes or foreign/unavailable targets reject the manifest before anything is created. Unknown target IDs return 404 without revealing another tenant's data.

## Endpoints

| Method | Path | Behaviour |
| --- | --- | --- |
| GET/POST | `/v1/evidence-intakes` | Paginated session list / create manifest |
| GET | `/v1/evidence-intakes/{session_id}` | Live per-file states, receipts, stored observations and latest reviews |
| GET | `/v1/evidence-intakes/{session_id}/history` | Paginated immutable intake events |
| PUT | `/v1/evidence-intakes/{session_id}/items/{item_id}/content` | Upload exact original bytes; queue existing processing |
| POST | `/v1/evidence-intakes/{session_id}/items/{item_id}/refresh` | Persist current processing observations; send `{}` |
| POST | `/v1/evidence-intakes/{session_id}/items/{item_id}/review` | Independently review exact version and observations |
| GET | `/v1/evidence-intakes/{session_id}/items/{item_id}/original` | Permission-checked original with reviewed download name |

Lists use `limit` 1–100 and `offset` 0–1,000,000. Session detail includes its bounded item list; no binary data or private object keys are returned. It also provides `accepted`, `total`, `upload_complete` and counts by current state. `upload_complete` means no item is waiting for upload; it does not mean processing or compliance review is complete.

Create with a session idempotency header:

```json
{
  "title": "Q2 access review evidence",
  "items": [
    {
      "client_ref": "roster",
      "assessment_id": "existing-assessment-id",
      "filename": "roster.csv",
      "sha256": "<64 lowercase hex characters calculated from the original bytes>",
      "size": 1234,
      "control_id": "C08",
      "period_start": "2026-04-01",
      "period_end": "2026-06-30"
    }
  ]
}
```

Each returned item includes its `upload_url`. PUT the file bytes to that URL with the existing session/workspace/CSRF headers. A queued upload returns 202; an already completed/replayed receipt returns 200. No per-file idempotency header is needed: the item ID and declared digest/size fix that request's identity. Repeating batch creation with the same account, key and exact body returns the same session with its current receipts. Changed bodies or different accounts using the same key return 409.

Accepted receipts bind the evidence ID, version, SHA-256, original filename and job ID. Bytes must match both declared size and hash before storage. Integrity failures return 400 and leave a durable observation, allowing correct bytes to be retried. Storage/processing conflicts return 409 and retain a blocked-upload observation. Foreign objects and permission failures remain access denials. Rejected manifest declarations require a new corrected manifest.

Deduplication uses the existing assessment + filename + latest digest scope, not global or cross-tenant deduplication. Different bytes under the same filename create a new version. A collector member reused by intake retains its original processing job, parent-bundle fences and execution authority. Replaying a fixed accepted receipt never recreates purged content or restarts a failed job. Use existing `/v1/jobs/{job_id}/retry` permission checks to authorise retries, and run the existing worker to process queued files.

## Processing and pre-check observations

Live item states are `waiting_upload`, `rejected`, `processing`, `ready_for_review`, `attention_required` or `content_unavailable`. A scanner outage remains quarantined/retryable, a processing failure is visible per file, and another file can still finish. Job URLs, statuses and error codes come from the existing queue. No intake state implies that facts or controls are approved.

Preflight observations retain extension, declared integrity, target-control and declared-period checks. The declared reporting period is intake metadata and does not rewrite an assessment or classify evidence automatically. A different/historical period is flagged for review, since older policies and supporting records can legitimately support a later assessment.

POST `refresh` after processing to persist a versioned observation snapshot and history event. GET detail always reads live job/evidence states but does not mutate the stored pre-check snapshot. Refresh records scanner/extraction states and bounded typed-record scope/date observations, inspecting at most 250 extracted rows and flagging a sampling limit. It retains source locators without copying raw document content into the intake audit log. Prose is not guessed into facts. Missing/mismatched typed scope or dates require review; no absence of detected issues proves complete coverage. Rule-specific chronology exceptions, citations, confirmations, population reconciliation and separate requirement decisions still run through the existing assessment workflow.

## Independent review and display naming

Refresh and inspect the original document, then send:

```json
{
  "base_revision": 3,
  "observation_hash": "<current observation hash>",
  "evidence_id": "<exact uploaded version id>",
  "sha256": "<exact original digest>",
  "outcome": "acknowledged",
  "reason": "Reviewed the original, its scope and pre-check limitations",
  "approve_display_name": true
}
```

Use `acknowledged` or `needs_clarification`. The current integer revision, observation hash, evidence ID and digest must match. Changed processing/scan state requires a fresh pre-check snapshot. Acknowledgement requires completed processing, released storage and verified original bytes. Reviews remain immutable and retain their actor/reason/version. This review is an intake/content acknowledgement, not fact confirmation, independent assessment review, human Met or legal applicability approval.

The API proposes an ASCII download name from declared dates, control and a sanitised original stem, for example `2026-04-01_2026-06-30_C08_roster.csv`. Only independent acknowledgement with `approve_display_name: true` enables the named-download endpoint. Existing original filename history, stored bytes, object keys, citation IDs and signed archive paths are unchanged. A newer `needs_clarification` review disables that named download. Quarantine, collector parent holds, integrity errors and deletion still block access even after naming approval.

## Reports, retention and recovery

Reports include intake provenance only for exact evidence versions already selected by the report, with a 200-reference limit. Other files in the same session are not added. Intake creators, uploaders and reviewers join the report's existing independent-approval exclusions. The provenance describes intake/naming only and does not promote it to a compliance decision or verify source authenticity.

Workspace exports include intake sessions, items, events and reviews. Retention previews disclose and fingerprint intake references/revisions; refresh or review can invalidate an older preview. Intake membership is not a legal hold and does not reset retention age. Existing policy, hold, purge approval, worker and deletion journals remain authoritative. Coordinated backups include intake metadata; restoring an older receipt never restores payloads deleted after that backup.

The existing collector protocol remains separate for governed machine bundles and keeps its own preview, customer approval, manifest hashes and provider/authenticity limitations. This milestone chooses no collector/storage provider and does not add AI work. The Evidence vault now provides batch frontend wiring; see [frontend implementation and verification](../frontend/IMPLEMENTATION.md). Full-suite and combined manual testing remain deferred.

Bulk upload does not automatically change audit-cycle selections. Authorised reviewers can link the exact resulting evidence versions through the existing cycle APIs.

## Verification

On 14 December 2026, 232 targeted tests passed in 185.321 seconds across bulk intake, jobs, collector bundles/recovery, private storage, record coverage, reporting, retention, offboarding, recovery, audit cycles and security. A final focused run of the 23 new intake, collector-provenance and deletion-safe recovery regressions passed in 10.676 seconds after optimising metadata queries to avoid loading original bytes. Logs: `var/bulk-intake-targeted.log` and `var/bulk-intake-final.log`. Django system checks passed; the migration check detected no missing migrations. These results do not constitute combined manual or production acceptance testing.
