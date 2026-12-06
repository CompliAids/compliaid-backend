# C04 processor governance

Implemented 5 December 2026 in the existing Django API as the C04 portion of remaining-work checklist section 3. Reuses approved processing-register inputs, independently published source packages, private originals, cited fact confirmation, assessment review, jobs, remediation/retests, lifecycle and audit/workspace exports. No pages or automatic regulator submissions were added. Combined manual testing remains deferred.

## Two independent requirement scopes

| `requirement_key` | Evidence question |
|---|---|
| `processor_contract` | Is there an attributable executed written agreement covering the selected parties, processing and period, with human-reviewed clause evidence? |
| `processor_review` | Were scoped supplier checks actually performed, with an explicit result, issue population and verified follow-up? |

Each scope has its own assessment, requirement, confirmed facts, findings, independent review and lifecycle decision. Agreement clauses are design evidence. They cannot be imported into the operating-review scope as completed checks. A supported review does not approve contract design. Shared originals do not merge decisions.

The reviewed source-package candidates are NDPA section 29 across P01 PDF pages 19–20; GAID Article 34 across P02 pages 39–40; Schedule 2 Part 5 context on pages 79–80; and the existing scope/reference/issue pages. Cite GAID 2025, reference `NDPC/NDP ACT-GAID/01/2025`. Source publication remains an editorial/evidence gate, not legal applicability approval. This implementation does not execute the separate CBN bank third-party route in the research catalogue; CBN licence mapping remains pending legal review.

## Prerequisites and creation

Use the existing authenticated workspace APIs, sessions/CSRF and granted permissions. A named human reviewer is required for approval; anonymous dev principals cannot approve C04 runs or fixes.

1. Draft and independently publish a C04 package through `/v1/library/publications`, using the exact role map from `/v1/library/publications/candidates`. No real source package is automatically approved.
2. Select a current independently approved `/v1/document-inputs` version containing `processing_activities`, belonging to the assessed verified company and workspace. Its application/environment and period must cover this case.
3. `POST /v1/assessments`:

```json
{
  "entity": "Fictional Shared Bank",
  "application": "Identity Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "control": "C04",
  "publication_id": "<published-C04-package-UUID>",
  "requirement_key": "processor_contract",
  "processing_input_id": "<approved-input-version-UUID>",
  "register_observed_at": "2026-06-20T09:00:00+01:00"
}
```

The bound input, source package, scope, requirement key and explicit reviewer-supplied observation are immutable. Upload time does not become evidence of register accuracy. Use a new case for a replacement binding or different scope.

Create a separate `/v1/compliance/requirements` record for each case, using the source passage for its selected key. Link the original cited by the approved input's `processing_activities` field through the existing evidence-link API. Register proposals use the original version/locator without copying or auto-confirming files.

Processor details are versioned cited facts within each scoped assessment, not a new automatically populated global vendor directory. The approved register's free-text `processors` value is not split into guessed identities. A human explicitly supplies the engagement population and `register_basis`, confirms the activity mapping and reviews its source evidence.

## Evidence contract

Upload typed JSON arrays/CSV through the existing private evidence endpoint, or manually transcribe reviewed PDF/TXT facts with exact original citations. Narrative supplier extraction and AI legal review are outside this milestone.

Every typed row has matching `entity`, `application`, `environment`, `kind` and an offset-aware `at` timestamp in the assessment period. Confirmation includes the current `version` and exact `locator`. Activity IDs must exist in the pinned approved register; register-derived fields must match the approved data and original citations exactly. All ordinary strings are required; use `not_stated` for unknown values where appropriate. Unknown values do not pass completeness checks.

| Kind | Additional fields |
|---|---|
| `processing_activity` | Existing register-derived C02 activity fields. Proposed for review from the pinned input. |
| `processor_population` | `engagement_count` (integer 0–5000), `scope_basis`, `subprocessor_scope`: `included`, `none_confirmed`, `unknown`. Count distinct activity/processor pairs. |
| `processor_engagement` | `activity`, `processor` (stable scoped ID), `legal_name`, `identity_ref`, `relationship` (`direct` or `subprocessor`), `parent_processor`, `processing_role` (`controller`, `processor`, `uncertain`), `activity_scope`, `register_basis`, `processing_starts_on`. The role is the assessed entity's engaging role for the activity. |
| `processor_agreement` | `activity`, `processor`, `agreement_ref`, `engaging_party`, `engaged_party`, `execution_status` (`executed`, `draft`, `pending`), `signed_on`, `effective_from`, `effective_until`, `reviewed_by`, `reviewed_on`. |
| `processor_clause` | `activity`, `processor`, `agreement_ref`, `clause`, `section_ref`, `assessment` (`present`, `missing`, `uncertain`, or conditionally `not_applicable`), `rationale`, `reviewed_by`, `reviewed_on`. |
| `processor_review` | `activity`, `processor`, `agreement_ref`, `review_ref`, `scope_basis`, `performed_on`, `review_due_on`, `reviewed_by`, `result` (`clear`, `gaps`, `uncertain`), `issue_count` (integer 0–5000). |
| `processor_review_check` | `activity`, `processor`, `review_ref`, `topic`, `outcome` (`supported`, `gap`, `uncertain`, or conditionally `not_applicable`), `evidence_ref`, `rationale`. |
| `processor_review_issue` | `activity`, `processor`, `review_ref`, `issue` (stable scoped ID), `description`, `owner`, `due_on`, `disposition` (`open`, `resolved`), `action_ref`, `verification_ref`, `verified_by`, `resolved_on`. Unresolved completion fields may be `not_stated`; they do not prove resolution. |

Both scopes accept register activities, population and engagement facts. Only contract cases accept agreements/clauses. Only review cases accept performed reviews, review checks and review issues.

Dates are ISO dates. Signature/review/performance/resolution events cannot be later than the observation that reports them. For a draft or unsigned agreement, `signed_on` may be `not_stated`; its design remains unestablished. `effective_until` may be explicitly `open_ended` when supported by reviewed tenure evidence; no expiry date is invented.

Each engagement has one consolidated agreement version or review reference for the selected scope. Conflicting versions/results require reconciliation. Refer to the actual master agreement/addendum bundle rather than silently choosing one favourable clause version.

## Contract design checks

The written agreement must identify the correct parties, be executed and cover the selected processing period. Its signature must be no later than the first covered day, `max(case.start, processing_starts_on)`, and no later than its recorded review. A later agreement cannot repair an earlier uncovered period by backdating; a future case can assess its own coverage separately.

Direct engagement uses the assessed entity as engaging party. A subprocessor agreement uses the named upstream processor as engaging party. The chain must be explicit, acyclic, scoped to the activity, rooted in a direct engagement and consistent with processing-start dates. The system does not assume that the customer directly signs every subcontract.

The clause keys cover section 29(1)(a–e):

`s29_compliance`, `s29_rights_assistance`, `s29_security`, `s29_demonstration`, `s29_subprocessor_notification`.

They also cover GAID Article 34(2)(b–t):

`party_names`, `party_addresses`, `principal_agreement`, `purpose`, `location`, `scope`, `lawful_bases`, `responsibilities`, `technical_measures`, `dpia_outcome`, `potential_risks`, `ndpa_compliance`, `confidentiality`, `tenure`, `restrictions`, `indemnity`, `insurance`, `force_majeure`, `dispute_resolution`.

Each key needs a cited section, attributable human assessment and rationale matching the selected agreement reference. Only conditional `dpia_outcome` permits an explicitly reviewed `not_applicable` rationale. It does not create or approve a C03 decision. Recorded terms do not establish enforceability, adequate protection, registration applicability, lawful transfers or performed controls; these remain separate evidence and professional judgments.

## Operating review and follow-up checks

A review needs actual performance within the selected period and after engagement begins, a named reviewer, scope, agreement/review reference, explicit result and customer-supplied next-review date covering the selected period. No statutory or universal quarterly cadence is inferred.

The review topics are `ndpa_accountability`, `security`, `rights_assistance`, `subprocessor_compliance`, `incident_protocol`, and `dpia_involvement`. These are the milestone's selected evidence checklist, not a claim that every item has identical statutory applicability to every supplier. Each needs actual check references and human rationale. A registration/accountability check must explain the applicable role/status; the system does not infer that every supplier must register with NDPC.

Conditional `not_applicable` is permitted only for DPIA involvement and subprocessor compliance. The latter also needs an explicitly confirmed absence of subprocessors in the population. Existing subprocessors cannot be waived by a topic label. A provider certificate or agreement audit-right clause does not itself record a performed supplier review.

Review checks and issues must match the selected review reference. A clear result requires an explicit reconciled zero issue count; a gaps result requires a reconciled positive issue population. Each open issue keeps its owner and due date. Resolution requires actual action and verification references, named verifier and a resolution date after or on the review date and within the period. Closing a ticket without verification evidence remains unestablished. Unknown or conflicting outcomes stay visible.

This scope assesses selected engagement reviews and follow-up. It does not add a termination-specific disposal/access-revocation checker, determine transfer legality, or approve C02/C03/C06/C07/C08/C11 decisions. The surrounding archived Schedule 2 context is retained for professional review; no full-catalogue legal certification is implied.

## Confirmation, independent acceptance and Met

Use the existing endpoints:

1. `GET /v1/assessments/{case}/facts/candidates` or `POST .../evaluate` with `{}` previews cited proposals.
2. Review originals and submit the full `base_revision`, `versions`, `facts` confirmation through `POST .../evaluate` (or the separate confirmation/run endpoints).
3. A saved run remains `awaiting_review`. Names in uploaded fields are attributed statements, not authenticated application approval.
4. A different named reviewer calls `POST /v1/assessments/{case}/runs/{run}/review`:

```json
{
  "outcome": "accepted",
  "reason": "Reviewed the supplier/activity mapping and selected contract or performed-review evidence; legal applicability remains pending.",
  "acknowledge_processor_review": true
}
```

Acknowledgement is required for accepted and returned C04 reviews. Acceptance rechecks the current publication, approved input, confirmation revision, evidence versions, links and clean processing state. Reviewer identity, reason, acknowledgement and time are recorded in immutable decision history. Reports expose `human_review_required`, `review_status` and `decision_review`.

Accepting a report containing gaps does not make its findings pass. Met still needs the existing independently accepted current run, supported evidence review and separate guarded human lifecycle approval for this exact requirement. Contract Met cannot approve the operating-review requirement. Stale input/source/evidence invalidates current support; historical findings remain reproducible.

## Existing integrations

Missing-evidence findings become tasks through the existing remediation APIs, with owners/deadlines and immutable targets. C04 fix acceptance requires `acknowledge_processor_review: true`, a named independent reviewer and successful current retest. Source/register support is rechecked before closure. Retests cannot change the requirement, period or source edition; drop or repurpose known activities/processors/chains/issues; move processing-start or known issue due dates; or shrink engagement/issue populations to hide gaps. Completing missing context with reviewed evidence is allowed.

An evidenced open issue cannot be resolved by replacing it with an earlier completion day or older/same-time observation. Resolution requires a later verified observation and a completion date no earlier than the observed open date. Same-day fixes remain possible with later verified observation evidence. Correction of contradictory historical source records requires explicit review rather than automatic task closure.

Background assessments use `/v1/assessments/{case}/runs/jobs` and recheck source/input support at execution. Original-input access is included in delegated scope checks; expiry/revocation still apply. Assessment holds protect cited register originals even before linking. Existing private-storage, retention, offboarding and restore-review protections apply through the reused input/publication models.

Audit packs and workspace exports retain separate requirement keys, source publications and original provenance, with shared originals included once. Filter `/v1/compliance/requirements` or `/v1/compliance/summary` by `control=C04` and/or `requirement_key`. Source/input withdrawal blocks new work and current approval while preserving historical reports.

## Validation and next work

With the virtual environment already active:

```powershell
python manage.py test tests.test_c04_processors --noinput
```

Backend tests use fictional suppliers and actual archived source bytes in an isolated database. They cover publication, register bindings/citations, design/review separation, wrong/draft/expired agreements, clauses, conditional rationale, processor chains, performed reviews, issue populations/follow-up, permissions and independent review, stale acceptance, jobs, grants, holds, retests, human Met and exports.

Validation on 5 December 2026: **all 476 backend regression tests passed**, including 27 C04 scenarios (`var/c04-processors-full-suite.log`). After the final isolated retest-chronology tightening, **three affected C04 tests passed again** (`var/c04-final-retest-checks.log`), covering backdated and same-day evidence, verified follow-up and independent task closure. Django system checks and migration drift checks passed. Existing business rows and 13 private files were preserved; no real C04 assessments, source publications or customer approvals were seeded.

No new tables or migrations are required. No real customer source publication, supplier approval, assessment or lifecycle decision is automatically seeded. Combined manual testing, professional legal acceptance and deployment testing remain open. Next in checklist section 3 is **C11 privacy incident readiness**; C05 remains conditional on pilot data flows.
