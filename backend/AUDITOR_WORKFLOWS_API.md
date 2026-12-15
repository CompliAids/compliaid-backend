# Auditor reviews, returned deliverables and advisory tasks

Implemented 14 December 2026. API-only Django services, with the existing Next.js console connected to them. These records do not grant legal approval, set controls Met, manufacture certificates, or contact regulators. Human professional/legal review remains pending.

## Access and lifecycle

The existing customer-approved `POST /v1/reports/{report}/dpco-handoffs` accepts two optional **boolean** fields, both false by default:

- `enable_artifact_review`: grants the assigned external reviewer `auditor.review` and requires completed per-artifact review before countersigning.
- `enable_deliverables`: grants `deliverables.upload` for this engagement's returned originals.

Legacy handoffs and partner/support grants gain neither permission automatically. Account verification, MFA, recent authentication, invitation acceptance, live expiry/revocation checks, source/archive integrity, report-only scope and existing signing requirements remain enforced. An auditor who becomes a native member of the customer workspace loses external independence. Queued external processing revalidates its grant before running.

Requests use authenticated sessions and the existing workspace/access-grant headers and CSRF rules. Mutation bodies include the engagement's integer `base_revision`; stale writes return 409. Customer-only actions require a native owner/admin/reviewer. External reviewers cannot browse the workspace evidence catalogue, triage their own advice into customer tasks, or accept returned files on the customer's behalf.

## Document-by-document review

Base URL: `/v1/reports/{report}/auditor/{handoff}`.

| Route | Method | Meaning |
|---|---|---|
| Base URL | GET | Exact inventory, capabilities, revision, decisions, submissions, returned files, recommendations and manifests |
| `/history?limit=50&offset=0` | GET | Paginated engagement history |
| `/history?limit=50&offset=0&artifact_id={artifact}` | GET | History for one artifact in this exact engagement; invalid UUIDs return 400, unavailable/other-engagement artifacts return 404 |
| `/artifacts/{artifact}/download` | GET | Hash/size-checked bytes from the immutable signed archive |
| `/artifacts/{artifact}/review` | POST | Assigned auditor: `action`, `note`, `submission_id`, `base_revision` |
| `/artifacts/{artifact}/resubmit` | POST | Customer reviewer: `evidence_id`, `note`, `approve_external_share:true`, `base_revision` |
| `/submissions/{submission}/download` | GET | The explicitly shared replacement's exact evidence version |
| `/transition` | POST | Assigned auditor: `action:request_changes/complete`, `reason`, `base_revision` |

Review actions are `comment`, `verified`, `flagged`, `clarification_requested`. Inventory is built from the verified signed ZIP manifest (1–200 artifacts), recording report, snapshot/archive hash, path, size and content hash. Decisions carry the current exact `submission_id` or null. A stale replacement cannot receive a decision intended for its successor.

Customer resubmissions append a reference to a processed, released, same-workspace evidence version and its digest. They reset that artifact to pending, retain every previous submission/decision and require explicit external sharing. They never replace a path inside the original ZIP. Submission metadata includes the exact shared evidence version's filename. File inspection uses permission-checked downloads. The external Next.js dossier now renders bounded PDF, PNG/JPEG and plain-text previews from those exact bytes after checking SHA-256 (and original manifest size). It does not create a new public-file route, edit the signed archive or generate stored derivatives. Other formats use exact-file download for inspection.

All artifacts must be verified before `complete`. The completion receipt covers the source, artifact bindings, current replacements and review events. The countersignature challenge and proof bind that receipt; changed review state invalidates an outstanding challenge. Artifact review is frozen once countersigned. Later deliverable events do not alter the completed review receipt or the original signature.

## Returned DPCO originals

Four supported types: `filing_receipt`, `final_audit_report`, `remediation_plan`, `registration_certificate`.

1. Assigned auditor declares a version with `POST /deliverables`, an `Idempotency-Key`, and `base_revision`, `kind`, `filename`, `sha256`, integer `size`, `period_start`, `period_end`, `issuer_reference`, `absence_reason:null`. Existing supported document extensions/5 MiB limit apply. An explicit absence instead requires empty filename/hash, integer size zero and a non-empty explanation. Applicability is a recorded human claim.
2. `PUT /deliverables/{id}/content` sends the exact original bytes. Name/length/hash are declared before storage; content is immutable for that version. Uploads use the private-storage abstraction and quarantine, then enqueue `auditor_deliverable`. The response exposes job/storage status; existing job status/retry controls apply within their permissions.
3. Processing validates scan epoch, source workspace/grant, digest, format and extraction limits. No compliance facts are inferred from a returned file. Downloads require clean quarantine **and** successful processing, with exact hash validation on every read.
4. Native independent customer reviewer uses `POST /deliverables/{id}/review`: `outcome:accepted/returned/withdrawn`, exact `sha256`, `reason`, `base_revision`. Acceptance cannot precede successful processing. Every review is retained; a newer file creates a new version instead of overwriting bytes.
5. Download: `GET /deliverables/{id}/download`. Customer security control: `POST /deliverables/{id}/scan` with `action:hold/rescan`, `reason`, `base_revision`. A hold immediately blocks reads; explicit rescans get a fresh scan revision and job.
6. An accepted real filing receipt may receive `POST /deliverables/{id}/filing` with exact hash, reason, base revision and `status:filed/accepted_by_regulator/not_filed`. This is separately attributed **human evidence of a filing assertion**, not regulator verification. Uploading a certificate does not verify an organisation's licence.
7. Native customer reviewer uses `POST /returns` (`reason`, `base_revision`) once all four latest versions have an accepted file or accepted explicit absence. `GET /manifests/{id}` retrieves the canonical immutable return manifest and its hash. Originals remain separate permission-checked downloads. This manifest is independent of the signed customer ZIP and has no new cryptographic signing statement.

Customer register: `GET /v1/auditor-deliverables` with pagination, optional `kind`, issuer-reference `q`, overlapping `period_start/end`, `audit_cycle_id`. Native non-reviewers see accepted versions only. `GET /v1/auditor-deliverables/{id}/download` rechecks membership, acceptance for non-reviewers, storage/job status and digest. External users have only their engagement-scoped routes.

## Recommendations and reviewed conversion

Assigned auditor: `POST /recommendations` with `base_revision`, `title`, `recommendation` and exactly one source (`artifact_id` or `deliverable_id`, other null). Provenance includes the exact source hash/version/archive and current replacement where relevant.

Native reviewer: `POST /recommendations/{id}/triage` with base revision, reason and action:

- `accept`: supply `owner_user_id`, `due_date`, `existing_task_id:null`. Creates one `AuditorTask` with source and advice frozen into its origin.
- `link`: supply an existing same-workspace assessment-remediation task ID. The link does not mutate that task's baseline, finding, retest or closure.
- `dismiss`: retain a reason without creating work.

Repeated identical triage returns the existing decision/task. A changed replay conflicts. A recommendation from a returned document needs accepted source content before task conversion.

`GET /v1/auditor-tasks` lists paginated advisory work. `GET/POST/PATCH /v1/auditor-tasks/{id}` supports integer `base_revision`, `reason` and actions `assign`, `submit_fix`, `close`, `return`, `reopen`. Assignment requires a native reviewer and active owner plus deadline. Submit fixes as 1–50 exact current, processed same-workspace `evidence_ids`; preserve their hashes and submission history. An independent native reviewer, distinct from owner/submitter, closes or returns the fix. Superseded, quarantined, purged or changed evidence cannot close it. Closure is a human advisory decision and creates no deterministic retest/pass or compliance approval.

Existing notifications/outbox and preference-aware deadline generation cover these tasks. No mail provider is selected or live delivery claimed.

## Audit, retention, offboarding and restore

`POST /v1/reports` optionally accepts up to 20 unique `auditor_engagement_ids`. Annexes require accepted current returned versions, a current sealed return manifest and hash checks. They include artifact/review/submission/recommendation/task history and selected returned originals. All contributing actors join independent-release exclusions. A selected audit cycle must match each annex's source cycle. Sensitive annex reports require native customer access and cannot be silently shared under old external signing grants.

Offboarding captures all new scoped metadata and eligible private originals; unavailable/quarantined payloads are explicit omissions under the existing export policy. Returned originals use the evidence-retention duration. Report/workspace/legal holds apply. Purge previews disclose source reports, resubmission/fix references, cached audit packs and workspace copies; dependent cached copies are purged together. Review metadata and source history remain retained.

The recovery protection journal records returned-file deletion tombstones. Restores preserve purges and workspace closure, quarantine surviving originals and mark returned files `recovery_review`. Historical acceptance is retained as history but cannot release the restored content: a native rescan and fresh customer acceptance are necessary. Existing restore revocation of grants/signing authority also remains in force.

## Validation and deferred scope

Migrations: `0034_auditor_review_deliverables_tasks`, `0035_auditor_notification_target`.

Backend regressions exercise real Django endpoints, isolated private storage, real cryptographic signature fixtures, scan/job gates, permissions, revisions, review independence, retention and SQLite restore checks. Frontend browser tests use fictional API fixtures and are separate from live Django acceptance. Production scanner/service configuration, real issuer verification, legal approval, combined manual acceptance and the complete backend suite remain separate work. AI, provider selection and CF01–CF04 remain deferred.


Recorded checks: 271 affected backend regressions passed in 472.110 seconds; after the final processing, authentication and uploader-independence changes, 96 targeted tests passed in 88.776 seconds. Both `manage.py check` and `makemigrations --check --dry-run` passed. All 21 console browser cases passed in 50.6 seconds; a subsequent seven-case compatibility run passed in 17.7 seconds. Six frontend unit tests, TypeScript and the final production build passed. These overlapping runs must not be summed as unique test counts. Full-suite and combined manual acceptance testing were not run.
