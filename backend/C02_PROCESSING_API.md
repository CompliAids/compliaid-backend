# C02 processing records and privacy retention

Implemented 5 December 2026 in the existing Django API. Reuses independently approved `DocumentInputVersion.data.processing_activities`, source publication, original-file links, cited fact confirmation, assessments, remediation, jobs, lifecycle and audit packs. No pages, automatic disposal, regulator integration or AI interpretation were added. Combined manual testing remains deferred.

## Three independent requirement scopes

| `requirement_key` | Bounded evidence question | Boundary |
|---|---|---|
| `processing_records` | Are the selected processing records complete, reviewed and reconciled to an explicitly supplied activity population? | A chosen accountability implementation; no claim that NDPA section 24 prescribes this exact register format. Recorded lawful basis/recipients do not establish legality. |
| `retention_schedule` | Is an attributable, reviewed schedule consistent with the register and effective throughout the assessed period? | Design evidence only. No universal duration, inferred statutory clock or proof that disposal occurred. |
| `retention_disposal` | For selected due cohorts, are primary/backup/processor copies accounted for through corroborated disposal or supported preservation? | Preservation is not deletion. Tests cover supplied populations and observations, not a complete technical erasure or mathematical proof of irreversible de-identification. |

Create a separate assessment and requirement for each key, even if they reuse the same input version and original file. Facts, confirmations, findings, reviews, tasks and Met decisions remain separate. One passing scope never closes another.

## Reviewed sources and applicability

C02 requires an independently published package through the existing library publication API. Include `C02` in `controls` and the complete `source_passage_ids` role mapping from publication candidates. Existing editorial permissions, MFA, independent review, hash/provenance checks and withdrawal rules apply. No packages or approvals are published automatically.

This slice uses the archived NDPA 2023 P01 page 16 (section 24, including storage limitation/accountability), GAID 2025 P02 pages 60–61 (storage-limitation explanation, policy and residue handling), and source/application/reference/date context. Publication freezes a distinct C02 requirement contract. New package intervals retain the existing GAID-era publication boundary; historical/transitional interpretation needs separate review.

Source citations use physical PDF pages. These are existing archived editions, not a fresh online currentness verification. The C02 catalogue's open-banking/CBN branch is not implemented here. Processing role, necessity, lawful basis, exceptions and source applicability remain under human legal review. Runs retain `legal_review: pending`; no licence-based obligation is inferred.

## Create a C02 assessment

Use the existing session, CSRF and `X-Workspace-ID` contract:

```json
{
  "control":"C02",
  "entity":"Fictional Shared Bank",
  "application":"Identity Desk",
  "environment":"production",
  "start":"2026-04-01",
  "end":"2026-06-30",
  "publication_id":"<reviewed C02 package UUID>",
  "requirement_key":"processing_records",
  "processing_input_id":"<latest approved DocumentInputVersion UUID>",
  "register_observed_at":"2026-06-20T09:00:00+01:00"
}
```

POST to `/v1/assessments`. All three binding fields are required for C02 and rejected for other controls. The register must contain activities, be current/approved, match the verified legal entity/application/environment and cover the assessment period. The explicit offset-aware observation time must fall in that period; upload/approval timestamps are never substituted for the observation.

The binding is immutable. When the register changes, approve a new input version and create a fresh same-scope/period assessment referencing it. Historical assessments remain pinned. Retests may use that new case while preserving the old task and findings, subject to identity/population/source guards.

## Reuse originals and review proposals

1. POST `/v1/compliance/requirements` with the new assessment and its selected `regulatory_basis[requirement_key].id`. C02 rejects a context-only source in place of the selected requirement source.
2. Link an original cited by the approved input's `processing_activities` field using the existing requirement evidence-link API.
3. Upload additional population, policy, cohort/copy, disposal and preservation records through existing evidence intake/quarantine APIs.
4. GET `/v1/assessments/{id}/facts/candidates` or POST `/evaluate` with `{}`.
5. Inspect each proposal, its original locator/excerpt and the supplied observation time. Confirm through `/facts` or `/evaluate` before running.

The adapter proposes one `processing_activity` fact per register activity and uses original evidence IDs/locators. It creates no copied file, exhibit or automatic confirmation. Register fact values must match the approved input exactly, including null-to-`not_stated` unknown markers. Only a linked current cited original can support those facts.

Register length is not automatically converted into a complete-population assertion. Original-source scope, grant access, quarantine, scan revision, hash integrity and input/source approval are rechecked. The C08 prose extractor is not used for C02. Additional C02 facts use typed CSV/JSON or explicit reviewer transcription against extracted PDF/TXT citations.

## Fact contract

Common fields are `kind`, `at` (offset-aware, in-period), `version`, `locator`. Typed CSV/JSON also supplies matching `entity`, `application`, `environment`; intake attaches citations. Counts accept bounded integers (numeric CSV strings are normalised); booleans are rejected.

| Kind | Additional fields |
|---|---|
| `processing_activity` | `activity` plus the approved activity's name, purposes, lawful_basis, data_categories, data_subjects, recipients, processors, transfers, retention_basis, retention_period, owner, review_due_on |
| `processing_population` | `activity_count`, `scope_basis`; observation must match `register_observed_at` |
| `retention_schedule` | activity, record_class, trigger, duration, basis, reviewed_by, reviewed_on, valid_from, valid_until, review_status |
| `retention_cohort` | activity, cohort, record_class, retention_due_on, due_basis, schedule_ref, review_status |
| `cohort_population` | cohort_count, scope_basis |
| `copy_population` | activity, cohort, copy_count, scope_basis, backup_scope, processor_scope |
| `retention_copy` | activity, cohort, copy, location, holder, route |
| `disposal_action` | activity, cohort, copy, method, outcome, performed_by, performed_on, ticket_ref |
| `disposal_observation` | activity, cohort, copy, state, observed_on, check_ref |
| `retention_exception` | activity, cohort, copy, reference, reason, authorised_by, valid_from, valid_until, review_status |

`review_status`: confirmed/pending. `route`: primary/backup/processor. Backup/processor scope: included/none_confirmed/unknown. Action method: deleted/irreversibly_deidentified; outcome: completed/failed/pending. Observation state: absent/present/irreversibly_deidentified/unknown. Use pseudonymous cohort/copy references and redacted evidence; raw customer records are unnecessary for these checks.

Inventory accepts activity/population facts. Schedule scope accepts activity/schedule facts. Handling scope accepts activity/cohort/copy/action/observation/exception facts. Cross-scope kinds are rejected rather than merging conclusions.

### Record and schedule checks

Records reconcile to the selected approved activity IDs. Unknown fields and overdue customer review dates remain requests, not legal breach findings. A separate explicit population declaration establishes the asserted inventory boundary.

Schedules need attributable review, period coverage, a declared trigger/duration/basis and consistency with the register. Durations are strings supplied by the customer; the system does not turn them into automatic expiry dates. A schedule alone never satisfies handling checks. Policy communication/DSAR implications and legal adequacy are outside this first selected slice.

### Disposal and preservation checks

Due dates are explicit reviewed evidence, not arithmetic from an unreviewed duration. Future-due or pending-review cohorts cannot establish handling of expired records. Reconcile cohort and copy populations, including declared backup/processor scope. Missing populations, omitted copies, unknown scope and orphan records stay unresolved.

Completed tickets need attributable actions and matching subsequent state observations. Actual observation dates govern state ordering; a later report of an older absence cannot override a newer observed presence. Observations must cover the assessed period and due point. Missing corroboration is unknown; observed remaining copies, failed actions or contradictions are disclosed without automatically declaring unlawful retention.

Preservation requires an attributable, reviewed reference/reason/authority, sufficient validity coverage and a corroborating present-state observation. Pending/expired/unsupported instructions cannot pass; simultaneous active preservation and claimed completed disposal require reconciliation. `review_status: confirmed` records a human-reviewed basis, not a legal waiver approved by the platform.

Findings explicitly count `disposed_count`, `preserved_count` and `unresolved_count`. A supported preservation route is reported as `resolution: preservation`; it is never counted as deleted. Platform `LegalHold` records do not automatically become evidence of customer-system preservation.

## Existing workflows and audit history

Runs retain the exact requirement key, input version/hash/revision, supplied observation time, approving input reviewer/date, confirmed facts and published source references. Reports disclose current register approval/staleness while preserving original findings. Source/input withdrawal blocks new candidates, confirmations, assessments and queued publication; historical runs remain readable.

Remediation reuses `/runs/{run}/tasks`, fix submission, retest and independent acceptance. Retests must retain requirement, scope, period, source edition, known activity identity, cohort due dates and copy identity. Smaller populations, renamed copies or backdated absence claims cannot hide the original gap. Acceptance rechecks current C02 source/input support. Changing register data requires a freshly bound case; it does not rewrite the baseline.

Met still requires the existing named independent human gate, accepted current run, supported bound evidence review and closed/current retests. Source/input changes invalidate approval support. C02 has no automatic cross-requirement approval or legal-applicability decision.

Discovery exposes C02's requirement keys and approved-register requirement. Requirement responses and summary filters accept `requirement_key` independently of evidence/lifecycle status. Audit packs preserve separate requirement snapshots and source publication contracts while including a shared original once. New historical report snapshots disclose stale register input as a limitation. Workspace exports include the pinned case bindings and existing input versions/reviews.

Delegated access needs the existing assessment/evidence capabilities and every register source/history dependency, not just the receiving case. Dependency traversal is cycle-safe. Retention previews and holds recognise register originals referenced by a C02 assessment even before an evidence link is added; preservation IDs enter the existing recovery journal. This phase assesses customer retention evidence and never executes the platform purge mechanism.

## Verification

```powershell
python manage.py test tests.test_c02_processing --noinput
python manage.py test --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

Fictional backend cases cover source/input approval, scoped register reuse, incomplete data, independent decisions, population reconciliation, schedules versus disposal, backups/processors, preservation, conflicts/chronology, stale jobs, permissions, human Met, retesting, packs, exports and holds. Combined manual testing and professional interpretation review remain deferred.
