# Reporting and audit-pack exports

Newer-record extension (6 December 2026): [explicit document/AI provenance annexes, automatic bound privacy inputs, collector provenance and scoped audit history](RECORD_COVERAGE_API.md). Optional `document_version_ids` and `analyst_run_ids` extend report creation; source permissions and current final-document approval apply to exports and cached downloads. Legacy snapshots remain supported.

The backend can save an immutable compliance report, record an independent release decision, and generate an authenticated ZIP audit pack. This release is API-only. It produces JSON and a plain-text summary, not formatted PDF/Word reports or a public sharing page.

Use existing Django sessions, verified email, active workspace membership and `X-Workspace-ID`. Fetch CSRF from `GET /v1/auth/csrf` and include `X-CSRFToken` for writes. API tokens are not required. The earlier anonymous/shared development context does not provide the account directory and reviewer identities required for report release.

## Start and automated verification

From `D:\cyber`, with the virtual environment already active:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

```powershell
python manage.py test tests.test_reporting
python manage.py test
```

The combined manual testing round is deferred. No new PowerShell walkthrough or Django pages are introduced here.

## Endpoints

| Method and path | Purpose |
|---|---|
| GET /v1/reports | List visible report snapshots, newest first. |
| POST /v1/reports | Reviewer saves a new snapshot from selected assessment runs and optional plans. |
| GET /v1/reports/{id} | Read the saved summary, complete snapshot and release/withdrawal decisions. |
| POST /v1/reports/{id}/review | Independent reviewer approves release or returns the snapshot. |
| GET /v1/reports/{id}/export | Reviewer reads metadata and manifest for an existing approved audit pack. |
| POST /v1/reports/{id}/export | Reviewer generates or reuses the audit pack for the approved snapshot. |
| GET /v1/reports/{id}/export/download | Download ZIP after current membership, report state and permission checks. |
| GET or POST /v1/reports/{id}/download-grants | Owner/admin lists grants or creates a time-limited grant for a workspace member. |
| DELETE /v1/reports/{id}/download-grants/{grant} | Owner/admin revokes the specified grant. |
| POST /v1/reports/{id}/withdraw | Owner/admin withdraws an approved report and blocks future downloads. |

Listing accepts `status=draft|approved|returned|withdrawn`, `limit=1..100` (default 50) and `offset=0..1000000`. It returns `count`, `limit`, `offset` and `reports`. Owner/admin/reviewer members can inspect drafts, returned and withdrawn records. Other active workspace members see only approved, non-withdrawn reports.

## Create a snapshot

```json
{
  "title": "Quarterly access-review report",
  "run_ids": ["SAVED_ASSESSMENT_RUN_ID"],
  "plan_ids": ["OPTIONAL_PLAN_UUID"]
}
```

`run_ids` is required and selects saved, confirmed assessment results. It is not a list of assessment IDs and does not automatically select the latest run. `plan_ids` is optional and defaults to an empty list. All selected records must belong to the authenticated workspace.

An optional `Idempotency-Key` header (up to 100 characters) makes request retries return the original report. Reusing that key with a different JSON request returns HTTP 409. The original snapshot is returned even when tasks or evidence changed since that request. Without a key, each successful request intentionally creates a new snapshot.

The snapshot includes:

- Selected run scope, rule versions, confirmed facts, findings, missing evidence and exceptions.
- Regulatory passage citations and source-edition provenance.
- Assessment sign-off state as it existed at snapshot creation.
- Tasks originating from the selected runs or associated with a selected retest, including owners, deadlines, status and full event history.
- All fix submissions, their evidence references, retest results and reviewer decisions.
- Full linked baseline and retest snapshots, including a later-period retest assessment where applicable.
- Evidence-version metadata for selected runs and submitted fixes.
- Optional planning scope, company/licence snapshots, controls, readiness and applicability decisions.
- A summary, explicit limitations and snapshot timestamp.

The response includes `id`, `status`, `snapshot_sha256`, `summary` and `snapshot`. The snapshot hash is SHA-256 of canonical UTF-8 JSON: sorted keys, compact separators and Unicode preserved. Later uploads, task changes, planning changes or assessment sign-offs do not rewrite the report.

Summary counts apply to the **selected runs**, not every workspace control. If several historical runs of one assessment are selected, their findings are counted separately; `assessments` counts distinct assessment IDs. Linked baselines and retests are separately identified and do not inflate selected-run finding counts. Selecting a retest also brings in its originating task and baseline for provenance. Closing a remediation task does not erase the original run's missing-evidence finding. Optional plans are separately selected context and are not automatic assertions that every assessment matches a planned control.

No percentage compliance score is generated. The only executable assessment rule remains C08. Pending legal applicability, unaccepted assessment sign-offs, outstanding findings and open work remain visible. Planning applicability decisions do not silently change saved assessment legal-review states.

## Review and replacement

```json
{
  "snapshot_sha256": "EXACT_HASH_FROM_REPORT",
  "outcome": "approved",
  "reason": "Reviewed the selected historical scope, evidence references and disclosed limitations.",
  "acknowledge_limitations": true
}
```

The reviewer must be a current owner/admin/reviewer and independent of the report creator, included fact confirmers, evidence uploaders and fix submitters. For a normal fixture workflow this means an uploader, a report-author/fact reviewer and a separate report approver. The API derives these restrictions from the saved inputs; callers cannot edit the excluded-actor list.

Approval requires the exact snapshot hash and explicit acknowledgement of limitations. It authorises release of the **historical report**, not a legal compliance certification. A report can accurately disclose incomplete work and pending assessment sign-off and still be approved for release. Source changes after snapshot time do not automatically invalidate an historical report; review its timestamp and create a replacement for updated information.

Use `outcome: "returned"` with a reason to return a report. Each snapshot has one immutable release decision. Returned reports cannot be exported. To correct a report, create another snapshot using optional `supersedes_id`:

```json
{
  "title": "Updated quarterly access-review report",
  "run_ids": ["SAVED_ASSESSMENT_RUN_ID"],
  "supersedes_id": "EARLIER_REPORT_UUID"
}
```

The earlier report and its decision remain accessible according to role. A replacement does not automatically withdraw its predecessor or inherit its approval or download grants.

## Export contents and integrity

Send `{}` to `POST /v1/reports/{id}/export` after approval. Creation is synchronous and bounded. There is one stored ZIP per report; repeated requests return the same artifact, byte hash and manifest.

For background generation, send `{}` to `POST /v1/reports/{id}/export/jobs` and poll the returned job status URL. The [job worker](JOBS_API.md) preserves the same approved snapshot, artifact uniqueness and download permissions.

```text
manifest.json
report.json
summary.txt
remediation.json
plans.json
assessments/{hash-of-run-id}.json
evidence/index.json
evidence/{content-sha256}.{extension}
sources/index.json
sources/{edition-sha256}.{extension}
```

The pack includes original evidence bytes from the pinned versions and original regulatory source editions. Submitted fix evidence is included even if that submission was not yet confirmed or retested; the saved submission and run records preserve that distinction. Evidence metadata maps the original filename, version, case and digest to its archive path. Identical content at the same generated path is stored once. Archive paths do not use uploaded filenames or free-form report titles.

Customer evidence must also pass the [private-storage quarantine gate](PRIVATE_STORAGE_API.md). Generated packs are stored privately, and an existing pack cannot be downloaded while any referenced evidence is held or unscanned. Report snapshots and manifests remain unchanged by those later security-state changes.

`manifest.json` lists the SHA-256 and byte size of each other file. It includes the report hash and approval decision. The manifest excludes its own file entry to avoid a circular hash. The API returns the entire ZIP's SHA-256 and byte size, and the download includes `X-Content-SHA256`. Source/evidence hashes are checked before generation; the stored ZIP and report snapshot are checked before download. Integrity failures return HTTP 409. Hashes establish byte integrity, not document authenticity, reviewer accreditation or a digital signature.

Snapshot selection limits are 50 selected runs, 20 plans, 100 selected-plus-linked runs, 200 tasks, 500 fix submissions, 2,000 task events and 200 evidence versions. Canonical report JSON is capped at 50 MiB, and all uncompressed ZIP entries together are capped at 50 MiB. Oversized selections fail without storing a partial report or export. PDF/Word layouts, very large asynchronous exports and selective redaction are future work.

## Downloads, grants and withdrawal

Current workspace owners, admins and reviewers may download approved packs. Contributors and viewers require an active report-specific grant in addition to their active, verified workspace account.

An owner/admin can create a grant:

```json
{
  "user_id": 4,
  "expires_at": "2026-12-10T18:00:00+01:00",
  "reason": "Authorised audit-pack review"
}
```

The expiry must be offset-aware, in the future and within 30 days. A grant cannot target another workspace's user. Multiple grants may exist; any unexpired, non-revoked grant permits download, so revoke all active grants to remove that grant-based access. Changing a reviewer's role to contributor also removes implicit download permission unless that member has a grant. Membership revocation prevents downloads regardless of grants.

Grants control this ZIP download. They do not change existing workspace permissions for assessment JSON or individual evidence endpoints, and do not create public links or report-only external partner accounts. Export metadata is a reviewer endpoint; granted members use the documented download path and receive the manifest inside the ZIP.

To withdraw an approved report, POST a nonempty `reason` to `/withdraw`. Future export creation and downloads are blocked, and non-reviewers no longer see the report. The stored snapshot, approval, withdrawal, grants and ZIP remain in history. Withdrawal cannot retract copies already downloaded.

Report creation, release decisions, export generation, successful downloads, grant creation/revocation and withdrawal are recorded in workspace access events. These events use the existing workspace audit API. Account/membership checks apply to every request, including established sessions. Download responses use attachment headers and `Cache-Control: private, no-store`.
