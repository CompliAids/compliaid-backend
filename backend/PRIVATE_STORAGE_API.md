# Private storage and upload quarantine

New customer evidence and generated audit ZIPs are stored under a private filesystem root, default `D:\cyber\var\private-documents`. It is not a media/static URL. File-serving remains behind the existing assessment/report APIs, workspace membership checks and report download grants.

The database holds private-object references, hashes, sizes and security state. New evidence `original` and audit-pack `archive` binary fields remain empty. Historical database bytes are retained during a non-destructive copy. The shared regulatory archive remains separate.

## Start and test

From `D:\cyber`, with the virtual environment active:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

Run the worker in another terminal:

```powershell
python manage.py process_jobs --watch
```

```powershell
python manage.py test tests.test_private_storage
python manage.py test
```

There are no new pages. Combined manual testing is deferred. Automated tests use an explicitly configured **test-only** scanner and isolated temporary roots; they do not verify a live antivirus installation.

## Scanner configuration

The default adapter is `backend.scanning.ClamAVScanner`. Configure an installed ClamAV executable and its current signature database in both API and worker environments:

```powershell
$env:CLAMSCAN_PATH = 'C:\path\to\ClamAV\clamscan.exe'
```

Use the actual installed path. This feature does not install antivirus software or download signatures. Configuration:

| Environment setting | Default |
|---|---|
| PRIVATE_DOCUMENT_ROOT | Project `var/private-documents` |
| DOCUMENT_SCANNER | `backend.scanning.ClamAVScanner` |
| CLAMSCAN_PATH | `clamscan` on PATH |
| DOCUMENT_SCAN_TIMEOUT | 30 seconds |

The adapter runs without a shell, suppresses raw engine output and uses no destructive remove/move options. Exit 0 releases the unchanged file, exit 1 blocks it, and other codes/startup errors/timeouts leave it quarantined. Scan-limit alerts are enabled so inspection-limit failures cannot silently pass. References: [official scanning guide](https://docs.clamav.net/manual/Usage/Scanning.html), [ClamAV command reference](https://github.com/Cisco-Talos/clamav/blob/main/docs/man/clamscan.1.in).

**Without a functioning scanner, uploads stay quarantined.** There is no API that accepts a caller-provided clean verdict. A clean verdict is not proof of document authenticity or legal compliance.

## States and gates

| State | Meaning |
|---|---|
| legacy_unscanned | Evidence has no private-object reference yet |
| quarantined | Stored original awaiting a verdict |
| scanning | Scanner owns the current scan token |
| scan_failed | Scanner unavailable or invalid verdict |
| infected | Detection or scan-limit alert |
| held | Explicit owner/admin security hold |
| clean | Successful scan of unchanged stored bytes |
| generated | Backend-generated audit ZIP released through report approval |

Security state is separate from extraction status. Passing a scan does not create facts or guarantee that parsing succeeds. Evidence must be clean and successfully processed before current fact confirmation, assessment or fix submission. A clean but malformed file may remain rejected by the parser.

Synchronous uploads scan before parsing. Queued uploads store first, then the worker scans before extraction. Identical latest bytes/filename reuse their version/object. Different workspaces never share private objects even when content hashes match. A later replacement does not delete historical originals or change citations.

## API

Use existing verified-account/session/workspace checks and CSRF for writes. API tokens are not required.

| Method and path | Purpose |
|---|---|
| POST /v1/assessments/{case}/evidence?filename=file.pdf | Synchronous gated upload |
| POST /v1/assessments/{case}/evidence/jobs?filename=file.pdf | Queued gated upload |
| GET /v1/assessments/{case}/evidence/{version}/original | Permission-checked original download |
| GET /v1/assessments/{case}/evidence/{version}/storage | Security metadata and scan history |
| POST /v1/assessments/{case}/evidence/{version}/quarantine | Owner/admin places a hold |
| POST /v1/assessments/{case}/evidence/{version}/scan | Reviewer queues a scan/rescan |

Upload responses include `storage` metadata. Current-version listing includes `storage_state`. Metadata includes the opaque object ID, security state, SHA-256, size, scan revision, scanner identifier and completion time. It omits filesystem paths and object keys.

Hold body:

```json
{"reason": "Investigating a security concern"}
```

A hold increments the scan revision, blocks future file/row downloads and records the reason/actor without deleting originals, extracted rows or saved findings.

Rescan body:

```json
{}
```

The endpoint supports `Idempotency-Key` and returns a job with `kind: scan_evidence`. Repeated requests for one pending/failed scan generation reuse its job. Use existing job retry endpoints for eligible scanner outages. An explicit rescan of clean/held/infected evidence starts a new quarantine revision, and only a fresh clean verdict releases it.

Scan tokens and revisions prevent stale verdicts from overriding newer holds. Interrupted scans can be taken over after the configured timeout plus a short safety interval. Changes to stored bytes during scanning cannot pass the integrity check. Every recorded verdict includes the exact digest, revision, engine identifier, actor and timestamp.

A scan-only job does not complete previously unfinished extraction. Once security release succeeds, retry the eligible extraction job; terminal malformed-document errors require corrected content. Already-completed rows and confirmed facts remain unchanged by a rescan.

## Download boundaries

Workspace access is checked before filesystem reads. Paths use a workspace hash and random identifier, never an uploaded filename. Traversal and file/directory symlinks or Windows junctions are rejected. Reads verify regular-file type, byte size and SHA-256. Corruption, missing files and unavailable storage fail closed with generic errors rather than private paths.

Downloads use binary attachment disposition with a generated filename, `nosniff`, `Cache-Control: private, no-store` and `X-Content-SHA256`. Extracted rows are also blocked while their source is held/unscanned. Historical report JSON remains an immutable account of earlier facts; holding a file does not rewrite saved assessment findings.

New audit ZIPs are private objects. Existing approval, current membership, grant expiry/revocation and withdrawal checks still apply. Even a cached ZIP is blocked if any referenced evidence is now held/unscanned. A subsequent clean rescan permits downloading the unchanged archived pack again.

There is no generic download-by-object-key endpoint or public object URL. This release does not provide application-level encryption or cloud object storage. Files/new directories request modes 0600/0700 where supported; operators must configure appropriate Windows ACLs, service-account access, disk encryption and storage deployment controls.

## Historical copy and preservation

Schema migration adds nullable references and preserves historical data. Until copied and scanned, old evidence is `legacy_unscanned` and blocked from download/operational reuse. Copy bounded batches without deleting database bytes:

```powershell
python manage.py migrate_private_documents --limit 100
python manage.py migrate_private_documents --workspace YOUR_WORKSPACE_UUID --limit 100
```

The command validates digests, copies evidence as quarantined objects and attaches references. Generated historical ZIPs are copied only after size/hash verification. Repeated runs skip attached objects. It never labels legacy evidence clean without scanning. Use the scan endpoint/worker afterward. Historical evidence IDs, sequences, hashes, locators and old database originals are retained.

API and worker must share the same storage root. Exclusive opaque filenames and flush-before-reference writes prevent references to partially written files. A process/database rollback can leave an unreferenced private file, which cannot be reached through any download API. Preserve both the database and private root in operational backups; database-only copies cannot restore newly stored bytes.

The [retention API](RETENTION_API.md) supports explicit, previewed content purge, legal holds and legacy binary-copy clearing. Purged documents retain metadata tombstones and cannot be scanned/migrated back into availability. The [recovery commands](RECOVERY_API.md) now coordinate database/file backups and protection-aware isolated restores. Orphan cleanup, full retained-record erasure and storage encryption remain separate operational work.
