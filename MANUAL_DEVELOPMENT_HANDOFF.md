> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# CompliAid manual development handoff

Prepared: 15 December 2026
Workspace: `D:\cyber`

## Instructions for the next chat

We are continuing an existing Nigerian fintech compliance platform called CompliAid. I will edit code manually. Help me complete the backend/frontend integration described below. Read this handoff first, ask me for the relevant current files, then give precise edits or complete replacement files where practical. Work in small verifiable steps and explain the commands I should run in PowerShell with my virtual environment already activated. Do not invent current endpoint paths, payloads, model fields, frontend filenames, or test results. Preserve existing behavior and unrelated changes.

The immediate authorized task is: connect the C08 access-review workflow to the CompliAid interface, starting by fixing the control ID mapping.

This handoff contains recorded project history, not a fresh source audit. Local execution tools failed before reading files during this session. Therefore verify the current implementation from the files I provide before making code recommendations. No integration edits or new tests were completed in this session.

## Product and current objective

The platform helps Nigerian fintech teams identify applicable compliance controls, assess evidence, plan work, and manage remediation with human decisions and review. The backend is Django. Previous backend work was API-only; do not add Django-rendered product pages. The current integration request authorizes connecting the existing CompliAid frontend to those APIs.

Our immediate milestone is one functioning workflow using the existing access-review assessment: authenticate, select the appropriate workspace, submit the evidence required by the real API, run assessment, view persisted findings, create and manage remediation, retest, and obtain independent review. Inspect the actual backend to determine which steps and evidence mechanisms already exist. Do not assume there is a file-upload endpoint.

## Critical control ID correction

There are two different numbering systems:

| Concept | Recorded identifier |
| --- | --- |
| Backend/research access-review control | `C08` |
| Access review in the HTML prototype | `C-04` |
| Breach notification in the HTML prototype | `C-08` |

Prototype `C-04` maps to backend `C08`. Prototype `C-08` does NOT map to backend `C08`; it represents breach notification. Never derive backend control IDs merely by removing hyphens or changing number formatting.

Inspect current code for every use of these identifiers: catalogue records, navigation, selected-control state, assessment dispatch, API requests, displayed results, planning links, remediation links, and fixtures. Use the backend's actual stable identifier as the canonical API identity. If prototype identifiers must remain for UI compatibility, keep an explicit, documented mapping. Check whether backend responses already supply suitable IDs before designing a mapping layer.

Verify that selecting access review calls the access-review rule, and selecting breach notification never calls that rule. A display label change alone does not fix the integration.

## Recorded completed backend work

These are historical reports; inspect the present files for drift.

- The project uses Django with an API backend.
- Regulatory library and assessment foundations were implemented.
- Accounts and authenticated workspaces were added.
- Authenticated workspace mode became the default. `COMPLIANCE_AUTH_REQUIRED=0` retains the earlier shared development mode. Inspect configuration and deployment assumptions before using this switch; it is not the desired production authentication model.
- Planning functionality was implemented, including pinned revisions and authorized human applicability decisions.
- Remediation functionality was implemented, including a requirement for a current successful retest and independent review before acceptance.
- C08 access review is the only recorded executable assessment rule.
- There is no recorded running AI model. Existing assessment behavior is deterministic; do not describe simulated or deterministic behavior as AI inference.
- `research/03-controls.md` was recorded as containing 29 researched controls. Research coverage is not executable assessment coverage.

Known backend documentation and validation entry points:

- `backend/PLANNING_API.md`
- `backend/REMEDIATION_API.md`
- `test-planning.ps1`
- `test-remediation.ps1`

Locate additional README, accounts, assessment, regulatory-library, configuration, and API documentation from the actual repository. Their exact filenames were not verified for this handoff.

## Recorded validation and its limits

- The remediation PowerShell script previously passed 46 checks on PowerShell 5.1 and 7.
- The remediation script retains fictional data in the selected database. Use an appropriate development/test database and inspect the script before running it.
- A full backend suite previously passed 40 tests.
- A later overview counted 43 test methods; that was not evidence of a subsequent successful 43-test run.
- No new test run, browser verification, deployment, or live verification occurred during this session.
- Fictional examples and passing software tests are not legal or regulatory approvals.

## Recorded frontend state

- The CompliAid HTML prototype was an in-memory simulation rather than an authoritative assessment interface.
- Its visual control catalogue and numbering differed from the backend/research catalogue.
- Prototype `C-04` represented backend C08 access review.
- Prototype `C-08` represented breach notification.
- The precise frontend file paths, framework, build commands, API client, and hosting arrangement have not been verified in this session. Ask for the current frontend tree and relevant files.
- Do not assume the prototype is already a React app or introduce a new framework without first inspecting it.

## What happened in this conversation

1. I asked what we should do next.
2. The assistant recommended connecting a complete C08 workflow to the CompliAid interface, beginning with the ID mismatch.
3. I authorized that implementation.
4. The assistant attempted to inspect the repository, but local execution failed at process setup with `helper_unknown_error: setup refresh had errors`.
5. The attempt was interrupted before any code inspection, implementation, or testing could be completed.
6. I requested this Markdown handoff so we can continue in normal chat while I edit the code manually.

The workflow integration is authorized but still pending. Do not report it as implemented. The suggested expansion order for other controls was previously a proposal, not an approved roadmap.

## Source collection: first step in the next chat

Ask me for these in manageable batches, avoiding secrets and actual customer evidence:

1. Root directory listing, current Git status, applicable `AGENTS.md`, and main README or project overview.
2. Frontend entry file(s), control catalogue data, assessment interaction code, any API client, and package/build configuration if present.
3. Django project URL configuration and app URL files for accounts, workspaces, assessment, planning, and remediation.
4. Relevant views, serializers or request validators, models, services, permissions, and C08 rule implementation.
5. `backend/PLANNING_API.md`, `backend/REMEDIATION_API.md`, and assessment/accounts documentation if present.
6. Relevant tests and the two PowerShell self-test scripts.
7. Sanitized settings for API base URL, authentication, CSRF, CORS, and allowed hosts only if needed. Never request `.env` contents, keys, passwords, tokens, or database credentials.

Useful initial PowerShell commands, if available:

```powershell
Set-Location D:\cyber
Get-ChildItem -Force -Name
git status --short
rg --files -g AGENTS.md -g '*README*' -g '*API.md' -g '*urls.py' -g '*.html' -g 'package.json'
rg -n 'C-04|C-08|C08|access.review|breach' . --glob '!*.lock' --glob '!*.min.js' --glob '!node_modules/**' --glob '!venv/**' --glob '!.venv/**'
```

Review output before pasting; omit secrets, real evidence, and personal data. If `rg` is unavailable, use PowerShell file discovery instead. These commands have not been executed successfully in this session.

## Implementation plan: backend

### 1. Confirm the actual API contract

Read the owning source and existing documentation. Build a compact contract table listing actual route, HTTP method, authentication/CSRF requirements, workspace scoping, request fields, successful response shape, and expected errors for each needed operation. Cover sign-in/current user, workspace selection, control retrieval, assessment submission/run/results, planning, remediation, retest, review, and acceptance as supported by the backend.

Reuse existing endpoints and business rules. Add or change backend APIs only where the frontend requires a real missing capability. Do not invent endpoints to fit a proposed UI.

### 2. Resolve canonical control identity

Confirm how C08 is stored and exposed. Keep IDs consistent across assessment results, pinned control revisions, plans, and remediation records. Preserve existing records and revision semantics. If an alias is needed, define it explicitly and narrowly. Review any migration against actual stored data before running it.

### 3. Close genuine integration gaps

Depending on source findings, expose the existing assessment and workflow state through authenticated, workspace-scoped APIs. Keep validation and permissions on the server. Enforce membership and role checks for every object operation. Do not trust a workspace ID or control ID from the browser without authorization and validation.

Preserve the existing requirement that remediation acceptance needs a current successful retest and independent review. Inspect the exact freshness, reviewer independence, and transition rules rather than guessing them. Let the API remain authoritative about allowed actions and errors.

### 4. Add focused verification where behavior changes

Verify control mapping, correct dispatch to C08, workspace isolation, invalid IDs and evidence, persisted result retrieval, and relevant remediation transitions. Confirm unsupported controls do not produce fabricated assessments. Test stale retest and non-independent review rejection according to current rules. Use existing tests and scripts where appropriate.

## Implementation plan: frontend

### 1. Fix the ID mapping first

Locate and correct the catalogue/dispatch mapping. Separate display references from backend identifiers where needed. Confirm the access-review selection uses canonical C08 throughout the request and result flow. Preserve breach notification as a different control with its actual implementation status.

### 2. Add or reuse the API client and authentication

Use the frontend's existing architecture. Configure the API base URL appropriately. Follow the backend's actual session/token mechanism. If sessions are used, implement the actual CSRF and cookie requirements. Configure CORS only if the hosting arrangement requires it. Do not store secrets in frontend code.

Support authentication failures and workspace selection using real backend state. Clear or refresh workspace-specific state when the workspace changes. Prevent old asynchronous responses from showing data for a previously selected workspace/control.

### 3. Connect assessment submission and results

Render the actual C08 input requirements, validate for usability, submit the API's real payload, and display persisted assessment findings and explanations returned by the backend. Represent loading, empty, validation error, permission error, server error, and success states. Prevent accidental duplicate submissions while a request is pending.

Remove simulated success behavior from the connected workflow. Do not present local calculations, random scores, or placeholder findings as backend results. If a demo mode remains, label it clearly and keep its state separate from real assessment state.

### 4. Connect planning and remediation

Use returned assessment/finding identifiers to create or link real actions. Render actual statuses and available transitions. Respect pinned revisions and human applicability decisions. Connect retest, review, and acceptance to their existing APIs, displaying server validation errors clearly. Ensure the page reloads from persisted data after refresh.

### 5. Keep unimplemented controls truthful

Other researched controls may remain catalogue entries, but show their actual availability. Do not dispatch them to C08 or generate passing findings for them. Confirm which labels and states best fit the existing UI once its source is available.

## Definition of done for this milestone

- Access review maps to backend C08; prototype breach notification never triggers C08.
- A user authenticates and accesses only authorized workspace data.
- The frontend submits the evidence/input format the actual C08 API requires.
- Results and findings come from the backend and survive reload.
- Assessment results link to the correct planning/remediation records.
- Retest, independent review, and acceptance follow server-enforced rules.
- Workspace switching does not leak or mix data.
- Loading and error states work, including unauthenticated and forbidden responses.
- Unsupported controls are accurately marked and do not produce simulated real results.
- Relevant backend checks pass, and the complete frontend workflow is manually exercised.
- Documentation records real routes, payloads, launch commands, and any remaining limitations.

## Suggested manual verification sequence

Use fictional data in a development environment. Determine the exact launch commands from the repository first.

1. Run existing relevant backend tests and record their actual outcome.
2. Start backend/frontend using their documented commands.
3. Sign in and choose a workspace.
4. Open access review and confirm the network request targets canonical C08.
5. Submit input that yields findings according to the real deterministic rule.
6. Reload and confirm the same saved result is retrieved.
7. Create/link the appropriate plan or remediation action.
8. Exercise corrective work and a successful retest using the API's actual transition sequence.
9. Confirm prohibited acceptance/review attempts fail under the real backend rules.
10. Complete the independent review and acceptance path with appropriately authorized fictional accounts.
11. Switch workspaces and verify isolation.
12. Select breach notification and confirm that no C08 assessment is dispatched.
13. Exercise errors and retry behavior; record any remaining gaps separately from completed checks.

## Regulatory and product accuracy boundaries

- Applicability remains recorded as 'confirm by licence'; legal review was pending.
- A November 2026 data-localisation FAQ claim was recorded as unverified. Do not repeat it as an established requirement without checking authoritative sources.
- Human review is essential for applicability and compliance interpretation.
- Do not equate a software pass, prototype score, or accepted remediation record with regulatory certification.
- Research catalogue mappings may require specialist review.
- If new legal/regulatory claims are needed, verify current authoritative sources and cite them. This integration itself does not require inventing new legal content.

## What comes after this milestone

Once the connected C08 workflow is verified, choose a second researched control based on useful customer evidence, deterministic assessability, and specialist-reviewed requirements. Define its input contract, assessment logic, findings, tests, and UI availability before implementation. The choice and ordering are still pending; do not treat an earlier suggestion as user approval.

Deployment is separate from local implementation. No new deployment or live validation is claimed by this handoff.

## How to collaborate with me in normal chat

Start with the frontend catalogue/dispatch source and backend C08 API source. Tell me exactly which files to paste. Establish the current routes and identifiers, then supply the first small mapping fix. For each step, provide the filename, exact replacement/edit, command to run if needed, expected observable behavior, and what output I should return. Keep a running list of completed, verified, and pending work. Never say a change is complete until I have applied it and returned enough verification evidence.
