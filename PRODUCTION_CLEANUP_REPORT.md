# Backend integration and production cleanup

## Changes

- AI is paused: the local analyst and inference flags are disabled, the model bridge is stopped, and the assessment AI tab is hidden. Experimental source remains available for later work.
- Company and external DPCO identities require separate accounts and email addresses. Inviting a company account cannot convert it into a DPCO, including accounts without membership history. The frontend explains the boundary and offers sign out. Existing backend workspace and reviewer permissions remain authoritative.
- All normal console routes now use authenticated backend records, including legacy demo query selectors. Removed the generated company iframe, public demo HTML/CSS, its generator hook and obsolete tests. The standalone reference builder now writes outside frontend public assets.
- Removed the fictional snapshot loader and internal help/strategy financial assumptions. Moved the internal workflow brief out of the frontend source. Strategy links redirect to Help. Snapshot JSON now comes from the user.
- Added Django CSRF and clickjacking middleware. Expanded Docker build exclusions for local databases, credentials, caches, generated output, internal references and experimental assets.
- Preserved required control definitions, legitimate configuration, explicitly illustrative public landing previews and actual customer records. No customer database records were deleted.

## Local verification

- New snapshot/AWS capture and DPCO/account regressions: 54 passed (`var/backend-production-cleanup-tests.log`).
- Account, standalone DPCO and proxy security checks after middleware changes: 34 passed (`var/production-cleanup-auth-security-tests.log`). These overlap the preceding suite; counts are not unique totals.
- Frontend typecheck, production build and 9 unit tests passed. Browser suite: 65 passed, 4 intentionally skipped AI checks (`var/production-cleanup-browser-tests.log`).
- Live browser/Django suite: 8 passed, 1 intentionally skipped AI test (`var/production-cleanup-live-tests.log`). Verified real snapshot preview/upload and worker completion, company signup/verification and DPCO conversion denial, assessment persistence, recovery, MFA, team/object isolation, CSRF/private endpoint protection and evidence release state.
- Production dependency audit: zero reported vulnerabilities in npm production dependencies (`var/production-dependency-audit.json`). Python dependencies were not audited in this pass.
- Synthetic production settings: security configuration valid; Django deployment check reports two domain-specific HSTS warnings (include subdomains and preload). These were not enabled without a verified HTTPS subdomain policy (`var/production-cleanup-settings-check-final.log`).
- Local production frontend responds at http://127.0.0.1:3000/workspace; removed demo HTML returns 404; /strategy redirects to /help. AI flags verified off.
- Existing database metadata check found no external DPCO accounts with active native company memberships.
- Targeted backend diff whitespace checks passed. The frontend full diff check reports a preexisting trailing blank line in settings.tsx, outside this cleanup.

## Remaining release boundary

These are local checks, not a production deployment or a complete certification. Verify the target environment's TLS/origins, secret management, email delivery, durable database/private storage, backups and restore, worker scheduling and provider authorisation before release. Snapshot observations remain unverified evidence and do not approve controls. Real AWS collection is a separate customer-authorised workflow. Earlier full-suite and integration receipts are documented in SECURITY_BRANCH_INTEGRATION.md; this pass focused on the changed account, security and snapshot workflows.

No commit, push or deployment was performed. Unrelated existing work was preserved.
