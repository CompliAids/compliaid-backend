# End-to-end verification report

15 December 2026. Fictional organisations/accounts/evidence only. There are three distinct evidence layers: isolated Django rule/API tests (test scanner where specified), browser fixture tests (mocked APIs), and a separate real Next.js/Django/worker suite (no API interception, real scanner adapter). None establishes deployed or legal acceptance.

Continuation: 16 December 2026. The interrupted jobs-module follow-up was confirmed successful (25 tests in 24.918s). The clean complete rerun passed: 1,007 non-skipped tests executed/passed, zero failures/errors, two existing skips, 1,009 discovered/accounted for, 811.835s (`var/platform-final-backend-clean.log`). Earlier receipts retain their original dates.

## Environment and isolation

- Django security pin: 5.2.20. Existing development virtual environment was patched only after stopping its old live server. A separate `var/platform-verified-runtime` resolves the pinned requirements for complete regression.
- Default development `var/compliance.sqlite3` was not reset or populated by live tests. Django tests create isolated test databases; four-worker execution clones those test databases.
- Real live harness: `var/platform-live-20261215-final/acceptance.sqlite3`, private documents/journal/backups/restores beneath that same isolated directory, captured file-based email, API 127.0.0.1:8766, frontend 127.0.0.1:3100, explicit local CSRF origins, real durable worker. No fixture scanner or auth bypass. Earlier disposable run artifacts were retained rather than resetting their records/quotas.
- Mocked browser suite uses a separate frontend instance on 127.0.0.1:3000. Live artifacts have their own `var/platform-live-artifacts` directory so running one suite does not delete the other's traces.
- Before any live browser or PowerShell walkthrough mutation, the driver checks the actual proxied/direct API's `X-CompliAid-Acceptance-Run` marker against the isolated run manifest. This marker grants no authentication/permission and exists only in the explicit live harness settings. A stale rewrite to another backend must fail before test records are created.
- Account/password/factor tests retain real Django password validation and proof/quotas. Captured codes/private ephemeral test data stay under ignored runtime directories. No real email delivery or regulator submission was attempted.

## Commands and receipts

| Check | Actual result / receipt |
| --- | --- |
| Initial frontend `npm test`, `npm run typecheck` | Seven baseline unit tests passed; TypeScript passed. |
| Changed frontend `npm test`, `npm run typecheck`, `npm run build` | Eight unit tests, typecheck and build passed. Latest final-copy receipts: var/platform-unit-tests.log, platform-typecheck.log, platform-frontend-build.log. |
| `npx playwright test` | 60 cases passed in 2.6m on the final application build, including corrected wording and mutation/session handling (var/platform-fixture-browser.log). No mock run is counted as live integration. |
| `npx playwright test --config playwright.live.config.ts` | Seven scenarios passed in 2.0m on Django 5.2.20, including isolated-target preflight, cookie assertions and bounded timing (var/platform-live-browser.log and platform-live-results.json). |
| `python manage.py check` | No issues. |
| `python manage.py makemigrations --check --dry-run` | No changes detected. No migration file added by this task. |
| Full Django suite | 1,009 discovered. Initial old-dependency serial run interrupted for the security patch. Patched parallel attempt found a real missing-import HTTP 500 and failed traceback transport; it is not a pass. After the requirement and clock-fixture fixes, the clean `--parallel 4` run accounted for all 1,009: 1,007 passed, zero failures/errors, two skipped, 811.835s. tblib is installed only in isolated test tooling. Final summary: var/platform-final-backend-clean.log; earlier error summary: var/platform-final-backend.log. |
| Collector isolation diagnosis | 19 tests passed in 39.330s (var/platform-collector-isolation.log). No collector fixture assertion was removed or weakened. |
| Existing account/planning PowerShell walkthroughs | Both passed against the disposable server, 55 PASS lines in their combined receipt; see var/platform-powershell-walkthroughs.log. Wrapper supplies locally captured fictional codes; original scripts remain unchanged. |
| Existing remediation PowerShell walkthrough | Passed all 46 assertions on 16 December with real ClamAV against isolated data: var/platform-real-clamav-remediation.log. |
| Backup/integrity/restore | VERIFIED: real isolated coordinated backup, check_backup, prepare_restore and check_restore. No live cutover. var/platform-recovery-drill.log and live directory/recovery-drill.json. |
| Dependency audits | Initial direct pins: seven Django advisories; patched direct pins: zero. Resolved patched runtime including transitives: zero reported. npm production and all-dependency audits: zero reported. Audit scope/time limits still apply. |
| Deployment checks | Development settings intentionally fail the production gate. Synthetic production settings/application checker exit zero; Django reports four warnings requiring custom middleware/domain-policy review. var/platform-production-checks.json. |

Overlapping executions are not summed. Interrupted/failed runs remain diagnostic evidence, not additional passed tests. The final clean summary is authoritative; see the completion report for consolidated actual numbers.

## Real live scenarios

1. Company browser signup → generic message → captured email verification → login → initial workspace → backend catalogue (29 controls) → canonical C08 creation → reload and persisted retrieval. C04 is processor compliance; hyphenated prototype aliases are rejected. Settings is reachable and no sensitive browser storage keys are introduced. Cookie assertions inspect HttpOnly and SameSite=Lax; loopback HTTP does not test production Secure-cookie transport.
2. Password-reset UI → captured code → password update → old-session rejection; password change also revokes sessions. Invalid reset proof and deactivated login are rejected.
3. Real MFA setup/confirmation, pending password login, unauthenticated current-account rejection, reused TOTP rejection, one-use recovery login and recent reauthentication. Proof secrets are not printed by the test helper.
4. Two workspaces and distinct invited/outsider accounts: invitation acceptance, viewer write denial, foreign object-ID rejection, contributor role update, privilege-escalation rejection, membership revocation, selected-workspace refresh/reload and own-session revocation.
5. Missing-CSRF registration is rejected. Standalone external profile cannot list/create native workspaces. Portfolio access requires MFA/recent assurance; after real enrolment it can view its empty portfolio and own keys. Logout-all invalidates it.
6. Real queued JSON upload, exact digest verification, worker polling and scanner gate. With unavailable scanner, job fails, storage is scan_failed, original download/evaluation return 409 and no facts are confirmed. The receipt expressly marks downstream acceptance BLOCKED. If a future real scanner succeeds, the test records availability but still does not claim the entire downstream chain.
7. Twenty-five sequential fictional assessment creates and exact collection retrieval; local p50/p95 and list timing saved in bounded-performance.json. No uncontrolled load, threshold fiction or production SLA claim.

## Required full chain: actual boundaries

| Requested step | Evidence / remaining status |
| --- | --- |
| 1 Registration and verification | Live verified. |
| 2 Login/workspace creation | Live verified. |
| 3 Control catalogue | Live verified, 29 canonical controls. |
| 4 C08 assessment creation | Live verified and persisted. |
| 5 Fictional upload | Live stored and hashed; quarantine retained. |
| 6 Evidence processing | Real worker failure handling verified earlier; real ClamAV clean release/hash verification passed on 16 December. |
| 7 Human fact confirmation | Real C08 clean-evidence confirmation passed in the original remediation walkthrough. |
| 8 Deterministic execution | Real C08 execution passed; all supported contracts covered separately by backend tests. |
| 9 Persisted findings | Real C08 source and retest reports persisted and retrieved with expected findings. |
| 10 Plan/requirement association | Planning PowerShell live passed; catalogue requirement HTTP 500 fixed and full backend regression rerun. Combined live association remains outstanding. |
| 11 Task generation | Real source finding→task passed on 16 December. |
| 12 Fix evidence | Real ClamAV-scanned corrected evidence and submission passed. |
| 13 Successful retest | Real linked retest passed; effective removal confirmed and missing evidence cleared. |
| 14 Independent review | Real independent reviewer accepted the contributor's fix after retest. |
| 15 Task closure | Real closed status and complete transition history verified; original source finding preserved. |
| 16 Audit report | Backend/UI tests; real clean evidence now available, full report preparation still pending execution. |
| 17 Independent release | Backend/UI tests; complete live report chain BLOCKED. |
| 18 External invitation | Backend/UI tests; eligible full live report/handoff BLOCKED. |
| 19 External auth/acceptance | Separate external registration/login/MFA live verified; scoped engagement acceptance BLOCKED on eligible report. |
| 20 Artifact inspection/review | Real extraction/PDF and mocked browser transport are separate tests; full live dossier BLOCKED. |
| 21 Countersignature | Cryptographic/offline fixture tests; full real report chain BLOCKED. |
| 22 Returned originals | Backend/UI fixtures; real released returned document path BLOCKED. |
| 23 Customer return review | Backend/UI fixtures; full live BLOCKED. |
| 24 Workspace/client isolation | Native live workspace isolation verified; external cross-client full live acceptance BLOCKED, existing fixture tests remain separate evidence. |
| 25 Session/engagement revocation | Session/membership revocation live verified; full live engagement revocation BLOCKED, backend/UI fixtures cover it. |

## Failures investigated and corrections

- Initial live test loader used top-level await under a CommonJS-transformed test file; moved manifest reading to readFileSync. This was test tooling, not an API defect.
- Initial randomly generated UUID-style password could trigger Django's username similarity validator; changed only fictional password generation, retaining validation.
- Corrected test expectations for dynamic accessible workspace labels/empty-state rendering, optional workspace session-storage key, external MFA gate and evaluation refusal while processing is incomplete. Server security was not relaxed.
- Running two Playwright suites in the same artifact directory caused one trace-close failure. Separated live output directory; complete 60-case rerun passed.
- A repeated disposable run reached persisted authentication quota and returned 429. Preserved its records and gates, then used a separate new isolated run; no rate bucket was deleted. Resume mode preserves existing quotas and records.
- The local outbox wrapper initially referenced script scope across invoked walkthrough scripts; moved its process-local task context to a dedicated variable. Both original walkthroughs then passed.
- Full patched backend attempt exposed `backend/compliance.py:requirement_values` referencing queries without importing it. Added the local import in that branch; existing catalogue/control-source regressions cover this exact endpoint. A collector duplicate-edition exception during the aborted parallel run did not reproduce in its 19-test independent run. Added traceback serialization tooling to the isolated test environment so subsequent failures are fully reported.
- The next full run accounted for all 1,009 tests in 1,063.143s: 1,006 passed, zero assertion failures, one mocked-clock error and two skips. The clock fixture provided only two timestamps despite shared Django/extraction metadata time calls. Replaced this incidental call-count dependency with expiry triggered after actual exhibit writes; kept LostLease/status/exhibit assertions and added metadata rollback proof. All 25 jobs tests passed in 24.918s. The complete clean rerun is separate; no totals are summed across overlaps.
- The two existing skip prerequisites are explicit live-model benchmark opt-in (excluded AI scope) and unavailable AF_UNIX on this Windows Python runtime. Git and real Tesseract prerequisites are present. No skip was introduced to get a passing result.

## Remaining execution prerequisites

Local scanner and C08 steps 6–15 were verified on 16 December (46 remediation assertions and a separate real queued-worker pass). See ANTIVIRUS_REMOVAL.md and var/clamav/adapter-verification.json for clean/detection/outage checks; readiness now returns HTTP 200. Build the remaining full live report/external lifecycle driver using independently authorized fictional accounts/keys. Steps 16–25 remain pending, with pre-existing partial boundaries documented above. Earlier missing-scanner descriptions record the previous run and no longer describe the local installation. Verify production-like mail/worker/storage/TLS and professional acceptance separately.

Use DEPLOYMENT_RUNBOOK.md for exact local launch/test commands. No production deployment was performed. Release status remains NOT READY while these mandatory acceptance steps are blocked.
