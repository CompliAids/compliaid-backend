# CompliAid architecture review

Source inspection: 15 December 2026. This supersedes the historical manual handoff for current architecture. Verification receipts are tracked separately; source inspection is not deployed acceptance.

## Repositories and runtime

`D:\cyber` is the Django repository. `frontend/` is a separate nested Git repository and is ignored by the root repository; deliver changes to both repositories separately. Initial status was clean except the root's previously created untracked handoff. No remote Git writes or deployment were performed.

Backend: Django 5.2.20/Python virtual environment (security patch from 5.2.19 during this review), session authentication, SQLite configured through `COMPLIANCE_DB`, private local storage with pluggable adapters, durable database jobs and an explicitly started worker. Architecture proposals mentioning PostgreSQL or an identity vendor are proposals, not the implemented runtime. The SQL adapter/importer and recovery paths are SQLite-specific; do not change only ENGINE to claim PostgreSQL compatibility.

Frontend: Next.js 16.5.1 App Router, React 19.3.1, TypeScript, CSS, local fonts and PDF.js. Browser requests use same-origin `/v1/` paths. `next.config.mjs` forwards to a fixed server-only HTTPS or loopback backend origin. Rebuild/restart as appropriate when changing origin configuration. No second frontend framework was introduced.

## Identity and authority

`accounts.py`, `mfa.py`, `security.py`, `security_middleware.py`, `workspaces.py`, `middleware.py` and `delegation.py` own identity, proof/session assurance, tenant context, quotas and delegated authority. Django HttpOnly session cookies carry credentials. Mutations fetch fresh CSRF tokens. `X-Workspace-ID` selects a requested tenant and grants no authority. Report-scoped external requests also use `X-Access-Grant-ID` and are revalidated.

Company and standalone `external_dpco` profiles share password/verification/MFA infrastructure but have distinct product areas and authority. External profiles cannot create/join native workspaces; company profiles cannot switch identity into external review. Explicit legacy enrolment remains narrowly guarded. Owner/admin/reviewer/contributor/viewer and applicability-review permission are separate gates. MFA, recent reauthentication, review independence, record freshness, revoked memberships and expired grants remain server-owned.

Runtime settings reject anonymous-access flags and legacy bearer credentials. Historical handoff references to `COMPLIANCE_AUTH_REQUIRED=0` are obsolete. `DEBUG=False`; production requires stable configured application/MFA keys and secure cookies. Production proxy trust is opt-in with validated trusted networks.

## Controls and assessments

`control_registry.py`, `rules.py`, the specialised rule modules, `catalogue_contracts.py` and `catalogue_rules.py` define all 29 bounded control contracts. C08 remains the dedicated access-review contract; specialised modules cover C02 processing, C03 DPIA, C04 processors, C06/C07 privacy workflows, C09/C17 IAM, C10/C26 security, C11 privacy incidents, C12/C27 continuity and C14/C15 assurance. The remaining 14 control IDs use explicit separate catalogue requirement contracts.

The public research catalogue is imported into database Control/Edition/Passage records. `views.control_catalogue()` combines those records with actual execution availability, publication prerequisites, requirement keys and evidence contracts. Operational selectors use returned IDs directly. Historical prototype C-04 meant access review; backend C04 means processor compliance. Historical C-08 meant breach notification; access-review API identity is C08. No alias coercion layer is necessary or added. The stale landing access-review reference was corrected to C08.

`service.py` validates case/control scope, stores evidence versions and confirmations, and creates append-only run snapshots. `reports.py` preserves source-linked findings, proposed facts and missing-evidence requests. `views.py` wraps transactions, errors and access audit. Published source requirements and control-specific approved document inputs are enforced before supported assessment creation. Executable does not mean legally applicable or professionally approved.

## Evidence pipeline

Single upload and bulk intake preserve original bytes and hashes. `private_storage.py`, `storage_backends.py`, `scanning.py`, `jobs.py`, `bulk_intake.py` and `evidence.py` enforce quarantine, scanning, file validation, extraction, immutable versions and processing. Bounded Office parsing and configured OCR support PDF/TXT/CSV/JSON/DOCX/XLSX/PNG/JPG/JPEG. Scanner failure cannot release evidence. Extraction results are candidates, not confirmed facts.

`proposals.py`, rule schemas and source locators bind human-confirmed facts to exact evidence versions, entity, application, environment and period. `content_risk.py` supplies bounded extracted-text observations and independently approved derivatives; it does not establish comprehensive PII detection, safe arbitrary instructions, or visual document redaction. `shared_evidence.py` and `compliance.py` preserve distinct recipient requirements and evidence assertions. Originals and signed archives are not rewritten by labels, replacements or derivatives.

## Planning and remediation

`planning.py` pins source, company/licence and item revisions. Human applicability review requires its explicit permission. `compliance.py` and `control_lifecycle.py` keep requirement evidence review, technical result, lifecycle status and legal applicability separate.

`remediation.py` generates deduplicated tasks from saved confirmed findings, assigns owners/deadlines, records comments, pins fix evidence and creates deterministic retests. Acceptance requires current resolved retest and independence from fix submitter/new uploaders. Stale evidence/fact revisions invalidate acceptance; returning and reopening preserve history. Advisory auditor tasks in `auditor.py` have a distinct human closure path and cannot manufacture assessment outcomes.

## Audit and external reviewer flow

`reporting.py` freezes immutable snapshots, excludes involved actors from release approval, creates ZIP manifests and rechecks current permission at download. `signatures.py` and `signature_format.py` verify session-bound challenges signed using signer-held private keys. `scripts/audit_signing_client.py` is the offline signer; private signing keys are never server credentials.

`email_engagements.py`, `access_grants.py`, `engagement_context.py`, `audit_cycles.py`, `cycle_preparation.py`, `auditor.py` and `readable_audits.py` implement scoped email-first invitations, portfolio/dossier context, exact artifacts and replacement inspection, explicit completion, countersigning, quarantined returned originals, customer review, return manifests and advisory tasks. Readable PDFs/attestation covers are customer audit records, not regulatory certificates. An outbox record proves recording, not mail delivery.

## Frontend integration and changes

`workspace-app.tsx` restores sessions, handles separate identity areas and verified workspace onboarding. `console/shell.tsx` keys page state by workspace/section. `console/data.tsx` aborts old resource requests and clears records during workspace/path/grant changes. API responses use `no-store`; only selected workspace ID is persisted in session storage.

Assessment/fact/intake/planning/remediation/report/dossier screens already call real endpoints. Existing browser tests intercept fictional APIs and therefore establish UI contracts rather than live backend integration. This task adds a separate live suite and disposable real Django/worker harness. It also mounts the existing company Settings panels, adds password-reset UI, exposes session/deactivation actions for both account areas, and propagates operational mutation 401s to the authentication shell. Backend permissions remain unchanged.

## Operations and limitations

`monitoring.py`, operational controls, recovery/checkpoint/backup/restore commands, retention/holds and offboarding preserve operational state and audit history. Provider selection, production storage encryption/access policy, durable services/scheduling, email delivery, trusted TLS proxy, operational ownership and restore acceptance need deployment-specific evidence. No cloud provider or deployment system was invented here.

The local machine has Tesseract and, as of 16 December, vendor-signed ClamAV 1.5.5 with official definitions and a loopback daemon. Real clean/detection/outage, queued worker release and C08 remediation acceptance passed; see ANTIVIRUS_REMOVAL.md. Existing unit/API fixtures use an explicit test-only scanner and remain separate evidence. Full live report/external acceptance and production operations remain pending. AI Analyst implementation and model-quality work remain intentionally excluded.

The fresh live library import reports 29 control records and 16 acquisition/import issues. Record availability and reviewed publication are distinct from having an executable contract; do not silently dismiss missing/unverified/held source branches. Import receipts remain in `var/platform-live-launch-final.log`. No import was treated as source publication or legal approval.
