# Content-risk review, email-first engagements and readable audits

Implemented 14 December 2026. Django remains API-only; the existing Next.js workspace exposes these workflows. Provider selection, AI work, the complete backend suite and combined manual acceptance remain deferred. Human legal/professional approval is not inferred by any of these endpoints.

## 1. Bounded PII and content-risk observations

`content-risk/1` checks extracted text for ASCII email addresses, possible Nigerian phone/11-digit identifiers, credential-like assignments and a small set of suspicious instruction phrases. It records kind, source locator, character range, rule version, original SHA-256 and an extraction fingerprint. Raw matched values are withheld from observations and their API responses.

This is not a comprehensive PII detector, a general prompt-injection defence or a six-point ingestion firewall. Names, medical context, hidden graphics, handwriting, filenames/user-entered metadata, all card/identity formats and other sensitive content are not comprehensively recognised. Zero warnings does not establish that a file is PII-free or compliant. Malware quarantine still runs before parsing. The landing-page wording now describes these narrower capabilities.

Checks run through the existing extraction persistence hook for ordinary/queued/bulk evidence, materialised collector evidence and returned DPCO documents. Empty, incomplete, truncated or visually uncertain extraction requires explicit review. Scan bounds are one million extracted characters and 1,000 findings per original; limited coverage is recorded rather than silently reported as clear.

| Endpoint | Method | Contract |
|---|---|---|
| `/v1/assessments/{case}/evidence/{evidence}/content-risk` | GET/POST | Same-workspace native inspection/refresh of processed, released originals |
| `/v1/content-risk/{observation}` | GET | Native source-scoped observations, review history and derivative references |
| Same endpoint | POST | Independent native reviewer: `base_revision`, exact `fingerprint`, `outcome`, `reason`, `inspected_original:true` |
| `/v1/content-risk/{observation}/redactions` | POST | Native contributor/reviewer: `fingerprint`, `finding_ids`, `manual_ranges`, `assessment_id`, `reason` |
| `/v1/redacted-derivatives/{id}/approve` | POST | Independent native reviewer: exact derivative `sha256`, `reason`, `inspected_derivative:true` |

Review outcomes are `cleared`, `needs_redaction`, `restricted`. Clearance is the human's documented exposure decision, not a detector's compliance conclusion. Source authors cannot approve their own observations. Revisions, extraction fingerprints and detector/source integrity are rechecked; stale/tampered data conflicts. Native verification, role, current workspace and recent-authentication requirements apply. External engagement grants cannot triage customer content risks.

### Redacted derivatives

Select stored finding IDs and/or explicit manual `{locator,start,end}` character ranges. Overlapping intervals are merged. The backend replaces those spans with `[REDACTED]` in a **new extracted-text TXT document**; the parent original is unchanged. For a returned DPCO original, choose a same-workspace target assessment for the new evidence record. JSON-object returns use the same canonical extracted representation as their observations.

The derivative passes through the existing private-storage, malware and extraction flow, with normal citations and new findings of its own. It does not preserve the original PDF/DOCX/XLSX layout, images, signatures or issuer authenticity. It is not a visual PDF/image redaction tool, an official replacement certificate or automatic evidence of the original's regulatory contents. The user must inspect the actual derivative before an independent reviewer approves it for sharing. Remaining observations require their own triage.

Provenance retains the parent observation/hash, selected ranges, reason, creator and independent approver. Independence follows the full source lineage, bounded to 20 generations: adding another redaction generation cannot hide an original author. Report snapshots capture derivative references and include contributing authors/reviewers in independent-release exclusions. The original bytes are not silently added to a derivative-only report.

New external handoffs, explicit resubmissions and content downloads enforce content-risk clearance and derivative approval. Older evidence is evaluated from its retained extracted text when sharing is attempted; absent text requires explicit visual review. A later malware/security hold still permits historical engagement **navigation metadata**, while original downloads/signing remain blocked. Newly restricted content can also block engagement access. An old grant acquires no new permissions.

Originals and derivatives remain one hold/purge dependency family. Previews expose the whole family, including returned-parent derivatives and cached copies. Offboarding includes scoped observations, decisions and lineage. Restore keeps historical decisions but invalidates restored risk clearances and derivative approvals; new observations and fresh independent review are required. Evidence/private blobs still use the existing deletion journal.

## 2. Email-first invitations and multi-client portfolio

The customer no longer needs to find an existing account's numeric ID. A verified native owner/admin with MFA and recent authentication can invite an email address against an already signed, approved dossier.

`POST /v1/reports/{report}/email-invitations` requires `Idempotency-Key` and:

```json
{
  "email": "reviewer@example.test",
  "expires_at": "2026-12-30T12:00:00+01:00",
  "identity": {
    "name": "Invited reviewer",
    "organisation": "Reviewed DPCO organisation",
    "accreditation_reference": "Customer-reviewed claim",
    "verification_reference": "Customer identity-review record"
  },
  "reason": "Review the selected signed dossier",
  "acknowledge_identity_review": true,
  "enable_artifact_review": true,
  "enable_deliverables": true
}
```

Creation records an invitation and delivery outbox, with HTTP 202 and the same response shape/message for existing and unregistered addresses. It performs no recipient-account lookup and creates no access grant. Exact idempotent replay returns the existing invitation; changed replay conflicts. Expiry is bounded by the existing partner maximum of 90 days. Identity and accreditation remain customer-reviewed claims.

The email contains `/dpco?email_invitation={uuid}` on the validated configured frontend origin. This UUID is navigation, **not a bearer credential**. The recipient signs in or registers, verifies the exact invited email, enables MFA and recently authenticates. These normal account-security steps are not bypassed.

- `GET /v1/dpco-email-invitations/{id}` resolves only the current verified invited email. Other accounts get an unavailable response.
- `POST` to the same endpoint explicitly accepts with integer `base_revision` and `accepted:true`.
- Acceptance rechecks current customer authority, workspace lifecycle, invitation expiry/revocation, signed source, report scope, content risks and reviewer independence. It creates the existing narrow DPCO handoff/grant and accepts it atomically. No workspace-wide evidence permission is added.
- `GET /v1/reports/{report}/email-invitations` gives the customer invitation/delivery history.
- `POST .../email-invitations/{id}/resend` or `/revoke` requires current `base_revision` and `reason`. Pending sends deduplicate; superseded failed retries are cancelled; five generations maximum are retained. Revoking an accepted invitation revokes its access grant too.

### Delivery and restore

Existing `python manage.py dispatch_signing_invitations --limit 100` processes both legacy and email-first outboxes within the total limit. It uses the configured Django mail backend, honours incident pauses and revalidates authority before delivery. Failures use bounded retries/backoff and retain safe error codes. An outbox row is not proof of successful email delivery. No provider has been selected or real delivery demonstrated by tests.

Restores revoke these invitations and cancel pending/failed delivery rows in addition to the existing signing/grant resets. Closed/closing workspaces and revoked customer authority cannot send or accept invitations. Offboarding exports retain customer-scoped invitation, delivery and event history.

### Portfolio

`GET /v1/dpco-portfolio?limit=50&offset=0` requires the account's verification, MFA and recent authentication. It lists only that account's current report-scoped engagements across clients. Entries include company, captured cycle/report, expiry and acceptance state. Accepted engagements additionally expose their review state and counts of outstanding artifacts, returned versions and recommendations. Offered invitations reveal only acceptance context. Expired, revoked, inaccessible and other-account engagements do not contribute. Staff use approved support access instead.

The frontend portal includes pending email invitations and per-client entry points. Each dossier still opens under its own existing access-grant header. Portfolio membership never confers cross-client document access. Legacy numeric-ID invitations remain available under a collapsed compatibility section.

## 3. Readable audit outputs and historical register

- `GET /v1/reports/{report}/readable.pdf`: readable approved-snapshot report, exact scope/cycle, saved decisions, gaps/tasks, evidence/version index, source references, limitations and signatory/proof references.
- `GET /v1/reports/{report}/attestation.pdf`: a shorter customer attestation/proof-reference cover of the same source.
- `GET /v1/audit-register?limit=50&offset=0&q=...&audit_cycle_id=...`: native reviewer history of approved/withdrawn audit records, proofs and separately attributed filing assertions. The existing returned-deliverable register remains the issuer-reference/period document search.

Native reviewer authority is required for these outputs. Existing delegated report-read/download/signature-read scopes can retrieve only their own permitted dossier's PDF. Quarantine, source/report withdrawal, grant revocation, source/archive integrity, sensitive-annex fences and legal-pending limitations remain enforced. Each download has a SHA-256 response header and audit event. PDFs are generated from retained approved snapshots and current recorded proof status; they do not modify the original signed ZIP or produce a new embedded PDF signature.

The output explicitly states that it is a customer audit record, not a regulator-issued compliance certificate. A typed name, detached signature, PDF cover, customer-reviewed accreditation claim or human filing assertion does not automatically establish statutory certification, trusted timestamping, regulator acceptance or verified professional accreditation. Professional/legal wording approval remains pending.

ReportLab is pinned in backend requirements. Unicode fonts are embedded. Configure `AUDIT_PDF_FONT_PATH` for an appropriate installed TrueType font when needed; the Windows Arial/bundled Vera fallback is checked and unsupported glyphs are rejected rather than silently lost. Output is bounded to 300,000 source characters; select smaller reports if necessary. No persistent PDF cache is introduced, so deleted/quarantined source content cannot be recovered through a new output cache.

## Validation and remaining boundaries

Migration `0036_risk_email_readable` adds six workflow metadata tables. Existing auth, original storage and legal control mappings are reused. Tests use fictional originals and real Django permission/signature/storage/restore paths; browser tests use fictional API fixtures. A two-page fictional Unicode PDF was rendered and visually inspected. See `var/risk-email-*.log` for actual targeted results. No real regulator filing or invitation email was sent. Full-suite, combined live acceptance, production mail/storage/scanner configuration and professional wording approval remain separate work.


Final recorded checks: `var/risk-email-release-tests.log` reports **97 tests passed in 218.202 seconds**; `var/risk-email-readable-browser.log` reports **27 browser cases passed**. Six frontend API/configuration unit tests, TypeScript, `manage.py check`, migration-drift check and production build passed. The malformed-range test also passed independently. Earlier broader affected-module/restore runs supplied additional coverage; retained earlier failure logs precede the metadata-navigation and cached scanner-state corrections and should not be mistaken for the final release result. Full-suite and combined manual testing were not run.
