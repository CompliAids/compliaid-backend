# C03 high-risk processing and DPIA screening

Implemented 5 December 2026 in the existing Django API. This is the C03 portion of remaining-work checklist section 3. It reuses reviewed library publication, approved processing-register inputs, shared original evidence, fact confirmation, independent assessment review, remediation/retests, jobs, compliance lifecycle and audit packs. No pages were added. Combined manual testing remains deferred.

## Separate requirement decisions

| `requirement_key` | What is checked |
|---|---|
| `dpia_screening` | An explicit change/processing population; nature, scope, context, purposes, processing role and start date; attributable trigger decision and rationale before processing. |
| `dpia_assessment` | Timely screening establishing a required DPIA, followed by scoped, dated assessment content and review before processing. |
| `dpia_risk` | Screening and assessment evidence, an explicit risk population, mitigation implementation references, residual-risk rationale and accountable human decisions. Continuing high risk remains escalated. |

Use a separate assessment and workspace requirement for each key. Sharing the same original or source page does not share a decision. No outcome automatically changes a requirement to Met.

The source package contains archived NDPA section 28 (P01 PDF page 19), scope context, GAID reference/issue pages and the **whole Schedule 4, PDF pages 82–100**. Publication still requires an authorised source editor and a different MFA-authenticated reviewer. Source publication is not legal applicability approval. Existing CBN licence mappings remain pending legal review.

## Prerequisites and case creation

1. Independently publish a C03 source package through `/v1/library/publications`. `/v1/library/publications/candidates` lists the exact required source-role map. No package is automatically approved for real workspaces.
2. Use an approved, current `/v1/document-inputs` version containing `processing_activities`. It must belong to this workspace and verified company profile; its application/environment and period must cover the case. Refer to [document drafting](DOCUMENT_DRAFTING_API.md) for input creation/review.
3. Create the case with `POST /v1/assessments`:

```json
{
  "entity": "Fictional Shared Bank",
  "application": "Identity Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "control": "C03",
  "publication_id": "<published-C03-package-UUID>",
  "requirement_key": "dpia_screening",
  "processing_input_id": "<approved-input-version-UUID>",
  "register_observed_at": "2026-06-20T09:00:00+01:00"
}
```

The observation timestamp is explicitly supplied by the reviewer; upload time is never used as proof of when a register was accurate. Binding fields are immutable. New input versions or changed scope require a new bound case rather than silently reinterpreting an old run.

Create `/v1/compliance/requirements` for the assessment with `source_passage_id` from its selected source role, then use `/v1/compliance/requirements/{id}/evidence-links` to link an original cited by the input's `processing_activities` field. This produces reviewable activity proposals without copying files or confirming facts. An assessment-scoped legal hold protects register dependencies even before an explicit link is added.

## Evidence contract

Upload through the existing private evidence API. JSON arrays/CSV typed records produce candidates; PDF/TXT originals support cited manual fact transcription. This milestone does **not** add automatic narrative DPIA extraction or AI risk classification.

Every typed record includes `kind`, matching `entity`, `application`, `environment` and an offset-aware `at` observation timestamp in the case period. Confirmation adds the current original `version` and exact `locator`. `activity` must match the pinned register, and register-derived fields must exactly match approved data and its original citations.

| Kind | Additional fields |
|---|---|
| `processing_activity` | Proposed from the approved register using the existing C02 field contract. |
| `processing_change` | `activity`, `change`, `nature`, `scope`, `context`, `purposes`, `processing_role`, `processing_starts_on`. Role: `controller`, `joint_controller`, `processor`, `uncertain`. |
| `change_population` | `change_count` (integer 0–5000), `scope_basis`. |
| `dpia_screening` | `activity`, `change`, `trigger_basis`, `rationale`, `outcome`, `reviewed_by`, `reviewed_on`. Outcome: `required`, `not_required`, `uncertain`. |
| `dpia_assessment` | `activity`, `change`, `dpia_ref`, `description`, `necessity_proportionality`, `rights_risks`, `safeguards`, `stakeholder_consultation`, `completed_on`, `reviewed_by`, `reviewed_on`. |
| `dpia_risk_population` | `activity`, `change`, `dpia_ref`, `risk_count` (integer 0–5000), `scope_basis`. |
| `dpia_risk` | `activity`, `change`, `dpia_ref`, `risk`, `harm`, `mitigation`, `implementation_ref`, `residual_level`, `residual_basis`, `decision`, `decision_basis`, `decision_owner`, `reviewed_by`, `reviewed_on`. Residual: `high`, `not_high`, `uncertain`. Decision: `proceed`, `defer`, `stop`, `pending`. |
| `dpia_consultation` | `activity`, `change`, `dpia_ref`, `reference`, `submitted_on`, `response_ref`, `outcome` (`pending` or `responded`). |

Screening cases accept change/population/screening facts and register activities. Assessment cases additionally accept DPIA content. Risk cases additionally accept risk populations, risk decisions and consultation records. Other requirement facts are rejected rather than borrowing their outcomes.

All event dates are ISO dates. Review, completion and submission cannot be later than their observation. Processing start may be a planned future date and must be supported by the cited evidence. With date-only evidence, the check requires a strictly earlier review/submission date to establish “prior”; a same-day event needs clarification rather than an inferred time ordering. Completion must precede or equal its review, and risk review must follow or equal DPIA review and precede processing.

Counts must reconcile to supplied distinct change/risk IDs; zero counts do not establish adequate screening or risk coverage. Missing/unknown information remains unknown. Conflicting decisions or scope references remain visible. No universal trigger list, risk score, review cadence or launch approval is inferred.

## Fact confirmation and required human review

Use the existing workflow:

1. `GET /v1/assessments/{case}/facts/candidates` or `POST .../evaluate` with `{}` to preview cited proposals.
2. Review originals and edit `confirmation_input.facts`. A reviewer submits the full `base_revision`, `versions`, `facts` through `POST .../evaluate`, producing a saved assessment. Alternatively use the fact-confirmation and run endpoints separately.
3. The result remains `awaiting_review`. Names in uploaded `reviewed_by` fields are attributed customer statements, not authenticated approval.
4. A different, named authenticated reviewer calls `POST /v1/assessments/{case}/runs/{run}/review`:

```json
{
  "outcome": "accepted",
  "reason": "Reviewed the scoped source evidence, trigger rationale and risk decisions; unresolved matters are recorded separately.",
  "acknowledge_trigger_review": true,
  "acknowledge_risk_review": true
}
```

Trigger acknowledgement is mandatory for every C03 run review. Risk acknowledgement is additionally mandatory for `dpia_risk`. Acceptance rechecks current register approval, source publication, evidence versions, confirmation revision, links and clean processing state. Same-person review and anonymous dev approval are blocked. Acknowledgements, reviewer identity, reason and time are recorded in immutable decision history. Reports expose `human_review_required`, `review_status` and `decision_review`.

Independent acceptance can record a report containing gaps; it does not turn its findings into passing findings. Continuing high residual risk produces `escalation_required`. Consultation submission/response evidence is reported separately as `recorded_requires_legal_review`, never automatic clearance. Internal acceptance, a regulator receipt or a recorded response cannot waive section 28(2). Legal applicability, adequacy of safeguards, authority and launch decisions require professional review.

The existing supported-evidence review and guarded lifecycle API still govern any subsequent Met approval. Each requirement needs its own accepted current run, supported evidence review and independent human lifecycle decision. An accepted high-risk escalation cannot meet the all-supported-outcomes gate. A `not_required` screening decision may support the screening requirement but cannot pass the assessment/risk requirements; handle applicability separately with human review.

## Remediation, jobs and records

Missing-evidence items feed the existing task APIs with owners, deadlines and immutable targets. Submit fixes, retest and independently review as documented in [remediation](REMEDIATION_API.md). C03 fix reviews also require `acknowledge_trigger_review: true` and, for risk requirements, `acknowledge_risk_review: true`. Closure rechecks current source/register support. Retests cannot change the requirement, period or source edition, drop/rename known activities/risks, move processing-start dates, or shrink populations to conceal the baseline gap.

Assessment jobs use `/v1/assessments/{case}/runs/jobs`; execution rechecks the bound sources/input and existing job permissions. Reports, audit packs and workspace exports retain separate requirements and shared original provenance. Existing grant checks require source-assessment access as well as target-case scope, and enforce expiry/revocation. Holds, purge dependencies, offboarding and restore protections reuse the existing input/publication models. Restored approvals still require fresh review under the established recovery rules.

Filter requirements and summaries by `control=C03` and/or `requirement_key`. Source/input withdrawal blocks new work and invalidates current lifecycle support; historical reports preserve their original findings and show current publication/input state.

## Validation

Run the dedicated tests with the virtual environment already active:

```powershell
python manage.py test tests.test_c03_dpia --noinput
```

Tests use fictional records and actual archived source bytes in an isolated test database. They cover source publication, scope/input binding, original citations, trigger uncertainty/conflicts/timing, separate decisions, content gaps, high-risk escalation, consultation limits, permissions, explicit independent review, stale acceptance, jobs, grants, holds, remediation/retests, human Met and historical/audit export behaviour. They do not provide actual professional approval or replace combined manual/deployment testing.

Validation on 5 December 2026: **28 dedicated C03 tests passed; all 449 backend tests passed**. Logs: `var/c03-dpia-focused-final.log` and `var/c03-dpia-full-suite.log`. Django system checks and migration drift checks passed. Existing business rows and 13 private files were preserved; no real customer approvals or C03 assessments were seeded.

No new tables or migrations are needed: the existing immutable assessment bindings and review records are reused. Next checklist item within section 3 is **C04 processor governance**, followed by C11 privacy incident readiness; C05 remains conditional.
