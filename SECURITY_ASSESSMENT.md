# Local security assessment

15 December 2026. Authorized source review and safe local tests with fictional accounts/files only. This is not a certification or exhaustive penetration test. No external infrastructure was attacked and no real mail was sent. Final suite receipts and live blockers are in END_TO_END_TEST_REPORT.md and PLATFORM_COMPLETION_TRACKER.md.

## Findings and action

| ID | Severity | Finding | Action / evidence / residual status |
| --- | --- | --- | --- |
| SEC-01 | HIGH | Django 5.2.19 pin had seven published advisories, including SQL-injection and HTML truncation XSS cases. Application-specific exploitability of each was not asserted. | Updated backend/requirements.txt and development runtime to 5.2.20. pip-audit of updated direct pins reports no known vulnerabilities. The complete existing suite runs in a separate patched runtime; its lease-expiry fixture was made deterministic and its rollback assertions strengthened. Final runtime transitive audit and test totals are recorded below/elsewhere. |
| SEC-02 | LOCAL RESOLVED; production prerequisite remains | Vendor-signed ClamAV 1.5.5 and official definitions installed 16 December; loopback daemon verified. | Real clean/detection/outage checks, queued worker clean release, readiness 200 and original C08 remediation through closure passed. Prior scan_failed rejection remains historical evidence. Production supervision/update policy and full report→DPCO acceptance remain open. See ANTIVIRUS_REMOVAL.md. |
| SEC-03 | MEDIUM | Company Settings implementation was unmounted; security/team/signing controls were unreachable there. Recovery UI was absent and session controls were read-only. | Mounted existing panels; added password recovery, session revocation/logout-all/deactivation and proof-gated factor management for both account areas. Backend roles, MFA/recent-auth and last-owner checks are unchanged. Live recovery/session/MFA/role tests and mocked settings regressions exercise the changes. |
| SEC-04 | MEDIUM | Operational mutation 401s did not reliably clear the authenticated shell; resource hooks already handled reads. | API helper now signals native operational mutation/read expiry. Grant-denial events retain the exact engagement; login rejection is not treated as an expired operational session. New unit and browser mutation-expiry regressions pass. |
| SEC-05 | MEDIUM product accuracy | Marketing asserted application-wide AES-256/TLS 1.3, auto-login invitations, automatic renaming and available AI functions without corresponding deployment evidence. | Narrowed public copy to actual quarantine/hashes, reviewed naming, separate registration/MFA/acceptance, deterministic/template functions and deployment prerequisites. Kept AI functionality unchanged and deferred. Corrected canonical access-review demo ID. |
| SEC-06 | MEDIUM release prerequisite | Default storage/backup/journal are local; encryption, OS ACLs, independent/off-site journal replication, mail, operational ownership and production service settings are not established here. | Documented in production/runbook documents. Real isolated backup/integrity/restore verification succeeded; that does not prove off-site resilience or production recovery targets. |
| SEC-07 | LOW / bounded-scale limitation | Assessment/task collections include unpaginated array surfaces; some UI overview counts summarize the latest 100 requirements. | Current UI discloses overview bound and paginates other collections. Preserve API array compatibility; validate expected tenant sizes before controlled release. A bounded local timing receipt is separate from production performance acceptance. |

The authoritative [Django security release announcement](https://www.djangoproject.com/weblog/2026/dec/02/security-releases/) identifies 5.2.20 as the security update for the affected 5.2 series. Audit IDs recorded locally: CVE-2026-115868, CVE-2026-119642, CVE-2026-124827, CVE-2026-125673, CVE-2026-127929, CVE-2026-132092 and CVE-2026-132809. Do not treat unused GIS/admin/cache features as proven application exploits; the maintained dependency was patched regardless.

## Scope inspected

- Accounts, sessions, password/reset/verification token binding and expiry, registration privacy and pair/network quotas.
- MFA encryption, one-use TOTP counters/recovery hashes, assurance revision and recent-auth enforcement.
- Native membership, explicit workspace headers, role changes, last-owner protection, separate standalone DPCO identity, report-bound delegation, expiry/revocation and job authority.
- Private storage, filenames, hash-addressed immutable bytes, quarantine/release, worker leases/retries, upload/body/format limits, Office external relationships/formulas/macros, PDF/image/OCR boundaries, derivatives and lineage independence.
- Transactions, report snapshots, source/fact versions, independent review, task freshness and signing challenges/keys.
- Safe SQL parameters and fixed identifier allowlists in recovery; no arbitrary archive extractall, shell execution of input, unsafe HTML rendering or pickle loading was found in the searched application surfaces.
- Regulatory fetch worker uses an explicit official HTTPS host set, validates resolved public addresses, connects to the checked address, bounds size/time and refuses redirects. No external fetch was needed for this local review.
- Audit metadata allowlists and structured logs; private keys/passwords/codes are not accepted audit metadata. Captured fictional mail and runtime artifacts remain ignored under var/; no customer material was collected.

Source files: backend/accounts.py, mfa.py, security.py, security_middleware.py, middleware.py, workspaces.py, delegation.py, service.py, views.py, private_storage.py, storage_backends.py, scanning.py, evidence.py, document_rows.py, document_inputs.py, jobs.py, bulk_intake.py, content_risk.py, remediation.py, reporting.py, signatures.py, signature_format.py, auditor.py, email_engagements.py, recovery.py, recovery_journal.py, regulatory_fetch.py, operational_middleware.py and frontend API/state/dossier/rendering components. See route appendix for individual owners and test references.

## Executed evidence and limits

- npm production dependency audit: zero reported advisories (`var/platform-npm-audit.json`). This is an advisory snapshot, not a guarantee of future safety.
- Original direct Python dependency audit: seven Django advisories; patched direct-pin audit: zero (`var/platform-python-audit-final.json`). Do not claim the first no-deps scan covered transitives.
- Resolved patched-runtime audit: all 15 frozen installed packages, including transitives and isolated traceback tooling, report zero known advisories (`var/platform-resolved-python-audit.json`). All npm dependencies, including development tooling, also report zero (`var/platform-npm-audit-all.json`).
- Bounded credential-pattern scan of backend/config/scripts/frontend source found no matches. Values would have been withheld; runtime/customer data and archived third-party sources were excluded. This is not a comprehensive secrets-detector guarantee (`var/platform-credential-pattern-review.json`).
- On 16 December the isolated-run preflight was verified positively (seven real scenarios and unchanged account/planning walkthroughs) and negatively: a mismatched marker aborted before walkthrough execution, with the fictional account count unchanged at 33. The marker is not an authorization grant and is absent from default application settings (`var/platform-negative-preflight.json`).
- Live browser tests: seven passed against real Django/Next/worker, including native object-ID substitution, role escalation rejection, revoked membership/session, CSRF denial, external account separation, MFA replay/recovery and unavailable-scanner gates. They do not cover every external artifact because no scanner released evidence.
- Existing backend security/storage/recovery/signing suites exercise positive and negative cases using explicitly configured isolated test scanners. Those tests are not a live antivirus check. Final patched suite: 1,007 passed, zero failures/errors, two existing skips out of 1,009 accounted for in 811.835s (var/platform-final-backend-clean.log).
- Existing mocked browser suite: 60 passed, including scoped artifact hash/expiry/revocation, current replacement review, mutation expiry and factor/session controls. Mocked API responses are not live authorization evidence.

## Deployment-check interpretation

The local development configuration fails the production-specific check as expected: production mode, secure cookies, HTTPS redirect/HSTS, privileged MFA, explicit keys and production hosts are absent. No guard was disabled to change that result.

`scripts/check_production_configuration.py` uses temporary fictional keys and an example origin solely to inspect the production settings path. Both commands exit zero, and the application production security checker reports valid. Django still reports W002/W003 because X-Frame-Options and CSRF are enforced by custom middleware/decorated wrappers rather than those exact built-in middleware names. Actual missing-CSRF rejection was verified live. Do not suppress these warnings as a substitute for route-by-route coverage.

W005/W021 remain because subdomain-wide HSTS and preload are not configured; those require an actual domain/subdomain policy and must not be enabled blindly. Synthetic checks do not establish TLS certificates, proxy header correctness, real mail, encrypted disks or an approved deployment. Review these warnings for the selected infrastructure before release.

## Release decision

NOT READY while the real scan-dependent live chain and production prerequisites remain unresolved. No known critical tenant-authorization exploit was established by the executed checks; this is bounded evidence, not a claim that no such defect can exist. Repeat tests and dependency audits after relevant code/configuration changes.
