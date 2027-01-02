# Local regulatory library, evidence and assessments

> Current status, 16 December 2026: all 29 canonical control IDs have bounded executable contracts with control-specific publication/input/human-review prerequisites. Earlier milestone counts below are historical. Use ../PLATFORM_COMPLETION_REPORT.md and ../API_CONTRACT_MATRIX.md for current implementation and actual verification; complete scanner-dependent live acceptance remains blocked until a real scanner is configured.

External reviewers: [standalone DPCO identities, invitation-only client connections and PDF-based portfolio](STANDALONE_DPCO_ACCOUNTS.md).

Guided cycle preparation: [setup discovery, independently reviewed carry-forward and atomic bulk owner assignment](CYCLE_PREPARATION_API.md). API-only; guided setup frontend wiring remains pending.

Additional evidence formats, 14 December 2026: [DOCX/XLSX extraction, PNG/JPEG and scanned-PDF local OCR](DOCUMENT_FORMATS_API.md). Reuses quarantine, processing jobs, stable citations and human review, with version-bound extraction metadata and bounded parsing. English OCR remains uncertain; formula workbooks require a verified values-only copy.

Bulk evidence intake, 14 December 2026: [bounded manifests, per-file upload receipts, pre-check history and independent naming review](BULK_EVIDENCE_INTAKE_API.md). Reuses quarantine, queue/retries, collector provenance, evidence permissions, report snapshots, retention and recovery. API-only; additional formats/OCR and frontend wiring remain pending.

Shared audit cycles, 14 December 2026: [cycle lifecycle, version-pinned links, collection filters and immutable report context](AUDIT_CYCLES_API.md). Reuses workspace roles, separate requirement decisions, evidence security gates, export/retention and recovery. API-only; guided setup, carry-forward proposals and bulk owner assignment remain pending.

Audit signing milestone, 11 December 2026: [detached Ed25519 signatures and report-only external DPCO countersignatures](AUDIT_SIGNING_API.md). Signer-controlled private keys, MFA/re-authentication, independent report approval, exact archive/source integrity, proof exports, revocation and restore resets are implemented API-only. Accreditation/legal acceptance and the external frontend remain pending; existing approvals/checksums are not relabelled as signatures.

Item 9 review handoff: [read-only source/control review-pack generator and professional acceptance checklist](../research/ITEM_9_REVIEW_PACK.md). Reuses the source index and deterministic rules, exports the substantive 34-page lawyer-review document for all 29 controls, 55 separate pending requirement records and source hashes/quality labels. This is a management command and local handoff artifact, with no new pages, automatic legal approvals or customer data export. Actual professional review remains pending.

Final catalogue batch: [14 additional controls and 29 separate evidence requirements](CATALOGUE_COMPLETION_API.md). All 29 catalogue IDs now have bounded API support. Typed evidence contracts are discoverable through `GET /v1/library/controls`; source publication, independent catalogue review, task retests, human Met, private evidence and audit packs are reused. Documented OCR/transcription, actor and licensed-source branches remain held for professional review. Combined manual testing and provider selection remain deferred.

C12/C27 continuity evidence: [customer recovery, backup usability and voluntary assurance APIs](C12_C27_CONTINUITY_API.md). Separate plan/exercise and backup/report decisions reuse reviewed source publication, private evidence, independent review, remediation, lifecycle and audit packs. Applicability remains pending legal review; ISO/AICPA pages are publisher context rather than licensed clause validation or attestation. Combined manual testing remains deferred.

C10/C26 security evidence: [reviewed NDPA security measures, risk records and treatment APIs](C10_C26_SECURITY_API.md). Four separate requirements reuse typed evidence, quarantine, source publication, independent review, remediation/retests and audit packs. Applicability remains pending legal review; no active security scanning or automatic Met decisions. Combined manual testing remains deferred.

Newer-record audit coverage: [record annexes, scoped report permissions and audit-history API](RECORD_COVERAGE_API.md). Reuses report approvals, private evidence, grant expiry/revocation, queued exports and retention. Final documents require continuing human approval; AI annexes contain metadata only. Professional format feedback and combined manual testing remain open.

Shared collector evidence bundles: [format, preview/upload and queued intake APIs](COLLECTOR_BUNDLES_API.md). Reuses private quarantine, extraction jobs and requirement evidence links. Archive/member copies share hold-aware deletion. Provider selection and executable provider collectors remain deferred, as does combined manual testing.

Local AI analyst: [retrieval, queued generation and human review API](AI_ANALYST_API.md). Ollama and `qwen3:1.7b` are available locally, with the model on D:. The [December 6 same-input rerun](../research/evaluation/LOCAL_ANALYST_RETRIEVAL_CITATIONS_2026-12-06.md) completed six citation-valid responses in 16–59 seconds after retrieval/citation fixes. Semantic errors remain, so human review and further quality acceptance are required. Generation is disabled by default; `./start-analyst-runtime.ps1` configures the local CPU profile for that terminal. Backend unit tests remain distinct from model-quality testing.

C11 privacy incident readiness: [API contracts and human trigger/deadline review](C11_PRIVACY_INCIDENT_API.md). Separate readiness, exercise and actual-notification decisions; API-only, with combined manual testing deferred.

C04 processor governance: [API contracts, design/review separation and evidence boundaries](C04_PROCESSOR_API.md). API-only; combined manual testing remains deferred.

C03 high-risk processing and DPIA screening: [API contracts and review boundaries](C03_DPIA_API.md). API-only; combined manual testing is deferred.

The backend uses Django 5.2 LTS, Python 3.12, SQLite with FTS5, and pypdf. The database lives at **var/compliance.sqlite3** and contains the searchable library, regulatory archive and document metadata. New customer originals and audit ZIPs use the [private filesystem store and integrity checks](PRIVATE_STORAGE_API.md). No antivirus service is required; uploads enter bounded extraction and human review directly. Use fictional evidence here. The API uses Django accounts and session authentication by default; see [AUTH_API.md](AUTH_API.md). Host ACLs, encryption and document processing remain operational configuration.

## Start the backend

Run from the project root in PowerShell. The current workspace already has the virtual environment and imported sources.

~~~powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8765
~~~

For a fresh checkout, first run `py -3.12 -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt`. After migrating, use `.\.venv\Scripts\python.exe manage.py library import` to populate an empty library. The initial migration recognises the existing prototype tables and registers them in place. Django URL patterns, views and model definitions live in the backend app. The indexed search and the assessment engine reuse the existing SQLite queries.

Import is repeatable. It verifies the manifest hash, archives each distinct file once, preserves URL and retrieval metadata and records unavailable sources. PDF locators use the physical page number. Saved web pages have a web locator. The C08 rule also has paragraph locators on PDF page 34. Search covers historical material, issuer listings and unverified research copies. A search hit alone establishes neither legal effect nor applicability. On Windows, run **python manage.py library ocr** using the project environment to transcribe pages where native text extraction returned nothing. OCR rows carry the status **ocr_unreviewed**. Pages that still have no text remain available in the original file.

Use the session-authenticated [account/workspace APIs](AUTH_API.md) to access the library and assessments. Anonymous development reviewer access and legacy bearer grants have been removed; see [session-only security](SESSION_ONLY_SECURITY.md).

The workspace opens a Django upload form. Enter the company, application, environment and assessment dates, choose a file, and click **Upload and extract facts**. The next page quotes the evidence behind each proposal. Correct the fact values if needed, check the proposals you want to include and confirm your review to run the assessment. Results show the confirmed evidence, missing records and exact indexed rule passage. Saved assessments reopen from the landing page. The regulatory library is available at **/library**.

## Try the upload-to-finding flow

For a guided manual test on Windows, run the following in the project root with the local API running:

~~~powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\try-assessment.ps1
~~~

Press Enter at the file prompt for the [fictional policy PDF](../research/evaluation/C08/manual-test/Access-review-policy.pdf), or enter a path to your own development evidence. The [one-page test guide](../research/evaluation/C08/manual-test/Manual-assessment-test-guide.pdf) gives the prompts and expected result. The runner shows extracted rows and asks you to confirm, edit, or skip the proposed facts. A confirmed run prints its saved report URL.

With the server running, use another PowerShell in the project root. This example uploads the policy-only fictional packet, previews the evidence, and saves a C08 assessment with one reviewer-confirmed fact.

~~~powershell
$python = "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$base = 'http://127.0.0.1:8765/v1'
$packet = 'research/evaluation/C08/packets/development/D02.json'
$doc = Get-Content -Raw $packet | ConvertFrom-Json
$scope = @{entity=$doc.entity; application=$doc.application; environment='production'; start='2026-04-01'; end='2026-06-30'} | ConvertTo-Json
$case = Invoke-RestMethod "$base/assessments" -Method Post -ContentType application/json -Body $scope
$url = "$base/assessments/$($case.id)"
$file = Invoke-RestMethod "$url/evidence?filename=packet.json" -Method Post -ContentType application/octet-stream -InFile $packet
$draft = Invoke-RestMethod "$url/evaluate" -Method Post
$draft.documents | Select-Object filename, seq, status, row_count, passages_to_review
$fact = @{kind='schedule'; version=$file.id; locator='D02-P.1'; at='2026-06-30T00:00:00+01:00'; cadence='quarterly'}
$confirmation = $draft.confirmation_input
$confirmation.facts = @($fact)
$result = Invoke-RestMethod "$url/evaluate" -Method Post -ContentType application/json -Body ($confirmation | ConvertTo-Json -Depth 5)
$result.evidence_found
$result.missing_evidence | Select-Object kind,request
$result.rule_checked.passages.periodic_review | Select-Object source,locator,page,text
$result.findings | Select-Object check,status,message
~~~

The confirmed quarterly schedule produces an evidenced schedule and unknown operation. The result requests the roster and review decisions. It retains the evidence locator, B02 edition hash, paragraph and source URLs. Legal applicability remains pending. Development uses a single actor, so independent sign-off requires a separately configured multi-user instance.

## API contract

Authenticated clients select an active membership with **X-Workspace-ID**. Anonymous development access is removed; old workspace records are preserved without an unauthenticated fallback. The account and workspace flows are described in [AUTH_API.md](AUTH_API.md). All assessment paths below follow **/v1/assessments/{id}**.

| Resource | Operations |
|---|---|
| /v1/library/editions, /v1/library/retrievals, /v1/library/controls | GET the edition inventory, source history including issues, or 29 research control records. |
| /v1/library/search?q=words | GET ranked passage hits with edition title, source tags, provenance status and transcription status. |
| /v1/library/editions/{hash}, /v1/library/editions/{hash}/original | GET metadata and passage IDs, or download the exact archived file. |
| /v1/library/passages/{hash}/{locator} | GET the exact stored page or provision. |
| /v1/library/history/{series}?as_of=YYYY-MM-DD | GET an explicitly mapped provision as of a date. Omit the date to list its history. B02.III.1.1.b and B02.III.1.1.c use the full-compliance date in the B02 cover letter. Other series initially have no dated mapping. |
| /v1/assessments | POST entity, application, environment, start, end and optional control (C08 default, C06, C07, C09, C14, C15 or C17; C06/C07 also require publication_id). GET workspace assessments. |
| /evidence?filename=name | POST original bytes up to 5 MiB. Supports UTF-8 text, CSV, JSON and PDF. Same name and identical latest bytes reuse the version. Changed bytes create a version. Check the returned status and issue. |
| /evidence, /evidence/history, /evidence/{version}, /evidence/{version}/original | GET current versions, history, extracted rows/pages, or original bytes. Scanned customer pages require visual review. Malformed input has a rejected version and a processing issue. |
| /facts/candidates | GET suggested typed CSV/JSON records with matching entity, application, environment and period. Invalid rows carry locators and correction reasons. Free-form text is available for manual confirmation. |
| /facts | GET the latest confirmed fact set. PUT the full revised set with base_revision and all current version IDs in the ordering returned by GET /evidence. Only reviewers may confirm. |
| /runs, /runs/{run} | POST /runs to evaluate the current confirmation. GET run history or the immutable input and findings snapshot. Uploading a replacement requires reconfirmation. Identical runs reuse the stored result. |
| /evaluate | POST after uploading. An empty request previews unconfirmed typed facts, or uses an existing current confirmation. Submit versions, base_revision and reviewed facts together to confirm and save the run atomically. A stale revision or changed input returns HTTP 409. |
| /runs/{run}/report | GET the saved assessment report with pinned source passages, upload versions, row or page excerpts, missing evidence, exceptions and legal-review status. |
| /runs/{run}/review, /audit | POST outcome (accepted or returned) and a reason as a second reviewer. GET access and activity history as a reviewer. |

### Evidence facts

The report identifies the evidence basis in **fact_basis**. A draft carries **unconfirmed_candidates** and a null run ID. Typed records can supply candidate facts. Free-form files supply extracted pages or lines, and **passages_to_review** highlights possible schedule wording for a reviewer. Inspect **rows_url** for the full extraction or visually inspect a scanned PDF before confirming a page citation. Missing evidence means a requested item is unestablished by the facts used. Superseding an upload does not change an earlier run’s evidence citations.

**GET /facts/candidates** now also proposes review schedules and explicit licence statements from extracted prose in PDF, TXT and JSON exhibit text. All supported typed CSV/JSON fact kinds continue to work. The response includes **proposals**, each with its fact, evidence version, page or row locator, exact excerpt, extraction method, extractor version and uncertainty notes. Schedules with contradictory cadences remain separate proposals with a conflict notice. Negated, historical, draft and instruction-like sentences are skipped by the conservative text matcher. This first extractor recognises explicit wording and can miss valid paraphrases.

The prose extractor suggests the assessment end date as an applicability date and flags it for correction. It requires human review of entity, application, environment and period. A proposal does not confirm a fact or create an assessment run. **POST /evaluate** includes the same details as **fact_proposals** and offers **confirmation_input**. Remove or correct unsupported facts before submitting that object to confirm and run. The manual tester displays the backend proposals and their quoted passages. The supplied PDF has no prefilled schedule in the tester.

Extractor **c08-text/2** also reads explicit access-review records in the [complete review PDF](../research/evaluation/C08/manual-test/Complete-access-review.pdf). It recognises a full-population export timestamp and count, the account/role/permission table, a dated reviewer statement with its decision table, a closed removal ticket, and an effective-access observation. Event timestamps come from the evidence text and are interpreted in Africa/Lagos time, flagged for review. Each table row proposal includes its quoted row and supporting date or reviewer context on the same page. Other layouts, paraphrases and scanned pages can still require manual fact entry. Every proposal requires confirmation.

A library operator can record a dated revision with **python manage.py library record-revision entry.json**. The JSON object contains series, start_date, passage_id, date_basis (another indexed passage ID), recorded_by and rationale. Verify both passages against the original beforehand. A new edition can revise one series while others retain their earlier references. A C08 run spanning a change or selecting a different provision than its implemented check is returned for review. Prior run snapshots stay accessible.

Each fact carries kind, version, locator and an offset-aware timestamp in **at**. Confirm that the cited row supports the fact for this entity, application, environment and period. For a standing policy, use the date in the assessment period on which you confirm the policy applied. For grants, decisions, role events and effective changes, use the evidenced event or observation time. A historical policy date alone does not establish that it applied in the assessed period. Leave an uncertain fact out and record the missing support during review.

| Kind | Additional fields |
|---|---|
| licence, schedule | class or cadence respectively |
| full_roster | pair_count, the confirmed number of distinct account-permission pairs in the full snapshot |
| grant | account, permission, same snapshot time as full_roster |
| decision | account, permission, action (retain or remove), reason, reviewer |
| effective_state | account, permission, state (present or absent) |
| ticket_closed, role_ended | account, permission |
| review_skipped | reason, supported by an affirmative record |

A JSON array or a CSV with these fields plus entity, application and environment can be imported for confirmation. The service assigns the evidence version and row locator itself. Missing confirmation blocks a run. Confirming a packet with zero supported facts produces unknown evidence findings. A closed ticket alone cannot establish effective removal.

## Verification

The [C02 processing records and privacy-retention API](C02_PROCESSING_API.md) adds three independent requirement scopes reusing approved processing-register inputs: records, schedules and selected cohort/copy handling. Proposals cite original files; human confirmation remains mandatory. Disposal and preservation are counted separately. Published sources, scoped grants, jobs, remediation, lifecycle, packs and holds retain their review/history boundaries. Run **python manage.py test tests.test_c02_processing --noinput**. Eight catalogue controls are executable; 21 remain. No pages or automatic customer deletion were added.

The [C02 processing records and privacy-retention API](C02_PROCESSING_API.md) adds three independent requirement scopes reusing approved processing-register inputs: records, schedules and selected cohort/copy handling. Proposals cite original files; human confirmation remains mandatory. Disposal and preservation are counted separately. Published sources, scoped grants, jobs, remediation, lifecycle, packs and holds retain their review/history boundaries. Run **python manage.py test tests.test_c02_processing --noinput**. Eight catalogue controls are executable; 21 remain. No pages or automatic customer deletion were added.

The [versioned document drafting API](DOCUMENT_DRAFTING_API.md) adds independently reviewed templates, cited customer-input versions, deterministic privacy-policy/register/breach-plan drafts and independent final approval. Final ZIP downloads contain text, JSON, provenance and hashes and recheck current support and permissions. Retention, workspace exports and recovery account for retained document records. Run **python manage.py test tests.test_document_drafting tests.test_recovery --noinput**. No templates or customer statements are automatically approved; no pages were added.

The [versioned document drafting API](DOCUMENT_DRAFTING_API.md) adds independently reviewed templates, cited customer-input versions, deterministic privacy-policy/register/breach-plan drafts and independent final approval. Final ZIP downloads contain text, JSON, provenance and hashes and recheck current support and permissions. Retention, workspace exports and recovery account for retained document records. Run **python manage.py test tests.test_document_drafting tests.test_recovery --noinput**. No templates or customer statements are automatically approved; no pages were added.

The [control-status lifecycle API](CONTROL_LIFECYCLE_API.md) adds named human transitions, guarded Met approval, reviewed expiry dates, support invalidation and immutable history. Summaries, reports, grants, exports and recovery preserve these separate decisions. Run **python manage.py test tests.test_control_lifecycle tests.test_recovery --noinput**. Combined manual testing and legal applicability review remain deferred.

The [first NDPA/GAID milestone](NDPA_GAID_MILESTONE_1_API.md) adds independently reviewed source publication and publication-pinned C06 registration/C07 audit-return workflows. It separates UHL/EHL CAR, OHL annual renewal, audit completion and human-reviewed deadlines. No source is automatically approved; authorised library roles, MFA and independent publication review are required. Run **python manage.py test tests.test_privacy_milestone**. [Fictional packets](../research/evaluation/privacy-milestone-1/README.md) support later manual testing.

The [shared evidence and workspace summary API](SHARED_EVIDENCE_API.md) links immutable originals to separate source-bound requirements, preserving independent facts, assessment decisions and evidence assertion reviews. Filtered summaries reconcile to visible requirements. Source/recipient permissions, job input changes, holds, exports and recovery include shared references. Run **python manage.py test tests.test_shared_compliance tests.test_recovery --noinput**. Evidence support does not set Met or approve legal applicability.

The [shared evidence and workspace summary API](SHARED_EVIDENCE_API.md) links immutable originals to separate source-bound requirements, preserving independent facts, assessment decisions and evidence assertion reviews. Filtered summaries reconcile to visible requirements. Source/recipient permissions, job input changes, holds, exports and recovery include shared references. Run **python manage.py test tests.test_shared_compliance tests.test_recovery --noinput**. Evidence support does not set Met or approve legal applicability.

The [second related control batch](CONTROL_BATCH_2_API.md) adds C14 vulnerability assurance and C15 pre-deployment risk/sign-off checks. All five executable controls share intake, planning, queue and report dispatch through the control registry. Licence applicability remains pending legal review. Run **python manage.py test tests.test_assurance_controls**. [Fictional samples](../research/evaluation/assurance-batch-2/README.md) are ready for later manual testing.

The [first related control batch](CONTROL_BATCH_1_API.md) adds C09 authentication and C17 privileged-log evidence checks alongside C08. The document reviews all remaining catalogue controls, defines supported fact schemas and explains the source and legal-review limits. New controls use CSV/JSON proposals or reviewer-transcribed PDF/TXT citations; arbitrary PDF prose inference is not implemented for them. Run **python manage.py test tests.test_iam_controls**. Combined manual testing remains deferred.

The [partner/DPCO and customer-approved support API](ACCESS_GRANTS_API.md) adds explicit, MFA-backed, expiring access grants with capability/resource scope, independent customer support approval and customer-visible access history. Grants are checked across APIs, downloads and delegated jobs; closure/recovery revoke them. Run **python manage.py test tests.test_access_grants**. Combined manual testing remains deferred.

The [security hardening API](SECURITY_API.md) adds authenticator MFA, hashed single-use recovery codes, recent session-bound authentication for sensitive actions, API quotas and scoped security history. Run **python manage.py test tests.test_security** and **python manage.py check_security_config**. Production mode requires privileged MFA; existing development accounts are not automatically enrolled. Combined manual testing remains deferred.

The [operational monitoring and incident API](OPERATIONS_API.md) adds health/readiness, operator status/worker/alert APIs, correlated JSON logs and journalled platform/workspace pauses. Run **python manage.py monitor_operations** to observe dependencies and reconcile alerts; **python manage.py process_jobs --watch** now records heartbeats. Run **python manage.py test tests.test_monitoring**. Combined manual testing remains deferred.

The [backup and disaster-recovery commands/API](RECOVERY_API.md) add coordinated database/private-file snapshots, operator-only history, an independent protection journal and isolated restore preparation/checks. Restore reconciliation carries forward deletion and workspace closure, preserves holds and disables stale credentials and processing. Run **python manage.py backup_platform --reason "Development checkpoint"** and **python manage.py test tests.test_recovery**. Live deployment cutover and combined manual testing remain separate operator steps.

The [workspace offboarding API](OFFBOARDING_API.md) adds owner-controlled closing/closed states, private workspace exports, operational shutdown, exact-export acknowledgement and hold-aware cleanup through the existing retention previews/purge jobs. Run **python manage.py test tests.test_offboarding** for API-only lifecycle and cleanup tests. Existing workspaces stay active after migration; combined manual testing remains deferred.

The [retention API](RETENTION_API.md) adds disabled-by-default policy revisions, preservation holds, dependency-aware deletion previews and owner/admin purge jobs. Purges journal file deletion and clear extracted text/legacy binary copies while retaining disclosed audit facts and snapshots. Run **python manage.py test tests.test_retention** for hold, permission, interruption and recovery tests. No existing workspace content is purged automatically.

The [private-storage API](PRIVATE_STORAGE_API.md) provides workspace-bound files, scanner quarantine, security holds, queued rescans and permission-checked downloads. Run **python manage.py test tests.test_private_storage** for security-boundary tests. Historical bytes can be copied non-destructively with **python manage.py migrate_private_documents** and require a clean scan before downloads resume.

The [background-job API and worker](JOBS_API.md) add asynchronous evidence intake, pinned assessment runs and approved audit-pack generation, with status/health endpoints, retries, idempotency keys and recoverable worker leases. Start the worker with **python manage.py process_jobs --watch**, or process a batch with **python manage.py process_jobs --once**. Run **python manage.py test tests.test_jobs** for queue and processing regression tests. Combined manual testing remains deferred.

The [reporting and audit-pack API](REPORTING_API.md) saves scoped report snapshots, records independent release approval and exports ZIPs containing pinned evidence, sources, remediation history and a SHA-256 manifest. Download grants can expire or be revoked; withdrawal blocks future downloads. Run **python manage.py test tests.test_reporting** for backend coverage. Combined manual testing remains a later step.

The [notification API and reminder jobs](NOTIFICATIONS_API.md) add private workspace inboxes, remediation lifecycle notices, due-soon/due-today/overdue reminders, and an opt-in email outbox. Run **python manage.py test tests.test_notifications** for backend tests. Generate reminders with **python manage.py remind_deadlines**; dispatch opted-in emails separately with **python manage.py dispatch_notifications**. Automatic periodic execution requires a deployment scheduler.

The [remediation and retesting API](REMEDIATION_API.md) turns a saved assessment's missing evidence into assigned tasks with deadlines, reviewed fix submissions and linked deterministic retests. It preserves the original assessment and task history, supports later-period retest assessments, and requires a successful retest plus independent fix approval before closure. Run **python manage.py test tests.test_remediation** for its API-only workflow and permission tests.

The [compliance planning API](PLANNING_API.md) manages versioned company and licence scope, chosen controls, owners, schedules, evidence requests and source-specific applicability reviews. It uses the authenticated workspace API and requires an owner to authorise applicability reviewers explicitly.

### Organisation profiles and licence verification

Use **/v1/organisations** for company records. Authenticated clients select a workspace using **X-Workspace-ID**. Development also requires account sessions, verified email and active membership. All write requests accept JSON. Profile and licence submissions are versioned independently.

| Method and path | Purpose |
|---|---|
| GET or POST /v1/organisations | List workspace companies or create a draft profile. |
| GET or PUT /v1/organisations/{id} | Read the latest profile or save a complete replacement with base_revision. |
| GET /v1/organisations/{id}/history | Read all profile revisions and their verification decisions. |
| POST /v1/organisations/{id}/submit | Submit the given revision for verification. Repeat submission before review is safe. |
| POST /v1/organisations/{id}/review | Reviewer records verified, returned or rejected with revision and reason. |
| GET or POST /v1/organisations/{id}/licences | List the company’s licences or create a licence draft. |
| GET or PUT /v1/organisations/{id}/licences/{licence} | Read the latest licence version or replace it with base_revision. |
| GET /v1/organisations/{id}/licences/{licence}/history | Read licence revisions and decisions. |
| POST /v1/organisations/{id}/licences/{licence}/submit | Submit a licence revision. |
| POST /v1/organisations/{id}/licences/{licence}/review | Record a human licence verification decision. |

Create a company from PowerShell while the Django server is running:

~~~powershell
$base = 'http://127.0.0.1:8765/v1/organisations'
$profile = @{
  legal_name = 'Fictional Ledger Ltd'
  registration_number = 'TEST-RC-001'
  country = 'Nigeria'
  registered_address = '1 Fictional Street, Lagos'
  business_activities = 'Payment services'
  contact_name = 'Test representative'
  contact_email = 'contact@example.com'
  representative_authority = 'Director authorised by a fictional board resolution'
}
$company = Invoke-RestMethod $base -Method Post -ContentType application/json -Body ($profile | ConvertTo-Json)
$url = "$base/$($company.id)"
Invoke-RestMethod "$url/submit" -Method Post -ContentType application/json -Body '{"revision":1}'
Invoke-RestMethod "$url/history"
~~~

Licence creation accepts **issuer**, **licence_class**, **identifier**, **activities**, **valid_from** and optional **valid_until** in ISO date format. A replacement profile or licence requires all its details plus **base_revision**. It starts a new draft and leaves the earlier decision in history. Reviewing a stale or already reviewed version returns HTTP 409. Invalid details return HTTP 400. Workspace access requires an authenticated session and an active native membership or approved delegated access grant.

A review body contains **revision**, **outcome**, **reason**, and **sources**. A verified decision requires at least one source containing **url** (HTTPS), **description** and **checked_on** (ISO date). The API records the human reviewer’s assertion about sources actually checked. It does not automatically contact a regulator or verify a website. A contributor member can submit records, while an authorised reviewer member is required to verify them. Every licence response retains **applicability: confirm by licence** and **legal_review: pending**. These records do not automatically change earlier C08 assessments.

Run the organisation API tests independently with **.\.venv\Scripts\python.exe manage.py test tests.test_organisations**.

Run **.\.venv\Scripts\python.exe manage.py test**. The suite starts an actual loopback HTTP server with a temporary database and exercises the six development packets, document formats, typed import, fact revisions, cross-workspace denial, historical downloads, independent sign-off and repeatable runs. The held-out packets are reserved. The tests supply reviewer transcriptions of fictional exhibit rows. They evaluate deterministic decisions, not automated interpretation of free-form prose.

# Customer-requested operational workflows

New API-only [historical evidence search, privacy operations and regulatory watches](CUSTOMER_OPERATIONS_API.md) extend the existing evidence, review, reminder and export workflows. See the coverage matrix and deployment limits before using these with real records.


# External auditor workflows

[Document-by-document review, quarantined DPCO returns and customer-triaged advisory tasks](AUDITOR_WORKFLOWS_API.md) extend the existing signed handoff without changing old grants or the original signed ZIP. Review the access, retention and restore rules before using real dossiers.

# Content review and audit delivery

[Bounded content-risk checks, reviewed redacted derivatives, email-first DPCO invitations, client portfolios and readable audit outputs](RISK_EMAIL_READABLE_API.md) reuse the existing security and evidence workflows. Detector coverage and legal/professional wording limits remain explicit.
