# Accounts and workspace API

Run these commands from the project root with the virtual environment activated.

~~~powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
~~~

Authentication is enabled by default. The API uses Django session cookies. For requests that create or change data, send the CSRF value in **X-CSRFToken** and retain the cookies. GET **/v1/auth/csrf** supplies a CSRF value and cookie. Login rotates the CSRF secret, so get a new value after login. The local email backend prints verification, recovery and invitation codes in the server terminal. Set **DJANGO_EMAIL_BACKEND** to your configured email backend for delivery.

## Accounts

| Method and path | Body or response |
|---|---|
| GET /v1/auth/csrf | Returns csrfToken and sets the CSRF cookie. |
| POST /v1/auth/signup | name, email, password. Returns the same generic message for new and existing addresses; account details are available after login. |
| POST /v1/auth/dpco/signup | name, email, password. Creates a standalone external DPCO identity with the same generic registration response and email-verification safeguards. No company workspace or membership is created. |
| POST /v1/auth/dpco/enrol | accepted: true. Explicit enrolment of an invited, verified legacy account with recent authentication and no company membership history. Company accounts with membership history require a separate DPCO account/email. |
| POST /v1/auth/login | email, password. Returns the account and establishes the session cookie. |
| GET /v1/auth/me | Returns the current account, email_verified and account_type (organisation or external_dpco). Login returns the same account classification after any required MFA challenge. |
| POST /v1/auth/verify-email | code from the verification email. Single use, expires after one hour. |
| POST /v1/auth/resend-verification | Requests a replacement verification email for the signed-in account. |
| POST /v1/auth/password-reset/request | email. Returns the same message for known and unknown accounts. |
| POST /v1/auth/password-reset/confirm | code, password. Consumes the reset code and revokes active sessions. |
| POST /v1/auth/password/change | current_password, password. Requires login and revokes active sessions. |
| GET /v1/auth/sessions | Lists your active session IDs and identifies the current session. |
| DELETE /v1/auth/sessions/{id} | Revokes your selected session. Session IDs from other users are unavailable. |
| POST /v1/auth/logout | Ends the current session. |
| POST /v1/auth/logout-all | Ends all your tracked sessions. |

### Registration privacy and login abuse controls

Updated 10 December 2026. A valid signup returns HTTP 200 with exactly:

```json
{"message":"If registration can proceed, an email with next steps will be sent."}
```

This response contains no account ID, name, email, verification status or session.
Validation of supplied name/password is identical for new and existing addresses.
Malformed input still returns HTTP 400 and request quotas can still return 429.
Clients must obtain account details from successful login or authenticated
`GET /v1/auth/me`; the three PowerShell walkthroughs use that flow.

New accounts receive a single-use verification email. Repeated signup sends a
bounded informational notice to the mailbox and never replaces an existing
password/name, reactivates an account or rotates existing verification/reset codes.
Registration emails are limited to three per address per fifteen minutes, shared
across client addresses. The existing twenty-signups-per-client and network API
quotas remain. Delivery failure is logged without mailbox, message or credentials
and does not change the generic signup response. This does not provide a new mail
outbox/retry service; after restoring mail delivery, use the existing authenticated
resend-verification or password-reset flow as appropriate.

Failed-password budgets are five failures per email-and-verified-client-IP pair
per fifteen minutes, with HTTP 429 for further incorrect credentials. There is no
global email lock. Correct credentials can proceed despite a saturated pair;
MFA-enabled accounts still require their second factor before a session is granted.
A valid password clears only its own pair budget. Inactive/unknown accounts cannot
authenticate, and a valid password does not bypass network quotas or MFA quotas.
Old global email-throttle rows are ignored without rewriting account history.

Wrong-password requests still perform password verification, bounded by the
network quota. This avoids both an email lockout and an immediate response timing
distinction caused by skipping password hashing on a saturated pair. Signup hashes
the validated supplied password on both new/existing paths. This reduces obvious
timing differences; it is not a constant-time HTTP/SMTP guarantee or a complete
defence against distributed credential guessing. Network/bot controls remain a
deployment concern. No CAPTCHA provider is introduced.
| POST /v1/auth/deactivate | password. Deactivates your account and memberships and revokes sessions. Transfer any sole workspace ownership first. |

Password validation uses Django’s similarity, length, common-password and numeric-password checks. Login is throttled after five attempts per email in a 15-minute window. Verification resends and reset requests are limited to three requests per account or email per 15 minutes. The secret in **var/development-secret** persists local sessions across server restarts. Configure **DJANGO_SECRET_KEY** and **DJANGO_COOKIE_SECURE=1** for a hosted HTTPS environment.

## Workspaces and permissions

Verify your email before creating, accepting invitations to, or managing workspaces.

| Method and path | Purpose |
|---|---|
| GET /v1/workspaces | List your active memberships. |
| POST /v1/workspaces | name. Creates a workspace with you as owner. |
| GET /v1/workspaces/{id} | Read a workspace where you are an active member. |
| GET /v1/workspaces/{id}/members | List its membership records. |
| PATCH /v1/workspaces/{id}/members/{user_id} | role and/or active. Owner or administrator required. |
| GET or POST /v1/workspaces/{id}/invitations | List invitations, or invite an email with a role. |
| DELETE /v1/workspaces/{id}/invitations/{invitation_id} | Revoke a pending invitation. |
| POST /v1/workspace-invitations/accept | code from the email. Must match your verified email. Expires in seven days. |
| GET /v1/workspaces/{id}/audit | Workspace owners and administrators can read activity history. |

| Role | Permissions |
|---|---|
| Owner | Manage membership and invitations, assign another existing member as owner, manage company and assessment records, and perform reviews. |
| Admin | Manage members and invitations, company records and reviews. Ownership changes require an owner. |
| Reviewer | Upload and review evidence, run assessments and record verification decisions. |
| Contributor | Submit evidence and company records. Fact confirmation and verification decisions require a reviewer. |
| Viewer | Read workspace resources. |

Users, including viewers, may manage their own [notification inbox and preferences](NOTIFICATIONS_API.md). This personal-access exception does not permit viewers to change business records or trigger deadline sweeps.

A workspace must retain an active owner. To transfer ownership, first promote another active member, then change the former owner’s role. Revoked membership and role changes are checked on each request, including requests made with an existing session.

For company, library, evidence and assessment API requests, send **X-Workspace-ID** with the chosen workspace UUID. Missing or invalid IDs return HTTP 400, unavailable workspaces return HTTP 404 and forbidden actions return HTTP 403. Workspace selection uses the explicit header on each request. It cannot be supplied through company data or a document upload.

Earlier local records remain preserved, but anonymous development access and legacy bearer grants have been removed. Development requires a verified account, a session and an active workspace membership with an explicit workspace header. Old access-disable flags fail startup. See [session-only security and migration guidance](SESSION_ONLY_SECURITY.md).

## Manual API test in PowerShell

For the complete guided test, run **powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\test-accounts.ps1** from the project root, with Django running in another terminal. The script contains its helper function and creates fresh fictional owner and viewer accounts. It prompts for two email verification codes and one invitation code from the Django terminal, then checks permissions, last-owner protection, revocation and logout.

~~~powershell
$base = 'http://127.0.0.1:8765/v1'
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$csrf = Invoke-RestMethod "$base/auth/csrf" -WebSession $session
$headers = @{'X-CSRFToken'=$csrf.csrfToken}
$body = @{name='Test user'; email='tester@example.com'; password='Replace-this-with-your-test-password!'} | ConvertTo-Json
Invoke-RestMethod "$base/auth/signup" -Method Post -WebSession $session -Headers $headers -ContentType application/json -Body $body
$code = Read-Host 'Paste the verification code printed in the backend terminal'
Invoke-RestMethod "$base/auth/verify-email" -Method Post -WebSession $session -Headers $headers -ContentType application/json -Body (@{code=$code} | ConvertTo-Json)
Invoke-RestMethod "$base/auth/login" -Method Post -WebSession $session -Headers $headers -ContentType application/json -Body $body
$csrf = Invoke-RestMethod "$base/auth/csrf" -WebSession $session
$headers = @{'X-CSRFToken'=$csrf.csrfToken}
$workspace = Invoke-RestMethod "$base/workspaces" -Method Post -WebSession $session -Headers $headers -ContentType application/json -Body '{"name":"Test workspace"}'
$headers['X-Workspace-ID'] = $workspace.id
Invoke-RestMethod "$base/organisations" -WebSession $session -Headers $headers
~~~

## Backend tests

Account-abuse correction validation, 10 December 2026: **69 targeted tests passed**
in 46.425 seconds, including 17 new registration/lockout regressions. Existing
account, MFA/security and trusted-proxy suites were included. Django checks passed,
the migration dry-run reported no changes, and all three updated PowerShell
walkthroughs passed syntax parsing. Their interactive flows and the complete
backend suite were not run. Log: `var/account-abuse-regression-final.log`.

```powershell
python manage.py test tests.test_account_abuse tests.test_accounts tests.test_security tests.test_proxy_security --noinput --verbosity 2
```

The [access-grant API](ACCESS_GRANTS_API.md) adds partner engagements and customer-approved read-only support. These explicit, expiring authorities do not create permanent memberships. MFA is required for delegated use, and grants are selected with `X-Access-Grant-ID` plus the normal workspace header.

~~~powershell
python manage.py test tests.test_accounts
python manage.py test
~~~

The account suite uses Django’s test email backend, real password hashing and CSRF-enforced API clients. It covers signup, verification, sessions, recovery, invitations, ownership, role enforcement, tenant boundaries and immediate revocation. The [security API](SECURITY_API.md) now adds MFA enrolment/challenge, recovery codes, recent authentication and audit history. Account email changes remain future work. An MFA-enabled login returns a pending challenge after password verification and requires its second step before workspace access.
