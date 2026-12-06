# Vulnerability oversight and pre-deployment risk assessment: C14 and C15

Implemented 4 December 2026 in the existing Django API. No pages were added. Combined manual testing remains deferred.

Subsequent coverage: [the first NDPA/GAID milestone](NDPA_GAID_MILESTONE_1_API.md) adds publication-gated C06/C07 workflows. The 24-remaining count below records the state after this batch; current support is seven controls with 22 catalogue entries remaining.

## Batch scope and remaining catalogue

C14 and C15 share the same B02 section and security assurance evidence model. This batch adds both to the existing C08, C09 and C17 checks. Five of the 29 catalogue controls are executable; the remaining 24 still need distinct evidence contracts, source review and deterministic tests.

| Remaining group | Control IDs |
|---|---|
| Entity perimeter, registration, audits and regulatory submissions | C01, C06, C07, C16 |
| Privacy, processing, transfers, incidents, requests and preservation | C02, C03, C04, C05, C11, C22, C28 |
| Protection, restoration, supplier resilience and API handling | C10, C12, C13, C18 |
| Product-, channel-, licence- or scheme-specific duties | C19, C20, C21, C23, C24, C25, C29 |
| Voluntary assurance baselines | C26, C27 |

These are development groups, not universal legal obligations. Control IDs are project identifiers. A control being executable does not establish that its regulatory mapping applies to a customer.

## Source, dates and legal boundary

Both controls cite the archived CBN Risk-Based Cybersecurity Framework for DMBs and PSBs (2024), B02, SHA-256 057d6c205c03a37ab03ea761fb51ac2e7c4c6eff454cbae1d182cacd73031ade.

| Control | Exact source locators | Physical PDF page |
|---|---|---|
| C14 | 2.2.ii (yearly vulnerability assessment and threat analysis), 2.2.iii (at least annual third-party penetration test), 2.2.iv (quarterly internal scans) | 15, printed 11 |
| C15 | 2.2.i (risk assessment and sign-off before deployment of new technology-based products) | 15, printed 11 |
| Both | page:5 for institution scope; page:1 for the cover-letter compliance date | 5 and 1 |

Migration 0018_assurance_source_locators adds these four native-text paragraphs and four dated provision-history mappings. Fresh imports use the same seeding function. Prior source bytes, URLs/retrieval dates, passages and mapping history are preserved; saved runs retain their snapshots. This work uses the existing archived edition and does not claim a new online regulatory-currentness review.

Research mappings use the cover letter's 1 July 2024 full-compliance date, as in the earlier controls. A period preceding the mapping or crossing a different dated revision is blocked for source review.

All runs retain **applicability: confirm by licence** and **legal_review: pending**. C14/C15 planning items allow only an unresolved applicability decision in this batch, even for an authorised reviewer. A verified licence or accepted evidence/report review does not approve a legal mapping. Non-bank PSPs are not automatically assigned a binding bank-framework duty.

## API integration

Use the existing session, CSRF, workspace membership and optional explicit delegated-grant contract:

1. POST /v1/assessments with entity, application, environment, start, end and control C14 or C15.
2. Upload through /v1/assessments/{id}/evidence?filename=... or /evidence/jobs.
3. Preview GET .../facts/candidates or POST .../evaluate with an empty JSON object.
4. Inspect the excerpts and confirm/correct the facts. Submit the returned confirmation_input to POST .../evaluate, or use PUT .../facts followed by POST .../runs.
5. Read the pinned /runs/{run}/report; generate missing-evidence tasks, submit fixes and retest using the existing remediation APIs.
6. Include saved runs in existing report snapshots and independently approved audit-pack exports.

The control registry is shared across intake, validation, planning, discovery, reporting and remediation dispatch. GET /v1/library/controls and planning items identify executable support. Queued assessments pin C14/1 or C15/1 and exact dated source citations, and recheck them before publication. No new worker or authentication mechanism was introduced.

CSV/JSON typed records produce citation-bearing proposals. PDF/TXT extraction remains available for reviewer transcription with page/line citations; automatic interpretation of arbitrary prose is not implemented for these controls. C08 prose heuristics do not run against them. Quarantine, clean-file checks, permissions, grant expiry/revocation, independent review and audit history remain in force.

## Common fact contract

Typed records need entity, application, environment, kind and timezone-aware ISO at. A confirmed fact needs version and locator resolving to a current clean evidence version. Typed imports attach these citations automatically; values remain proposals until reviewed.

Normally fact dates must be in the assessment's Africa/Lagos interval. C15 release_assessment and release_signoff can precede the interval because a release in this period may have been assessed earlier. They must still match a deployed product/version in the assessment; no future facts are accepted. Deployment/population records remain in-period. This exception does not permit cross-control facts, foreign citations or out-of-period deployments.

Optional licence facts use class. Missing licence evidence creates a request without establishing legal non-compliance. Do not upload secrets, raw customer data or live target credentials.

## C14: vulnerability assessment oversight

The first rule supports one reviewer-confirmed twelve-month assurance cycle. It can follow the institution's approved calendar and need not begin in January. Four quarterly windows are consecutive three-month intervals from that start. The scheduling basis needs human/legal review; the source does not specify this implementation's calendar convention.

| Fact kind | Additional fields |
|---|---|
| assurance_population | asset_count: integer 0..5000 |
| assurance_asset | asset, classification |
| assurance_schedule | cycle_start and cycle_end (ISO dates, one twelve-month cycle), basis |
| assurance_result | exercise, activity, assessor, assessor_role, collection, conclusion, finding_count |
| assurance_coverage | exercise, asset, outcome |
| vulnerability_finding | finding, exercise, asset, severity |
| vulnerability_fix | finding, asset, ticket |
| vulnerability_retest | finding, asset, tester, outcome |

Allowed values:

- activity: vulnerability_assessment, threat_analysis, penetration_test, internal_scan.
- assessor_role: internal or third_party. Penetration testing must identify a third-party assessor; this label does not independently verify professional competence or independence.
- collection: complete, partial, failed.
- conclusion: findings or no_findings.
- Coverage outcome: tested, not_tested, failed.
- severity: critical, high, medium, low, informational.
- Retest outcome: resolved or still_present.
- finding_count: integer 0..5000, reconciled to the report's distinct finding IDs.

Confirm one population snapshot and asset rows at that snapshot time. Conflicting classifications remain conflicts. This is the declared assessment boundary, not an automatic institution-wide inventory. Zero population cannot demonstrate operation.

Each exercise needs a completed report and coverage for every declared asset. Coverage/finding observations cannot predate the exercise; the exercise cannot predate the inventory. Missing coverage or an unreconciled finding count remains unknown. Conflicting results/coverage remain conflicts. Failed collection, a known untested/failed asset or an internal assessor for the third-party penetration-test requirement is an observed gap. An empty findings list from failed collection is never a clean result.

Seven windows are reported separately: yearly vulnerability assessment, yearly threat analysis, yearly penetration testing and four quarterly internal scans. One report category cannot automatically satisfy another. Missing evidence does not establish that an organisation failed to perform the exercise. Conflicting/failed supplied results are not silently discarded in favour of a positive result.

For each finding, match the original exercise, asset and severity to a dated fix and successful retest. Ticket closure alone is insufficient. Conflicting latest retests require reconciliation; a latest still-present result remains an observed gap. No statutory fix deadline is inferred. This follow-up is an evidence/oversight check, not a claim that section 2.2 prescribes a fixed remediation SLA.

Operation is evidenced only for the reconciled population, supported windows and supported follow-up of recorded findings. If the cycle covers only part of the assessment interval, period_coverage remains unknown for the extra period. Split multi-cycle/partial-cycle scopes or review the limits explicitly. Report quality, methodology, competence and institution-wide scope still need human review. The backend never launches a scanner or penetration test.

## C15: risk assessment and sign-off before deployment

| Fact kind | Additional fields |
|---|---|
| release_population | release_count: integer 0..5000 |
| release | release, product, release_version (at is the deployment instant) |
| release_assessment | release, product, release_version, assessor, assessment_ref, adequacy |
| release_signoff | release, product, release_version, reviewer, outcome |

Adequacy is supported, gap or unknown: the human reviewer's evidence-supported interpretation, not an automatic judgement of report quality. Sign-off outcome is approved, rejected or pending.

Reconcile deployment rows to one population snapshot at/after deployment. Release IDs identify one immutable product/version/deployment event. Assessments/sign-offs must match that product/version; another build creates a scope conflict. Matching is explicit and never guessed from filenames.

The rule selects the latest assessment strictly before deployment and retains contradictions at that timestamp. It then requires attributable approval at/after that assessment and strictly before deployment. Approval at the deployment instant is not demonstrably prior. No evidence means unknown; only retrospective evidence demonstrates a timing gap. Later records remain cited and cannot establish an earlier approval.

One evidenced release does not cover all releases without population reconciliation. Older supporting records can cover the same immutable version, subject to human review of continuing applicability. No particular job title, risk threshold or minimum lead time is invented.

## Remediation and historical limits

Findings distinguish evidenced, unknown, partial, conflict, observed_gap and pending_legal_review. They describe supplied evidence and scope, not an automatic legal compliance label or organisation-wide score.

Gap tasks retain citations and a stable exercise, activity/window, finding or release target. Retests:

- Preserve original asset classifications, cycle basis, finding identities and deployed product/version/time.
- Cannot erase unknown coverage by shrinking the population count.
- Cannot relabel a failed original exercise as a new dated attempt to close its historical exercise task. A new attempt has a separate identity.
- Cannot use a successful finding retest older than the baseline fix/still-present observation.
- Cannot move deployment to make a late approval timely. Earlier source-backed evidence found later may resolve missing evidence after human review; approving after deployment cannot repair historical timing.

Original runs and snapshots remain unchanged. Closure requires a supported retest and independent fix approval. Historical gaps that cannot be resolved by evidence remain open for human disposition rather than being fabricated away.

## Fictional samples and automated checks

[C14/C15 samples and expected results](../research/evaluation/assurance-batch-2/README.md) use invented entities and records for the later combined manual test.

From the activated environment:

~~~powershell
python manage.py migrate
python manage.py test tests.test_assurance_controls
python manage.py test
~~~

Tests use isolated databases/files, the archived source and the existing test-only clean scanner. They cover scheduling, population/coverage, failed collection, third-party scope, findings/retests, release versions/timing, prior-period support, invalid facts, dated mapping changes, tenant/reviewer boundaries, legal-review holds, queued publication, immutable history and approved ZIP download/hash checks. Combined manual testing and deployed scanner/service configuration remain separate work.

Verified on 4 December 2026: all 302 backend tests passed, including 22 new assurance tests. Django system checks and migration-drift checks passed. Migration 0018 was applied after a database/private-file backup and added four paragraphs plus four dated mappings. All prior passage/history rows, existing business records and all 13 private files were preserved. No customer evidence or legal decisions were created, and combined manual testing was not performed.
