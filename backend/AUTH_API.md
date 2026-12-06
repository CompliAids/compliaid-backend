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
| POST /v1/auth/signup | name, email, password. Creates an unverified account and queues its verification email. |
| POST /v1/auth/login | email, password. Returns the account and establishes the session cookie. |
| GET /v1/auth/me | Returns the current account and email_verified. |
| POST /v1/auth/verify-email | code from the verification email. Single use, expires after one hour. |
| POST /v1/auth/resend-verification | Requests a replacement verification email for the signed-in account. |
| POST /v1/auth/password-reset/request | email. Returns the same message for known and unknown accounts. |
| POST /v1/auth/password-reset/confirm | code, password. Consumes the reset code and revokes active sessions. |
| POST /v1/auth/password/change | current_password, password. Requires login and revokes active sessions. |
| GET /v1/auth/sessions | Lists your active session IDs and identifies the current session. |
| DELETE /v1/auth/sessions/{id} | Revokes your selected session. Session IDs from other users are unavailable. |
| POST /v1/auth/logout | Ends the current session. |
| POST /v1/auth/logout-all | Ends all your tracked sessions. |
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

Earlier local records remain in the **local-development** workspace. To access that shared test workspace anonymously, explicitly set **COMPLIANCE_AUTH_REQUIRED=0** before starting Django. A signed-in user still requires an active membership and an explicit workspace header. A stale session cookie never falls back to anonymous development access. The previous operator-grant adapter is retained for existing integration callers.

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

The [access-grant API](ACCESS_GRANTS_API.md) adds partner engagements and customer-approved read-only support. These explicit, expiring authorities do not create permanent memberships. MFA is required for delegated use, and grants are selected with `X-Access-Grant-ID` plus the normal workspace header.

~~~powershell
python manage.py test tests.test_accounts
python manage.py test
~~~

The account suite uses Django’s test email backend, real password hashing and CSRF-enforced API clients. It covers signup, verification, sessions, recovery, invitations, ownership, role enforcement, tenant boundaries and immediate revocation. The [security API](SECURITY_API.md) now adds MFA enrolment/challenge, recovery codes, recent authentication and audit history. Account email changes remain future work. An MFA-enabled login returns a pending challenge after password verification and requires its second step before workspace access.
