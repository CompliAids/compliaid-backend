# Workspace offboarding and controlled closure

This phase adds an API-only lifecycle: `active → closing → closed`. A closing workspace can return to active with an explicit cancellation. A closed workspace has no reopen endpoint. Closure preserves customer records and legal holds; retention cleanup is a separate preview-and-purge operation. It does not delete user accounts or affect their other workspaces.

## Authority and routes

All routes below require a signed-in, email-verified **owner of the workspace in the URL**. Admins cannot export an entire workspace or complete closure. Writes require the session cookie and `X-CSRFToken` as in [AUTH_API.md](AUTH_API.md). The URL selects the workspace for these account routes; existing business/job/retention endpoints continue to require `X-Workspace-ID`.

Use prefix `/v1/workspaces/{workspace_uuid}/offboarding`:

| Method | Suffix | Purpose |
|---|---|---|
| GET | empty | State, `base_revision`, timestamps, transition history, active holds/jobs and retention policy |
| POST | `/start` | Freeze normal operations and record shutdown effects |
| POST | `/cancel` | Return a closing workspace to active |
| GET / POST | `/exports` | List the latest 100 exports / enqueue an owner-only workspace export |
| GET | `/exports/{export_uuid}` | Export manifest, inventory, hashes, status and job ID |
| GET | `/exports/{export_uuid}/download` | Permission-checked private ZIP download |
| POST | `/complete` | Acknowledge an exact current export and close the workspace |

`start` and `cancel` require:

```json
{"base_revision": 1, "reason": "Customer requested contract closure"}
```

Each transition increments the revision. Refresh the status before submitting another transition. Wrong state or stale revision returns 409; unavailable resources return 404; insufficient role returns 403.

## Operational shutdown

Starting closure atomically cancels queued, running and retry-wait jobs, fences their worker leases, cancels pending/failed email deliveries, revokes pending invitations, report download grants and legacy workspace tokens, and invalidates running scanner verdicts. Completed jobs, delivered emails and accepted invitations remain historical records. A cancelled purge retains its deletion journal and remains eligible for an explicit authorised retry within the job retry budget.

Normal writes stop across evidence intake, fact confirmation, assessments, company/licence updates, planning, remediation, reporting, personal notification updates and reminder APIs. The older development routes observe the same lifecycle fence. Workers recheck the current lifecycle and membership before publication. Reminder generation excludes closing/closed workspaces, and delivery rechecks that exclusion.

While closing, existing members keep read access. Owners/admins can revoke membership and perform retention or security maintenance, including holds, quarantine and scans. Owners can generate offboarding exports. Pending invitation acceptance, new invitations, membership reactivation and role changes are blocked. Cancellation resumes normal operations but does not restore cancelled jobs, revoked invitations, tokens, emails or grants.

Completing closure repeats shutdown and deactivates all non-owner workspace memberships. Owners retain archival access, hold administration, explicit scanning and controlled retention cleanup. Workspace closure never disables a global account or membership in another workspace.

## Generate and review the export

After starting closure:

```json
{"allow_omissions": false, "export_key": "handover-1"}
```

POST to `/exports`. Both fields are optional; defaults are `false` and `default`. It queues `workspace_export` and returns a standard [job response](JOBS_API.md), including `/v1/jobs/{id}`. Existing worker commands process it:

```powershell
python manage.py process_jobs --watch
```

An optional `Idempotency-Key` replays the same request; conflicting reuse returns 409. Repeating the same generation key and unchanged inputs reuses the job. Changed data produces a new export. A different `export_key` requests a fresh generation when data has not changed, for example after an older artifact was purged. Reusing an idempotency key continues to return its original job, even after later changes.

The ZIP contains:

- `workspace.json`: tenant-scoped company and licence history, plans and applicability decisions, assessments, evidence metadata, released extracted rows, confirmed facts, runs, remediation history, reports, memberships/contact details, notification history, ordinary processing history, retention/hold/purge records and lifecycle history.
- `evidence/{hash_of_evidence_id}.bin`: released original bytes. Match IDs and original filenames using the evidence table in `workspace.json`; file paths use the SHA-256 of the evidence ID to avoid unsafe supplied filenames.
- `audit-packs/{id}.zip`: available privately stored audit-pack bytes whose source originals remain released.
- `manifest.json`: workspace/lifecycle identity, source fingerprint, capture time, explicit omissions, file lengths and SHA-256 hashes. The manifest describes every payload file except itself; the outer export SHA-256 covers the complete archive.

Exports exclude passwords, sessions, account recovery tokens, invitation verifiers, internal storage paths, worker lease/scan tokens and recursive workspace-export archives/jobs. Shared regulatory-library binary editions remain in the library; existing report/rule citations and hashes remain in the exported tenant records. This is a customer-data archive, not a database restore backup.

Snapshot collection is bounded to 20,000 rows, 50 MiB of JSON and 100 MiB total uncompressed ZIP content. Larger workspaces need a future partitioned export. The audit log is pinned to the queue request's cutoff so status polling/download audit events do not invalidate their own export. Other business data, holds, retention configuration, ordinary job states and original release metadata are fingerprinted and rechecked before publication and closure.

Strict mode fails with job error `export_omissions_require_acknowledgement` if any original/pack is quarantined, held, purged or otherwise unavailable for inclusion. Request another export with `allow_omissions: true` to include available material and an explicit omission list. Quarantine is never bypassed, and raw extracted rows for unreleased evidence are excluded. Previously confirmed facts and immutable report/run snapshots remain disclosed historical records, consistent with retention APIs. Missing/corrupt files fail integrity checks rather than becoming silently accepted omissions.

## Complete closure

Review the export metadata and download, then POST:

```json
{
  "base_revision": 2,
  "reason": "Owner reviewed and retained the handover archive",
  "export_id": "CURRENT_EXPORT_UUID",
  "export_sha256": "EXACT_SHA256_FROM_EXPORT",
  "acknowledge_omissions": true,
  "acknowledge_holds": true
}
```

The export must be available, intact, from this workspace and the current lifecycle revision, with unchanged source inputs. `acknowledge_omissions` is required when its manifest lists omissions. `acknowledge_holds` is required when active legal holds exist. Acknowledging a hold **does not release it**. Changed data requires a fresh export; a cancelled or earlier closure cycle's artifact cannot approve a later cycle.

Closure records the export ID/hash, omissions, preserved hold count, revoked access and shutdown counts in the transition history. Owners can subsequently export the closed archival state. This later archive is distinct from the handover archive that authorised closure.

## Hold-aware cleanup

Use the existing [retention API](RETENTION_API.md) after closure, with an owner session and `X-Workspace-ID`:

1. Review/configure the versioned retention policy; its default remains disabled.
2. Create a deletion preview for explicitly selected `evidence_ids` and/or `export_ids`.
3. Review every dependency, minimum age and hold blocker.
4. Submit the exact preview hash and acknowledgement to its `/purge/jobs` endpoint.
5. Process the job and inspect its per-item receipt.

`export_ids` accepts audit-pack and workspace-export UUIDs. Evidence deletion automatically includes workspace exports that reference it; deleting an audit pack includes workspace ZIPs containing it. Pending workspace exports are cancelled by purge intent to prevent publication of deleted content. Workspace, assessment, evidence and report legal holds propagate to workspace archives through retained reference inventories. Both artifact kinds use `export_days`, so a recent cached ZIP can block an otherwise old original's purge.

Purging removes private ZIP bytes and retains their manifests, hashes and tombstones. Export download returns 410 after purge, 409 while unavailable/purging, and also stops when included evidence is quarantined or an included audit pack is no longer available. There are no public file URLs or offboarding download grants.

Retained facts, immutable run/report JSON, metadata and backup copies remain outside payload cleanup. Full privacy erasure, orphan cleanup and backup expiry remain separate work. Offboarding never claims those copies were erased.

The [recovery implementation](RECOVERY_API.md) now writes lifecycle decisions to an independent protection journal and carries later closure into isolated restores. Recovered credentials/memberships are disabled for explicit operator recovery; an older backup cannot automatically reopen a workspace or restore old access.

## Automated validation

```powershell
python manage.py test tests.test_offboarding
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Tests use isolated databases/private directories and an explicit fictional clean-scanner fixture. They cover owner/tenant/CSRF boundaries, lifecycle revisions, shutdown effects, worker fencing, archive hashes and omissions, stale inputs, closure, other-workspace preservation, holds, retention cascade and interrupted-purge recovery. Combined manual testing remains deferred.
