# Remaining catalogue controls: evidence API contracts

Implementation checkpoint: 6 December 2026. This batch adds C01, C05, C13, C16, C18–C25, C28 and C29 to the existing Django backend. All 29 catalogue IDs now have bounded executable evidence contracts. These are engineering checks over human-confirmed facts, not legal compliance certification. Applicability, operative source editions and professional interpretations remain pending human review.

No pages or new parallel evidence stores were added. The implementation reuses accounts, workspace permissions, reviewed library publication, private upload quarantine, extraction jobs, citations, separate requirements, evidence links, independent reviews, remediation/retests, lifecycle and audit-pack exports. No schema migration is required.

## Implemented requirements

Each key below is a separate assessment and requirement decision. Passing one does not satisfy the other.

| Control | Requirement keys | Evidence reconciled |
|---|---|---|
| C01 entity/service perimeter | `perimeter_inventory`, `permission_reconciliation` | Selected entity, activity, territory and authority; matching dated permission record and attributable scope review. A missing licence is not proof of illegal operation. |
| C05 overseas transfers | `transfer_map`, `transfer_basis` | Recipient, country, data/purpose and complete onward-flow count; separately reviewed direct/onward mechanisms, actual recipient/purpose coverage, validity and review before transfer. Encryption alone is insufficient. |
| C13 supplier resilience | `supplier_design`, `supplier_operation` | Supplier/service identity, signed SLA, assurance rights and objective; actual assurance review, joint exercise, measured recovery and reconciled issue follow-up. A certificate or vendor-only exercise is insufficient. |
| C16 regulatory self-assessment | `self_assessment_design`, `self_assessment_submission` | Specific authority/addressee/period, frozen questionnaire and payload digests, evidence index and approval; matching acknowledged receipt after approval and before the explicitly reviewed deadline. No filing is executed. |
| C18 open banking | `api_data_handling`, `endpoint_protection` | Provider/consumer identity, API path and classification; complete synthetic field traces through transport, storage and disposal; endpoint configuration corroborated by subsequent attributed testing. No live probes. |
| C19 algorithm assurance | `algorithm_testing`, `algorithm_monitoring` | Deployed algorithm/release identity, full selected test/sample counts, approved pre-launch tests with matching expected/actual results; post-release monitoring with independent qualified human review. |
| C20 platform resilience | `platform_capacity`, `platform_assurance`, `communications_backup` | Declared metrics, reviewed bounds/units and measured results; independent assurance with matching scope, report kind, period and exclusions; complete communications components with backup freshness, restoration and integrity evidence using the existing C27 evaluator. |
| C21 digital asset platform | `platform_risk_review`, `platform_monitoring` | DAOP-specific platform/risk identity, named assessment, mitigation, detection and verified monitoring outcomes. Custodian-only classification does not satisfy the DAOP role. |
| C22 lending/privacy | `lending_privacy`, `customer_requests` | Covered lender/service-provider identity and actual processing scope; reviewed notice/minimisation/security references; full selected usage-statement request population, matched complete deliveries and precise elapsed time against human-reviewed deadlines. These are not universal DSAR deadlines. |
| C23 channel operators | `channel_responsibility`, `channel_operation` | Selected ATM/POS actor, entity and channel; signed source-bound responsibility split; full selected asset × requirement coverage with dated checks. Merchant evidence cannot replace acquirer evidence. |
| C24 scheme governance | `new_product_review`, `existing_product_review` | Scheme-board/product-version identity; risk review before launch or within a reviewed existing-product window; board minutes/register, complete action count and dated verified completion. Ordinary participants do not inherit board duties. |
| C25 card environment | `card_scope`, `segmentation_review` | Included card-handling/security-impacting paths and reviewed criteria; complete declared network boundaries and matching synthetic isolation tests after changes. Tokenisation alone cannot justify exclusion. |
| C28 record handling | `retention_preservation`, `record_release` | Explicit reviewed privacy retention basis, declared hold count (including explicit zero), hold-aware disposition; scoped prior release authority, minimised delivery, matching content digest and complete ordered hash-linked custody events. No actual record release or deletion is executed. |
| C29 custody safeguards | `custody_scope`, `supplier_safeguards` | Dated custodian approval and service identity; complete selected entitlement/decision/removal evidence; exact supplier confidentiality/access/security references, full selected risk population and exception follow-up. No private keys or signing secrets. |

## Source boundaries and open branches

Source publication snapshots retain edition SHA-256, source URL, retrieval date, native text, passage locator and independent editorial approval. Publication is not a legal applicability decision. The candidate date profile starts on 19 September 2025 for engineering compatibility; that date is not a common legal commencement date for all authorities.

| Control | Activated research source context | Remaining professional/source work |
|---|---|---|
| C01 | P01 scope and S01 SEC perimeter context | B06 payment-category text is unreviewed OCR. Its CBN branch is held; this contract accepts the selected NDPC/SEC evidence routes only. |
| C05 | P01 §§41–43, P02 Article 51 and Schedule 5, plus edition context | Legal adequacy, safeguards, exceptions, onward routes and actual pilot flow applicability. GAID Schedule 5 is PDF pages 101–103; page 104 is not included as Schedule 5. |
| C13 | B02 bank/PSB scope and third-party-risk context | Confirm by licence; no extension to every payment company. |
| C16 | B04 request, B02 bank context and S06 archived SEC exercise | Keep CBN and SEC identities separate. S06's November 2026 exercise is historical, not an annual deadline. Actual request/period/deadline must be reviewed. |
| C18 | B09 definitions and operations-security pages | Confirm participant role, licence and operative source mapping. |
| C19 | S03 robo-adviser testing/monitoring | S02 Rule 76 sub-broker branch is held: indexed page 9 contains only a page number, not reviewed substantive text. |
| C20 | P01 security plus voluntary ISO/AICPA publisher context | Supporting evidence methods only. S02 Rule 76(g–j) remains held pending reviewed transcription; no direct SEC conclusion. No licensed ISO/SOC clause mapping or attestation. |
| C21 | S04 Part B DAOP context | Operative edition and approval need legal review. S05 consultation proposals are not activated. |
| C22 | F01 lending/privacy/request context | Gazette placeholders, BOFIA boundary, covered actor and deadline applicability need professional review. |
| C23 | B07 selected ATM/POS role context | Review operative subclauses and subsequent circulars. Web/mobile role branches are not implemented in this contract. No obsolete cipher or exclusive provider requirement is hard-coded. |
| C24 | B05 scheme-board §8.4 context | Confirm scheme-board role and operative requirements. No universal review cadence is inferred. |
| C25 | T01 PCI publisher context and supporting P01 security | Full licensed PCI clauses, QSA validation and B10 supervisory incorporation remain held. Exclusion/not-required decisions do not automatically count as supported operation. |
| C28 | P01 storage/scope principles supporting the evidence method | Cybercrimes provider-specific traffic retention/preservation durations are held because the amendment text is unreviewed OCR. No blanket two-year retention is imposed. |
| C29 | S04 Part C custody and supporting P01 security | Confirm custodian approval, operative edition and legal applicability. DAOP evidence alone is insufficient. |

These open branches remain tracked under checklist item 9 and release acceptance. Completion of item 8 means every catalogue ID has its documented executable slice; it does not assert every legal route or subclause is implemented or approved. Earlier C02/C04/C10/C11/C12/C26/C27 source limitations also remain in their respective contracts.

## API workflow

Existing session authentication, verified membership, CSRF, workspace header, permission checks, recent authentication and MFA rules apply. There is no development-only permission bypass.

1. `GET /v1/library/controls` lists supported IDs, separate requirement keys, source boundaries and typed evidence schemas for this batch (`fields`, `integer_fields`, enum `choices`). Communications backups expose the reused continuity fields as well.
2. Authorised library editors use `GET /v1/library/publications/candidates`. Create a package with the exact complete role mapping, reviewed period and date basis using `POST /v1/library/publications`. A different authorised human publishes it through the existing publication endpoint. Missing sources, unreviewed OCR and page-number-only extracts cannot be published.
3. `POST /v1/assessments` selects `entity`, `application`, `environment`, `start`, `end`, `control`, `requirement_key` and `publication_id`. No approved processing-register or response-plan binding is required for these direct-evidence contracts.
4. Upload typed JSON/CSV through `POST /v1/assessments/{id}/evidence?filename=packet.json`, or queue it through `.../evidence/jobs`. Every row includes the exact entity/application/environment, fact kind and offset-aware observation `at`. Quarantine and private-storage checks still apply. Integers may be CSV numeric strings; booleans/negative/unbounded counts are rejected.
5. Review `GET .../facts/candidates` or preview with `POST .../evaluate {}`. Typed candidates are proposals, not confirmed facts. Normal PDF/TXT documents remain cited material for human transcription; this batch does not add arbitrary narrative extraction or autonomous AI decisions.
6. Confirm the reviewed `base_revision`, evidence `versions` and cited `facts` through the existing facts/evaluate APIs. Citations must resolve to a current released evidence version and locator in the same workspace/assessment.
7. A different named reviewer accepts a current run with `POST /v1/assessments/{id}/runs/{run_id}/review` and `{ "outcome": "accepted", "reason": "...", "acknowledge_catalogue_review": true }`. Source withdrawal/change, stale confirmation or blocked evidence prevents acceptance. Acknowledgement is required for returns as well as acceptance.
8. Create and link separate compliance requirements using the selected key and actual authority/actor source. `requirement_source_candidates` is exposed by the controls API. C01 uses S01 for SEC and P01 for NDPC; C16 uses B04 for CBN and S06 for SEC. C23 uses the actual actor's ATM/POS passages (acquirer, PTSP, terminal owner or merchant). Current confirmed scope narrows creation choices; a supported requirement review needs a bound run and the matching authority/actor passage. Review evidence separately for each requirement. Technical `evidenced` does not set Met: current accepted evidence, independent requirement review, review-cycle basis and explicit lifecycle approval are still required.
9. Missing evidence becomes normal remediation tasks with owners/deadlines. Submit a fix assessment in the same scope/control/key/period, retest, then independently review with `acknowledge_catalogue_review: true`. Only a successful current retest can close the task. Reports and audit packs reuse existing approvals, source originals, file digests and permission-checked downloads.

## Population, chronology and retest rules

`catalogue_scope` records actor, authority, owner, reviewed boundary, reviewer, review date/status and validity. `catalogue_population` declares a positive complete selected item count; primary item observations share its snapshot time. Contradictory item identities, orphan child records, zero populations and missing declared child rows keep operation open. Source gaps or missing evidence are not automatically labelled statutory violations.

Effective event timestamps select current operating observations. A later upload/observation wrapper cannot conceal a newer failed test. Same-effective-time contradictory observations remain unresolved. Immutable identities/objectives/deadlines are reconciled across the supplied history rather than selecting whichever record happens to appear last.

Retests preserve the baseline facts semantically, allowing new evidence-version citations to the same original records, then add fix evidence. Dropping failed observations, shrinking scope, changing request deadlines, relaxing capacity/recovery objectives or swapping product/request identities cannot automatically resolve the baseline task. Changed scope/objectives need a separately reviewed reassessment. Remediation retains the original failure in its audit trail.

For `custody_event`, `event_sha256` is SHA-256 of UTF-8 canonical JSON containing exactly `item`, `release`, `record_sha256`, `sequence`, `prior_sha256`, `operator`, `at`, `event_ref`, with sorted keys, compact separators and Unicode preserved. Sequence starts at 1 with a 64-zero prior digest; subsequent digests link to the previous event. Events must be ordered and no earlier than release authority. This verifies internal chain consistency, not digital signatures or factual authenticity.

## Automated validation and local specimens

Run in the existing activated environment:

```powershell
python manage.py check
python manage.py test tests.test_catalogue_controls --noinput
```

The test packet factory is [catalogue_packets.py](../tests/catalogue_packets.py). Complete fictional JSON specimens for each key are in [catalogue fixtures](../research/fixtures/catalogue). They deliberately contain synthetic identifiers and fictional approval/reference strings. They are engineering specimens, not real permissions, professional approvals, filings, customer records or regulatory certificates.

Tests cover all 29 new requirement branches, missing records, wrong actors/scopes, mismatched versions/recipients/authorities, incomplete populations, incorrect expected results, late deliveries, pre-change isolation tests, active-hold deletion, altered custody chains, API source gates, separate decisions, named review, human Met, task closure, queued CSV extraction, scoped grants and hashed exports. Combined manual testing, provider selection/implementation, AI quality acceptance, legal approval and deployed acceptance remain open.

Validation recorded on 6 December 2026:

- Broader regression: **158 tests passed** across catalogue, continuity, security controls, shared compliance, planning, remediation, jobs, lifecycle and record coverage (`var/catalogue-regression.log`).
- Final catalogue suite after authority/actor source-binding refinements: **16 tests passed**, including all 29 positive requirement branches, 73 missing-record variants and adversarial scope, chronology, identity and integrity cases (`var/catalogue-final-test.log`).
- `manage.py check` passed; `makemigrations --check --dry-run` reported no changes.
- Preservation check: no existing business-table mismatches, all 13 private-file digests unchanged, three workspaces active, no workspace closure/export events created.
- These are local automated results on fictional data. Combined manual testing, live provider behaviour, professional source acceptance and deployed operation were not performed.
