# Shared audit cycles

Implemented 14 December 2026. API-only; migration `0031_shared_audit_cycles`.

An audit cycle gives a workspace a named review period shared across plans, assessments, selected evidence versions and reports. It organises existing records without changing their periods, facts, applicability, review outcomes or signatures. Overlapping cycles and evidence reused across cycles are supported; there is no automatic annual carry-forward.

## Access and lifecycle

Use the existing authenticated session, `X-Workspace-ID` and CSRF header for writes. Verified active native workspace members can read cycles and their visible links. Owners, administrators and reviewers manage cycles and read detailed history. Contributors/viewers cannot discover draft, returned, withdrawn or operational-annex reports through cycle links or counts. Existing delegated grants do not grant cycle discovery or filtering. External reviewers may receive the selected cycle context inside a report they are already authorised to open; no other cycle records are exposed.

Cycles begin `active`. PATCH `state: closed` freezes cycle metadata/link changes; PATCH `state: active` explicitly reopens it with a reason and audit event. Closing a cycle does not shut down its workspace or change the original assessment/evidence APIs. Workspace closure continues to fence all business writes. Cycle history is still readable by authorised reviewers in closed workspaces.

Every change requires a nonblank reason, and changes to an existing cycle require the exact integer `base_revision`. Stale changes return 409. Changes increment the cycle revision and retain an event. The date range can change only before any link has ever existed; revoking all links does not erase that restriction. There is no deletion API. Names are unique within a workspace, and dates are inclusive ISO calendar dates.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET/POST | `/v1/audit-cycles` | List/create cycles |
| GET/PATCH | `/v1/audit-cycles/{cycle_id}` | Read or revise name, dates, state |
| GET/POST | `/v1/audit-cycles/{cycle_id}/links` | List active links or attach one exact record |
| POST | `/v1/audit-cycles/{cycle_id}/links/{link_id}/revoke` | Revoke a link; preserve history |
| GET | `/v1/audit-cycles/{cycle_id}/summary` | Counts of visible active links by kind |
| GET | `/v1/audit-cycles/{cycle_id}/history` | Reviewer-only cycle event history |

Lists use `limit` (1–100, default 50) and `offset` (0–1,000,000, default 0). Cycle lists optionally accept `state=active|closed`. Link lists optionally accept `include_revoked=true|false` (default false). Read data includes the current cycle revision. Summary counts describe links, not a compliance percentage.

Create:

```json
{"name":"FY 2026 audit","start":"2026-01-01","end":"2026-12-31","reason":"Annual review programme"}
```

Attach (use the current revision returned by cycle detail):

```json
{"base_revision":1,"kind":"assessment","record_id":"assessment-id","reason":"Included in the reviewed scope"}
```

Kinds are `plan`, `assessment`, `evidence`, `report`. IDs must belong to the selected workspace; unavailable/foreign records return 404. Each link has exactly one target, enforced by a database constraint. Duplicate active links return 409. Revoke with `{"base_revision":2,"reason":"Scope corrected"}`; relinking creates a new history record. Original objects remain intact.

- Plans pin the latest plan revision and its scope. Plan and assessment periods must fit inside the cycle. A later plan revision never silently changes an existing link. Revoke/relink after reviewing a revision change.
- Assessments retain their original control/requirement identity, entity, application, environment and dates. Requirement listing and summaries are scoped through linked assessments; each requirement's decisions remain separate.
- Evidence links pin the exact version ID, filename, sequence and SHA-256 digest. Supporting evidence may predate the cycle or belong to a different assessment in the same workspace. A link does not assert that its period or contents satisfy a requirement. Quarantined metadata can be organised, but scanning, downloads, citations, fact confirmation, chronology and assessment gates still apply. New links to purging/purged evidence or exports are rejected.
- Reports can be associated after creation if their selected assessment/plan periods fit the cycle. This preserves the original snapshot, approval, archive hash and detached signatures. A link's `captured_cycle_id` is null unless the report actually captured cycle context. A later association is not covered by an earlier signature.

## Shared filters and report snapshots

Existing GET collections accept optional `audit_cycle_id`:

- `/v1/plans`
- `/v1/assessments`
- `/v1/evidence-catalogue`
- `/v1/reports`
- `/v1/compliance/requirements` and `/v1/compliance/summary` (use the existing compliance routes)

These narrow the existing permission-filtered results using active links. They never include evidence merely because its assessment was linked; every evidence version selection is explicit. Collection output remains live source data, while the cycle link records the version selected at association time. Evidence updates, new plan revisions, approvals or withdrawals may change existing source endpoints' output; they do not rewrite the pinned link or report snapshot.

POST `/v1/reports` accepts optional `audit_cycle_id` alongside existing report fields. All selected assessment runs must have linked assessments in that cycle, all selected plans must have links to their current revision, and every exact evidence version included by the report (including baseline/retest, drafting or operational references) must be explicitly linked. Existing report selection, provenance and permissions run first. Reports capture only selected supporting links and the cycle revision at capture, not the entire cycle or hidden unrelated reports.

Creation atomically adds an `audit_cycle` section to the immutable snapshot and a report link to the cycle. The snapshot hash and exported ZIP include that captured context; subsequent cycle changes do not alter it. Existing idempotency keys reuse the exact original report, including after cycle closure. Ordinary reports created without `audit_cycle_id` retain their prior format and workflow. Human release, signature and legal-review requirements remain unchanged.

## Retention, export and recovery

Workspace export inventories include cycles, link history and event history. Retention previews include cycle references and fingerprint their revisions/active state; adding or changing a link invalidates a previously reviewed preview. Cycle membership is not a legal hold and does not reset a file's retention age. Authorised purge still follows the existing policy, holds, approval, worker and deletion-journal rules. Links retain metadata after content deletion and never recreate bytes. Coordinated database backups include these tables, with the existing recovery deletion and workspace-closure safeguards.

## Verification and remaining BA02 scope

Targeted regressions cover tenant/role/CSRF/delegation boundaries, chronology and scope, revision conflicts, link history, fixed evidence versions, report visibility, independent approval, immutable exports, idempotency, retention reference fingerprints, workspace exports and recovery of cycle metadata with deleted payloads still deleted.

Verified 14 December 2026: 212 targeted tests passed in 148.227 seconds across `test_audit_cycles`, `test_reporting`, `test_planning`, `test_shared_compliance`, `test_retention`, `test_offboarding`, `test_recovery`, `test_access_grants` and `test_audit_signatures`. Includes 18 new cycle tests and one new recovery regression. `python manage.py check` passed; `python manage.py makemigrations --check --dry-run` detected no missing migrations. Test log: `var/audit-cycles-targeted.log`.

Guided setup, carry-forward proposals, bulk owner assignment and frontend FY-selector integration are separate remaining BA02 work. AI, provider selection, the full backend suite and combined manual testing remain deferred.


## Workspace reporting-year filter

The company header offers fiscal years from 2023 through the next calendar year
(at least through 2027), newest first, and defaults to the current calendar year.
Options and the automatic default refresh on window focus and every minute, so
an open workspace advances at New Year. An explicitly selected year is remembered
per workspace for the browser session and is retained across date changes and
company pages. Local date-rollover and navigation browser tests passed (4 checks;
`var/audit-year-auto-tests.log`); production build passed (`var/audit-year-auto-build.log`). This is a reporting-year filter, independent of explicit cycle
association records; selecting a year creates no database records.

`audit_year=2024` uses inclusive January 1 through December 31. Assessments and
requirements use assessment-period overlap; evidence uses its classified period
with assessment-period fallback for unclassified evidence; plans use the latest
revision period. Reports use the snapshotted audit-cycle period or included
assessment/plan periods. Remediation uses its source assessment period; manual
workspace tasks and privacy operations use their recorded due date. Filtering
runs before pagination and intersects an explicit `audit_cycle_id` when supplied.
Invalid years return 400. Existing workspace, native membership, role and record
visibility checks remain authoritative. Settings, people, catalogue definitions
and integration connections are workspace-wide and are not assigned invented
years. Year filtering is available on assessments, compliance requirements and
summary, evidence catalogue, plans, reports, remediation tasks, workflow tasks
and operational-record collections.

Local verification receipts: `var/audit-year-backend-final.log` (4 focused
backend regressions), `var/audit-year-browser-tests.log` (5 browser checks,
including exact dropdown options, narrow widths, remembered selection across
11 routes and year-filter requests), `var/audit-year-build.log` (production build).
