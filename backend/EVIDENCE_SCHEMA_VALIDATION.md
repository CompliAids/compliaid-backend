# Control-specific evidence schema validation

Correction prepared on 9 December 2026. Public request/response shapes, database models,
rule identifiers and regulatory source mappings are unchanged. Legal review remains pending.

## Defect and original failures

The old registry merged module `FIELDS` maps by evidence kind. Catalogue C28's
`release_population = (item, scope_basis)` replaced assurance C15's empty text-field
tuple. C15 still requires the separately validated `release_count` integer. Intake
rejected the valid C15 population record before reaching the assurance validator.

The unchanged 22-test assurance suite reproduced five failures before the fix:

| Test suffix | Consequence of the missing C15 population |
| --- | --- |
| complete_controls_pin_exact_sources_and_preserve_pending_legal_review | Operation was partial instead of evidenced. |
| preperiod_release_assessment_is_allowed_but_future_facts_are_not | Valid earlier assessment/sign-off did not restore missing population coverage; operation stayed partial. |
| retest_cannot_drop_assets_findings_or_change_deployment_identity | Baseline resolution could not establish population preservation. |
| task_fix_retest_closure_and_approved_audit_pack | The submitted fix still lacked an accepted population; retest stayed unresolved. |
| tenant_isolation_confirmation_permissions_and_no_prose_guessing | Four candidates were returned instead of five. Tenant and permission checks themselves were not the failing assertions. |

## Resolution and consumer audit

`control_registry.fields_for(control, kind)` verifies ownership and resolves fields
from the selected control's module. No merged field map remains. `C08_FIELDS` is an
explicit independent contract. The only cross-module fallback contracts are named
`licence` and `processing_activity`; ownership must still be declared by the receiving
control, and its specialised validation is still called. Catalogue registration also
rejects replacement of an already registered specialised control module.

`allows_preperiod(control, kind)` consults only the selected module's exception set,
intersected with that control's accepted kinds. C15 allows earlier assessments and
sign-offs; C06/C07 retain their existing privacy exceptions. Other controls receive
no exception. Future observation dates are always rejected; Lagos date boundaries,
module event chronology and deployment-identity checks remain unchanged.

Repository consumers were checked:

- Typed intake and prose proposals in `service._candidates` both call
  `rules.validate_fact`. Prose extraction remains limited to C08.
- Human confirmation in `service._confirm` calls the same validator with current,
  assessment-local version/locator references and unchanged review/permission gates.
- Processing-register and response-plan proposals call that validator and retain
  approved-input identity, citation and observation checks.
- Assessment execution, queued execution and remediation consume confirmed facts
  and dispatch to the existing specialised evaluators. No evaluator or baseline
  preservation rule was changed.
- Reports and audit packs consume pinned run facts/findings and original source
  references; neither builds evidence schemas from the old global map.
- Collector intake, evidence extraction/linking and the AI analyst do not use the
  removed merged maps. Intake must still pass quarantine and confirmation.
- `/v1/library/controls` catalogue `evidence_contracts` now resolves text fields
  through the same control-specific resolver. Integer and enum descriptions stay
  with their existing specialised definitions. C15's documented contract already
  requires only `release_count` for its population and remains correct.

## Overlapping evidence kinds

Only `release_population` has different text-field contracts across current owners:
C15 uses `release_count`, while C28 additionally requires `item` and `scope_basis`.

Intentional reuse, retained without widening control ownership:

- `licence`: C08, C09, C14, C15 and C17.
- `processing_activity`: C02, C03 and C04; the latter two delegate to the original
  processing-register validator.
- `privacy_entity`, `privacy_classification`, `privacy_change` and
  `registration_receipt`: C06 and C07.
- `security_scope`: C10 and C26.
- `continuity_scope`, `continuity_population`, `continuity_service` and
  `continuity_component`: C12, C27 and the explicit C20 backup requirement.
- `backup_policy`, `backup_observation` and `backup_restore_check`: C27 and C20,
  with C20 retaining its separate-requirement guard and continuity validator.
- `catalogue_scope` and `catalogue_population`: the 14 catalogue controls using
  their common catalogue contract and per-requirement checks.

Integer bounds/conversion, boolean rejection, required strings/length limits,
enums, citations, entity/application/environment checks, conflicting evidence,
population reconciliation, human/independent review and source integrity remain
in their existing paths. Original tests were not edited.

## Regression tests and operating limits

`tests/test_evidence_schemas.py` adds 12 tests for both population contracts,
module independence, shared licence/processing/backup definitions, explicit C08,
all forbidden control/kind pairs, pre-period and future/Lagos boundaries, integer
bounds, missing fields, string lengths, enums, citation references, overlapping
definition inventory and API schema descriptions.

Previously saved runs and confirmations are immutable history; this correction
does not rewrite them or silently invent the omitted population fact. For an
affected assessment, refresh candidates, human-confirm the corrected facts against
current evidence, and create a new run/retest through the existing workflow.

The complete backend suite is intentionally deferred. Targeted execution receipts
are under `var/assurance-schema-before.log`, `var/assurance-schema-after.log`,
`var/evidence-schema-affected-controls.log` and `var/evidence-schema-c08-jobs.log`.

Initial verified results: Django system checks found no issues; migration dry-run
reported no changes; the original isolated assurance suite passed 22/22 tests in
21.493 seconds; the combined assurance/new-schema run passed 34/34 in 15.819
seconds; five selected C08/queued-assessment integration tests passed in 21.079
seconds.

The additional affected-control run passed **211/211 tests in 991.453 seconds**:
`tests.test_catalogue_controls`, `tests.test_iam_controls`,
`tests.test_privacy_milestone`, `tests.test_c02_processing`, `tests.test_c03_dpia`,
`tests.test_c04_processors`, `tests.test_c11_incidents`,
`tests.test_security_controls` and `tests.test_continuity_controls`.
No failures or skips were reported in these targeted runs. All five original
assurance failures are resolved; no independent remaining cause was found.
`git diff --check` passed. The original assurance tests, database model and source
mapping files were not modified. These are local targeted results, not a full-suite
or deployment acceptance result.
