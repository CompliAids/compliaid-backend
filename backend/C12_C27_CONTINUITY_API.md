# C12 customer recovery and C27 continuity assurance evidence

Implemented 6 December 2026, API-only. This assesses customer-supplied evidence using the existing deterministic review workflow. It does not execute customer restores, contact providers or change this platform's operational backup service. Combined manual testing remains deferred.

## Bounded source coverage

**C12** implements a supporting NDPA section 39 recovery-evidence method. Its reviewed publication uses P01 PDF page 25, Act scope and existing GAID reference/issue context. The CBN MMO/open-banking branches in the research catalogue remain outside this slice, with licence applicability and legal interpretation pending review. Recovery objectives and exercise schedules are explicitly customer-reviewed choices; no universal RTO, RPO or statutory exercise cadence is inferred.

**C27** implements an expressly voluntary/contractual evidence baseline. The archived ISO 22301 catalogue and AICPA Trust Services Criteria landing page are publisher context, not full licensed clauses. The engine checks selected report metadata, scope, periods, exclusions and follow-up against a customer-reviewed engagement. It does not certify ISO compliance, issue a SOC report, verify assessor accreditation or perform an attestation. Exact licensed standard interpretation and professional acceptance remain open.

Reuse `/v1/library/publications` for independent source preparation and publication. `/v1/library/publications/candidates` includes C12/C27 mappings and explicit `control_profiles` boundaries. C27 packages include a `baseline_notice`. C27-only publications use a voluntary context reference and do not inherit GAID's profile date floor. C12/mixed privacy publications retain the existing 19 September 2025 source-profile boundary; that boundary is not the Act's commencement date. Publication verifies source bytes, transcription, HTTPS retrieval provenance, period and a different named reviewer; no live source package is automatically approved by this implementation.

## Four separate decisions

Existing `POST /v1/assessments` accepts:

```json
{
  "entity": "Fictional Shared Bank",
  "application": "Identity Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "control": "C12",
  "publication_id": "REVIEWED_PUBLICATION_UUID",
  "requirement_key": "recovery_exercise"
}
```

| Control | Requirement | Evidence decision |
|---|---|---|
| C12 | `recovery_design` | Named service/component boundary, approved plan, objectives and component strategies. |
| C12 | `recovery_exercise` | Declared exercise window/count, actual restore/failover, component recovery, measured objectives and verified issue follow-up. |
| C27 | `backup_coverage` | Reviewed per-component backup requirement, observed backup age and exact snapshot restore/integrity evidence. |
| C27 | `assurance_review` | Selected voluntary/contractual engagement, appropriate report type, scope/period, component coverage and exception follow-up. |

Use separate assessments/requirements and decisions. No processing-register or response-plan input binding is required. The existing requirement API pins the correct published source passage for the selected key. The historical aggregate finding name `operation` means support for that selected requirement; passing `recovery_design` remains design evidence, not a performed exercise.

## Evidence contract

Reuse existing PDF/TXT/CSV/JSON uploads, private quarantine, extraction jobs, linked evidence, fact candidates, human confirmation and saved runs. Typed JSON/CSV rows become unconfirmed cited candidates. PDFs/TXT provide extracted text for human transcription; no new heuristic/model infers completed restores or professional assurance from prose. Upload never confirms facts or sets Met.

Each row includes `kind`, exact `entity`, `application`, `environment` and an offset-aware ISO `at` observation in the selected assessment window. The pipeline supplies `version`/`locator`; confirmed facts must cite an available source location. Event dates/timestamps cannot follow `at`. Use redacted references, not credentials, production data, signing keys or backup contents.

### Common inventory

| Kind | Additional fields |
|---|---|
| `continuity_scope` | `owner`, `scope_basis`, `basis_type` |
| `continuity_population` | `service_count`, `scope_basis` |
| `continuity_service` | `service`, `criticality`, `owner`, `component_count` |
| `continuity_component` | `service`, `component`, `role`, `location` |

C12 basis is `ndpa_supporting` or `uncertain`; C27 basis is `voluntary`, `contractual` or `uncertain`. Component role is `primary`, `backup` or `dependency`. Service and component rows reconcile one population snapshot instant and exact distinct counts. Zero, missing, conflicting or orphan scope cannot prove complete service recovery/assurance. Logical component identities and boundaries must be confirmed by the reviewer; no provider inventory is inferred.

### C12 plan and exercise records

| Kind | Additional fields |
|---|---|
| `recovery_plan` | `service`, `plan_ref`, `approved_by`, `approved_on`, `review_due_on`, `valid_from`, `valid_until`, `rto_minutes`, `rpo_minutes` |
| `recovery_plan_component` | `service`, `component`, `plan_ref`, `strategy` |
| `recovery_schedule` | `service`, `window_start`, `window_end`, `exercise_count`, `basis`, `reviewed_by` |
| `recovery_exercise` | `service`, `exercise`, `plan_ref`, `exercise_kind`, `status`, `started_at`, `completed_at`, `measured_loss_minutes`, `executor`, `result_ref`, `issue_count` |
| `recovery_component_result` | `service`, `exercise`, `component`, `state`, `recovered_at`, `checked_at`, `checker`, `evidence_ref` |
| `recovery_issue` | `service`, `exercise`, `issue`, `severity`, `detail` |
| `recovery_issue_fix` | `service`, `exercise`, `issue`, `ticket`, `verification_ref`, `verified_by`, `result`, `checked_at` |

Strategies: `restore`, `failover`, `manual`. Exercise kinds: `restore`, `failover`, `tabletop`. Exercise status: `completed`, `failed`, `partial`. Component state: `recovered`, `not_recovered`, `uncertain`. Non-recovered/uncertain states use `recovered_at: "not_recovered"`; recovered states require a timestamp no later than their check. Issue severity: `high`, `medium`, `low`. Fix result: `resolved`, `still_present`, `uncertain`.

An approved current plan must cover the selected period and define a strategy for every component. Use a version-specific `plan_ref`: conflicting objectives/coverage under the same reference are conflicts. The performed exercise must reference the plan applicable at its dated start, and plan review must remain current through the last recovery. Split ambiguous/multiple plan periods for review rather than treating a newer plan as proof of an older exercise.

The customer-reviewed schedule must cover the selected assessment window and reconcile all declared exercise IDs/counts. A tabletop supports readiness discussion and cannot establish actual service recovery. Actual restore/failover needs matching component results for every selected component. Precise recovery seconds run from exercise start through the later of declared completion and the last recovered component. The derived recovery metric remains null for tabletop, incomplete, conflicting or unsupported recovery evidence. Supported actual recovery is compared without minute rounding to the approved customer RTO. The declared integer-minute data-loss measurement is compared to customer RPO; missing/unsupported measurements are not inferred as zero. These are dated observations, not a guarantee of continuous resilience.

Declared issues must match a distinct issue register. Each issue needs attributable later verification; a closed ticket alone is insufficient. Failed/missed historical objectives cannot be converted into success by renaming an exercise, dropping a component or relaxing the objective. A later exercise is separate evidence; the original failed run remains historical.

### C27 backup evidence

| Kind | Additional fields |
|---|---|
| `backup_policy` | `service`, `component`, `policy_ref`, `requirement`, `max_age_minutes`, `retention_basis`, `reviewed_by`, `reviewed_on`, `valid_from`, `valid_until` |
| `backup_observation` | `service`, `component`, `policy_ref`, `snapshot`, `completed_at`, `observed_at`, `result`, `monitor_ref` |
| `backup_restore_check` | `service`, `component`, `snapshot`, `checked_at`, `restore_result`, `integrity_result`, `checker`, `check_ref` |

Requirement: `required`, `not_required`, `uncertain`. Backup observation result: `successful`, `failed`, `uncertain`. Restore result: `restored`, `failed`, `uncertain`. Integrity result: `matched`, `mismatch`, `uncertain`.

Each component needs a reviewed policy covering the selected period and a stated retention basis. `not_required` is a human-review candidate, not automatic exemption or operational success. Policy references identify versions; contradictory objectives under one reference conflict. Backup monitoring observations must be within the assessment window and after backup completion. Exact age seconds at `observed_at` are compared to the customer objective, without imposing a retention duration.

A successful backup job does not establish usability. Require later restore and integrity evidence for the exact identified snapshot. Snapshot/attempt identities are version-specific; contradictory completion/outcome claims for the same snapshot remain conflicts. The engine uses effective monitoring/check times to choose observations, so a later wrapper timestamp on older evidence cannot hide a newer monitoring failure. Equal-time contradictions stay unresolved. No claim is made about unobserved backups or their state after the evidence date.

### C27 assurance evidence

| Kind | Additional fields |
|---|---|
| `assurance_engagement` | `service`, `engagement`, `framework`, `criteria_ref`, `required_kind`, `assessor_requirement`, `period_start`, `period_end`, `reviewed_by`, `reviewed_on`, `scope_basis` |
| `continuity_assurance_report` | `service`, `engagement`, `report`, `report_kind`, `system_ref`, `assessor`, `assessor_role`, `report_ref`, `period_start`, `period_end`, `as_of_on`, `issued_on`, `reviewed_by`, `reviewed_on`, `review_result`, `exclusions`, `exception_count` |
| `assurance_component_coverage` | `service`, `engagement`, `report`, `component`, `coverage`, `rationale` |
| `assurance_exception` | `service`, `engagement`, `report`, `exception`, `owner`, `detail` |
| `assurance_exception_followup` | `service`, `engagement`, `report`, `exception`, `result`, `checked_on`, `reviewer`, `evidence_ref` |

Kinds: `design_as_of`, `operating_period`. Assessor requirement: `independent`, `internal_acceptable`, `uncertain`; declared role: `independent`, `internal`, `unknown`. Review result: `supported`, `gaps`, `uncertain`. Component coverage: `included`, `excluded`, `uncertain`. Follow-up result: `resolved`, `still_present`, `uncertain`.

The engagement identifies the exact chosen framework/criteria reference and target period, not a universal obligation to obtain a report. The assessment observation window contains that target and the report's issue/review dates; the target operating period can end before report issuance. A design-as-of target uses a single point date (`period_start == period_end`); a matching design report also has those dates equal to `as_of_on`. Operating reports use `as_of_on: "not_applicable"` when no such date is stated. An as-of report cannot satisfy an operating-period engagement. Issuance must follow the relevant period/point, and review must follow issuance.

The report must cover the selected system/component boundary and required period. Independent assessment is required only where the engagement explicitly requires it; a declared assessor name/role does not independently establish accreditation. Coverage exclusions stay open for human judgment. Free-text `exclusions` should record the actual review conclusion, such as `none_confirmed`, not be inferred from a certificate. Declared exception counts must reconcile with the register, and each exception needs later named follow-up evidence. Customer report/criteria validity and professional interpretation remain human responsibilities.

## Review, retesting and preservation

Run and fix reviews additionally require `acknowledge_continuity_review: true`. Existing named-user, independent-reviewer, current-facts/evidence, quarantine and published-source checks apply. Acceptance after source withdrawal is blocked. Acknowledgement is review of scope, objectives, type/period, exclusions and evidence; it does not resolve legal applicability.

The existing remediation APIs turn missing/conflicting evidence into tasks with owners and deadlines. A fix supplies the exact current evidence IDs, is retested against the same requirement/target and needs independent review before closure. Retests preserve the original period, inventories, objectives, exercise/report identity and exception history. Populations/counts cannot shrink; effective observations cannot move backwards. Appending a different, relaxed backup policy cannot automatically close an original requirement gap. Broader scope or changed governance choices need explicit human reconsideration.

Existing lifecycle approval remains separate from run approval or task closure. Met requires an accepted run, supported requirement evidence review, current clean originals, successful closed retests where applicable, independent named approval and a future review date. It remains scoped evidence progress with legal review pending and can expire when support changes.

Existing scoped partner/support permissions, audit history, shared evidence links, jobs, immutable snapshots, hashed audit packs, private downloads, holds/deletion, workspace exports and restore protection are reused. Audit packs include the exact archived HTML publisher context where selected. No new pages, provider SDKs, database tables or operational restore jobs are added.

Dates use ISO `YYYY-MM-DD`; event timestamps require UTC offsets. Counts are integers 0–5000. Objective/age/data-loss minute values are nonnegative integers up to 5,256,000 for input bounds, not recommended targets. Numeric CSV strings are accepted; booleans are not counts. Unknown named references do not establish approval, resourcing, verification or adequacy.

## Backend verification

```powershell
python manage.py test tests.test_continuity_controls --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

Fixtures are fictional, storage is temporary and scanning is explicitly test-only. Tests cover all four decisions, tabletop/single-component limits, precise RTO/RPO, stale plans, issues, backup age/snapshot usability, as-of/period distinctions, exclusions/assessor scope, chronology, conflicting counts, jobs/CSV, publication gates, scoped access, hashed packs, actual fix/retest closure and separate human Met approval. Combined manual testing, licensed-source/professional acceptance and deployment verification remain open.
