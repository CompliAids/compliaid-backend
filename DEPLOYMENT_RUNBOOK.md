> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# Deployment and recovery runbook

15 December 2026. **Production execution is not authorized or completed.** This runbook documents implemented commands and target-selection blockers. It is reproducible for local isolated verification; production service installation/proxy/secret/storage commands cannot be finalized before infrastructure is selected. Do not substitute development defaults for those decisions.

## Release preparation

1. Review `PLATFORM_COMPLETION_REPORT.md`, `PRODUCTION_READINESS.md`, security findings, test receipts and all remaining blockers. Stop a production release while the status is NOT READY.
2. Record exact backend/frontend Git revisions and package locks separately; frontend is a separate repository. Preserve unrelated changes. This task did not commit or push either repository.
3. Create isolated staging/service directories and provision the selected Python/Node runtimes, production application server, private storage/ACL/encryption, scanner definitions, TLS edge and email provider. Concrete provider/service commands remain BLOCKED pending selection.
4. Inject the sanitized example's actual values through the selected secret/process manager. Keep staging and production databases, documents, mail destinations, keys, journals and backups separate. Django does not automatically read the example file.
5. Install pinned backend requirements in the release environment and `npm ci` in frontend. Record resolved package versions and vulnerability audit. Do not alter the excluded AI runtime or make model API calls.
6. Set the fixed `COMPLIANCE_API_ORIGIN`, then run TypeScript/unit checks and build. Do not rebuild `.next` while a production/test server is serving that same directory; use separate immutable release directories or stop/restart the local instance.

## Reproduce the isolated live acceptance environment


```powershell
Set-Location D:\cyber
python scripts/run_live_backend.py --directory var/platform-live-NEW-UNIQUE --port 8766
```

Keep that terminal running; it imports archived sources, starts a real API and durable worker, captures email under its directory, and writes run.json. Inspect `api.log`, `worker.log` and import issues. Import does not publish or approve sources. Never substitute a test clean scanner.

In another terminal, build while no frontend instance serves that output:

```powershell
Set-Location D:\cyber\frontend
$env:COMPLIANCE_API_ORIGIN = 'http://127.0.0.1:8766'
npm run typecheck
npm test
npm run build
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3100
```

In the test terminal:

```powershell
Set-Location D:\cyber\frontend
$env:COMPLIANCE_LIVE_DIRECTORY = 'D:\cyber\var\platform-live-NEW-UNIQUE'
npx playwright test --config playwright.live.config.ts
```

The live suite does not intercept application APIs. It captures only fictional local mail and does not send regulator filings. The seven cases do not implement or claim the full 25-step acceptance chain. Its worker case records BLOCKED on scan failure or AVAILABLE on real clean release. Clean release passed after installation on 16 December. The original remediation walkthrough also passed 46 assertions; repeat it with `./scripts/run_local_walkthroughs.ps1 -Directory D:/cyber/var/platform-live-20261215-final -RemediationOnly` while the guarded API/worker are running. Full report/external acceptance remains pending.

The suite includes bounded local timing. A mandatory API-response marker check confirms the actual proxy target is this isolated harness before any mutation; a missing/mismatched marker aborts. It is not an authentication shortcut and is absent from normal application settings. Resume preserves the marker as well as records/quotas. Never work around a failed target check by adding the header to production.

Run the unchanged account/planning PowerShell walkthroughs against this exact harness:

```powershell
Set-Location D:\cyber
.\scripts\run_local_walkthroughs.ps1 -Directory 'D:\cyber\var\platform-live-NEW-UNIQUE'
```

Use test-remediation.ps1 only after real scanning is configured; the original walkthrough prompts for its locally captured verification/invitation codes and retains fictional records. Never run these scripts against a customer database. Repeated acceptance runs retain quotas and may correctly return 429; wait the returned window or start a separate newly isolated run. Do not delete quota records or weaken limits.

Ctrl+C stops the harness's own API/worker. To resume the **same** fictional directory with its records and quotas intact:

```powershell
python scripts/run_live_backend.py --directory var/platform-live-NEW-UNIQUE --port 8766 --resume
```

## Production migration and startup sequence (gated)

Once all release gates and explicit deployment approval exist:

1. Stop or fence writers using the chosen service manager; include API writes, workers, reminder/email dispatch and maintenance jobs. Preserve exact prior code/build/config references and latest independent journal.
2. Create and verify a coordinated backup with the **actual selected production configuration**; never run against default local paths inadvertently.
3. Inspect migration plan and compatibility, then execute `python manage.py migrate --plan`, `python manage.py migrate --noinput`, `python manage.py check`, `python manage.py makemigrations --check --dry-run` and `python manage.py check_security_config --production`. This task adds no model migrations.
4. Run `python manage.py check --deploy`; investigate warnings against actual custom CSRF/header enforcement and domain HSTS policy. Do not silence warnings to pass a gate.
5. Start the selected WSGI/ASGI application server, supervised worker and built Next.js service with the approved secrets/storage/scanner configuration. Production server/edge commands remain unresolved until selected. Do not use Django runserver for production.
6. Start approved schedulers for existing notification/invitation dispatch, deadlines, monitoring and backups only after configuration is reviewed. No real outbound communication is authorized by this local task.
7. Verify through the actual TLS edge: liveness/readiness, allowed hosts, redirects, Secure/HttpOnly/SameSite cookies, CSRF, expiry/MFA, tenant isolation, worker readiness, a fictional original's hash/quarantine/release, recovery and approved full lifecycle acceptance. A successful static page response is insufficient.
8. Record service versions, migration receipt, health/functional results and rollback decision before reopening normal writes.

Match the actual backend-origin hostname to `DJANGO_ALLOWED_HOSTS`: Next's installed proxy changes Host to its target, and Django's forwarded-Host trust is intentionally disabled. The example's API and browser hostnames are placeholders. Confirm health routing separately: the Next config forwards `/v1/*`; backend `/health/live` and `/health/ready` require the chosen edge's actual routing rather than an assumed frontend route.

## Coordinated backup and restore verification

Set all real database/document/journal/backup/restore roots explicitly first. Production execution requires separate approval. Implemented commands:

```powershell
python manage.py recovery_checkpoint
python manage.py backup_platform --reason 'Approved release backup'
python manage.py check_backup BACKUP_UUID
python manage.py prepare_restore BACKUP_UUID --reason 'Approved isolated restore drill'
python manage.py check_restore RESTORE_CHECK_UUID
```

Use the backup ID from backup_platform and the **different check ID** from prepare_restore. Retain the latest independently replicated journal; a historical backup checkpoint alone is insufficient. Restore preparation writes a separate candidate and invalidates copied sessions/grants/assurance/job state conservatively; it never replaces live files through HTTP. Never activate a failed, stale, partial or unverified candidate.

To reproduce the bounded fictional drill:

```powershell
python scripts/verify_local_recovery.py --directory 'D:\cyber\var\platform-live-NEW-UNIQUE'
```

That command creates a backup and separate restored candidate only within the harness roots and saves recovery-drill.json. It does not perform cutover or prove off-site encryption/replication or a recovery-time objective.

## Rollback and incident recovery

Stop writers and retain incident logs/current database/latest journal before deciding. If a code-only rollback is schema-compatible, restore the exact prior code/build/config through the selected service manager, then recheck health and permissions before enabling writes. Do not reverse data migrations or replace customer data automatically.

If data recovery is needed, preserve current artifacts and obtain explicit cutover authorization. Prepare/verify an isolated candidate using the latest trusted journal, inspect tombstones/holds/closed workspaces and reconciliation, then configure its database/private root during the approved outage. Use the preserved current journal root, recover operator/account/MFA authority through controlled administration, and explicitly reapprove eligible engagements/jobs. Historical signatures and originals must remain byte-preserved; restoring a backup does not recover all later business records. Provider-specific restore paths, service commands, RPO/RTO and cutover owners remain required production prerequisites.
