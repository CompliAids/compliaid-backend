# NDPA/GAID milestone 1: reviewed publication and C06/C07 workflows

Implemented in Django, API-only. This milestone reuses accounts/MFA, workspace permissions, document quarantine, extraction, cited fact confirmation, immutable assessments, jobs, remediation, reporting, exports and recovery. No pages, live regulator integration or automatic source approvals were added.

## Boundary

C06 checks the supplied designation, registration/annual coverage and significant-change notification evidence. C07 separates audit completion, CAR acknowledgement, the OHL renewal route and explicitly reviewed schedule dates. These are bounded evidence workflows, not legal certification or a complete Schedule 2 technical audit.

All source packages and runs retain legal_review pending. Privacy applicability is **confirm by processing role and designation**, rather than the CBN licence label. No tier is guessed from a fintech name, logo or customer count. Exempt means a proposed registration exemption, not an automatic exemption from every privacy obligation.

Seven catalogue controls now have executable support: C06, C07, C08, C09, C14, C15 and C17. The other 22 remain catalogue/planning entries. C06/C07 additionally require an explicitly selected published source package.

## Reviewed library publication

The archive remains research material until a source package is independently reviewed. Global publication is separate from customer workspace authority:

- A verified active staff account needs the native Django permission backend.add_librarypublication to draft a package.
- Reviewing, returning and withdrawing need backend.change_librarypublication. Staff status, workspace ownership and DPCO/support grants alone are insufficient.
- Publication mutations also require enrolled MFA and recent session-bound authentication. Existing superusers retain their explicit platform authority.
- The draft creator cannot approve or return their own draft, even if they hold both permissions.
- The package freezes the exact source text, edition SHA-256, page locators, source URLs, retrieval dates/filenames, reference number, effective interval and editorial date basis.
- The reviewer approves the exact package SHA-256 and explicitly acknowledges source completeness, transcription, provenance and dates. This does not approve customer applicability or a legal interpretation.
- Drafts have no update/delete API. Correction means a new immutable draft; return/approval/withdrawal history is append-only through the API.
- Published and withdrawn packages are readable by verified accounts. Drafts/returned packages are visible only to authorised native library editors. Explicit delegated access cannot expose drafts or administer publication.

Migration 0019 creates the records and nullable assessment link. It grants no editor permissions, enrols no MFA devices and publishes nothing automatically. Existing CBN controls do not require a privacy publication. Their prior assessment snapshot shape and idempotent run replay are retained.

### Endpoints

| Method and path | Behaviour |
|---|---|
| GET /v1/library/publications/candidates | Authorised editors obtain the exact candidate source-role mapping and missing passage IDs. |
| GET /v1/library/publications | List up to 100 packages; non-editors/delegates see published history only. |
| POST /v1/library/publications | Draft an immutable package. |
| GET /v1/library/publications/{id} | Read package metadata, payload and editorial history within visibility rules. |
| POST .../{id}/publish | Independent approval of the exact hash. |
| POST .../{id}/return | Independent return for correction. |
| POST .../{id}/withdraw | Stop new use of a published package. |

Draft body fields are controls (a unique nonempty C06/C07 list), effective_from, effective_until (date or null), date_basis, reason and source_passage_ids (the complete role-to-passage map returned by candidates).

Approval requires sha256, reason and acknowledge_source_review true (an actual JSON boolean). Return and withdrawal require sha256 and reason. Stale hashes, decided drafts and missing/changed source material are rejected.

The first milestone intentionally supports the archived NDPA/GAID editions below and a package interval starting no earlier than 19 September 2025. The effective date is an explicit editorial review boundary from the supplied research context; publication must document its basis. Historical/transitional application, new editions and later deadline notices need separate source/interpretation review. This is not a generic legal-update publisher.

### Archived sources

| Source | Edition SHA-256 | Included physical PDF pages |
|---|---|---|
| P01, Nigeria Data Protection Act 2023 | 5bfb22cf7b344e92ecca9b80decf73db694a0d1000c4f42188f46e047d8df075 | 7 (commencement/application), 29 (section 44). |
| P02, GAID 2025, NDPC/NDP ACT-GAID/01/2025 | e4359e90c9a11cd772f9605c797d6f36af000c58a27bfba251fa37a89824cc5a | 1 (reference), 13 (Article 7 measures for C07), 15–18 (designation/registration/audit provisions as applicable), 64–80 (all Schedule 2 for C07), 105–109 (all Schedule 7 for C06), 117 (issuance/fee schedule page). |

The standalone registration notice is reproduced in GAID Schedule 7; it is not silently combined with a separate incompatible edition. The gazetted Act's Bill-labelled schedule/header quirks do not cause substitution of the separate Bill 2022.

Sources are reused from the existing archive. The online NDPC URLs could not be refreshed through the browsing tool during implementation; no new online currentness verification is claimed. Publication reviewers must check operative editions/current directions. Indexed OCR-unreviewed text, absent provenance, non-HTTPS/missing-date retrievals and bytes that fail the edition hash check cannot be approved. Native text is still subject to editorial verification.

## Assessment workflow

Use the existing authenticated session, CSRF and X-Workspace-ID contract:

1. Obtain a published package through the library API.
2. POST /v1/assessments with entity, application, environment, start, end, control C06 or C07 and publication_id.
3. Upload through the existing evidence or evidence/jobs API.
4. Inspect facts/candidates or evaluate with an empty JSON object. Review every proposed value and source excerpt.
5. Confirm the returned confirmation_input through evaluate, or PUT facts then POST runs.
6. Read the saved report, generate assigned missing-evidence tasks, submit fixes, retest and obtain independent fix approval.
7. Include saved runs in independently approved reports/audit-pack exports.

An assessment pins a package at creation. Its complete period must be inside that package's effective interval. New cases, previews, synchronous runs and queued publication all recheck that the package remains published and its archived bytes/transcription are intact. There is no silent switch to a newer package.

Withdrawal fences new assessments/runs/jobs. Historical saved runs remain readable with their original findings/citations; current_source_publication_state discloses withdrawal. New report snapshots disclose withdrawn source use as a limitation. Existing approved report/archive bytes remain historical snapshots.

Audit packs include sources/publications.json with the package payload/hash/history, alongside original NDPA/GAID PDFs, source provenance and the normal SHA-256 manifest. Workspace exports include only source packages/history referenced by that workspace. Hashes establish byte integrity, not an external digital signature.

Recovery withdraws restored published packages and records a system withdrawal with no invented human actor. Fresh independent publication review is required before new assessments; this prevents an old backup from reviving a later-withdrawn approval. Source database records are not changed by an isolated restore rehearsal.

## Facts and review

CSV/JSON records need entity, application, environment, kind and a timezone-aware ISO at. The service attaches version and row locator. Reviewers can also transcribe facts against extracted PDF/TXT page/line citations. Arbitrary privacy prose is not automatically interpreted, and C08 access-review heuristics are not reused.

Facts normally need an in-period observation. Identity, classification, registration, audit/filing support and DPCO credential records may predate the assessment where they still cover the declared period. Significant-change events and their notifications must be in the assessed change period. No fact after the assessment end is accepted. Citation resolution, version freshness, quarantine and reviewer permissions remain mandatory.

| Fact kind | Required additional fields |
|---|---|
| privacy_entity | registered_name, established_on, business_started_on |
| privacy_classification | tier, role, rationale, valid_from, valid_until |
| privacy_change | change, significant, detail |
| registration_receipt | registered_name, tier, registration_id, receipt_type, valid_from, valid_until, status, authority |
| registration_change_receipt (C06) | registered_name, change, receipt_ref, status, authority |
| privacy_obligation_plan (C07) | audit_period_start, audit_period_end, audit_due_on, filing_due_on, deadline_review, audit_cycle, filing_cycle, deadline_basis |
| privacy_audit (C07) | registered_name, audit_period_start, audit_period_end, report_ref, workpapers_ref, audit_scope, auditor, status |
| privacy_filing (C07) | audit_period_start, audit_period_end, registered_name, tier, receipt_ref, channel, provider, status, authority |
| dpco_credential (C07) | provider, licence_ref, valid_from, valid_until, checked_by, verification_basis |
| filing_exception (C07) | approval_ref, approved_by, valid_from, valid_until |

Allowed values:

- tier: UHL, EHL, OHL; classification also permits non_major, exempt and unknown.
- role: controller, processor or both.
- significant: yes or no.
- receipt_type: initial or renewal.
- Receipt/filing status: acknowledged, payment_only or rejected.
- Receipt authority must identify NDPC; another authority creates a conflict.
- Audit status: completed, draft or incomplete.
- deadline_review: confirmed or pending. audit_cycle and filing_cycle: first or annual.
- Filing channel: dpco_portal, portal or approved_alternative.
- Dates use YYYY-MM-DD. UHL/EHL registration valid_until may be not_stated; OHL needs evidenced annual coverage no longer than twelve months.
- A proposed non-major/exempt plan can use filing_due_on not_required. That value never satisfies a major-importance filing timing check.

### C06 registration and changes

Identity and classification are independent checks. A classification needs a reasoned role/tier covering the full assessment period. Conflicting, unknown, expired or out-of-period designation remains unresolved. Significant changes reopen designation until the reviewer provides a subsequent classification observation.

Registration needs an NDPC acknowledgement matching legal entity, tier and evidenced coverage. A payment alone is unknown registration. UHL/EHL do not receive an invented annual renewal requirement; their initial acknowledged registration can support later periods. OHL needs current annual coverage. Unrelated names, authorities, tiers or conflicting registration IDs do not pass.

Each supplied significant change needs a matching notification acknowledgement. The source's 60-day interval is checked on dates, including its boundary. An acknowledged later notification is an observed evidence timing gap; an absent receipt is unverified notification, not proof that notification never occurred. Legal qualification of a change and any applicable directions remain human decisions.

Proposed non-major/exempt registration routes are not_required_candidate, not automatically legally not applicable or compliant. This first workflow does not infer a date of becoming major importance or enforce an initial six-month registration clock from an arbitrary classification observation.

### C07 audits, filings and OHL renewal

The obligation plan identifies the exact reporting period, first/annual route, reviewed dates and the basis for current directions. Audit completion needs a completed attributable report, workpaper reference and explicit scope for this entity and period. The record must cover the audit period through completion. An acknowledgement alone cannot demonstrate an audit.

CAR acknowledgements are matched separately to the same entity, tier and audit period. UHL/EHL require dated licence evidence for the named filing DPCO through the portal, or an explicit NDPC-approved alternative. Granting a partner/DPCO access to the platform does not establish the provider's professional licence. DPCO credentials are reviewer-verified exhibits, not a live regulator lookup.

For OHL, supported annual renewal removes the annual CAR evidence request for that renewed route. Audit completion remains required. Initial registration is not silently treated as annual renewal. Without renewal support, the CAR/renewal evidence remains unverified rather than being labelled a legal failure. Non-major/registration-exempt proposals do not automatically receive a CAR clock.

Audit and filing/renewal timing are separate. They are compared against a confirmed human-reviewed schedule, not automatically enforced statutory deadlines. Pending review, unknown dates and unverified extensions stay unknown. Nominal first-audit (15 months from business commencement) and post-Act first-CAR (15 months from establishment) dates are surfaced as review aids only; business and establishment dates are not conflated. The exact 12 June 2023 establishment boundary is not forced into a guessed first-filing route.

The milestone does not calculate fees/penalties, infer all annual deadlines, verify every Schedule 2 response, determine legal exemptions, directly register/file with NDPC, or certify a DPCO. These remain separate human review/integration/control work.

## Remediation and history

Existing owner/deadline assignment, notifications, fix submission, independent review and retest APIs are reused. The source finding/request and target are retained.

Automatic closure cannot change the assessed period, legal entity, a known tier/role, verified establishment dates, reviewed schedule dates/basis or significant-change identity to hide the original gap. An unknown designation or pending deadline review may be completed by supported review without moving the underlying scope or dates. Earlier findings and pending legal review remain visible.

## Development verification

Run from the activated environment:

~~~powershell
python manage.py migrate
python manage.py test tests.test_privacy_milestone
python manage.py test
~~~

The tests use actual archived NDPA/GAID bytes and native page text, fictional accounts/evidence, disposable databases/files and the existing explicit test-only clean scanner. No real source package or customer evidence is created. Combined manual testing remains deferred.

Verified on 4 December 2026: the final full suite passed all 331 tests, including 27 privacy/publication tests, a new recovery approval-reset test and an existing-control replay compatibility test. Django system and migration-drift checks passed. Migration 0019 was applied after a database/private-file backup. Existing business records, source material and all 13 private files were preserved. The real database has zero publication/approval records; actual source review and role assignment remain explicit human operations.

Fictional packets and their expected outcomes are in [the milestone sample folder](../research/evaluation/privacy-milestone-1/README.md). They require an actually reviewed published source package before API execution.
