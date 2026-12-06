# Newer-record audit packs, scoped access and history

Implemented 6 December 2026, API-only. This completes the engineering portion of remaining-work item 7. Professional/DPCO feedback on the pack format and combined manual testing remain acceptance work. Provider selection, executable provider collectors and AI semantic-quality evaluation remain deferred.

## Report selection and immutable annexes

The existing `POST /v1/reports` contract now accepts two optional lists, each containing at most 20 unique UUID strings:

```json
{
  "title": "Selected compliance evidence and reviewed records",
  "run_ids": ["SAVED_ASSESSMENT_RUN_ID"],
  "document_version_ids": ["APPROVED_DOCUMENT_VERSION_UUID"],
  "analyst_run_ids": ["OPTIONAL_ANALYST_RUN_UUID"]
}
```

`run_ids` is still required. Existing `plan_ids`, `supersedes_id` and idempotency semantics remain unchanged. IDs must belong to the same workspace; unknown or inaccessible records do not silently disappear. This API reuses the existing report snapshot, independent release decision, synchronous/queued pack export and permission-checked download APIs. It does not draft documents, invoke a model or run a collector.

New snapshots contain `record_coverage` (`record-coverage/1`):

| Section | Selection and meaning |
|---|---|
| `input_versions` | Exact input versions bound to selected C02/C03/C04/C11 saved runs, plus inputs supporting explicitly selected documents. Includes hashes, payloads, recorded/current-at-snapshot state and named review history. Saved-run input hashes must agree. Historical stale/withdrawn inputs remain labelled history; they do not become newly approved. |
| `document_versions` | Explicitly selected, current human-approved privacy-policy, processing-register or breach-response-plan versions. Includes rendered sections, support hashes, input reference, reviewed template/source provenance and approval history. Draft/stale/withdrawn versions are rejected. |
| `analyst_records` | Explicit AI-run provenance: model/digest, prompt/retriever version, support hash, job state, artifact hashes/status and recorded human review. Questions, retrieval text, raw artifact bytes and model outputs are excluded. `support_not_checked` is retained where appropriate. This is not AI-quality acceptance or a confirmed finding. |
| `collector_records` | Automatically included for selected collector member evidence, including evidence added through input/AI provenance dependencies. Identifies collection, protocol, outer archive/manifest hashes, selected member, capture time, declared collector identity/version/provider/permissions, capture window and named upload acknowledgement. Manifest metadata is hash-checked when available; unavailable metadata is returned as null with an explicit state. Full outer ZIPs and unselected member contents are not automatically included. Source/read-only claims remain unverified. |
| `audit_history` | Recorded successful actions for included input/document/AI/collector records, frozen at report creation. Reference-only event IDs, actors, operations and timestamps. No prompts, payloads, reasons or private filesystem paths. |
| `dependency_case_ids` / `required_permissions` | Frozen source-case and permission requirements used for scoped report access. |
| `export_permissions` | Additional permission for attached final-document downloads. |

All cited evidence originals from added input records and AI support manifests enter the existing report evidence index. Their actual source case, SHA-256, scan/integrity state and workspace are checked through the existing export gates. Reviewed document template editions enter the regulatory source index. Report approval excludes included document/input/AI authors and collector upload approvers, in addition to the existing report/fact/evidence/fix authors.

Approval remains independent report-release approval; it is not an operative legal interpretation or a replacement for per-requirement decisions. Input declarations and approved policy designs do not establish that a procedure operated. AI metadata is never promoted into confirmed facts or Met status.

## Pack contents and continuing protection

Existing packs retain `report.json`, requirements, assessments, remediation, plans, source editions and original evidence. New packs add:

```text
records/index.json
records/input_versions.json
records/document_versions.json
records/analyst_records.json
records/collector_records.json
records/audit_history.json
```

These entries are covered by the existing deterministic ZIP manifest and SHA-256 checks. Report snapshots and their hashes are frozen; later source/audit actions do not rewrite them. A new report is needed to capture newer history or attachments. Historical reports/packs without `record_coverage` remain readable under the prior contract.

Current approval/support of explicitly attached final documents is rechecked before new export, cached download and queued publication. Revoking or changing document/input/template support blocks final export even if the report itself was previously approved. Historical report detail still shows the original snapshot state, rather than rewriting its old approval. Existing evidence hold/quarantine/purge gates apply to all additional originals. Added originals participate in report/pack retention dependency tracking, so dependent cached copies cannot bypass controlled deletion. Existing retention rules still retain historical report snapshots and approved statement/review metadata; this feature does not introduce erasure of those retained business records.

Workspace exports already include these native record tables and now continue to carry the extended report snapshots. No new storage silo, duplicate document model, role model or database migration is introduced.

## Scoped permissions

Native workspace roles and independent approval rules are reused. For a delegated grant, existing report permissions alone do not authorize the extra contents:

| Included records/action | Additional permissions |
|---|---|
| Input/document annex | `documents.read`, `assessments.read`, `evidence.read`, `audit.read` |
| AI metadata annex | `analyst.read`, `assessments.read`, `evidence.read`, `audit.read` |
| Collector provenance | `collectors.read`, `assessments.read`, `evidence.read`, `audit.read` |
| Final-document pack export/download | `documents.download` in addition to applicable report export/download permissions |

The grant must cover every source case, including linked evidence and historical input/document dependencies. Uncited input/document records require workspace-wide scope. These checks apply when creating reports, reading detail/list results, viewing related jobs and executing exports. Workspace-wide scope does not bypass permission checks. Inaccessible reports/jobs are omitted from list counts/results; details fail closed. Existing report download grants cannot bypass attached-document approval or evidence quarantine. Legacy reports with no newer-record contents do not acquire unrelated new permissions.

Customer-approved partner/support grants retain expiry, revocation, MFA and recent-authentication requirements from the existing access system. Worker execution rechecks current grant permissions and scope; permission removal after enqueue prevents publication. Support access is still customer-approved and does not acquire automatic write access.

## Record audit API

```text
GET /v1/records/{record_type}/{record_id}/audit?limit=50&offset=0
```

`record_type` is `input`, `document`, `analyst`, `collector` or `report`. Input/document IDs identify their parent record, not a version. AI/collector/report IDs identify their run/bundle/report records. `limit` is 1–200 and offset is 0–1,000,000. Returns `count`, `limit`, `offset`, record identity, source dependencies and events ordered by descending event ID. Event shape:

```json
{"id": 123, "actor": "user:7", "operation": "document_approved", "created": "RECORDED_TIMESTAMP"}
```

Native owners/admins/reviewers can read this feed. Delegated read-only auditors can use `audit.read` plus the underlying record-read permissions and full source scope. The endpoint resolves actual workspace-bound models; caller-supplied IDs or type names cannot select arbitrary event prefixes. Audit reads and report-detail reads themselves are logged. Existing input/document review history, requirement lifecycle history and assessment audit APIs remain in place; scoped grants can now use `GET /v1/assessments/{id}/audit` with `audit.read`, `assessments.read` and `evidence.read`.

This feed exposes recorded successful source actions and related worker actions, not a claim that every historical read was captured. Denied delegated requests, expiry/revocation attempts and status codes remain available to customer managers through `GET /v1/workspaces/{id}/access-grants/audit`. Delegated event attribution now identifies document, input, AI, collector and record-audit targets instead of falling back to a generic assessment. Credentials, raw documents, model prompts and outputs are excluded from that event metadata.

## Backend verification

```powershell
python manage.py test tests.test_record_coverage --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

The fixtures are fictional, storage is temporary and scanners are explicitly test-only. Tests cover pack manifests, exact bound inputs, document approval/withdrawal, partner permissions/source scope, list filtering, queued revocation, metadata-only AI/collector provenance, reference-only history and retention dependencies. Combined manual testing and professional acceptance are separate and deferred.
