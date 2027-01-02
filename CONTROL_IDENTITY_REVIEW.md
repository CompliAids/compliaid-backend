# Canonical control identity review

15 December 2026. Titles read from research/03-controls.md; dispatch checked against backend/control_registry.py and rules.py. The live catalogue test retrieved 29 controls and confirmed C08 execution and C04 processor identity. Per-control actual evidence/source eligibility remains required; full rule/API tests are recorded separately.

Historical prototype C-04 (access review) is backend C08. Backend C04 is processor compliance. Historical prototype C-08 (breach notification) must never be coerced to backend C08; the current incident/notification contract is C11. Operational frontend selectors and API payloads already use backend IDs directly. No persisted ID migration or alias layer was introduced.

| Canonical ID | Catalogue title | Deterministic dispatch owner |
| --- | --- | --- |
| C01 | Entity and service perimeter | backend/catalogue_rules.py + catalogue_contracts.py |
| C02 | Privacy inventory and retention | backend/processing_rules.py |
| C03 | High-risk processing assessment | backend/dpia_rules.py |
| C04 | Processor governance | backend/processor_rules.py |
| C05 | Transfers outside Nigeria | backend/catalogue_rules.py + catalogue_contracts.py |
| C06 | Designation and registration | backend/privacy_rules.py |
| C07 | Privacy audit and return | backend/privacy_rules.py |
| C08 | Identity and access reviews | backend/rules.py (dedicated C08 branch) |
| C09 | Strong authentication | backend/iam_rules.py |
| C10 | Protection of stored and transmitted information | backend/security_rules.py |
| C11 | Incident response and notification | backend/incident_rules.py |
| C12 | Restore and continuity exercises | backend/continuity_rules.py |
| C13 | Supplier resilience | backend/catalogue_rules.py + catalogue_contracts.py |
| C14 | Vulnerability assessment oversight | backend/assurance_rules.py |
| C15 | Security risk assessment before release | backend/assurance_rules.py |
| C16 | Regulator self-assessment evidence | backend/catalogue_rules.py + catalogue_contracts.py |
| C17 | Technical monitoring and log review | backend/iam_rules.py |
| C18 | API data handling and endpoint protection | backend/catalogue_rules.py + catalogue_contracts.py |
| C19 | Algorithm change assurance | backend/catalogue_rules.py + catalogue_contracts.py |
| C20 | Digital investment platform resilience | backend/catalogue_rules.py + catalogue_contracts.py |
| C21 | Digital asset platform cyber risk | backend/catalogue_rules.py + catalogue_contracts.py |
| C22 | Lending privacy and customer requests | backend/catalogue_rules.py + catalogue_contracts.py |
| C23 | Channel operator security | backend/catalogue_rules.py + catalogue_contracts.py |
| C24 | Scheme risk review | backend/catalogue_rules.py + catalogue_contracts.py |
| C25 | Card environment scope and segmentation | backend/catalogue_rules.py + catalogue_contracts.py |
| C26 | Risk-based security management | backend/security_rules.py |
| C27 | Backup and governance assurance baseline | backend/continuity_rules.py |
| C28 | Preservation and release of records | backend/catalogue_rules.py + catalogue_contracts.py |
| C29 | Custody client-data safeguards | backend/catalogue_rules.py + catalogue_contracts.py |

Every control has a bounded executable contract, not automatic applicability or certification. Source publication, approved processing/response inputs, requirement keys and independent review remain control-specific. Unsupported IDs and historical hyphenated aliases are rejected by assessment creation, not converted. See API_CONTRACT_MATRIX.md.
