# Screen-to-backend gap review

Reviewed 14 December 2026 against the supplied `Project.pdf`, the current Next.js components, Django routes/models/services and existing API documentation. This is a code/design analysis, not a live authenticated acceptance test or legal review. No application behavior, customer records, mappings or permissions were changed. The full backend suite and combined manual testing were not run.

## Main finding

The backend already supports the core evidence-to-assessment-to-remediation workflow and actual detached signatures. The PDF describes additional audit-cycle, ingestion, auditor-review and post-filing workflows. The current frontend exposes the principal pages and existing contracts; it does not complete every deeper workflow drawn inside those pages. The external portal now includes the BA06–BA08 document-review, returned-deliverable and recommendation workflows described below; embedded document previews and combined live acceptance remain separate work.

## Existing capabilities to reuse

- Accounts, verification, session/CSRF protection, MFA/re-authentication, roles, workspace isolation, scoped external grants and audit history.
- Organisation/licence revisions and verification; plans, explicit source selection and qualified human applicability decisions.
- Source-bound requirements, separate evidence reviews, human lifecycle decisions, deterministic assessments, proposals/citations and explicit fact confirmation.
- Historical evidence metadata, original versions/hashes, quarantine/scanning, permission-checked downloads and collector bundle processing.
- Owned remediation tasks, deadlines, immutable fix submissions, retests, independent closure and notifications/outboxes.
- Reviewed templates and deterministic drafting, privacy registers, C03/C04/C11 evidence workflows.
- Approved historical snapshots, private ZIP exports, Ed25519 challenge/response signatures and report-only external countersignatures.
- Storage adapters, holds, controlled purge, offboarding, local coordinated recovery and operational controls.

These are existing foundations, not new rebuild tasks. Their implementation does not establish deployed encryption, live email/scanner operation, legal approval or regulator acceptance.

## Backend additions and integration corrections

### BA01 — P0: External engagement context and navigation

**Completed 14 December 2026:** [reviewer-owned engagement context](ENGAGEMENT_CONTEXT_API.md), own-grant navigation pointers, a safe invitation deep link and portal wiring now resolve the bound dossier without manual IDs. The original finding below is retained as review history; no wider DPCO review/upload permissions were added.

- [x] Return authorised engagement context to its intended reviewer: workspace/company display name, report ID, handoff ID, internal signature reference, grant status/expiry and permitted next actions.
- [x] Let the reviewer open the exact dossier without parsing the human-readable grant reference or typing missing UUIDs.
- [x] Provide a safe authenticated frontend deep link in the invitation and make its expiry/status clear.
- [x] Add contract tests joining actual invitation content, grantee reads, acceptance and countersigning prerequisites.

**Original integration defect (now fixed):** `ExternalPortal` required a handoff ID; own-grant APIs exposed no structured report/handoff binding and the invitation email supplied only a grant reference/expiry. The missing reviewer-owned context is now implemented, and a targeted backend test follows actual email content through context, acceptance, original ZIP download and countersigning without manually supplied dossier IDs.

Reuse `DPCOHandoff`, its existing report/signature/grant bindings and current acceptance/expiry/MFA gates. Metadata disclosure must be specific to the intended grantee and allowed invitation state. A deep link is navigation, never an anonymous document-access credential.

Evidence: [grant summary and grantee APIs](access_grants.py), [handoff data and invitation dispatcher](signatures.py), [external portal](../frontend/src/components/console/reports.tsx).

### BA02 — P1: First-class audit cycles and guided workspace setup

- [x] Create workspace-scoped audit cycles with explicit names, start/end dates and lifecycle/history.
- [x] Associate plans, assessments, exact evidence versions and reports with cycles, preserving original periods, source decisions and immutable report snapshots. Scope requirements through linked assessments without combining their decisions.
- [x] Supply cycle-filtered collections and compliance summaries; never silently carry forward Met decisions or legal applicability.
- [x] Supply reviewed carry-forward proposals and guided onboarding prerequisites.
- [x] Support reviewer-confirmed bulk owner assignment with revision checks and an audit trail.
- [x] Expose enough published source/control/binding metadata to guide setup without users entering opaque IDs or raw JSON.

The shared audit-cycle backend is implemented with revision-checked lifecycle/history and explicit version-pinned associations. Reports can capture selected cycle context in their immutable snapshot, and older signed reports can be associated without rewriting their signatures. Guided setup discovery, independently reviewed carry-forward proposals and atomic bulk owner assignment now reuse existing validators. Old Met and legal applicability decisions are never copied. See [preparation API](CYCLE_PREPARATION_API.md). The shared FY selector and guided setup screens still need frontend wiring.

Evidence: [audit-cycle API contract](AUDIT_CYCLES_API.md), [cycle service](audit_cycles.py), [workspace and plan models](models.py), [compliance filtering/summary](compliance.py), [report snapshots](reporting.py).

### BA03 — P1: Bulk evidence intake and persistent reviewable pre-check results

- [x] Add browser-friendly multi-file upload sessions: per-file target control/assessment and period, individual status/issues, idempotency and partial-success receipts.
- [x] Reuse existing blob quarantine, processing jobs, duplicate prevention and collector protocol; do not create an unchecked ZIP extraction or alternative upload path.
- [x] Persist structured intake observations for format, integrity, duplicate identity, extraction, scope/period mismatch and independent human content review.
- [x] Add reviewed display/download naming derived from period/control/document metadata without changing original bytes, original filename history or signed archive paths.

The API now supports bounded manifests, resumable independent per-file uploads, durable partial-success receipts, explicit pre-check refreshes and independent intake/naming reviews. It reuses the existing queue/scanner and preserves collector parent provenance when duplicate bytes are reused. The Evidence vault frontend is wired for batch creation/resume, per-file targets/periods, processing/pending-upload retries, status polling, original downloads, pre-check refreshes and independent intake/naming review. Targeted browser tests use fictional API fixtures; combined live acceptance remains pending. Deduplication remains scoped to the existing assessment/filename/latest digest; no global or cross-tenant deduplication is claimed. Pre-check scope/date observations are bounded typed-record checks, not proof that the whole document satisfies a control. Additional formats and OCR are covered by the completed BA04 milestone below.

Evidence: [bulk intake API contract](BULK_EVIDENCE_INTAKE_API.md), [batch service](bulk_intake.py), [jobs](jobs.py), [collector protocol](collectors.py), [metadata catalogue](evidence_catalogue.py).

### BA04 — P1 if the design's advertised formats are retained: DOCX/XLSX/image support and OCR

- [x] Add bounded, isolated extractors for DOCX/XLSX and PNG/JPG; define stable paragraph/sheet/cell/page locators.
- [x] Add a non-AI OCR path for scanned/image-only PDFs and images, recording extraction method and review uncertainty.
- [x] Keep malware scanning before parsing, resource/time limits, original provenance, locator validation and human fact confirmation.
- [x] Add tests for malformed archives/images, decompression limits, formulas/macros, parser failures and scanned documents with no reliable text.

The extra formats and English Tesseract OCR are implemented across the existing queued, bulk and collector intake paths, with per-version extraction provenance. Both frontend pickers advertise the new types and batch receipts show methods/warnings. OCR output remains subject to visual review; unavailable OCR is retryable. Formula workbooks require a verified values-only copy; macros/embedded objects/external workbook resources are rejected. Embedded DOCX images, complex layout/handwriting/multilingual recognition and incomplete native PDF text layers remain explicit limits. No AI analyst work is resumed, and combined live acceptance remains pending.

Evidence: [format/OCR contract and limits](DOCUMENT_FORMATS_API.md), [isolated parsers](document_rows.py), [accepted file types and extraction](evidence.py), [PDF extraction](pdf_rows.py), [scanner adapters](scanning.py).

### BA05 — P1: Content-risk observations and redaction workflow

- [x] Decide the supported deterministic pre-checks for sensitive-data exposure and suspicious embedded instructions; record observations, source locations and rule versions.
- [x] Provide human triage and separately authored redacted derivative versions, with parent/original provenance and permission-checked previews/downloads.
- [x] Recheck what is allowed into an external audit handoff, including any new returned document types.

Implemented: bounded versioned text-pattern observations, masked findings with exact locators/ranges, independent human triage, separately stored redacted TXT derivatives and source-lineage approvals. External sharing checks unresolved risks. Holds, purge dependencies, offboarding and restore include these records. Embedded images/layout are not redacted; no comprehensive PII-free or general prompt-injection/firewall guarantee is made. AI remains deferred. See [scope and API contract](RISK_EMAIL_READABLE_API.md).

Evidence: [scanner](scanning.py), [evidence validation](evidence.py), [analyst grounding](analyst_grounding.py), [external grant restrictions](signatures.py).

### BA06 — P1: Document-by-document external audit review

- [x] Add report-bound artifact inventory/detail access derived from the signed snapshot and verified ZIP manifest.
- [x] Add auditor comments and independent per-artifact states such as pending, verified and clarification requested.
- [x] Notify the customer of review questions and retain the exact document/version/hash, author and history.
- [x] Add engagement-level return/request-changes and resubmission rules without rewriting the original signed archive or old review decisions.
- [x] Define which unresolved review items block final countersigning.

Implemented: exact signed-manifest artifact downloads, comments, Verified/Flagged/clarification decisions, explicit customer-shared replacement history and a completed-review receipt bound into new countersignatures. Downloads support inspection; an embedded document preview remains separate frontend work. A ZIP download alone is never recorded as artifact verification.

New artifact access must preserve the report-only fence: do not broadly grant standalone evidence or assessment access. Customer-native report review, requirement evidence review and fix review remain distinct records.

Evidence: [signature and handoff models](models.py), [report-scoped signing](signatures.py), [delegation checks](delegation.py).

### BA07 — P1: Post-filing deliverables and filing-evidence register

- [x] Let the specifically authorised external engagement submit returned deliverables through quarantine: filing receipt, final audit report, remediation/gap plan and registration certificate where applicable.
- [x] Store deliverable type, applicability/absence explanation, issuer-provided reference, period, author, version/hash and timestamps.
- [x] Provide customer review, permission-checked download, retained history, notifications and an archive linked to the engagement/cycle.
- [x] Record filing as a separately evidenced human assertion. A countersignature or file upload must not automatically mark a regulatory filing accepted.
- [x] Cover these records in scopes, audit packs, retention/holds, purge previews, offboarding exports and recovery.

Implemented: four typed, versioned returned originals or explicit absences, narrow opt-in engagement upload authority, quarantine/jobs, customer acceptance, separately evidenced filing assertions, searchable register and immutable return manifests. Existing grants do not acquire new capabilities. See [API contract and safeguards](AUDITOR_WORKFLOWS_API.md).

Preserve the original customer ZIP and its signature. Returned artifacts need their own immutable manifest/bundle and, if required, a separately defined signing statement. Never append files to an already signed ZIP. Store real regulator/issuer certificates rather than manufacturing an official credential.

Evidence: [handoff models](models.py), [handoff permissions](signatures.py), [original pack immutability](AUDIT_SIGNING_API.md), [private storage contract](PRIVATE_STORAGE_API.md).

### BA08 — P1 after BA06/BA07: External recommendations into remediation

- [x] Store source-linked external recommendations separately from deterministic assessment findings.
- [x] Let an authorised customer triage recommendations and idempotently create/link owned tasks with deadlines and retained source references.
- [x] Keep existing saved-gap tasks' assessment baseline, retest and independent closure protections intact.

Implemented: source-linked proposals, idempotent native-customer triage, owned advisory tasks/deadlines, optional links to saved-gap tasks, current-evidence fix submission, independent human closure, history and deadline reminders. Advisory task closure does not generate a deterministic retest, set Met or resolve legal applicability. Existing saved-assessment remediation contracts remain intact.

Evidence: [remediation generation and retesting](remediation.py), [task model](models.py).

### BA09 — P2: Email-first external invitations and portfolio convenience

- [x] Invite an email address without making the customer look up a numeric account ID; bind acceptance to the correct verified account, customer approval and MFA.
- [x] Preserve generic responses that do not enumerate accounts; support expiry/revocation/resend with delivery audit and deduplication.
- [x] Provide a scoped multi-client portfolio read model with company/cycle/report/review states and counts.

Implemented: non-enumerating email invitations for registered or unregistered recipients, verified-email/MFA acceptance into existing narrow handoffs, current-authority rechecks, expiry/revocation/resend audit and retry deduplication. A scoped multi-client portfolio exposes review work only within accepted scopes. Delivery uses the existing configurable outbox; provider selection and real delivery acceptance remain deferred. See [API contract](RISK_EMAIL_READABLE_API.md).

Evidence: [handoff creation](signatures.py), [grantee listing](access_grants.py), [invitation outbox](models.py).

### BA10 — P2 / professional-scope decision: Human-readable audit output and attestation register

- [x] Generate a readable report/cover/attestation artifact from the approved snapshot, with exact scope, limitations, signatories and proof references.
- [x] Provide a searchable historical filing/attestation/deliverable register once BA02/BA07 exist.
- [ ] Obtain professional review of wording such as “statutory seal”, “approved filing”, “accredited” and “compliance certificate”.

Implemented: readable PDF reports and attestation/proof-reference covers from approved sources, plus a searchable customer audit/proof/filing register. Original ZIPs and detached proofs stay separate. The PDFs explicitly disclaim official regulator certification, embedded PDF signatures, trusted timestamps and automatic accreditation/filing acceptance. Professional wording review remains pending. See [API contract](RISK_EMAIL_READABLE_API.md).

Evidence: [report generation](reporting.py), [signing contract](AUDIT_SIGNING_API.md), [draft export formats](DOCUMENT_DRAFTING_API.md).

## Existing backend work that mainly needs frontend wiring

| Screen need | Existing backend | Remaining work |
| --- | --- | --- |
| Dashboard totals | `/v1/compliance/summary` calculates reconciled counts over visible filtered requirements | Use its aggregate counts instead of the frontend's first-100-record calculation. New cycle-scoped metrics depend on BA02; do not invent a legal-compliance percentage. |
| Rich evidence filters | Catalogue supports category, tag, control, entity, application, periods, current/history and pagination | Expose the existing filters and build readable source/citation selectors. Full-text document-body search is a separate optional feature. |
| Document drafting | Reviewed templates, versioned inputs/drafts, final human approval and export APIs | Add its frontend workflow. AI drafting and DOCX/PDF final rendering are separate pending extensions. |
| Account recovery/security | Password-reset request/confirmation, session revocation, MFA recovery and related APIs | Finish the relevant account-management UI; account recovery does not require a new auth system. |
| Reviewer decisions and history | Assessment review, requirement review, Met lifecycle decisions, fixes and audit history | Complete any missing controls and meaningful forms without merging their separate decisions. |
| Workers, scanners and email | Processing workers, ClamAV/clamd adapters, reminder sweeps and email dispatch commands | Configure/run and verify them in the chosen environment. A queued job/outbox row does not prove execution/delivery. Local verification email currently goes to the console backend. |
| External signing | Real Ed25519 signatures and report-only countersignatures | BA01 plus more usable key-custody UX; do not rebuild cryptography or use a typed-name substitute. |

## Design corrections required before treating the mockups as product truth

1. **Control identifiers differ.** Current catalogue: C01 entity/service perimeter, C02 privacy inventory/retention, C03 high-risk processing, C04 processor governance, C06 designation/registration, C07 privacy audit/return, C08 identity/access review, C09 strong authentication, C11 incident response, C12 restore/continuity. The PDF uses some of these IDs differently, including DPO/access/CAR labels. Render canonical server IDs/titles and reviewed aliases; do not silently remap regulatory sources to match the artwork.
2. **Document present, evidence supported, control Met, report approved, signed, filed and accepted are distinct states.** Additional filing/review states need real supporting records.
3. **AI pre-check, PII screening, accreditation, delivery and production encryption claims require their own verified implementation.** Neither mockup labels nor frontend fixture tests establish them.
4. **Old checklist entries are stale regarding frontend/signing UI.** Principal frontend pages and a basic signing interface now exist. Their existence does not complete the deeper auditor-review/deliverable workflow or live authenticated acceptance.

## Recommended implementation order

1. BA01: completed; the real invitation-to-dossier context contract is covered by targeted backend and frontend tests.
2. BA02: shared audit cycles and guided setup, then connect existing summary APIs properly.
3. BA03/BA04: bulk intake and the required document formats; keep original integrity and bounded processing.
4. BA06: external artifact review and clarification requests.
5. BA07/BA08: returned deliverables, evidenced filing history and customer-triaged remediation.
6. BA05/BA09/BA10: prioritise based on sensitive-data sharing needs, reviewer onboarding and professional output requirements. Content-risk/redaction requirements must be resolved before any new external sharing that depends on them.

Version 2 regulatory discovery/edition comparison/relevance/follow-up automation, AI analyst work, provider choice, the full backend suite and combined manual testing remain deferred. Production protection and professional applicability review remain launch prerequisites, not completed claims.
