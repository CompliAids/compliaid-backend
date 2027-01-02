> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# Production readiness

Assessment date: 15 December 2026. Release status: **NOT READY**. No production deployment or remote Git push was performed. Local/unit success does not establish regulatory approval, professional accreditation or legal compliance. AI Analyst enhancements are intentionally excluded.

## Mandatory release gates

| Gate | Evidence / status |
| --- | --- |
| Canonical controls and source contracts | Reviewed; all 29 bounded contracts and 258 registered routes inventoried. Access review is C08, processor compliance C04, incidents/notification C11. |
| Basic live account/workspace integration | Six real browser/API/worker scenarios passed; broader account/planning PowerShell walkthroughs passed. |
| Full live evidence→assessment→remediation→report→external DPCO chain | PARTIAL: real ClamAV installed and verified on 16 December; C08 evidence→assessment→fix→retest→independent closure passed. Full report→external DPCO acceptance remains outstanding. See ANTIVIRUS_REMOVAL.md. |
| Backend regression on patched dependencies | Complete suite passed: 1,009 accounted for, 1,007 non-skipped executed/passed, zero failures/errors, two existing skips, 811.835s (var/platform-final-backend-clean.log). |
| Frontend typecheck/unit/build/browser | Final TypeScript/build, eight unit tests and 60 mocked browser cases passed; seven guarded real local scenarios passed separately. |
| Dependency security | Django security pin upgraded to 5.2.20; direct-pin Python audit and npm production audit report no known advisories. Full resolved-runtime audit is recorded separately when executed. |
| Production service/proxy/TLS | BLOCKED: chosen host/domain, production WSGI/ASGI service, TLS edge and exact trusted proxy configuration are not established. |
| Private storage, encryption and access | BLOCKED: selected deployment ACLs/encryption/key custody and storage architecture need verification; local defaults do not encrypt original documents. |
| Real scanner and workers | LOCAL VERIFIED: ClamAV 1.5.5 with current definitions; clean/detection/outage checks, real queued worker clean release and readiness HTTP 200 passed. Production supervision, update scheduling and deployment policy remain open. |
| Mail and scheduling | BLOCKED: actual provider, safe deliverability test, outbox dispatcher/reminder/monitor/backup scheduling and operator ownership are not configured here. No real mail sent. |
| Backup/recovery | Isolated real backup, integrity check, restore preparation and restore verification passed. Production off-site copy/latest-journal replication, key/config recovery, RPO/RTO and controlled cutover acceptance remain open. |
| Human/legal/product acceptance | Pending specialist applicability, accreditation/identity and legal wording review; technical tests cannot approve these. |

## Configuration

`config/production.env.example` is a sanitized reference, not an automatically loaded dotenv file or deployment-ready credentials. Supply values through the selected service manager/secret facility. Empty secrets must fail startup. Preserve a stable high-entropy `DJANGO_SECRET_KEY` and a valid securely held Fernet `MFA_ENCRYPTION_KEY`; do not generate new values on every deployment. Back up required keys separately under approved access controls.

Use `COMPLIANCE_ENV=production`, an explicit allowed-host list, intended HTTPS CSRF origins, frontend email-link origin and secure cookies. Keep `COMPLIANCE_AUTH_REQUIRED=1`; never set retired bearer/access-disable flags. `DEBUG` is false in source. Proxy trust defaults off; enable only for the immediate validated network and a proxy that replaces untrusted forwarded headers. Test actual Host, HTTPS and cookie behavior through the chosen edge. Same-origin Next.js forwarding avoids inventing a permissive CORS layer.

`COMPLIANCE_API_ORIGIN` is server-only and fixed to the selected backend. Verify the intended value before frontend build/start. Do not embed account credentials or private signing keys in public environment variables. Use the same browser hostname consistently in local testing.

The installed Next.js rewrite proxy uses `changeOrigin: true`, while Django deliberately ignores forwarded Host. Therefore the backend origin's hostname must be in Django's allowed-host list. The sanitized example pairs `https://api.example.test` with `api.example.test`, and uses `https://app.example.test` for the browser/CSRF origin. These are placeholders, not selected infrastructure. Do not combine an internal loopback rewrite with an unrelated production-only allowlist, or enable untrusted forwarded Host to work around rejection.

SQLite is the implemented database and recovery format. The adapter uses SQLite SQL/raw cursors and IMMEDIATE transactions. PostgreSQL is not a configurable drop-in currently; provider migration would need a separate implementation and validation. Choose supported storage location, disk access policy, concurrency envelope and operational backup procedure before release. No production database credentials or customer files were inspected or changed.

## Runtime prerequisites

- Select a supported production WSGI/ASGI server around `config.wsgi:application` or `config.asgi:application`; the repository currently documents Django development serving. Do not expose runserver as a production service.
- Supervise API, frontend and `python manage.py process_jobs --watch`. Keep database/private storage/scanner/secret configuration consistent between API and workers. Test retry/cancellation and worker fencing after role/key/input changes.
- Install real ClamAV or an eligible loopback clamd service, keep definitions current, enforce archive/scan limits and test clean, detection, timeout and unavailable cases. No caller-provided clean flag exists. See ANTIVIRUS_REMOVAL.md.
- Configure OCR dependencies and limits explicitly. Tesseract is present locally; that does not prove deployment OCR configuration or acceptable extraction. Preserve uncertain/page-review status and human confirmation.
- Protect private documents, backups, candidate restores and the latest recovery journal with separate paths, ACLs and selected encryption/replication. Public static hosting must never expose them.
- Configure production email through the actual backend/provider. Current generic outbox records do not establish delivery. Use fictional recipients under explicit delivery-test approval.
- Schedule existing notification/signing-invitation dispatch, deadlines, monitoring, checkpoints/backups and verification commands with concrete owners and logs. Select schedule/frequency from actual service objectives; none is invented here.

## Operating and release evidence

Expose liveness/readiness according to backend/OPERATIONS_API.md. Liveness being 200 does not make an unready scanner or missing worker healthy. Readiness returns 503 on degraded dependencies; inspect authenticated operator status without leaking customer data. Test alerts, retry budgets and quota behavior. Keep structured request/job logs free of secrets/evidence and establish log access/retention.

Before a release, execute all commands and live scenarios in END_TO_END_TEST_REPORT.md, require the outstanding 25-step full lifecycle acceptance, review both repository diffs and package versions, verify migration drift and release inventory, and complete the target-specific runbook. Evidence version hashes, pinned revisions and independent review must survive deploy/reload.

Current local performance evidence is bounded and cannot establish production capacity. Assessment/task arrays and overview truncation require explicit expected tenant-size acceptance; paginate/change contracts carefully rather than silently truncating audit data. Confirm query plans/indexes on the selected database and use controlled fictional load only.

## Production-like checks

`python manage.py check --deploy` on development settings reports expected warnings. The synthetic checker uses ephemeral fictional secrets/origin and validates the production settings path only; its application security check passes, while W002/W003 (custom header/CSRF wrappers) and W005/W021 (subdomain/preload policy) still require review. These results do not provision HTTPS or demonstrate production readiness. See SECURITY_ASSESSMENT.md.

No completion percentage is assigned. Each outstanding gate must be satisfied by actual evidence before upgrading the release status.
