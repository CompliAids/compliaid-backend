# C10 protection evidence and C26 security risk management

Implemented 6 December 2026, API-only. These are bounded supporting NDPA section 39 evidence methods, not legal certification or complete implementations of every source branch in the catalogue. C10's SEC sub-broker communications/signature route and C26's voluntary ISO/NIST mappings remain outside this slice. Legal applicability remains pending, including when a human approves the scoped evidence lifecycle as Met. Combined manual testing remains deferred.

## Source and review gates

Reuse `/v1/library/publications`: an authorised editor prepares a C10/C26 source package; a different authorised editor reviews the exact hash and publishes it. `/v1/library/publications/candidates` supplies the required source-role mapping. The archived NDPA 2023 security provision is P01, PDF page 25, section 39. Act scope and GAID reference/issue context remain in the package. SHA-256, retrieval provenance, source transcription and reviewed publication dates are checked by the existing pipeline. This release does not automatically publish a live source package or establish current legal applicability.

Section 39 is risk-based. The inventory, evidence fields, count reconciliation and review workflow below are supporting implementation methods. They do not assert that the Act prescribes this exact register, a particular algorithm, universal encryption, risk appetite, funding amount or fixed testing/review cadence. These choices and their legal relevance require qualified human review. The existing publication profile accepts periods from 19 September 2025 onward; that profile boundary is not a claim that the Act began then.

## Four separate requirement decisions

Create assessments using existing `POST /v1/assessments`:

```json
{
  "entity": "Fictional Shared Bank",
  "application": "Identity Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "control": "C10",
  "publication_id": "REVIEWED_PUBLICATION_UUID",
  "requirement_key": "protection_operation"
}
```

| Control | `requirement_key` | Decision boundary |
|---|---|---|
| C10 | `protection_design` | Selected stores/transport paths, sensitivity, owner and explicitly reviewed protection measures. |
| C10 | `protection_operation` | Same declared scope and measures, plus configuration and subsequent attributable tests. Policy/provider defaults alone are insufficient. |
| C26 | `risk_assessment` | Selected risk population, affected asset, threat, impact/likelihood, named owner, review rationale and date. |
| C26 | `risk_treatment` | Reviewed treatment/acceptance route, authority reference, action population, resourcing/completion/verification and residual decision. |

Use a separate assessment and requirement for each decision. These controls consume confirmed evidence directly and do not require a processing-register or response-plan binding. Existing requirement creation pins the exact source passage for the chosen key. Existing planning APIs recognise the new controls as executable but only permit unresolved applicability decisions in this batch.

## Evidence and fact contract

Existing upload, private quarantine, processing jobs, candidate review, fact confirmation, evidence links, saved runs, human reviews, remediation and audit packs are reused. JSON arrays and CSV rows produce typed candidates with file/record citations. PDFs/TXT still provide cited extracted text for human transcription; no new prose heuristic or model converts an arbitrary security statement into a confirmed fact. Uploading a document never confirms facts or sets Met.

Every typed row includes `kind`, exact `entity`, `application`, `environment`, and `at` as an offset-aware ISO timestamp in the assessment period. Candidate extraction adds `version` and `locator`; manual confirmation must resolve those references. `at` is the dated effective observation, not inferred from upload time. Source event dates must not be later than their observation. References should be redacted identifiers or cited evidence pointers, never keys, passwords or production secrets.

Common row:

| Kind | Additional fields |
|---|---|
| `security_scope` | `processing_role` (`controller`, `processor`, `uncertain`), `owner`, `scope_basis` |

An identified processing role supports the declared scope only; legal applicability remains separate and pending. Missing or conflicting scope cannot establish complete operation.

### C10 rows

| Kind | Additional fields |
|---|---|
| `security_population` | `asset_count`, `scope_basis` |
| `security_asset` | `asset`, `classification`, `location_kind` (`store`, `transport`), `owner`, `measure_count` |
| `protection_requirement` | `asset`, `measure`, `requirement` (`required`, `not_required`, `uncertain`), `rationale`, `reviewed_by`, `reviewed_on`, `valid_from`, `valid_until` |
| `protection_configuration` | `asset`, `measure`, `state` (`enabled`, `disabled`, `unknown`), `configuration_ref`, `observed_on` |
| `protection_test` | `asset`, `measure`, `result` (`supported`, `gap`, `uncertain`), `tester`, `test_ref`, `checked_on` |

Counts must reconcile distinct asset/measure identifiers. Asset rows share the declared population snapshot instant. No zero-population, missing-measure or orphan-row shortcut establishes complete protection. Requirement coverage must contain the selected period. Latest same-time contradictions are conflicts. A configuration requires a matching subsequent observation/test of the same asset and measure; a test before the configuration does not establish that configuration's effectiveness. Explicit disabled/failed required protection is an observed technical gap, not a declaration of regulatory breach. An uncertain requirement stays unknown.

`not_required` needs a named review/rationale and yields only `not_required_candidate`; it does not automatically establish legal exclusion or operational success. Operating observations are rejected as facts in a `protection_design` case, preserving separate decisions. A passing configuration/test supports the dated observation and declared boundary; it does not prove continuous effectiveness throughout the quarter or independently inspect cryptographic strength.

### C26 rows

| Kind | Additional fields |
|---|---|
| `risk_population` | `risk_count`, `scope_basis` |
| `security_risk` | `risk`, `asset`, `threat`, `impact` (`critical`, `high`, `medium`, `low`, `unknown`), `likelihood` (`likely`, `possible`, `unlikely`, `unknown`), `owner`, `identified_on`, `review_due_on` |
| `risk_assessment` | `risk`, `assessor`, `reviewed_on`, `rationale`, `review_status` (`confirmed`, `uncertain`) |
| `risk_decision` | `risk`, `route` (`treat`, `accept`, `escalate`, `uncertain`), `authorised_by`, `authority_ref`, `rationale`, `decided_on`, `review_due_on`, `review_status`, `action_count` |
| `risk_action` | `risk`, `action`, `owner`, `resource_ref`, `due_on`, `status` (`planned`, `in_progress`, `completed`), `completed_on`, `evidence_ref` |
| `risk_verification` | `risk`, `action`, `verifier`, `result` (`supported`, `gap`, `uncertain`), `checked_on`, `evidence_ref` |
| `risk_residual` | `risk`, `rating` (same values as impact), `decision` (`accepted`, `escalated`, `pending`), `decided_by`, `authority_ref`, `rationale`, `decided_on`, `review_due_on` |

Unfinished actions use `completed_on: "not_completed"`; completed actions require a valid date. Other date fields use ISO dates. Counts are integers 0–5000; numeric CSV strings are accepted and booleans are rejected. Sentinel values such as `unknown`, `not_stated` and `not_supplied` cannot establish named authority, rationale, resourcing or verification.

Risk rows share one population instant and reconcile the distinct risk count. Assessment review must follow identification and satisfy the recorded customer review date. Treatment decisions require a named authority reference, review and exact action count. A treat route requires nonempty actions; an accept route requires zero actions and an authorised residual acceptance. Escalation is not automatically misconduct, but remains open and cannot establish completed treatment. High/critical residual risk is neither automatically accepted nor rejected by software.

Action completion needs resourcing/evidence references and later matching verification; a closed ticket alone is insufficient. Residual review must follow the decision and action observations, including same-day timestamp order. Original customer action due dates remain visible; moving a later record's due date cannot erase historical lateness. Customer-plan lateness is distinct from statutory lateness. Missing risk evidence, a certificate or a policy does not prove either an effective programme or a breach.

## Human review, remediation and lifecycle

Existing run review (`POST /v1/assessments/{id}/runs/{run}/review`) and fix review (`POST /v1/tasks/{task}/submissions/{submission}/review`) additionally require `acknowledge_security_review: true` for C10/C26. Reviews still need a named independent reviewer. Acceptance rechecks current facts, original evidence, source publication and scope; acknowledging security review does not resolve legal applicability.

Missing, contradictory and observed-gap evidence produces ordinary remediation tasks with owners and customer deadlines. Fixes require exact current evidence version IDs, a successful retest and independent review before closure. Retests preserve the baseline control, requirement, period, asset/risk identities, measures, action identities and deadlines. They cannot shrink a population, remove a required measure, change a known risk route or backdate a replacement observation to close the old task. Legitimate changes of route/scope need explicit human reconsideration. Historical timing gaps remain historical.

The existing control-status lifecycle still requires a separate independent human Met decision tied to accepted assessment and supported requirement evidence, current clean originals, closed related tasks and a future reviewed cycle. A successful run or closed task never sets Met automatically. Met remains scoped evidence progress, with `legal_review: pending`, and expires when source/evidence/review support changes. There is no automatic legal-applicability finding inside the technical findings list that would conflate those two decisions.

## Existing integrations

Saved reports retain C10/C26 requirement keys, exact source editions/publication approval and citations. Requirement histories, scoped partner/support grants, audit history, queued uploads/assessments/exports and audit-pack manifests are reused. Workspace isolation, quarantine, shared-link freshness, deletion/hold protection and recovery rules remain unchanged. No new pages, database tables or model/provider dependency are introduced.

```powershell
python manage.py test tests.test_security_controls --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

The test packets are fictional and storage/scanning are isolated test fixtures. They cover all four requirements, incomplete/conflicting/zero populations, configuration/test chronology, risk routes and residual decisions, CSV/jobs, source withdrawal, tenant/scoped access, immutable audit packs, real remediation closure, human review and separate Met approval. Combined manual testing, actual professional source approval and deployment acceptance remain open.
