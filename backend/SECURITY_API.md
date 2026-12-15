# Security hardening: MFA, re-authentication, quotas and audit history

10 December 2026: [session-only authentication](SESSION_ONLY_SECURITY.md) removes legacy bearer issuance/storage and anonymous development reviewer access. Development uses the same native session/workspace gates; retired environment flags fail closed at startup.

10 December 2026: [trusted-proxy configuration, fail-closed production MFA-key startup and source-byte integrity](PROXY_AND_SOURCE_SECURITY.md) are now implemented. Proxy trust is opt-in; forwarded client identity is shared by anonymous API quotas and signup throttling. Deployment and external proxy behavior still require verification.

This phase adds API-only authenticator MFA, single-use recovery codes, recent authentication for sensitive actions, database-backed API quotas and scoped security history. Existing Django passwords, sessions, email verification, CSRF and workspace permissions remain the foundation. Combined manual testing is deferred.

## MFA API

All writes require the session cookie and `X-CSRFToken`. Obtain/refresh the token from `GET /v1/auth/csrf`, especially after login or successful authentication changes. MFA proof codes are strings, preserving leading zeroes.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/v1/auth/mfa` | Enabled/pending state, revision, remaining recovery-code count and recent-auth state |
| POST | `/v1/auth/mfa/enrol` | Begin enrolment with the current password; verified email required |
| POST | `/v1/auth/mfa/confirm` | Confirm the authenticator code; enable MFA and issue ten recovery codes |
| POST | `/v1/auth/mfa/challenge` | Complete a pending password login with an authenticator or recovery code |
| POST | `/v1/auth/mfa/recovery-codes` | Replace recovery codes using the password and an unused second-factor proof |
| POST | `/v1/auth/mfa/disable` | Disable MFA using the password and an unused second-factor proof |
| POST | `/v1/auth/reauthenticate` | Refresh session-bound authentication for sensitive actions |

Start enrolment:

```json
{"password": "CURRENT_ACCOUNT_PASSWORD"}
```

The response contains a provisioning secret, `otpauth://` URI and a ten-minute expiry. Add it to an authenticator app. Pending setup is not enabled MFA. Confirm with:

```json
{"code": "123456"}
```

Successful confirmation returns ten recovery codes **once**, rotates the current session and revokes other tracked sessions. Old/unverified sessions also fail the account security-revision check. GET never returns the secret or recovery codes. Repeating enrolment while pending requires the password and replaces the pending secret; an enabled device cannot be overwritten through enrolment.

The authenticator uses [RFC 6238 TOTP](https://www.rfc-editor.org/rfc/rfc6238): SHA-1, six digits and 30-second steps, allowing the adjacent step for clock skew. A successfully accepted counter cannot be reused across login, re-authentication or factor-management operations. Wait for a new code or use an unused recovery code when immediately performing another proof-requiring operation.

Secrets are stored using authenticated [Fernet encryption](https://cryptography.io/en/latest/fernet/). Recovery codes contain 128 random bits each and are stored only as SHA-256 digests, bound to their account/device revision. They can be used once. Regeneration invalidates all previous unused codes. Submitted secrets, passwords and codes are excluded from security history and operational logs.

## Login with MFA

`POST /v1/auth/login` still accepts email and password. For an MFA-enabled account, a correct password returns:

```json
{"mfa_required": true, "challenge_expires_seconds": 300}
```

The account is **not authenticated yet**. Keep the same cookie session and POST to `/v1/auth/mfa/challenge` with exactly one proof:

```json
{"code": "123456"}
```

or:

```json
{"recovery_code": "YOUR_SINGLE_USE_RECOVERY_CODE"}
```

The pending challenge is session-bound, expires after five minutes and is invalidated by password or MFA revision changes. Only a successful second factor establishes the account session. Email password reset retains enabled MFA; changing the password does not turn it off. Losing the authenticator and every recovery code requires a separately controlled operator recovery process, not an email-only MFA bypass.

Disabling MFA and regenerating recovery codes require `password` plus `code` or `recovery_code`, even if the session is recent. Disabling retires unused recovery codes, increments the security revision and revokes other sessions.

## Recent authentication

Sensitive actions require a recent session-bound authentication, default **ten minutes**. A complete password login qualifies for an unenrolled account; a complete password-plus-factor login qualifies when MFA is enabled.

To refresh:

```json
{"password": "CURRENT_ACCOUNT_PASSWORD"}
```

For an MFA-enabled account, also provide an unused `code` or `recovery_code`. The endpoint rotates the session identifier and returns `reauthenticated` and `valid_for_seconds`. It does not issue a bearer token. Re-authenticating one browser/session does not refresh another.

Protected actions include membership/role changes, invitations, workspace offboarding and bulk workspace-export downloads, retention-policy changes, hold release, purge submission, processing retries, report download-grant changes/withdrawal, password changes and account deactivation. Existing action-specific permissions and proofs remain required. A fresh session does not grant ownership, legal-review authority or access to another workspace.

Expired assurance returns HTTP 403 directing the caller to `/v1/auth/reauthenticate`. The reason/status is recorded without copying submitted credentials into audit history.

Background jobs pin the execution account's MFA/security revision. Changing MFA invalidates older job authority. Eligible jobs require an explicit authorised retry, which pins the current revision; purge retry is also subject to recent authentication and existing hold/policy checks. Normal session expiry does not silently rewrite a previously submitted job's evidence/rule inputs.

## API quotas

The new quotas are persisted before the view transaction, so rejected or rolled-back requests still count. Buckets contain hashed identifiers, never raw passwords/codes or raw IP identifiers. Authenticated quotas are per account; anonymous authentication quotas use the connection's remote address, ignoring untrusted forwarded headers.

| Category | Default |
|---|---|
| Evidence uploads | 20 per hour |
| Assessments/evaluations/retests | 60 per hour |
| Report/workspace exports | 10 per hour |
| Original/export downloads | 120 per hour |
| Authentication POSTs | 60 per 15 minutes |
| MFA/proof operations per account | 5 per five minutes |

Proof quotas include enrolment, confirmation, challenge, re-authentication, disable and recovery-code regeneration attempts. Successful attempts count too. Signup and password-reset throttles remain active. Login's narrower failed-password budget is now per email-and-verified-client-IP pair; a correct password can proceed to the existing MFA gate without an attacker-created global email lockout. See [registration privacy and login abuse controls](AUTH_API.md). HTTP 429 includes `Retry-After`; new quota responses also include `retry_after_seconds`.

Limits are configured in `SECURITY_API_LIMITS` as `(limit, window_seconds)` per category. This is application-level throttling using the current SQLite writer transaction; network traffic controls and trusted reverse-proxy configuration remain deployment responsibilities.

## Security audit history

| Endpoint | Authority |
|---|---|
| `GET /v1/auth/security-history` | Own account history |
| `GET /v1/workspaces/{workspace_uuid}/security-history` | Current workspace owner/admin |
| `GET /v1/security/audit` | Verified platform superuser |

Responses return a total count and the latest 100 events. Records include actor, subject, optional workspace, event/outcome, request ID, timestamp and allowlisted reason/action metadata. Events cover login success/failure, MFA setup/change/use, recovery-code rotation, re-authentication, rate-limit denial, session-security rejection, password/reset/logout/deactivation and sensitive operations.

Successful API changes write queued audit events in their database transaction. Denials that roll back a view are persisted afterward by security middleware. The APIs provide no edit/delete operation. This is scoped application audit history, not a claim of signed or externally tamper-proof storage. Workspace exports include workspace security history with a fixed numeric cutoff, preventing their own export audit events from invalidating the snapshot.

## Development and production

Development remains usable with existing accounts: MFA is not automatically enrolled, and a normal fresh login satisfies password-only step-up until the account enables MFA. Existing older sessions may need `/v1/auth/reauthenticate` before sensitive actions.

Production mode is selected with `COMPLIANCE_ENV=production`. It requires MFA before privileged business API use for workspace owners/admins/reviewers and staff/superusers. Authentication and enrolment endpoints remain available to complete setup. Production also blocks legacy bearer workspace credentials, uses HTTPS redirect/HSTS and secure cookies, requires an explicit Django secret, and refuses shared development access.

Set `MFA_ENCRYPTION_KEY` to a protected Fernet key. Development uses an ignored local key file at `var/development-mfa-key`; production does not generate a replacement. Preserve encryption keys separately from database/file backups. Losing/changing the key prevents decrypting existing authenticator secrets; recovery codes remain independent second-factor proofs. Deployment account recovery and key rotation must be controlled separately.

Useful configuration:

- `DJANGO_SECRET_KEY`: strong, explicit production application secret.
- `MFA_ENCRYPTION_KEY`: explicit production MFA encryption key.
- `DJANGO_ALLOWED_HOSTS`: comma-separated deployment hosts.
- `DJANGO_COOKIE_SECURE`: defaults enabled in production mode.
- `SECURITY_REQUIRE_PRIVILEGED_MFA`: enabled by production configuration.
- `SECURITY_ENFORCE_REAUTH`: enabled; default window is `SECURITY_REAUTH_SECONDS=600`.
- `SECURITY_MFA_WINDOW_SECONDS`: default pending-login window 300 seconds.

From the already activated environment:

```powershell
python manage.py check_security_config
python manage.py check_security_config --production
python manage.py check --deploy
```

The production check intentionally fails against development settings and reports issue codes without exposing secret values. It does not provision HTTPS, a secret manager, mail delivery, a scanner, encrypted storage or a production deployment.

## Restore and verification

Isolated recovery now retires restored MFA secrets, pending setup and recovery codes, in addition to disabling restored accounts/sessions/memberships. Operator-led recovery must establish fresh credentials and factor enrolment; restoring an older database does not make old recovery codes usable again.

```powershell
python manage.py test tests.test_security tests.test_recovery
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Security tests use real Django login/session/CSRF flows, explicit fictional data and published RFC TOTP vectors. They cover replay, expiry, account/session binding, code rotation, password-reset preservation, encryption failures, recent-auth boundaries, quota persistence, history isolation, safe logging and worker revision checks. Existing business tests explicitly seed recent-auth fixtures; dedicated security tests verify the actual authentication gates. No real development account is enrolled or modified by the automated suite. Combined manual testing remains deferred.
