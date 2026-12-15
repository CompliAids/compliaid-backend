# Session-only authentication and development access

Implemented 10 December 2026. These changes remove authentication shortcuts in
every environment. No replacement API key or anonymous reviewer mode is added.

## Retired bearer credentials

- All bearer Authorization headers are rejected on application APIs, even when a
  valid session cookie is also supplied. Remove the header and use the normal
  account session. Public health endpoints remain public and grant no authority.
- `service.issue`, the workspace-token model and its authentication adapter are
  removed. `library grant`, `library revoke`, the compatibility CLI's grant/revoke
  commands and `serve --require-token` no longer exist.
- Migration `0026_remove_legacy_workspace_tokens` deletes the token credential
  table. It does not delete assessments, organisations, evidence, reports or user
  accounts. Reversing the schema migration cannot recover deleted credentials.
- Offboarding no longer queries the retired table. The historical response field
  `legacy_tokens_revoked` is retained as zero for compatibility. Delegated access
  grants, invitations and report-download grants are separate supported features.

Old migration files retain their historical model declaration so fresh databases
and the retirement migration remain reproducible. They are not runtime issuance
or authentication paths.

## Development is authenticated

Loopback addresses, localhost Host/Origin values, forwarding headers and stale
cookies no longer grant the `local-development` reviewer principal. Development
uses the same session, verified-email, workspace-membership, role and CSRF gates as
ordinary account APIs. MFA and recent-authentication requirements remain enforced
where configured; production's privileged-MFA policy is unchanged.

`COMPLIANCE_AUTH_REQUIRED` may be absent or `1`; any other value stops startup.
`COMPLIANCE_REQUIRE_TOKEN` is retired and its presence also stops startup, including
value `1`, to avoid silently retaining obsolete authentication configuration.
`LOCAL_DEV` is false in configured settings and is no longer an authority grant.

For an old PowerShell terminal:

```powershell
Remove-Item Env:COMPLIANCE_REQUIRE_TOKEN -ErrorAction SilentlyContinue
$env:COMPLIANCE_AUTH_REQUIRED = '1'
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

Use `/v1/auth/signup`, email verification, `/v1/auth/login`, `/v1/workspaces` and
`X-Workspace-ID`. Keep cookies and refresh `X-CSRFToken` after login. No token is
needed. Anonymous CSRF bootstrap and account-recovery endpoints retain their
existing public behavior; they do not grant access to workspace resources.

Historical records in literal legacy workspace names are preserved without being
assigned to an arbitrary account. They are not exposed through an anonymous
fallback. Adopting such records into a native workspace requires separately scoped,
reviewed migration work. New accounts should use their native workspace UUIDs.

## Recovery boundary

Recovery still disables restored users/memberships, sessions, account-action codes,
MFA secrets, grants and pending jobs. It no longer expects a token table in the
current schema. Existing strict migration-version checks remain: pre-0026 backups
cannot be restored into the newer schema through an unchecked shortcut. Take a
fresh coordinated backup after applying this migration. Older backups require an
explicit compatible offline upgrade/recovery procedure and protection-journal
reconciliation; no automatic old-backup conversion is introduced.

## Targeted regression coverage

The older organisation and live-HTTP evidence tests now use distinct verified
accounts, active workspace memberships, session cookies and CSRF tokens. Their
tenant isolation, contributor/reviewer boundaries, independent sign-off, evidence
citations, source dates and historical-run assertions remain in place. The former
anonymous-development tests now assert denial; no tests were skipped to preserve
the removed authentication mechanisms.

`tests/test_legacy_auth_removal.py` tests anonymous loopback denial, stale-cookie and
forwarded-header denial, bearer rejection in development/production including
mixed session credentials, live membership/verification/CSRF/role checks, retired
CLI/settings rejection, absence of the runtime issuer/model/table, and actual
migration deletion of a fictional credential while preserving a business record.

```powershell
python manage.py test tests.test_legacy_auth_removal tests.test_organisations tests.test_backend tests.test_proxy_security --noinput --verbosity 2
python manage.py test tests.test_offboarding tests.test_recovery tests.test_security tests.test_accounts tests.test_account_abuse --noinput
```

The full suite and combined manual testing remain deferred.

## Verification recorded on 10 December 2026

- Session-only/migration, organisation, live-HTTP evidence and proxy regression:
  49 tests passed in 63.897 seconds, including 12 new retirement/access regressions.
- Offboarding, recovery, MFA/security, accounts and account-abuse regression:
  102 tests passed in 72.696 seconds.
- Django and development security checks passed; migration dry-run reported no
  additional changes after generating the explicit retirement migration.
- Migration 0026 was applied to the local development database. The token table is
  absent. Counts for assessments, evidence, organisations, licences, workspaces,
  memberships, reports, remediation tasks and document records were unchanged.
  No private document files were read, moved or deleted by this migration.

Logs: `var/session-only-auth-regression-final.log`,
`var/session-auth-lifecycle-regression.log`. Local migration receipt:
`var/session-only-migration-validation.json`. No full-suite run, production
deployment, commit or push was performed.
