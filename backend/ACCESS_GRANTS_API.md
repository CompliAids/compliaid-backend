# Partner/DPCO engagements and customer-approved support access

Newer-record coverage (6 December 2026): [annex permissions, source dependencies and `audit.read`](RECORD_COVERAGE_API.md) extend the existing grant authority. Report access and queued/cached exports enforce permissions for the included input/document/AI/collector records; workspace-wide scope does not bypass those checks.

This phase adds API-only, time-limited delegated access. A grant is an additional, explicit authority, not a permanent workspace membership. Existing session authentication, MFA, CSRF, quotas, private-storage gates, report approval rules and human legal-review boundaries continue to apply. Combined manual testing remains deferred.

## Authority model

- A native customer **owner/admin** offers a partner engagement to an existing active, email-verified account. The partner must accept the exact offered revision.
- Platform **staff/superusers** submit support requests. A different native customer **owner** must approve the exact request. Customer admins cannot approve support, and requesters cannot approve their own requests, even if they also have a native owner membership.
- Support access is **read-only**, expires within 24 hours, and requires an incident/ticket reference. Partner engagements expire within 90 days. Dates are absolute, offset-aware timestamps.
- Platform staff cannot receive/use partner engagements to bypass the support flow.
- Every delegated user needs enrolled MFA. Acceptance, support requests and delegated writes require recent authentication; support reads do too. Customer support approval requires MFA and recent authentication. Normal customer grant-management writes also require recent authentication.
- Platform operator privileges alone grant no customer document access.

Partner/DPCO is an engagement label. This API does not certify professional accreditation, legal qualification or which regulation binds an institution. Partner grants do not authorise global library publishing or legal-applicability decisions.

## Routes

All writes use the session cookie and `X-CSRFToken`. Account/self-service routes do not need a selected customer workspace.

| Method | Path | Authority/purpose |
|---|---|---|
| GET | `/v1/access-grants` | Current user's latest 100 offers, requests and engagements |
| GET | `/v1/access-grants/{grant_uuid}` | Own grant details and lifecycle history |
| POST | `/v1/access-grants/{grant_uuid}/accept` | Partner accepts an offer |
| GET / POST | `/v1/support-requests` | Staff views own requests / submits one |
| GET / POST | `/v1/workspaces/{workspace_uuid}/access-grants` | Customer lists latest 100 grants of either kind / offers a partner engagement |
| GET | `/v1/workspaces/{workspace_uuid}/access-grants/{grant_uuid}` | Customer reads details/history |
| POST | `.../{grant_uuid}/approve` | Independent customer owner approves support |
| POST | `.../{grant_uuid}/reject` | Customer rejects a pending offer/request |
| POST | `.../{grant_uuid}/revoke` | Customer revokes offered, requested or active access |
| GET | `/v1/workspaces/{workspace_uuid}/access-grants/audit` | Customer owner/admin reads delegated access history |

The audit list supports `limit` (1..200, default 100) and `offset` (0..1000000), with a total count. A grant UUID identifies a record; it is not a bearer credential. No email invitations, external messages or automatic memberships are created by these APIs. Partners first register/verify through the existing account flow and supply their account ID to the customer.

## Offer a partner engagement

POST to the customer's `/access-grants` route:

```json
{
  "grantee_user_id": 42,
  "permissions": ["assessments.read", "evidence.read", "jobs.read"],
  "scope": {"assessment_ids": ["CUSTOMER_ASSESSMENT_ID"]},
  "expires_at": "2026-12-10T12:00:00+01:00",
  "reason": "Access-review evidence engagement",
  "reference": "ENGAGEMENT-001"
}
```

Optional `starts_at` defaults to now. It can be current/future, allowing five minutes of request-time tolerance. The expiry must be later than the start and current time, within 90 days of creation. Assessment IDs must already belong to this customer. Choose up to 100 unique IDs, or explicitly choose the broader scope `{"workspace": true}`. An assessment scope does not include later newly created assessments automatically.

The offered record starts at revision 1 and grants no access. The target accepts:

```json
{"base_revision": 1}
```

Acceptance requires MFA and recent authentication, an unexpired offer, an active workspace and a still-authorised customer issuer. It creates active revision 2 without adding a `Membership`. Acceptance before a future start is permitted; access remains unavailable until the start time.

Permissions, scope, target and dates are immutable after creation. To change them, revoke and issue a replacement. Repeating a decision with an old revision returns 409.

## Request and approve support

Staff POST to `/v1/support-requests`:

```json
{
  "workspace_id": "CUSTOMER_WORKSPACE_UUID",
  "permissions": ["assessments.read", "evidence.read", "jobs.read"],
  "scope": {"assessment_ids": ["CUSTOMER_ASSESSMENT_ID"]},
  "expires_at": "2026-12-03T18:00:00+01:00",
  "reason": "Investigate a reported extraction issue",
  "reference": "SUPPORT-123"
}
```

Use a genuinely future expiry within 24 hours; sample timestamps are illustrative. The pending request confers no customer access. A customer owner reviews its exact permissions, scope, purpose and deadline, then POSTs to the customer's grant `/approve` route:

```json
{"base_revision": 1, "reason": "Approved this investigation and its requested read scope"}
```

The requester cannot self-approve. Approval does not extend the requested expiry or enable writes. Expired/rejected/revoked requests cannot be approved. Reads are denied if staff status, MFA, recent authentication, workspace state or grant validity no longer permits access.

Customer rejection/revocation uses the same `base_revision` and `reason` shape. New grants cannot be created or accepted in closing/closed workspaces; existing grant use also requires an active workspace.

## Use a grant

Call existing customer APIs with all three:

```text
Authenticated Django session
X-Workspace-ID: CUSTOMER_WORKSPACE_UUID
X-Access-Grant-ID: ACTIVE_GRANT_UUID
```

The grant must belong to that account and exact workspace. The server rechecks acceptance/approval, current time, revocation, current account/staff/MFA state, permissions and resource scope. Invalid or wrong-account/workspace grants return 404; inactive/expired/revoked authority and disallowed actions return 403. Authentication/MFA setup routes remain reachable to refresh the account's own assurance.

Supplying the grant header explicitly constrains the request, even if the user separately has a broader native membership. Omitting it uses normal membership rules; a grant-only user cannot silently fall back to delegated authority. Use `/v1/access-grants` for delegated client selection; `/v1/workspaces` remains the native-membership list.

## Permissions and scope

| Permissions | Operations |
|---|---|
| `workspace.read` | Basic workspace metadata |
| `organisation.read`, `planning.read` | Organisation/licence and plan reads; require workspace-wide scope |
| `assessments.read` | Scoped assessment/run/result reads |
| `assessments.create` | Create assessments; requires workspace-wide scope |
| `evidence.read` | Scoped evidence metadata, extracted text, proposals and confirmed-fact reads |
| `evidence.download` | Original bytes, together with `evidence.read` and a current clean storage verdict |
| `evidence.upload` | Scoped synchronous/queued intake |
| `facts.review` | Confirm facts |
| `assessments.run` | Run/queue an assessment using reviewed facts |
| `assessments.review` | Existing assessment sign-off flow |
| `remediation.read`, `remediation.comment` | Scoped task/history reads and comments |
| `remediation.submit` | Fix submission, still requiring the existing assigned-owner eligibility rules |
| `remediation.retest`, `remediation.review` | Scoped retest/review with existing business and independence checks |
| `reports.read`, `reports.create`, `reports.review` | Scoped reports, snapshot creation and independent release review |
| `reports.export` | Generate/cache an approved report's audit pack |
| `reports.download` | Download the approved pack, including its bundled originals; requires `reports.read` |
| `jobs.read` | Scoped job metadata/status/queue summary |

Each listed permission is independent. Combined routes require all relevant permissions: `/evaluate` can confirm and assess, so requires `facts.review` plus `assessments.run`. A report's generation/review/download routes also require `reports.read`. Support requests accept only the read/download permissions.

Permission checks do not override existing owner assignment, reviewer independence, report approval/withdrawal, quarantine, incident pauses or legal-review limitations. Only C08 currently has an executable assessment rule.

Collections are filtered, not merely detail endpoints. Reports must fit the **whole** grant scope, including linked baseline/retest runs, evidence and remediation submissions. A mixed-scope report is hidden entirely; no partial ZIP is generated. Assessment-scoped grants cannot include workspace-wide planning data in reports. Task histories that include an out-of-scope later submission are likewise hidden until the customer issues an appropriate broader grant.

Grant requests fail closed on unsupported endpoints. They do not permit membership/invitation management, access-grant management, workspace exports/closure, retention or legal-hold administration, quarantine/scan administration, global operations/recovery, global library changes, planning writes or legacy Django development pages. Private object keys have no generic download route.

## Background jobs and revocation

Delegated extraction, assessment and approved audit-pack jobs pin the exact grant/revision, actor and account security revision. Authority is rechecked at execution and publication; report jobs retain their full-snapshot scope checks. Expiry can block a prepared result without a scheduler. Support cannot submit jobs.

Revocation atomically cancels queued/running/retry-wait jobs under that grant, invalidates leases and active scan tokens, and leaves original audit/evidence history. Late workers cannot publish. A grant cannot control a job submitted under another authority. Customer managers can cancel work, but cannot adopt/retry a revoked delegated job as if they were its requester.

Job fingerprints include delegated authority. Idempotency keys cannot replay another grant's operation. The existing one-processing-job-per-evidence-version contract remains: trying to reuse an evidence processing job across authorities returns 409 rather than adopting it. A separately versioned upload is required for a new processing authority.

Revoking a grant removes that grant's authority; a separately granted native membership remains independent. Deactivating a native membership also revokes that account's delegated grants in the workspace. Offboarding revokes all outstanding grants, and cancelling closure does not restore them. A recovery candidate revokes copied grants and records `recovery_revoked`; fresh customer consent is required after restoration.

Revocation is independently journalled before the database transaction commits. Journal failure rolls back the revocation and fencing. Earlier downloaded copies cannot be recalled, and external calls already in flight are not killed; subsequent authorised steps and publication remain fenced.

## Customer-visible audit history

Lifecycle records identify offers, requests, acceptance, independent approval, rejection, revocation and restore invalidation, with revision, actor, reason, request ID and time. Access records identify the grant, actor, route pattern, permitted capability, method, response status, safe resource/assessment identifiers and request/job IDs. Successful reads, downloads, denials and delegated job transitions are included.

No credentials, MFA proofs, document contents, raw URL queries or filenames are copied into these access records. The history APIs are read-only. Workspace exports include grant/lifecycle records and access history pinned to a numeric cutoff, so later read events do not invalidate their own snapshot. This is application audit history, not a claim that database administrators cannot alter storage.

## Automated verification

```powershell
python manage.py test tests.test_access_grants tests.test_recovery
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Tests use isolated databases/private roots, explicit MFA-assured session fixtures and a fictional clean scanner. They cover tenant/resource isolation, consent and self-approval restrictions, immutable scope, MFA/freshness, future starts/expiry, revocation and late workers, mixed-scope reports/tasks, authority-bound idempotency, customer history, membership/offboarding revocation and fresh consent after restore. No existing customer is granted access or contacted by migration/tests. Combined manual testing remains deferred.
