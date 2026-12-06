# IAM evidence checks: C09 and C17

Implemented 3 December 2026. API-only Django extension to the existing C08 workflow. Combined manual testing is deferred.

Subsequent coverage: [batch 2](CONTROL_BATCH_2_API.md) adds C14 and C15. The 26-remaining count below records the state after batch 1; current coverage is five executable controls with 24 remaining.



## Catalogue review and batch choice

The 29 entries in `research/03-controls.md` are candidate controls with distinct scope and decision limits. This review groups the remaining work by evidence model; grouping is a development recommendation, not a legal classification.

| Controls | Related evidence model | Current implementation / next requirement |
|---|---|---|
| C08, C09, C17 | Identity, authentication and privileged activity | C08 retained; C09 and C17 added in this batch. |
| C01, C06, C07, C16 | Entity perimeter, registration, audit and regulatory submissions | Profile/licence and planning infrastructure exists; executable checks still needed for each control's routes and filing exceptions. |
| C02, C03, C04, C05, C11, C22, C28 | Privacy inventories, DPIAs, processors, transfers, incident clocks, requests and preservation | Define separate fact models and source-specific triggers; legal boundaries and clock rules require review. |
| C10, C12, C13, C14, C15, C18 | Protection, restoration, supplier resilience, assurance and release risk | Candidate next technical batch; distinguish scope, exercise/scan population and design from operation. |
| C19, C20, C21, C23, C24, C25, C29 | Product-, licence- or scheme-specific duties | Confirm regulated role, operative edition and exact subclauses before implementing. |
| C26, C27 | Voluntary assurance baselines | Engagement scope must establish the selected baseline; do not turn these into universal legal duties. |

That leaves 26 catalogue controls without executable rules. Catalogue membership does not make a requirement applicable. No prototype control IDs are substituted for these local IDs.

## Source and applicability boundary

Both new controls use B02: CBN Risk-Based Cybersecurity Framework for DMBs and PSBs (2024), SHA-256 `057d6c205c03a37ab03ea761fb51ac2e7c4c6eff454cbae1d182cacd73031ade`.

| Control | Exact paragraph locator | Physical PDF page |
|---|---|---|
| C09 | III.1.1.d and III.1.1.e | 34 (printed 30) |
| C17 | III.1.2.d | 35 (printed 31) |
| Both | page:5 institution scope; page:1 cover-letter date basis | 5 and 1 |

The new paragraph rows are additive, extracted from the existing hash-pinned page text. `0017_iam_source_locators` seeds existing databases; `library import` seeds fresh/reimported archives. Existing edition bytes, retrieval provenance, provision history and saved runs are retained. This does not claim a fresh online regulatory-currentness review.

Research history uses the same 1 July 2024 full-compliance date as C08. Assessments outside that dated mapping, or crossing a different recorded revision, are blocked for source review. A publication date is not silently substituted for the cover-letter compliance date.

Every assessment retains `applicability: confirm by licence` and `legal_review: pending`, including bank-class evidence and independently accepted assessment reports. No result certifies compliance. The new planning items support source snapshots and execution discovery, but resolved `applies`/`excluded` decisions are deliberately blocked for C09/C17 in this batch; record `unresolved` pending legal review. Non-bank payment providers are not automatically assigned a binding B02 obligation.

## Existing API workflow

Use the existing authenticated session, CSRF and `X-Workspace-ID` contract. Partner/support grants continue to constrain the same routes. No new pages or authentication mechanism were added.

1. `POST /v1/assessments` with entity, application, environment, start, end and `control: C09` or `C17` (default remains C08).
2. Upload through `/v1/assessments/{id}/evidence?filename=...` or the existing `/evidence/jobs` route. Quarantine and permission checks still apply.
3. Inspect `GET .../facts/candidates` or `POST .../evaluate` with `{}`. All candidates are unconfirmed and citation-bearing.
4. Review and submit the returned `confirmation_input` to `PUT .../facts`, then `POST .../runs`; alternatively submit it to `POST .../evaluate` atomically.
5. Read `/runs/{run}/report`, generate `/runs/{run}/tasks`, submit fixes and retest through existing task APIs. Approved report/audit-pack exports include these runs and their pinned sources.

`GET /v1/library/controls` now identifies `execution_supported` and `rule_version`; only C08, C09 and C17 are executable. Planning candidates/items identify the same coverage. Queued assessments pin C09/1 or C17/1 and the dated citations and recheck them at publication.

New controls support typed CSV/JSON proposals and explicit reviewer transcription from extracted PDF/TXT page/line citations. The automatic C08 prose extractor does not interpret C09 or C17 prose. A normal PDF is extracted and available for review, but these new facts are not automatically inferred from arbitrary prose yet. Instructions inside evidence never execute.

## Common evidence contract

Each typed record needs `entity`, `application`, `environment`, `kind` and timezone-aware ISO `at` within the assessment's Africa/Lagos dates. Reviewers confirm source scope; `at` means the evidenced event, configuration observation or effective policy/population observation, not an upload timestamp. Confirmation supplies `version` and `locator` resolving to a current clean evidence version. The importer supplies these citations for typed records. Stale, foreign-scope, invalid and cross-control fact kinds are rejected or flagged; processing errors do not imply compliance failure.

Optional `licence` facts use `class`, as in C08. A missing licence generates an evidence request; providing it never resolves legal applicability automatically. Keep real credentials, secrets and customer data out of evidence packets.

## C09: strong authentication

| Fact kind | Additional fields |
|---|---|
| auth_population | path_count: integer 0..5000 |
| auth_path | path, audience (`employees`, `customers`, `third_party`), criticality (`critical`, `noncritical`), sensitivity |
| auth_config | path, mfa (`enforced`, `not_enforced`, `unknown`), rbac and layered (each `implemented`, `not_implemented`, `unknown`) |
| auth_test | path, outcome (`mfa_required`, `bypassed`) |

Use one population snapshot. All inventory paths must have that snapshot time and reconcile to its count. State the inventory boundary explicitly when confirming; one supplied path does not establish every institution access route. Duplicate conflicting path classifications are conflicts. Orphan configurations/tests create reconciliation gaps. A zero population cannot establish operation.

For each path, the check uses the latest configuration observation at or after the population snapshot. Conflicting values at that observation remain conflicts. MFA, RBAC and layered controls are separate findings. Confirm configuration exports and the supporting design rather than treating enrolment counts as enforcement. Exceptions are not automatic waivers. Dated sign-in outcomes must follow the selected configuration; any observed bypass in those supplied tests is an observed gap, even when another test requires MFA. These checks do not establish the quality of every authentication factor or layered-control design.

`operation: evidenced` means all supplied inventory paths have consistent supported configuration and sign-in observations. It does not prove full-period enforcement or source applicability. Criticality and sensitivity remain explicit reviewer-confirmed scope, not guessed from application names. C09 does not implement every other access-control clause in the framework.

## C17: privileged log preservation and review

| Fact kind | Additional fields |
|---|---|
| log_policy | cadence, retention_basis (effective/observed no later than the source events) |
| log_population | event_count: integer 0..5000 |
| privileged_event | event, account, action (`at` is the event time) |
| retained_log | event, account, action, event_at (`at` is the retention observation) |
| log_review | event, reviewer, outcome (`clear`, `exception`) |
| log_exception_closed | event, reviewer, reason |

Reconcile a declared source-event population to its count and one snapshot observed at or after the events. Event IDs are unique within that scope; conflicting account/action/time values remain conflicts. The retained log must match the source event ID, account, action and instant, and its observation cannot precede the event. A reviewer observation must follow an eligible retained-log observation. A review exception needs a dated follow-up at/after the review; contradictory clear/exception review records require reconciliation.

Preservation and review are separate findings. Logs alone do not prove review. A policy alone does not prove either. Supplied policy cadence and retention basis must be consistent. This first rule traces the supplied population and observations; it does not automatically calculate policy-specific review intervals or prove preservation over a full retention duration. Human review of regularity, selection/exclusions and the policy's substantive adequacy remains necessary. No fixed quarterly/daily review cadence or retention duration is inferred from the source.

## Findings, remediation and history

Findings distinguish `evidenced`, `unknown`, `partial`, `conflict`, `observed_gap` and `pending_legal_review`. There is no organisation-wide score or automatic compliant/non-compliant label. `operation` is a bounded summary, not a legal conclusion. Missing-evidence requests describe unresolved checks and retain target path/event identifiers and citations.

Task generation uses these requests. Retests must preserve baseline identifiers and path scope/original event identity, cannot resolve coverage by shrinking the population count, and cannot use earlier configuration/sign-in observations to erase an observed authentication gap. Closure still requires independent fix approval and a successful retest. Earlier findings, source citations, evidence versions and snapshots remain visible. Historical gaps are not rewritten by newer evidence.

## Verification

Two complete fictional JSON samples and expected results are in [research/evaluation/IAM-batch-1](../research/evaluation/IAM-batch-1/README.md). Their assessment scope is explicit; no manual test was run against customer workspaces.

Run from the activated project environment:

```powershell
python manage.py migrate
python manage.py test tests.test_iam_controls
python manage.py test
```

Automated fixtures use fictional accounts and packets, the actual archived B02 source, isolated databases and the existing test-only clean scanner. They cover positive/negative/ambiguous evidence, chronology, source periods, tenant/reviewer checks, proposals/confirmation, queued execution, task retests, history and audit-pack integration. Production scanner configuration remains a deployment prerequisite; it is not bypassed by this batch. No customer evidence or legal decisions are created by the migration.

Verified on 3 December 2026: the full suite passed all 280 tests (including 19 new IAM tests); Django system checks and migration-drift checks passed. Migration 0017 was applied after a coordinated local database/private-file backup. It added three source paragraph rows and three dated history rows, preserved every prior passage/history row, left existing business records unchanged and preserved all 13 private files. Combined manual testing was not performed.
