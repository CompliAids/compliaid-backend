# C11 privacy incident readiness

Implemented 5 December 2026 in the existing Django API, following remaining-work checklist section 3. Reuses independently reviewed source publication, approved breach-response inputs, private originals, cited fact confirmation, assessment review, jobs, tasks/retests, lifecycle and audit/workspace exports. No pages or automatic external notifications were added. Combined manual testing remains deferred.

## Three separate decisions

| `requirement_key` | Evidence question |
|---|---|
| `privacy_readiness` | Are the response-plan fields, approval/coverage and notification route rules supported by reviewed evidence? |
| `privacy_exercise` | Was a scoped tabletop or simulation actually performed, including human trigger/deadline checks and verified issue follow-up? |
| `privacy_notification` | For selected actual incidents, are breach records and each route's human trigger, awareness, timing, delivery/content and phased follow-up supported? |

Use a separate case and workspace requirement for each. A plan does not prove an exercise; an exercise does not prove a real notification. Shared originals do not share approvals. Met remains an explicit independent human lifecycle decision for the selected requirement.

The source package contains archived NDPA sections 39–40 across P01 PDF pages 25–27, GAID Article 33 across P02 pages 37–38, plus scope/reference/issue context. Cite GAID 2025 as `NDPC/NDP ACT-GAID/01/2025`. Independent publication is an editorial/evidence gate, not professional applicability approval. The separate CBN and other cybercrime-law branches in the C11 research catalogue are not executed by this milestone; licence and legal mapping remain pending review.

## Bind approved response-plan data

Use existing authenticated workspace APIs, sessions/CSRF and roles. Publish a C11 source package through `/v1/library/publications`, using the exact role map from `/v1/library/publications/candidates` and a different authorised publisher. No real package is automatically approved.

Select an independently approved, current `/v1/document-inputs` version containing breach-response-plan fields. Its verified company, workspace, application, environment and period must cover the assessment. A processing register is not required for C11. Approved partial inputs are allowed; missing plan information remains unestablished.

`POST /v1/assessments`:

```json
{
  "entity": "Fictional Shared Bank",
  "application": "Identity Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "control": "C11",
  "publication_id": "<published-C11-package-UUID>",
  "requirement_key": "privacy_readiness",
  "response_input_id": "<approved-input-version-UUID>",
  "response_observed_at": "2026-06-20T09:00:00+01:00"
}
```

These bindings are immutable. C11 exposes `response_input_id` and `response_observed_at`; it rejects register-binding names. Other controls reject response-binding names. Internally the adapter reuses the existing nullable document-input FK and observation columns (`processing_input`/`register_observed_at`), preserving existing schema, dependency, hold, backup and export protections. Raw workspace exports retain those storage column names alongside C11's control/key and public run snapshots. No migration is required.

Create `/v1/compliance/requirements` with the selected key's source passage and link originals cited by approved input fields through its evidence-link endpoint. Response-plan proposals preserve each original version/locator, input hash/review provenance and explicit observation time; they do not copy files or auto-confirm facts.

The reused input fields are `response_owner`, `response_contacts`, `detection_and_triage`, `containment`, `assessment_process`, `notification_rules`, `communications`, `recovery_steps`, `preservation_steps`, `exercise_schedule`, `plan_review_date`. Readiness checks their supplied content and reviewed coverage/dates. They do not validate operational performance or infer a universal exercise cadence.

## Evidence records

Use the existing private upload API. Typed CSV/JSON rows produce candidates; PDF/TXT originals support manually reviewed transcription with exact citations. This milestone does not add automatic narrative breach extraction or legal interpretation.

Every typed row includes matching `entity`, `application`, `environment`, its `kind` and an offset-aware `at` observation timestamp in the case period. Confirmation includes current original `version` and `locator`. Unknown values may be represented as `not_stated`; they do not pass completeness checks. Integer counts are bounded 0–5000 and reject booleans. Zero exercise/incident populations do not automatically establish readiness or absence of breaches.

| Kind | Additional fields |
|---|---|
| `response_plan_field` | `field`, `value`. Proposed from approved inputs; must match the pinned value, citation and observation exactly. |
| `response_plan_approval` | `plan_ref`, `valid_from`, `valid_until`, `reviewed_by`, `reviewed_on`, `review_due_on`. |
| `response_notification_rule` | `route`, `processing_role`, `applicability`, `scope_basis`, `trigger_basis`, `recipient_basis`, `clock_basis`, `timing_basis`, `decision_owner`, `reviewed_by`, `reviewed_on`. Applicability: `applicable`, `not_applicable`, `uncertain`. |
| `response_exercise_population` | `exercise_count`, `scope_basis`. |
| `response_exercise` | `exercise`, `event_kind`, `plan_ref`, `occurred_on`, `participants`, `scenario`, `detection_ref`, `containment_ref`, `recovery_ref`, `trigger_review_ref`, `deadline_review_ref`, `evidence_ref`, `outcome`, `reviewed_by`, `reviewed_on`, `issue_count`. |
| `response_exercise_issue` | `exercise`, `issue`, `description`, `owner`, `due_on`, `disposition`, `action_ref`, `verification_ref`, `resolved_on`. |
| `privacy_incident_population` | `incident_count`, `scope_basis`. |
| `privacy_incident` | `incident`, `event_kind`, `processing_role`, `breach_status`, `record_ref`, `affected_scope`, `categories`, `subject_estimate`, `record_estimate`, `effects`, `remedial_action`, `detected_at`, `aware_at`, `awareness_basis`, `reviewed_by`, `reviewed_on`. |
| `privacy_notification_trigger` | `incident`, `route`, `decision`, `risk_level`, `trigger_basis`, `recipient_set`, `recipient_basis`, `reviewed_by`, `reviewed_on`. |
| `privacy_notification_clock` | `incident`, `route`, `timing_basis`, `deadline_at`, `as_of`, `deadline_rationale`, `timing_judgment`, `reviewed_by`, `reviewed_on`. |
| `privacy_notification_receipt` | `incident`, `route`, `phase`, `recipient_set`, `coverage`, `sent_at`, `delivery_ref`, `content_ref`, `delivery_status`, `channel`, `public_basis`. |
| `privacy_notification_content` | `incident`, `route`, `content_ref`, `nature`, `contact`, `consequences`, `measures`, `recipient_advice`, `plain_language`, `additional_content_basis`, `assessment`, `reviewed_by`, `reviewed_on`. |
| `privacy_notification_phase` | `incident`, `route`, `content_ref`, `unavailable_information`, `rationale`, `owner`, `followup_due_at`, `disposition`, `completion_ref`, `completed_at`, `delay_review`. `completion_ref` identifies the delivered update's content reference. |

All three scopes accept cited plan fields. Only readiness accepts plan approval/rule facts; only exercises accept exercise populations/results/issues; only actual-notification cases accept incident and notification facts. Cross-scope facts are flagged instead of borrowing their outcomes.

Dates are ISO dates; event timestamps require offsets. Recorded events cannot be later than their observation. Actual awareness and notification `as_of` dates must lie within the assessed source period; historical/transitional incidents need a separately reviewed period/source mapping. A future deadline may extend beyond the period, but that does not prove future delivery. Notification timing is evaluated at the explicit reviewed `as_of`, not upload time or the server's current clock.

## Exercises and follow-up

Exercise `event_kind` must be `tabletop` or `simulation`; an `actual` event is not counted as a simulation. Outcome must be `completed` for supported performance. The performed date must fall within the period, with later/equal review and actual detection/containment/recovery and human trigger/deadline references.

Reconcile explicit exercise and issue populations. Each open issue keeps an owner and due date; `resolved` requires action, verification and an actual resolution date. A closed ticket label without verification remains unknown. Exercise evidence never supplies an actual regulator receipt.

## Human notification decisions and clocks

The four routes are:

- `regulator`: qualified controller-to-NDPC notification under section 40(2).
- `data_subject`: subject communications, considering the full NDPA/GAID provisions and any public-communication basis.
- `upstream`: processor notification to the controller or processor that engaged it under section 40(1).
- `authority_escalation`: the human-assessed containment/duty-of-care context in GAID Article 33(4), with explicitly reviewed relevant recipients.

Every selected actual incident needs explicit human route decisions: `required`, `not_required` or `uncertain`. Roles are `controller`, `processor`, `uncertain`; breach status is `confirmed`, `ruled_out`, `uncertain`; risk levels are human declarations `no_risk`, `risk`, `high`, `uncertain`. Event kind must be `actual` for actual notification support. No score, encryption-based exemption, recipient list or awareness time is inferred.

A confirmed processor breach cannot be waived merely by a no-risk label. Required controller/processor routes must match the recorded role. A recorded required duty is incompatible with a ruled-out breach. Known controller risk/high-risk declarations cannot silently waive the corresponding statutory route. GAID Article 33's broader subject/containment wording must be expressly considered in the human trigger and recipient basis; the system does not derive a low-risk subject exemption.

For a qualified `regulator` route, `timing_basis` must be `ndpa_40_2_72h`. The declared deadline must equal the human-selected awareness instant plus 72 hours. Offset-equivalent instants compare equally; exact-deadline delivery passes the arithmetic check, while one second later is `documented_late`. This calculation is not a finding that legal applicability or awareness was independently established by software.

Other routes require `human_interpretation`, a supplied deadline, rationale, attributable reviewer and `timing_judgment: supported`. The software does not translate “immediately” or “on becoming aware” into a universal one-hour/24-hour/72-hour allowance. It checks evidence against the stated human window while keeping legal immediacy and applicability under professional review. An arbitrary human deadline is not a statutory extension.

Unknown/conflicting awareness, roles, triggers or timing remain unestablished. Missing estimates do not postpone a clock whose core trigger/awareness is otherwise established. A detected-at timestamp never substitutes for reviewed awareness. Recorded trigger, awareness and clock reviews must not predate awareness.

## Delivery, content and phased information

Supported initial proof needs `phase: initial`, `coverage: full`, matching reviewed `recipient_set`, known content/delivery references and `delivery_status: delivered` or `acknowledged`. `sent`, `failed`, `pending`, partial coverage or an update alone do not establish initial delivery. Channels are `regulator`, `direct` (subjects), `upstream`, `authority`, or a subject `public` communication with an explicit reviewed basis. Public communication also needs the content review; its legal feasibility/reach is a human judgment.

Delivery must occur after/equal awareness and by the declared `as_of`. Before a future deadline, absent proof is `pending`; after it, absent proof is an `observed_gap`. Conflicting/missing evidence is not automatically labelled a legal breach.

Content needs cited human review of nature, contact, consequences, measures and the full applicable content checklist in `additional_content_basis`, including the source's where-feasible estimates, period, risk and communication information. Subjects additionally need mitigation advice and `plain_language: confirmed`. Assessment may be `supported`, `phased`, `incomplete`, `uncertain`. This milestone records that human checklist decision; it does not automatically validate legal prose or every content item.

Phased information under section 40(9) needs unavailable-information details, rationale, owner, human-reviewed follow-up timing, and eventual completion proof. Completed follow-up requires a delivered update matching `completion_ref`, supported update content and completion within the reviewed follow-up window/as-of. `delay_review` records the human undue-delay judgment. A completion label alone is insufficient. An update never resets the original awareness or initial deadline; timely supplementation cannot erase late initial delivery.

## Independent API review and Met

Preview candidates through `GET /v1/assessments/{case}/facts/candidates` or `POST .../evaluate` with `{}`. Review originals and submit the returned `base_revision`, `versions`, `facts` confirmation through `POST .../evaluate` (or the separate confirmation/run endpoints). Candidate arithmetic remains unconfirmed; a saved run remains `awaiting_review`.

A different named authenticated reviewer calls `POST /v1/assessments/{case}/runs/{run}/review`:

```json
{
  "outcome": "accepted",
  "reason": "Reviewed the selected C11 evidence, notification triggers, recipients, awareness and timing; professional legal applicability remains pending.",
  "acknowledge_notification_triggers": true,
  "acknowledge_notification_deadlines": true
}
```

Both acknowledgements are required for C11 accepted/returned reviews, including readiness and exercise timing evidence. Acceptance rechecks source/input approval, current confirmation, evidence versions, links and released processing state. Names in uploaded `reviewed_by` fields are attributed statements, not authenticated system approval. Independent reviewer identity, acknowledgements, reason and time are retained in immutable decision history; reports expose `human_review_required`, `review_status`, `decision_review` and `current_response_plan_state`.

Acceptance can record a report with gaps; it does not make those findings pass. Met still needs the existing independently accepted current run, supported evidence review, future human review schedule and separate guarded lifecycle approval. Readiness Met never approves exercise or notification requirements. Unknown, late, pending or conflicting outcomes cannot pass the all-supported-outcomes gate.

## Reused operational controls

Missing evidence feeds existing remediation tasks with human owners/deadlines. C11 fix reviews also require both trigger/deadline acknowledgements, a named independent reviewer and a successful source-current retest. Retests preserve known incident/exercise IDs, recipient sets, awareness, original notification deadlines, phased follow-up deadlines, issue due dates and populations. They cannot downgrade a required duty or move the assessment backwards. Equivalent timezone representations are allowed. Exercise/phase fixes cannot backdate completion against an observed open state.

Assessment jobs use `/v1/assessments/{case}/runs/jobs` and recheck source/input support at execution. Existing task reminders continue for created tasks; unapproved incident proposals do not automatically send reminders, notices or filings to external recipients.

Delegated access must include original input sources as well as the target case; expiry/revocation remain enforced. Holds protect approved plan originals even before linking. Retention/purge dependencies, offboarding and coordinated recovery reuse the existing input/publication models; restored approvals still need fresh review. Audit packs/workspace exports preserve separate keys, original provenance and shared files once. Input/source withdrawal blocks new work and invalidates current lifecycle support while preserving historical findings.

Filter `/v1/compliance/requirements` and `/v1/compliance/summary` by `control=C11` and/or `requirement_key`.

## Tests and remaining checklist

With the virtual environment already active:

```powershell
python manage.py test tests.test_c11_incidents --noinput
```

Tests use fictional incidents, recipients and receipts with actual archived source bytes, in an isolated database. They cover plan reuse, scoped populations, exercise/actual separation, role-specific triggers, exact/late/offset deadlines, unknown/conflicting awareness, missing estimates, human timing, delivery/content/phase boundaries, permissions, approvals, jobs, holds, retests, lifecycle and exports. They do not provide professional legal acceptance or replace combined manual/deployment testing.

Validation on 5 December 2026: **35 targeted backend tests passed**, comprising all 28 C11 tests and 7 compatibility checks for C02/C03/C04, source publication/withdrawal and reviewed document exports (`var/c11-final-integration.log`). The isolated retest guard check also passed (`var/c11-retest-guard.log`). Django system and migration drift checks passed. Existing business rows and 13 private files were preserved; no real C11 assessments, source publications or customer approvals were seeded. This phase did not rerun the entire backend suite or perform combined manual testing.

C03, C04 and C11's prioritised implementations are complete. Section 3 retains the **conditional C05 decision**, pending pilot data flows and professional scope review. Do not mark C05 implemented or unnecessary without that evidence. Checklist item 5, the AI analyst, is the next unconditional build item after this conditional scope decision. Combined manual testing remains deferred.
