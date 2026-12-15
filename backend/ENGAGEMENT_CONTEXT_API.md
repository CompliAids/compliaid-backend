# External engagement context and dossier navigation

Implemented 14 December 2026. The existing external portal now resolves its dossier from the authenticated reviewer's own grant. No database migration, new role or signing protocol is introduced.

## Reviewer flow

1. The invitation links to `/dpco?engagement=<grant UUID>`. This is navigation, not a bearer credential.
2. The reviewer signs in with the invited verified account and completes MFA/recent authentication. The query survives the existing login/MFA flow.
3. `GET /v1/access-grants/{grant_id}/engagement` returns the authorised workspace display name, report title/ID, handoff ID, internal signature ID/hash, current grant revision/state/expiry, endpoints and navigation actions.
4. Offered context has `actions.accept: true` and `actions.open_dossier: false`. Acceptance still uses the existing POST `/v1/access-grants/{id}/accept`, its current `base_revision`, session and CSRF checks.
5. The portal refetches context and opens the resolved report under `X-Workspace-ID` and `X-Access-Grant-ID`. There are no manual report/handoff ID fields or reference-label parsing.
6. Report, ZIP download and signature endpoints retain all independent permissions, scope, quarantine, integrity, signer and download-receipt checks.

Own-grant list/detail responses include `engagement_context_url` and `review_url` when a signing handoff exists. Ordinary partner/support grants gain no signing access. Historical navigation pointers do not make revoked or expired context accessible.

## Context contract

The endpoint looks up `grantee=request.user`. It needs no caller-supplied workspace/report binding, and another workspace/report in headers/query parameters cannot redirect it. Context includes:

```json
{
  "grant": {"id":"<grant>","status":"offered","revision":1,"expires_at":"<timestamp>"},
  "workspace": {"id":"<workspace>","name":"Customer workspace name"},
  "report": {"id":"<report>","title":"Approved historical report title"},
  "handoff_id":"<handoff>",
  "internal_signature":{"id":"<signature>","sha256":"<envelope hash>"},
  "actions":{"accept":true,"open_dossier":false},
  "review_url":"/dpco?engagement=<grant>",
  "endpoints":{"accept":"/v1/access-grants/<grant>/accept","report":"/v1/reports/<report>"}
}
```

The actual `grant` retains the existing full summary. Context excludes the report snapshot, document contents, evidence inventory, challenge bytes and other reviewers' identities/proofs. Successful reads are audited without advancing grant revision/history. Responses use `Cache-Control: private, no-store`.

Offered and accepted reads require an active verified non-staff grantee, enabled MFA, recent authentication, the offered/active period, no revocation and an active customer workspace. Existing handoff validation rechecks customer authority, released-report integrity and the internal signature/key/MFA chain. Accepted reads also run existing delegated report permissions, case-scope and annex checks. Foreign/non-signing lookups return 404; permission and expiry failures generally return 403; existing conflicts such as workspace shutdown retain 409 behavior.

`open_dossier` describes report navigation, not guaranteed availability of every later operation. A readable historical report can still have evidence under quarantine; ZIP download and signing continue to reject blocked support.

## Invitation origin

Set `COMPLIANCE_FRONTEND_ORIGIN` on Django/dispatch processes, for example `https://compliance.example.com`. Development defaults to `http://127.0.0.1:3000`; production has no implicit destination and requires configured HTTPS. Credentials, non-origin paths, query/fragment injection, backslashes, whitespace and malformed ports are rejected. Loopback HTTP is accepted only outside production. Neither request Host nor client redirect inputs choose the destination. Invalid configuration makes outbox delivery fail/retry rather than sending an unsafe link.

The existing dispatcher includes the link, grant reference and expiry without private dossier contents or authentication/signing secrets. Implementation tests use local-memory email; no real invitation delivery was triggered. Deployment delivery/scheduling remains separate.

## Verification boundaries

Final targeted results: 76 backend tests passed (`tests.test_audit_signatures`, `tests.test_engagement_links`, `tests.test_access_grants`), including 16 new context/link regressions. Four focused portal browser tests and five API-client/configuration tests passed. TypeScript, the frontend production build, `manage.py check` and `makemigrations --check --dry-run` passed; no migration is needed. Logs: `var/engagement-context-final-backend.log`, `var/engagement-context-browser-fixed.log`, and `var/engagement-context-frontend-build.log`.

Targeted backend tests follow the actual invitation email link through context lookup, acceptance, exact report/ZIP download and cryptographic countersigning using API-returned IDs. Negative cases cover foreign/anonymous users, ordinary grants, MFA/re-authentication, verification, expiry/revocation, customer authority, shutdown, narrowed scope, withdrawn reports, missing permissions, parent-key revocation, quarantine and unsafe link settings. Frontend fixture tests cover list/deep-link navigation, login continuation, acceptance, unavailable links and scope headers.

The full backend suite and combined manual testing remain deferred. Audit cycles, per-artifact auditor feedback, returned deliverables and email-first invitations remain separate milestones. This completes BA01 only.
