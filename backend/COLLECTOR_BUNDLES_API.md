# Shared evidence bundles and collector intake

Implemented 6 December 2026. API-only, provider-neutral foundation. Provider selection, provider-specific field allowlists/permission policies, executable collectors and combined manual testing remain deferred. No provider connection is made and no customer credentials are requested by these APIs.

## Format: evidence-bundle/1

A ZIP contains one root `manifest.json` and 1–10 files named exactly `files/<file_id>.pdf`, `.txt`, `.csv` or `.json`. IDs are lower-case slugs (40 characters maximum). Each file has its own immutable evidence ID after validation. Archives are at most 5 MiB, the sum of uncompressed evidence is at most 5 MiB, and the UTF-8 manifest is at most 64 KiB. Directories, unlisted members, duplicate names, links, encrypted entries, nested archives and paths outside the fixed pattern are rejected. ZIP members are read with bounds; archive paths are never extracted to disk or executed.

Example manifest (replace all scope fields, IDs, timestamps, hash and size):

```json
{
  "schema_version": "evidence-bundle/1",
  "bundle_id": "f58a1f12-3845-49c1-944c-354c86261181",
  "workspace_id": "d182d046-6ffa-46ae-86f7-b6090d313abc",
  "collector": {
    "name": "fictional", "version": "0.1.0", "provider": "unselected",
    "mode": "read_only", "permissions": ["read:accounts"]
  },
  "scope": {
    "entity": "Fictional Bank", "application": "Identity Desk",
    "environment": "test", "start": "2026-04-01", "end": "2026-06-30"
  },
  "capture": {
    "started_at": "2026-06-20T08:00:00Z", "completed_at": "2026-06-20T09:00:00Z"
  },
  "files": [{
    "file_id": "accounts", "path": "files/accounts.json",
    "sha256": "REPLACE_WITH_64_HEX_SHA256", "size": 123,
    "media_type": "application/json", "evidence_kind": "account_roster",
    "captured_at": "2026-06-20T08:30:00Z"
  }],
  "warnings": []
}
```

All shown keys are required; unknown keys are rejected at every structured level. UUIDs must be canonical lower-case UUID strings. Scope must exactly match the destination assessment, including its workspace and period. Capture timestamps require offsets, ordered bounds and file capture times inside those bounds; completion cannot be more than five minutes in the future. Collection outside the assessment period is recorded as declared capture metadata, not proof of coverage during that period. A warning is a short lower-case code, for example `partial_collection`; warnings do not establish completeness. Evidence kinds: `account_roster`, `access_review`, `configuration`, `audit_log`, `policy`, `other`. Extensions and MIME types must agree. SHA-256 covers exact file bytes. Duplicate JSON keys and non-finite constants are invalid.

`backend.collector_format.build(manifest, {file_id: bytes})` provides deterministic local ZIP packaging. It performs no collection or upload. Compute each file's SHA-256 and length before packaging, then hash the complete ZIP. `parse(archive_bytes, assessment_dict)` validates the full contract; the authenticated API supplies its own assessment scope.

Hashes verify consistency and integrity. Collector identity/version, permission identifiers, timestamps, warnings and read-only mode are customer declarations; they are **not verified source authenticity or proof of read-only execution**. A future provider implementation must separately define its supported fields and actual minimum permissions. File contents can contain arbitrary sensitive data: generic schema validation cannot detect every embedded secret. Inspect/redact customer-side; credentials must stay there.

## API sequence

All routes below are relative to `/v1/assessments/{assessment_id}/collector-bundles`. Use existing session authentication, CSRF headers for writes and `X-Workspace-ID`.

| Method | Route | Purpose |
|---|---|---|
| GET | `/schema` | Version, fields, limits and supported media/kinds |
| POST | `/preview` | Stateless manifest/scope validation and receipt |
| POST | base route | Upload approved raw ZIP, return 202 and intake job |
| GET | base route | Paginated bundle list (`limit` 1–100, `offset`) |
| GET | `/{bundle_record_id}` | Intake and individual evidence/job status |

Preview JSON has exactly `manifest`, `archive_sha256` and `archive_size`. This is a metadata preflight; it does not scan or inspect ZIP bytes and saves no evidence. Response includes `manifest_sha256`, `archive_sha256`, `scope_sha256`, `preview_sha256`, bundle/assessment/workspace IDs, count and unverified-claim indicators.

Upload the raw ZIP with these headers, taken from the preview:

```text
Content-Type: application/zip
X-Customer-Upload-Approved: true
X-Collector-Bundle-ID: <manifest bundle_id>
X-Bundle-SHA256: <archive_sha256>
X-Manifest-SHA256: <manifest_sha256>
X-Preview-SHA256: <preview_sha256>
Idempotency-Key: <optional unique request key>
```

The authenticated native uploader's ID and approval time are recorded. This is their explicit upload acknowledgement, not independent approval or proof they read a preview. The stateless receipt is an unkeyed consistency hash binding protocol, bundle, scope, archive size/hash and destination; it is not a signed authorization credential. The archive's actual manifest is checked after quarantine scanning. A caller cannot bypass the native membership/CSRF gate by constructing a receipt.

The same workspace/bundle UUID and same content returns the original record/job (200); changing its immutable content or destination conflicts (409). Deleted bundle content returns 410; retrying an upload cannot restore it. Use a new collection UUID for a new capture. Reuse requirement evidence links when the same existing evidence supports another requirement. Existing job APIs provide status, retry/cancel and authorization checks; scanner outages retry with backoff. A changed authorization or stale scope blocks publication.

## Processing and review

1. Upload validates acknowledgement, archive hash and receipt, stores the ZIP in existing private quarantine and enqueues `collector_intake`.
2. Worker rechecks current authorization/workspace/incident controls, scans the archive and validates exact member paths, JSON schema, declared scope, sizes and hashes.
3. Publication creates native quarantined Evidence records, `CollectorMember` provenance and ordinary `extract_evidence` child jobs atomically. It stores the original manifest as the parent evidence's `manifest` exhibit. A fenced/rolled-back publication removes uncommitted private files.
4. Each child is scanned and extracted by the existing document pipeline. Review facts with existing evidence/fact APIs; approve them before assessment as usual. `evidence_kind` is provenance metadata, not a confirmed fact or rule mapping.

Parent job `succeeded` means bundle validation/materialisation completed. Bundle status remains `processing` while children run, then `ready_for_review`. It can also show `quarantined`, parent job status, `attention_required`, `source_superseded`, `purging`, `purged` or `content_unavailable`. Member details include evidence IDs, storage/extraction status, SHA-256 and child job IDs. Assessments and requirement decisions remain separate; intake never confirms facts, approves a requirement or sets Met.

Each child can use the existing `POST /v1/compliance/requirements/{id}/evidence-links` API with `base_revision`, `evidence_id` and `reason`. No file is copied when linked. Source workspace, case permission, quarantine, current-version and review checks remain in force. A shared format does not convert every provider payload into recognised facts: unsupported structures still need review or a future field adapter.

## Permissions and preservation

Native contributors/reviewers/admins/owners can preview/upload subject to existing security gates. Viewers cannot upload. Delegated partner/support writes are not enabled; delegated reads require `collectors.read`, `assessments.read`, `evidence.read` and source-case scope. Existing evidence download permissions apply separately.

Originals use existing permission-checked download endpoints. The parent ZIP is blocked until intake succeeded, it has validated members, and every member is clean. Children require their own clean state and a clean successfully validated parent. Holds/infections prevent dependent ZIP exposure. Incident upload pauses cover both HTTP intake and parent/child workers; workspace shutdown stops processing. Provenance metadata is included in workspace export records.

Retention treats archive and children as one content family because the ZIP contains copies. Selecting any member expands the deletion preview to the archive and all siblings. Legal holds propagate across family references, including shared requirement case scope; purge must satisfy each item's age and hold restrictions. Existing journalled purge and restore tombstones retain deletion protection. Purging deletes original bytes and extracted manifest/content while keeping audit identifiers/hashes; exports containing copies are dependencies too. No automatic retention deletion is added by intake.

## Verification

```powershell
python manage.py test tests.test_collector_bundles --noinput
python manage.py check
```

Backend tests use isolated temporary storage and an explicitly test-only scanner. They do not establish deployment antivirus effectiveness, source authenticity, actual provider permissions or provider-specific collection correctness. Combined manual testing is deferred.
