# Retention, legal holds and controlled content deletion

This API adds versioned workspace retention settings, preservation holds, immutable deletion previews and permission-checked `purge_content` jobs. Nothing expires or is purged automatically: the default policy is disabled, and every purge requires an owner/admin to review a concrete preview and explicitly queue it.

## Deletion boundary

An evidence purge removes its private original, clears any legacy database binary copy and deletes its extracted exhibit rows. Cached audit ZIPs containing that evidence are automatically included in the same deletion scope. An export-only purge removes that ZIP and its legacy binary copy while retaining evidence originals.

**Confirmed facts, assessment snapshots, saved report JSON, regulatory sources, remediation history, hashes and identifying metadata remain as audit records.** Their references become tombstones with visible content-unavailable state. This endpoint does not erase those retained records or copies embedded in them. It is a file-content/extracted-text retention operation, not a complete personal-data erasure workflow. Database free pages, filesystem snapshots, external copies, orphan files and backups require separate lifecycle handling; no secure-media sanitisation is claimed.

Previews disclose deleted versus retained categories, relevant fact revisions, assessments, runs, reports, tasks, dependent ZIPs and jobs to cancel. A caller must acknowledge this scope before a purge can run.

## Start and automated tests

From `D:\cyber`, with the virtual environment already active:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

```powershell
python manage.py process_jobs --watch
```

```powershell
python manage.py test tests.test_retention
python manage.py test
```

This release has no new pages or automatic scheduler. Combined manual testing remains deferred. Tests delete only files in isolated temporary private roots and use fictional records.

## Authentication and endpoints

All retention endpoints require a verified, active workspace **owner or admin**, selected with `X-Workspace-ID`. Writes use the existing session cookie and CSRF protection. Reviewer/contributor/viewer membership alone cannot change policies, manage holds, create previews or control purge jobs. API tokens are not required.

| Method and path | Purpose |
|---|---|
| GET /v1/retention/policy | Read current policy and revision history |
| PUT /v1/retention/policy | Save a complete replacement using base_revision |
| GET or POST /v1/retention/holds | List or create preservation holds |
| POST /v1/retention/holds/{hold}/release | Record an explicit, reasoned hold release |
| POST /v1/retention/previews | Save a preview for explicitly selected evidence/exports |
| GET /v1/retention/previews/{preview} | Read its immutable snapshot and hash |
| POST /v1/retention/previews/{preview}/purge/jobs | Authorise and queue that exact preview |
| GET /v1/retention/previews/{preview}/purge | Read the execution journal and receipt |

Existing job-status, cancellation and retry APIs apply. Purge control remains owner/admin-only even though ordinary reviewers can control other job types. Worker authority is rechecked before marking content and before each deletion. Role changes, account deactivation or membership revocation prevent further work.

## Retention policy

Without configuration, revision 0 is disabled and both periods are null. No Nigerian regulatory duration is assumed or derived automatically. The workspace supplies its decision and rationale.

Illustrative fictional configuration:

```json
{
  "base_revision": 0,
  "enabled": true,
  "evidence_days": 30,
  "export_days": 30,
  "rationale": "Fictional customer retention decision for development"
}
```

Days must be integers from 1–36,500 or null. Null means the policy does not permit purging that category. An enabled policy needs at least one configured period. Revisions are immutable; stale base revisions return HTTP 409. Disabling a policy stops deletion, including remaining items of an already-started purge.

Eligibility uses calendar dates in Africa/Lagos: evidence's original upload date or an export's generation date plus its configured days. Private-storage migration does not reset evidence age. Original naive SQLite NOW timestamps are interpreted as UTC. Unparseable dates block deletion. Age is a minimum retention requirement, not a timer that automatically deletes content.

## Preservation holds

```json
{
  "scope": "assessment",
  "target_id": "ASSESSMENT_ID",
  "reason": "Preserve material for an authorised review",
  "reference": "INTERNAL-REFERENCE"
}
```

Supported scopes:

- `workspace`: all applicable workspace content; omit target_id or provide the selected workspace UUID.
- `assessment`: evidence, related report copies, and linked remediation submission material across assessment periods.
- `evidence`: the specific version and cached ZIP copies referencing it.
- `report`: files referenced by that report, its ZIP, and other ZIP copies containing the same referenced evidence.

Targets must belong to the selected workspace. Reasons are required; reference is optional. Holds do not expire automatically. Each release is a separate immutable record:

```json
{"reason": "Authorised release of the preservation requirement"}
```

A release never starts a purge by itself. A hold created after content was already deleted cannot restore it; retained metadata and other still-present applicable material can still be protected. Security quarantine holds (`held`) also block purging and remain distinct from legal holds.

## Create a deletion preview

```json
{
  "evidence_ids": ["EVIDENCE_VERSION_ID"],
  "export_ids": [],
  "reason": "Reviewed content-retention request"
}
```

Select 1–100 unique existing IDs. Export IDs are **audit-pack IDs**, not report IDs. Dependent cached exports are included automatically; the closure is capped at 500 content items. The backend derives paths and dependencies itself; callers cannot submit filesystem paths, arbitrary deletion filters or a clean eligibility verdict.

The response contains `id`, `snapshot`, `snapshot_sha256`, reason, creator and expiry. A snapshot includes policy revision, selected resources, expanded targets, minimum eligible dates, blockers, hold IDs, retained-reference metadata, jobs to cancel and explicit deletion/retention effects. Source fact values are not copied into the preview. Legacy database-only payload sizes can be unknown (`null`).

Blockers include disabled/unconfigured policy, minimum age not reached, unverifiable age, active holds, already-purged content and another purge in progress. If **any** expanded target is blocked, the whole preview is ineligible. For example, eligible evidence cannot be purged while a cached ZIP containing it is still required by export retention. Select a different scope or resolve the policy/hold requirement, then create another preview.

Previews expire after 24 hours and are bound to the exact dependency/policy snapshot. New references, changed task revisions, newly queued jobs, policy changes or holds can make a preview stale sooner. Date changes can also require a refresh because the preview records its eligibility date context.

## Authorise a purge job

```json
{
  "preview_sha256": "EXACT_HASH_FROM_PREVIEW",
  "acknowledge_scope": true
}
```

POST this to the preview's `/purge/jobs` endpoint. It returns the normal job response: HTTP 202 for active work, 200 for a terminal replay. `Idempotency-Key` is supported, and one preview has one execution/job. Retries of the same request do not create another deletion operation.

The preview must be intact, eligible, unexpired and still match current dependencies before first execution. A changed initial preview fails with no deletion and requires a new preview. Policies are rechecked again in the worker; merely enqueueing as an owner is insufficient if that user's rights later change.

## Journal, retries and partial completion

Filesystem deletion cannot be rolled back with a database transaction. The worker therefore:

1. Validates its live lease, owner/admin authority, preview hash, current policy, holds and full scope.
2. Commits durable deletion intent: creates per-item journal rows, marks content `purging`, invalidates scanner tokens and cancels conflicting queued/running extraction, scan, assessment and export jobs.
3. Before each item, rechecks current policy, hold propagation, authority and lease. It validates the opaque workspace-bound file path and expected bytes, then unlinks only that single file. Legacy binary copies and extracted rows are cleared, and the item is marked complete.
4. Records the completed execution and job result. Result URLs lead to the receipt rather than deleted data.

A newer hold or disabled/longer retention policy stops remaining deletions. Completed items remain deleted. Untouched bytes remain stored but logically unavailable under `purging`; an authorised explicit retry can resume only after current conditions permit it. Cancelling a queued/running purge stops further steps but does not restore deleted bytes or automatically undo committed intent. Its journal remains visible, and eligible explicit retry resumes pending items.

The preview's expiry is enforced before the first durable mark. Once an execution has started, resumption uses its fixed item journal and rechecks **current** policy/holds for each remaining item instead of expanding the scope or deleting additional resources. Current changes can block continuation. Ordinary job retry budgets still apply; exhausted jobs remain for operator investigation.

If a process dies after unlink but before its database update commits, the already-committed `purging` marker prevents access to a missing file. A later attempt recognises the absent file, clears remaining database copies/rows, and completes the same item. Completed items are skipped. Stale leases cannot start another deletion step. After an irreversible unlink, the item journal is allowed to commit even if its lease expires during final metadata writes; a new attempt can reconcile overall job completion.

The receipt contains execution/job/preview IDs, start/completion times and per-item type, ID, SHA-256, status and `file_was_present`. That flag describes what the successful journal step found; false can mean a legacy database-only payload or recovery after the file was already absent. It is not a claim of secure media sanitisation.

## Tombstones and ongoing access

Evidence and export rows, identifiers, original hashes, manifests and audit events remain. Evidence/ZIP file downloads return HTTP **410 Gone** after completion, and HTTP 409 while purging. Evidence metadata remains readable with empty extracted rows and `content_available: false`. Storage metadata reports `purged` and the purge timestamp.

Saved run/report APIs include `current_evidence_states` outside their immutable snapshots so clients can distinguish historical findings from current content availability. Snapshot hashes are not rewritten. New assessment/fact confirmation, scanning, migration and old in-flight workers cannot restore a purged version. Uploading identical bytes afterward creates a new evidence version and retention age; it does not restore the old ID. Purged audit packs cannot be regenerated under their old artifact identity; a new report/release is a separate workflow.

## Operational boundary

The [offboarding API](OFFBOARDING_API.md) now provides workspace exports and controlled closure. `export_ids` accepts either an audit-pack UUID or a workspace-export UUID. Workspace exports participate in dependency closure, legal holds and `export_days`: deleting evidence includes referencing workspace ZIPs; deleting an audit pack includes ZIPs containing it. Active workspace-export jobs are cancelled by purge intent. Owners can run reviewed retention cleanup after closure; closure itself never starts deletion.

No existing development documents are purged by migration, and no policy is enabled automatically. Existing private files and source editions are preserved. Deployment backup retention, orphan-file cleanup and full privacy erasure remain separate work. Backup copies and retained facts/report JSON are deliberately disclosed as outside this content-purge operation; restore workflows must reconcile purge decisions to avoid reintroducing deleted content.

The [recovery implementation](RECOVERY_API.md) now journals purge intent/deletion independently before destructive work and reconciles those decisions into isolated restored copies. A journal failure blocks further deletion. Backup payload expiry/erasure remains separate; historical backup bytes are not removed by a content purge.
