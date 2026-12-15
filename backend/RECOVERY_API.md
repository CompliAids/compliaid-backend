# Backups, restore checks and disaster recovery

This phase implements coordinated SQLite/private-file backups, isolated restored databases, a separate write-ahead protection journal, restore integrity/freshness checks and operator-only JSON status/history. It adds no pages and never replaces the running database or private document directory through HTTP.

## Operator commands

From `D:\cyber`, with the existing virtual environment active:

```powershell
python manage.py recovery_checkpoint
python manage.py backup_platform --reason "Development recovery checkpoint"
python manage.py check_backup BACKUP_UUID
python manage.py prepare_restore BACKUP_UUID --reason "Isolated recovery drill"
python manage.py check_restore RESTORE_CHECK_UUID
```

Each command returns JSON. `backup_platform` returns its backup UUID and directory. `prepare_restore` returns a **different** recovery-check UUID, its candidate directory and reconciliation report. Pass that check UUID to `check_restore`. Failures exit non-zero with a sanitised error code. Known-backup checks and preparation failures are recorded; malformed/untrusted unknown artifacts are rejected before importing metadata.

Commands run under the trusted operating-system account. They are deliberately independent of workspace tokens and workspace-owner permissions. Backups contain the entire platform, including every workspace and authentication database. A customer workspace export remains a separate [offboarding operation](OFFBOARDING_API.md).

## JSON API

These read-only endpoints require an active, email-verified Django **superuser**, authenticated through the existing session API. A workspace owner/admin alone has no access. No `X-Workspace-ID` is needed for these global operator routes.

| Method | Endpoint | Response |
|---|---|---|
| GET | `/v1/recovery/backups` | Latest 100 backup records, statuses, timestamps, hashes, counts and safe error codes |
| GET | `/v1/recovery/backups/{backup_uuid}` | Backup metadata and latest 100 integrity/restore checks |
| GET | `/v1/recovery/checks/{check_uuid}` | Verification/preparation status and reconciliation report |

There is no backup download endpoint, public artifact URL or HTTP live-restore endpoint. Filesystem paths, raw database bytes and object keys are not exposed by these APIs. Long-running privileged operations use the commands above. Periodic scheduling is not configured automatically; deployment operators can schedule the backup command.

## Storage configuration

| Environment variable | Default |
|---|---|
| `RECOVERY_BACKUP_ROOT` | `var/recovery-backups` |
| `RECOVERY_JOURNAL_ROOT` | `var/recovery-journal` |
| `RECOVERY_RESTORE_ROOT` | `var/recovery-staging` |
| `PRIVATE_DOCUMENT_ROOT` | Existing `var/private-documents` |

These four directories must be separate and cannot contain one another. Link/junction traversal and arbitrary restore destination paths are rejected. Backup and candidate folders are derived from UUIDs beneath configured roots. Existing artifacts are never overwritten.

Default storage is local and unencrypted. Configure Windows ACLs/service-account access, encrypted storage and independent/off-site replication before relying on this for machine-loss recovery. In particular, replicate the **latest protection journal independently of historical database backups**. Copying only an old backup's checkpoint cannot establish whether later deletion/closure decisions occurred. Application secrets, mail configuration, scanner binaries and deployment configuration are maintained separately.

## Coordinated backup

`backup_platform` first initialises/validates the protection journal. It records a running backup, reserves the SQLite writer with the existing IMMEDIATE transaction mode, and copies the committed database using SQLite's native backup API. Native serialization supports shared in-memory SQLite instances without dropping the coordination lock. This phase supports SQLite; it does not introduce a PostgreSQL backup adapter.

While the writer is reserved, the command copies every available **database-referenced** private object and verifies SHA-256 and length. Application upload publication, scanning, deletion and closure cannot commit midway through this snapshot. Normal writes wait during the coordinated copy; this is not a zero-downtime backup service. Unreferenced orphan files are excluded.

The backup folder contains `database.sqlite3`, referenced `objects/...` files and `manifest.json`. The manifest records database/object hashes and lengths, schema migrations, object scope and the journal checkpoint. A separate journal event attests the manifest hash before the backup is marked ready. A failed backup retains diagnostic artifacts but cannot pass verification without a complete attested manifest.

Available objects with missing/corrupt bytes fail the backup. Purged objects are excluded. An interrupted purge may legitimately have an unavailable `purging` file; its absence is explicit in the manifest and cannot become available after recovery. Legacy database binary columns and the shared regulatory-library archive are included in the database snapshot.

## Independent protection journal

`recovery_checkpoint` seeds existing non-active workspace states, active legal holds and purge tombstones. The first protected operation/backup also initialises it if necessary. A database anchor pins journal identity and a minimum sequence/hash.

The application writes and fsyncs hash-linked events **before** a protected database transaction commits or a purge unlinks bytes:

- Lifecycle transitions, including closure and cancellation of a closing workspace.
- Creation of legal holds.
- Durable purge intent for the complete dependency scope.
- Per-item deletion intent immediately before unlink or legacy-copy clearing.
- Completed backup manifest attestations and prepared-restore receipt attestations.

If journal persistence fails, closure/hold creation rolls back and deletion stops before unlink. A crash can leave an intent whose database update did not commit. Restore treats such intent conservatively: it may restrict access or preserve an extra hold. It does not assume the missing database commit means that destructive work never occurred.

Sequence gaps, hash changes, a missing journal, identity mismatch, rollback below the live database anchor and a complete event without its head update all block recovery. There is no automatic journal repair that guesses which protective decisions can be discarded. Conflicting lifecycle intents also block preparation and require operator investigation.

Hash chaining detects accidental corruption relative to a trusted journal/head and the database anchor. It is not a signed, externally witnessed transparency log. After complete database loss, the operator must supply the latest trusted journal replica; the system cannot discover an unreplicated tail that was also lost. Backup verification requires that journal and refuses a fallback to a historical checkpoint alone.

## Restore preparation and checks

`check_backup` verifies the manifest's independent attestation, checkpoint ancestry, database/file hashes, SQLite integrity and foreign keys, schema compatibility, object-key validity and workspace scope. Unexpected backup files are rejected. A different migration set fails rather than silently upgrading an old schema. An authenticated artifact can rebuild a missing backup-registry entry after database loss, once the current application schema has been initialised.

`prepare_restore` repeats those checks and restores known files into a **new isolated candidate**, then applies the latest journal while holding the source writer lock:

1. Carry forward later workspace lifecycle state/revision and recovery history; a closed workspace cannot become active through restoration.
2. Reapply purge intents/tombstones. Pending purge bytes remain unavailable under `purging`; completed deletion intents remove restored payload copies and legacy binaries and clear extracted rows.
3. Remove dependent cached audit packs and workspace ZIPs that contain affected evidence or packs. Historical confirmed facts, run/report snapshots and disclosed metadata remain retained records.
4. Reinstate journalled holds. Hold releases are deliberately **not replayed**; recovered holds require fresh authorised review/release, avoiding accidental loss of preservation when a transaction's outcome is uncertain.
5. Disable **all recovered accounts and memberships**, invalidate password hashes, delete sessions/account-action codes, revoke invitations and report download grants, and cancel pending/running jobs and unsent email. Legacy workspace tokens were removed by migration 0026 and are no longer a supported credential table. Existing schema-version checks reject incompatible older backups; see [session-only migration/recovery guidance](SESSION_ONLY_SECURITY.md). No old credential or pre-backup role automatically regains access.
6. Clear scanner tokens/revisions and quarantine previously released evidence. Existing infected/held/purging/purged restrictions remain. A fresh real scanner verdict is needed before operational reuse; scans are not fabricated during recovery.
7. Recheck database integrity, scope and surviving private-file hashes, then publish an attested receipt with reconciliation counts.

These changes affect the candidate only. The source database and current private objects are not replaced or modified by restore preparation. Recovery/check registry entries and journal attestations are the expected source-side operational records.

`check_restore` revalidates the candidate's database/files and receipt attestation and requires the journal head to remain unchanged. New protected decisions make a candidate stale; prepare another candidate from the backup with the latest journal. An interrupted preparation has no valid ready receipt and cannot pass this check.

## Offline cutover boundary

The [delegated-access phase](ACCESS_GRANTS_API.md) revokes copied partner/support grants in restored candidates and records their recovery invalidation. Fresh customer consent is required; an old backup does not reactivate old engagements.

The [security phase](SECURITY_API.md) retires restored MFA secrets, pending setup and recovery codes. Fresh account/factor recovery is required; historical second-factor credentials are not reactivated by restoration.

The [operations phase](OPERATIONS_API.md) journals incident controls. Restores carry forward later pause/resume decisions and stop copied worker heartbeats. Run a fresh monitoring cycle after cutover; copied alert status is resolved in the candidate rather than treated as a current health observation.

This phase prepares and validates actual restored files; it does not automatically switch a deployment to them. Before an operator cutover:

1. Stop the API, workers, email dispatch and reminder writers. Preserve current data and the latest journal independently.
2. Prepare/recheck the candidate while those processes remain stopped. Never activate a failed, partial or stale candidate.
3. Configure the deployment's `COMPLIANCE_DB` to its candidate `database.sqlite3` and `PRIVATE_DOCUMENT_ROOT` to the candidate `private-documents` directory. Continue using the same independently preserved `RECOVERY_JOURNAL_ROOT`; never point it at an old backup checkpoint.
4. Use trusted Django operator administration to establish a fresh platform operator, recover verified ownership and re-enable only explicitly approved accounts/memberships. Recovery does not grant a new owner through an unauthenticated endpoint. Keep closed workspaces closed; review held records and interrupted purge cases before resuming processing.
5. Reconfigure secrets/scanner services, inspect the reconciliation report, and authorise resumed uploads, processing and email. Restored jobs are cancelled rather than automatically replayed; interrupted purge intent remains unavailable for operator reconciliation.

Restoring a point-in-time backup does not reconstruct customer records created after that backup. The journal preserves protective decisions, not the complete later business database. Backup frequency and independent journal replication determine achievable data-loss limits; no recovery-time or recovery-point SLA is asserted here.

Backup expiry, remote replication/encryption adapters, full privacy erasure, orphan cleanup and automated live cutover are outside this implementation. Payload purge does not erase historical backup bytes; restore reconciliation prevents those copies from becoming available again.

## Automated validation

```powershell
python manage.py test tests.test_recovery tests.test_retention tests.test_offboarding
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Recovery tests create real SQLite snapshots and private-file copies in isolated directories. They cover writer coordination, corruption/missing files, journal rollback/interruption, closure and holds created after a backup, completed and interrupted deletions, dependent exports, credential/job invalidation, candidate freshness, operator API permissions and interrupted preparation. Combined manual testing remains deferred.
