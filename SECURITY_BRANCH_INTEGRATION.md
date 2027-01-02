# Security snapshot branch integration

Source: backend `feature/security-posture-integration`, commit `88f8ad0`.

The branch's seven new implementation/documentation/test files were brought
into the existing local backend in `D:\cyber`. Three assessment-scoped routes
were added to its existing URL configuration. Existing local asset, integration,
workflow and DPCO changes were retained. The separate upstream checkout at
`D:\cyber\compliaid-backend-latest` was not modified. Nothing was committed,
pushed or deployed.

## Connected flow

Start the existing local backend on `127.0.0.1:8765` and frontend on
`127.0.0.1:3000` using the frontend README. Open:

`http://127.0.0.1:3000/security?experience=connected&snapshot=1`

1. Choose an assessment and reporting period.
2. Load the explicitly fictional snapshot or import/paste a JSON snapshot.
3. Preview the five supported domain/AWS rule types and their individual
   outcomes, capture time, freshness, coverage and limitations.
4. Prepare an evidence package. This does not upload evidence.
5. Review its assessment scope/provenance, check the approval box, and upload.
   Changing the input, assessment or workspace clears the prior approval.
6. The API client sends raw ZIP bytes, CSRF/workspace headers, exact preview
   hashes and a stable upload retry key. It polls the collector bundle through
   child evidence processing before offering evidence review.

The example company interface exposes a link from Security/Integrations into
this connected flow. Integrations also links to snapshot review. It preserves
the existing separation between the example UI and authenticated API screens.

## Verification setup

Automated backend tests use Django's test database. Browser acceptance uses
`scripts/run_live_backend.py` and the disposable database, local email outbox
and private storage under `var/security-branch-live-20261230`. The real Next.js
proxy on port 3100 points to that test backend on port 8766. No default user
database or real AWS account is used.

The acceptance-only Django settings enlarge the development-server connection
backlog from 10 to 128 to handle concurrent dashboard reads. Both rate-counter
tables were cleared only in the disposable database between repeated runs;
authentication and request limits remain enabled. Older browser fixtures were
updated for the current connected-workspace navigation, invitation setup,
settings sections and dynamically future invitation expiry. A DPCO button
contrast failure found by Axe was corrected.

## Boundaries

This integrates declared snapshot review and evidence packaging. It does not
establish live AWS/domain collection, source authenticity, estate-wide coverage,
malware detection, automatic control approval, production acceptance or the full
live evidence-to-remediation-to-signed-report-to-DPCO lifecycle. The existing
local backend uses the scanner-free storage pipeline; its released state is
`available`, not a scanner's `clean` verdict.

## Verified results

| Check | Result |
| --- | --- |
| Django system checks | Passed |
| Migration drift check | Passed; no new migrations |
| Focused snapshot/AWS-adapter/collector tests | 60 passed |
| Frontend API and interface unit tests | 17 passed |
| TypeScript and production build | Passed |
| Complete frontend browser suite | 64 passed |
| Real Django/Next.js live suite | 8 passed |
| Additional desktop/mobile snapshot upload check | Passed; screenshots inspected |
| Retired scan-route retention regression follow-up | Passed |
| Complete backend regression coverage | 1,222 passed; 1 explicit live-model opt-in skip; no missing tests or unresolved failures |

Receipts:

- `var/security-posture-focused-tests.log`
- `var/security-branch-release-build.log`
- `var/security-branch-browser-final.log`
- `var/security-branch-live-final.log`
- `var/security-snapshot-final.log`
- `var/security-branch-live-20261230/snapshot-acceptance.json`
- `var/security-branch-normal-connection-final.json`
- `var/security-branch-backend-receipts.jsonl`
- `var/security-branch-backend-summary.json`
- `var/security-branch-source-integrity-recheck.log`

The first complete backend attempt found two old retention assertions for a
removed antivirus route. Both now expect 404 for that retired route; the actual
purged-original 410 and immutable-history checks remain intact. A Windows
parallel traceback-serialization error and a later command-session interruption
prevented that attempt from producing a complete suite result. The new local
runner in `var/branch_acceptance_runner.py` preserves pass/skip/failure receipts,
reports tracebacks without the optional `tblib` dependency, and can resume the
same unchanged suite after interruption. It does not change application
settings, authentication, password hashing, permissions or test assertions.

Final reconciliation on 31 December 2026 matched the latest receipt against
all 1,223 unique discovered test IDs. Two Git source-integrity checks initially
failed because the restricted runner could not perform their Git operations;
both passed in the permitted targeted rerun without test or application changes.
The combined full run and reruns have no unresolved failures. The one skipped
test is `LiveAnalystBenchmark.test_fictional_local_inference`, whose explicit
live-model opt-in was not enabled.

The normal local frontend (`127.0.0.1:3000`), integrated backend
(`127.0.0.1:8765`) and background worker were started again after testing.
The existing normal database already had all migrations applied and no pending
jobs. The final connection check returned 200 for CSRF and the security page,
and correctly returned 401 for an unauthenticated account request. Process IDs
are recorded in `var/connected-processes.json`; stdout/stderr logs use the
`var/connected-*` prefix. The disposable acceptance database remains separate.
