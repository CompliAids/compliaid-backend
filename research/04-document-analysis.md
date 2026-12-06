# Nigerian fintech compliance library document analysis

**26 November 2026.** This review covers the 37 PDFs and 25 saved web pages in the [source manifest](library/sources.json). Each entry links to the exact local file and its source. The two loose CBN PDFs in the research folder match the archived copies byte for byte. The entries identify selected provisions that matter to the AI library, who they concern, and evidence that could answer a compliance question. Evidence examples are suggested checks. A clause-by-clause extraction and an assessment of any specific company are separate phases.

The 27 November [nine-document verification record](05-source-verification.md) adds the CBN AML baseline standards and consumer protection regulations and checks seven earlier acquisitions.

## Three questions the library should answer correctly

| User question | Answer supported by the collection |
|---|---|
| “Our fintech detected a security incident. Is the deadline 24 or 72 hours?” | Ask for its licence, the type of incident, the role it plays in the processing, the dates of occurrence, detection and awareness, and the risk to individuals. A covered bank or OFI may have a 24-hour CBN duty. An in-scope personal data breach can separately require a controller to notify NDPC within 72 hours of awareness. Also evaluate the Cybercrimes Act’s incident and sectoral reporting provisions. Keep a separate recipient, trigger and receipt for each applicable duty. |
| “Does the May 2026 terminal circular replace the August 2025 circular?” | It specifically revises the radius and enforcement timetable and calls for evidence. Update the location test, retain the source of the former 10 m value for dated assessments, and continue to source the messaging requirements from the August instrument. |
| “Does every regulated fintech submit the same cybersecurity return?” | The bank framework gives covered banks an annual self-assessment deadline. The March 2026 CBN exercise uses the December 2025 data cut-off and two windows based on institution type. The SEC November notice applies to capital market operators and specifies its own portal and deadline. A firm with multiple regulated activities may need more than one assessment. |

## How to read the entries

PDF page references count from the first page of the saved file. Section and paragraph references follow the instrument itself. Application depends on the entity, its activity and the assessment period. A date below describes the linked instrument as issued. The archive is not a consolidated statement of every later circular or licence condition.

## CBN cybersecurity and banking

### 2018 cybersecurity framework for deposit money banks and payment service providers

Historical framework. Its original population included DMBs and PSPs. Section 5 (PDF p. 16) describes monitoring and incident reporting. The 2024 framework expressly replaces it but names a different supervised population. Use this edition to reconstruct a historical assessment. For a present-day non-bank PSP, identify its licence and another applicable instrument before carrying forward a duty. [Local PDF](library/PDFs/B01_cbn-risk-based-cybersecurity-framework-for-dmbs-and-psps_5391ad.pdf) · [B01 source](https://www.cbn.gov.ng/out/2018/bsd/risk%20based%20cybersecurity%20framework%20final.pdf)

### 2024 cybersecurity framework for banks and payment service banks

The introduction (PDF p. 5) names commercial, merchant, non-interest and payment service banks under Banking Supervision. Section 2.5 requires the CISO to sign and submit the previous calendar year’s self-assessment following executive endorsement, by 28 February annually. Section 5 calls for quarterly board reports and incident notification within 24 hours of detection. Appendix VII uses occurrence wording. Capture both timestamps and flag a difference that affects timeliness. Evidence includes the submission receipt and dated board pack (PDF pp. 17, 25, 48). [Local PDF](library/PDFs/B02_cbn-risk-based-cybersecurity-framework-for-dmbs-and-psbs_dedcc9.pdf) · [B02 source](https://www.cbn.gov.ng/Out/2024/BSD/CBN%20Risk-Based%20Cybersecurity%20Framework%20for%20DMBs%20and%20PSBs_2024.pdf)

### 2022 cybersecurity framework for other financial institutions

The signed cover letter gives **1 January 2023** for full compliance by OFIs. In the body, §§6.1–6.4 require a threat-intelligence programme, board-approved policy and documented sources. Sections 7.5–7.6 require quarterly reports to the board and senior management and reporting of defined incidents, successful or unsuccessful, to the Director of Other Financial Institutions Supervision within 24 hours of detection. Test board receipt, detection time and regulator acknowledgement. Cite the body on PDF pp. 17–18 because the scan’s contents page and body use different numbering. [Local PDF](library/PDFs/B03_cbn-risk-based-cybersecurity-framework-for-other-financial-institutions_356b3f.pdf) · [B03 source](https://www.cbn.gov.ng/Out/2022/OFISD/Letter%20to%20all%20OFIs%20Issuance%20of%20Risk-Based%20Cybersecurity%20Framework%20and%20Guidelines%20for%20Other%20Financial%20Institutions.pdf)

### March 2026 cybersecurity self-assessment letter

DMBs received three weeks to submit. PSBs, MFBs, PSPs, finance companies and development finance institutions received five weeks. The underlying data cut-off was 31 December 2025. The signed letter calls for a portal submission and supporting documents where applicable (PDF pp. 1–2). Match the exercise, legal entity, reporting period and receipt. The letter says the CISO will receive completion guidance separately. [Local PDF](library/PDFs/B04_cbn-deployment-of-cybersecurity-self-assessment-tool_0c472e.pdf) · [B04 source](https://www.cbn.gov.ng/Out/2026/CD/Letter%20to%20all%20Banks%20and%20Select%20OFIs%20on%20the%20deployment%20of%20the%20CSAT%20-%20final.pdf)

### Banks and Other Financial Institutions Act 2020

Section 2(1) establishes the banking licence threshold. Use it to establish whether the entity conducts banking business and which licence evidence is relevant before selecting sector rules. Match the grant to the legal entity and approved activity. The Act supplies the legal basis for supervision, while the detailed operational test needs its own provision. [Local PDF](library/PDFs/B11_federal-legislature-cbn-bofia-2020-banking-licence-perimeter_e5e882.pdf) · [B11 source](https://www.cbn.gov.ng/Out/2021/CCD/BOFIA%202020.pdf)

### State House announcement of BOFIA assent

The opening paragraph records presidential assent on 12 November 2020 and identifies the earlier Act repealed. Use it to cross-check legislative history. Cite the Act itself for the licensing test. [Local page](library/Web-pages/B11_state-house-assent-announcement_c2b306.html) · [B11 source](https://statehouse.gov.ng/president-buhari-assents-to-banks-and-other-financial-institution-act-2020/)

### House order paper on a proposed BOFIA amendment

Item 18 on PDF p. 8 concerns a committee report on HB.1168 about victims of fraudulent withdrawals. An order paper records business scheduled for consideration. Track the proposal by bill number and require evidence of enactment before changing a fraud-handling obligation. [Local PDF](library/PDFs/B11_house-proceedings-on-bofia-amendments-10-june-2026_468437.pdf) · [B11 source](https://nass.gov.ng/documents/download/11261)

## CBN payments and open banking

### Payments system risk and information security framework

Sections 3, 7, 8.2 and 8.6 cover participants, allocation of risks, continuity and information security. The operator’s board and management own specific governance responsibilities (PDF p. 11). Identify the scheme and actor, then reconcile dependencies, owners and continuity exercises against a risk register. A merchant’s use of a scheme alone does not establish operator responsibilities. [Local PDF](library/PDFs/B05_cbn-nigerian-payments-system-risk-and-information-security-management-framewor_4d5aba.pdf) · [B05 source](https://www.cbn.gov.ng/Out/2020/PSMD/Nigerian%20Payments%20System%20Risk%20and%20Information%20Security%20Management%20Framework.pdf)

### 2020 payment licence categorisation

Paragraphs 1–2 and Appendix 1 divide activities into switching and processing, mobile money, payment solution services and sandbox participation. Within the listed licence categories, only MMOs may hold customer funds. Compare actual fund flows, settlement accounts and licence permissions. A brand that offers a wallet may use a different licensed entity to hold balances. [Local PDF](library/PDFs/B06_cbn-new-licence-categorisations-for-the-nigerian-payments-system_e0bba4.pdf) · [B06 source](https://www.cbn.gov.ng/out/2020/ccd/categorization%20of%20psps.pdf)

### 2020 electronic payment channels guidelines

Sections 1 and 2 address ATM and PoS operations. Sections 1.5 and 2.3–2.4 provide starting points for security and participant responsibilities. Identify channel, terminal owner, acquirer and service provider before selecting tests. Use the device inventory and merchant or service-provider agreements to establish the population. Read later routing and location circulars alongside these guidelines. [Local PDF](library/PDFs/B07_cbn-guidelines-on-operations-of-electronic-payment-channels_467a44.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2020/CCD/Reviewed%20and%20Approved%20Guidelines%20on%20Operations%20of%20Electronic%20Payment%20Channels%20in%20Nigeria%202020.pdf)

### September 2024 payment terminal aggregator circular

Directions 1–7 assign separate duties to acquirers, aggregators, processors and PTSPs. Acquirers route terminal transactions through a licensed aggregator. PTSPs and aggregators submit different monthly returns within seven days after month-end. Check a routing sample, the appropriate return and its receipt. The separate 30-day written confirmation was an implementation event. [Local PDF](library/PDFs/B07_2024-aggregator-connectivity-circular_45d097.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2024/CCD/Payment%20Terminal%20Service%20Aggregators.pdf)

### December 2025 dual-connectivity circular

Items i–v require acquirers, processors and PTSPs to maintain active connectivity to NIBSS and UPSL and configure automatic failover. NIBSS and UPSL have additional notification duties, including real-time bank notification and notice to CBN within 24 hours of disruption. The implementation window was one month. Match evidence to role using failover tests, route configuration and notification timestamps. [Local PDF](library/PDFs/B07_2025-mandatory-dual-connectivity-circular_647d61.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2025/CCD/CIRCULAR%20ON%20MANDATORY%20DUAL%20CONNECTIVITY%20final.pdf)

### August 2025 payment messaging and terminal geo-tagging circular

Page 1 sets the ISO 20022 message format, mandatory data fields and 31 October 2025 migration deadline. Page 2 covers registered coordinates, certification, transaction-time location data and the original 10 m geofence. Use masked message samples for the first set and terminal registration evidence for the second. The May 2026 revision specifically addresses the geofence. [Local PDF](library/PDFs/B07_25-aug-2025-messaging-and-geo-tagging-circular_33cccb.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2025/CCD/CIRCULAR%20ON%20MIGRATION%20TO%20ISO20022%20STANDARD%20FOR%20PAYMENT%20MESSAGING.pdf)

### May 2026 PoS geofence revision

Items i–ii change the radius from 10 m to **70 m** and extend enforcement to **1 August 2026**. The next paragraph sets **31 July 2026** for evidence to CBN. Store the radius, evidence deadline and enforcement date separately. Test a dated terminal configuration and the submission receipt. This circular supplies no new deadline for the ISO 20022 messaging requirement. [Local PDF](library/PDFs/B07_29-may-2026-geo-fencing-revision_ae47fd.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2026/CCD/Revised%20Implementation%20Timeline%20and%20Enforcement%20on%20POS%20GEO-Fencing.pdf)

### October 2025 agent banking guidelines

The introduction supersedes earlier CBN guidelines on agent banking and agent banking relationships. Sections 4.2–4.4 distinguish an agent’s single principal and super-agent network from a super agent’s ability to contract with multiple principals. Identify the contractual role, appointment period, agent roster and terminal location. The cover, PDF p. 1, makes the circular effective on release and sets **1 April 2026** for agent location and exclusivity. [Local PDF](library/PDFs/B07_2025-agent-banking-guidelines-if-acting-as-principal-or-agent_8507bc.pdf) · [B07 source](https://www.cbn.gov.ng/Out/2025/CCD/CIRCULAR%20AND%20GUIDELINES%20FOR%20THE%20OPERATIONS%20OF%20AGENT%20BANKING%20IN%20NIGERIA%20OCTOBER%206%202025.pdf)

### July 2021 mobile money framework and guidelines

For MMOs, the guidelines’ §9 links the settlement-account balance to outstanding e-money and requires daily pool-account reconciliation (PDF p. 24). Sections 11–14 cover settlement, transaction security, infrastructure and risk. Compare each day’s wallet liability to bank and ledger records, including unresolved differences. Identify the MMO separately from its agent, bank or processor. [Local PDF](library/PDFs/B08_cbn-framework-and-guidelines-on-mobile-money-services_434e2e.pdf) · [B08 source](https://www.cbn.gov.ng/Out/2021/CCD/Framework%20and%20Guidelines%20on%20Mobile%20Money%20Services%20in%20Nigeria%20-%20July%202021.pdf)

### 2021 open banking regulatory framework

Section 5 relates participant status and risk-management maturity to categories of data and service access (PDF pp. 7–8). Determine the participant’s licence or sandbox status, access tier and requested data class. Compare its approved role with its actual API permissions. Use the 2023 guidelines for operating procedures. [Local PDF](library/PDFs/B09_2021-open-banking-regulatory-framework_53334f.pdf) · [B09 source](https://www.cbn.gov.ng/Out/2021/PSMD/Circular%20on%20the%20Regulatory%20Framework%20on%20Open%20Banking%20in%20Nigeria.pdf)

### 2023 open banking operational guidelines

The authorisation-stage provisions require a way to revoke permissions and record the change, timestamp and scope (PDF p. 36). Operations Security begins on PDF p. 53. Identify the API provider and consumer. Trace a test customer’s revocation from the request through the consent record and token scope to an attempted subsequent access. [Local PDF](library/PDFs/B09_cbn-operational-guidelines-for-open-banking-in-nigeria_c92952.pdf) · [B09 source](https://www.cbn.gov.ng/Out/2023/CCD/Operational%20Guidelines%20for%20Open%20Banking%20in%20Nigeria.pdf)

### IT standards blueprint v1.1 for PSPs and national MFBs

Section 2.5.1, PDF pp. 28–29, actually names **ISO/IEC 27001:2013, ISO/IEC 27002:2013 and PCI DSS 4.0**, and specifies maturity level 2 for this capability. Record the edition incorporated by CBN separately from the edition on a current certificate or assessment. Obtain its scope and the basis for accepting any successor edition. The blueprint applies to PSPs and national MFBs. [Local PDF](library/PDFs/B10_cbn-it-standards-blueprint-for-psps-and-national-mfbs_c08f59.pdf) · [B10 source](https://www.cbn.gov.ng/ITStandards/IT_Standards_Blueprint%20for%20Payment%20Solution%20Providers%20%28PSPs%29%20and%20the%20National%20Microfinance%20Banks%20%28NMFBs%29%20%20version%201.1.pdf)

### June 2026 market structure, ownership and payment-data circular

Paragraphs 1–3 have different populations and clocks. Covered institutions with digital-payment footprints must maintain significant shareholders’ beneficial-ownership records. Domestic payment transaction data must be stored and managed in Nigeria from **1 January 2027**. For covered issuers/acquirers, a share over 25% on one side limits the other to 15% in a rolling twelve-month period. The market-structure compliance date is **31 December 2026**. Test ownership, data location and group market share separately. [Local PDF](library/PDFs/B05-B06-B08_15-june-2026-payments-market-structure-data-localisation-ownership-and-oversig_04ed86.pdf) · [B05,B06,B08 source](https://www.cbn.gov.ng/Out/2026/CCD/CIRCULAR%20ON%20INTRODUCTION%20OF%20MARKET%20STRUCTURE%20REQUIREMENTS%2C%20DATA%20LOCALISATION%2C%20ULTIMATE%20BENEFICIAL%20OWNERSHIP%20DISCLOSURE%2C%20AND%20SYSTEMIC%20OVERSIGHT%20MEASURES%20IN%20THE%20NIGERIA%20PAYMENTS%20SYSTEM.pdf)

### November 2026 payment-data localisation FAQ

The archived FAQ was retrieved again from the CBN domain on 27 November. Its update history and its use for control mappings are unverified. Hold interpretations pending legal review. Paragraph 2 of the signed 15 June circular independently supplies the localisation duty and date. [Local PDF](library/PDFs/B05-B06-B08_nov-2026-data-localisation-faq_4a59cc.pdf) · [B05,B06,B08 source](https://www.cbn.gov.ng/Out/2026/CCD/FAQ%20Data%20Localisation%20Updated%2004-11-2026.pdf)

### CBN payment service provider register and guidelines page

The regulator’s directory helps resolve an operator’s legal name and licence category, and locate category-specific guidelines. Retain the lookup date and match the name against the grant. This saved directory can support a historical lookup but cannot establish a later licence variation. [Local page](library/Web-pages/index_cbn-psp-register-and-guidelines_7c4f45.html) · [Directory source](https://www.cbn.gov.ng/PaymentsSystem/PSPs.html)

## Data protection and cybercrime

### Nigeria Data Protection Act 2023

Sections 2–3 determine territorial scope and exemptions. Sections 39–40 cover security and breaches. A controller must notify NDPC within 72 hours of awareness where the breach is likely to create a risk to individuals’ rights and freedoms (§40(2), PDF p. 26). Processor escalation and notice to individuals have their own triggers. Request a chronology of awareness, risk assessment, controller notification and receipts. One breach can also engage sector-specific reporting. [Local PDF](library/PDFs/P01_federal-legislature-ndpc-nigeria-data-protection-act_cc782f.pdf) · [P01 source](https://ndpc.gov.ng/wp-content/uploads/2024/03/Nigeria_Data_Protection_Act_2023.pdf)

### NDPC General Application and Implementation Directive 2025

Articles 7–10 and Schedules 2 and 7 connect audit, filing, registration and tiering. Article 9(3), PDF p. 16, lets an ordinary-high-level controller or processor that renews annually satisfy that route without filing an annual compliance audit return. Record the entity’s tier, renewal evidence, audit activity and assessment year separately. A missing annual return alone cannot establish a breach under this exception. [Local PDF](library/PDFs/P02_ndpc-general-application-and-implementation-directive_0c5a4e.pdf) · [P02 source](https://ndpc.gov.ng/wp-content/uploads/2025/03/NDP-ACT-GAID-2025-MARCH-20TH.pdf)

### NDPC major-importance registration guidance

Paragraphs 1–3 distinguish the designation of a controller or processor from assignment to an ultra-high, extra-high or ordinary-high tier. Filing systems, data volumes, sector and other factors can matter. Preserve the triggering facts, period, selected tier and date of registration. This standalone copy carries the same reference used for the guidance in GAID Schedule 7. Treat that reproduction as one underlying designation instrument. [Local PDF](library/PDFs/P03_ndpc-registration-guidance-on-controllers-and-processors-of-major-importance-2_136c08.pdf) · [P03 source](https://ndpc.gov.ng/wp-content/uploads/2025/07/Updated-Guidance-Notice-on-Registtration-2024.pdf)

### Cybercrimes Act 2015

Sections 3, 21 and 38 respectively address infrastructure designation, reporting of attacks and service-provider record duties. Determine whether the entity meets the relevant actor definition and which event or information is covered. Read amended subsections with the 2024 Act before setting retention or reporting tests. The archive copy is hosted by the Policy and Legal Advocacy Centre. [Local PDF](library/PDFs/L01_cybercrimes-act-2015-plac-public-copy_db0cd3.pdf) · [L01 source](https://placng.org/i/wp-content/uploads/2019/12/CyberCrime_ProhibitionPreventionetc_Act_2015.pdf)

### Cybercrimes Amendment Act 2024

Amending §3 adds sectoral CERT/SOC routing in principal §21(1) and changes the time expression in §21(3) to 72 hours from detection. Amending §9 substitutes principal §38(1), addressing prescribed traffic and subscriber information and data protection. Map each amendment to its exact subsection. Preserve immediate reporting language where applicable and distinguish the NDPC breach clock. The local PLAC scan includes presidential assent dated 28 February 2024 on PDF p. 7. [Local PDF](library/PDFs/L02_cybercrimes-amendment-act-2024-plac-public-copy_d22af0.pdf) · [L02 source](https://placng.org/i/wp-content/uploads/2024/05/Cybercrimes-Prohibition-Prevention-etc-Amendment-Act-2024.pdf)

### Senate bills progression chart

PDF p. 95 lists SB.876 on a proposed Cybercrimes Act amendment. This file is a multi-bill progress table. A listed reading supports tracking legislative activity only. Keep the bill number as a research lead. Use an assented or gazetted instrument to establish any resulting legal change. [Local PDF](library/PDFs/L01-L02-L03_parliamentary-bill-record_548637.pdf) · [L01,L02,L03 source](https://nass.gov.ng/documents/billdownload/11207.pdf)

## Capital markets and virtual assets

### Investment and Securities Act 2025

Section 61 addresses registration of capital market operators. Section 355 and the Second Schedule inform asset classification, including specified digital assets. Decide separately what the product is and what regulated function the operator performs. Check the operator’s SEC registration and keep the basis for asset classification. The Act supplies the regulatory perimeter for more detailed rules. [Local PDF](library/PDFs/S01_federal-legislature-sec-investment-and-securities-act_7d22a4.pdf) · [S01 source](https://sec.gov.ng/documents/1326/INVESTMENT-AND-SECURITIES-ACT-NIGERIA-2025_1.pdf)

### 2021 SEC major amendments on sub-brokers

Rule 67 addresses digital sub-broker registration. The amendment to Rule 70 adds records such as proof of trade execution, transfer confirmations, dedicated-channel communications and parties to platform transactions (PDF p. 8). Rule 76(a), (g)–(j), on PDF p. 9 adds regular algorithm testing, capacity testing, independent infrastructure/security review and protections for electronic communications. Sample one client instruction through communication, execution and settlement, and link the records to the sponsoring broker. [Local PDF](library/PDFs/S02_sec-major-amendments-digital-sub-brokers_8526a3.pdf) · [S02 source](https://sec.gov.ng/documents/13/Major-Amendments-to-the-SEC-NIGERIA-rules-26-April-2021.pdf)

### 2021 SEC rule on robo-advisory services

The application clause covers persons offering or seeking to offer digital advisory services in Nigeria. Sections 6 and 8 address governance and monitoring of client-facing algorithms. Compare an approved model version with pre-release testing, supervisory review and monitoring of actual recommendations. Establish first whether the tool gives investment advice and how humans intervene. [Local PDF](library/PDFs/S03_sec-rule-on-robo-advisory-services_d87b59.pdf) · [S03 source](https://home.sec.gov.ng/documents/1292/Rules-on-Robo-Advisory-Services_Executed-30-August-2021.pdf)

### 2022 SEC digital-asset rules

Part A covers issuance as securities. Parts B–E address distinct roles including offering platforms, custodians, VASPs and exchanges. Part C, PDF pp. 28–29, supplies grounds for examining a custodian’s handling of cyber risk and systems failures. Request role-specific approvals, access evidence and incident records. The final amendment chain for these rules is unresolved in this collection. [Local PDF](library/PDFs/S04_sec-rules-on-issuance-offering-platforms-and-custody-of-digital-assets_639d6c.pdf) · [S04 source](https://sec.gov.ng/documents/8/Rules-on-Issuance-Offering-and-Custody-of-Digital-Assets.pdf)

### 2024 accelerated regulatory incubation framework

For participants admitted to ARIP, Part IX, para. 21 (PDF p. 9), calls for weekly and monthly trading statistics where applicable, and quarterly financial and compliance reports. Use the admission letter, business model, reporting periods and submission receipts. Programme admission, operating restrictions and full SEC registration are distinct facts. [Local PDF](library/PDFs/S04-S05_sec-2024-accelerated-incubation-framework_47c839.pdf) · [S04,S05 source](https://sec.gov.ng/documents/1294/ARIP-Framework-for-the-Onboarding-of-VASPs_4624.pdf)

### January 2026 SEC minimum capital circular

For digital sub-brokers and robo-advisers, the tables show revised capital of ₦100 million for each, up from ₦10 million. The transition paragraph sets 30 June 2027 (PDF pp. 1, 3–4). Match the operator’s exact registration category before selecting a threshold. Use a dated capital computation and the March guidelines to determine which components count. [Local PDF](library/PDFs/S02-S03_16-jan-2026-revised-minimum-capital-circular_ae62c7.pdf) · [S02,S03 source](https://sec.gov.ng/documents/1427/CIRCULAR_Number_26-1._Minimum_Capital_Requirements.pdf)

### March 2026 SEC capital implementation guidelines

Sections 7–9 distinguish ongoing capital maintenance, breach reporting, verification, and the transitional plan. Existing CMOs were directed to submit a board-approved plan by **30 April 2026**. The final recapitalisation deadline is **30 June 2027** (PDF p. 5). Ask for the plan receipt and capital evidence separately. An accepted plan by itself supplies no proof of final capital adequacy. [Local PDF](library/PDFs/S02-S03_18-mar-2026-implementing-guidelines_ed142a.pdf) · [S02,S03 source](https://www.sec.gov.ng/documents/1445/Guidelines_on_New_Capital_Base_CMOS_2026.pdf)

### November 2026 CBN regulations on non-security virtual assets

Section 4 and Schedule 8 distinguish CBN and SEC responsibilities according to the function performed. A business can perform more than one. Separate issuance, payment settlement, custody and trading before selecting requirements. For a service spanning categories, review approvals, asset and money flows, and the applicable part of the matrix (PDF pp. 28 and 159 onward). [Local PDF](library/PDFs/S04-S05_cbn-regulations-for-non-security-virtual-assets-5-nov-2026_b005cf.pdf) · [S04,S05 source](https://www.cbn.gov.ng/Out/2026/CCD/REGULATIONS%20FOR%20THE%20OPERATIONS%20OF%20NON-SECURITY%20VIRTUAL%20ASSETS%20IN%20NIGERIA.pdf)

### State House announcement on virtual-asset coordination

The 18 July 2026 announcement describes the executive order and coordinating council. It helps explain why more than one regulator may be involved. Link it as context for the CBN and SEC instruments. Decide a firm’s permission using the relevant operative text and its authorisation. [Local page](library/Web-pages/S04-S05_state-house-coordination-announcement_1d2651.html) · [S04,S05 source](https://statehouse.gov.ng/president-tinubu-signs-executive-order-on-virtual-assets-establishes-council-to-harmonise-regulation-of-digital-economy/)

### SEC cybersecurity risk assessment submission notice

The operative paragraph of the 2 November 2026 notice directs all CMOs to complete the e-Portal Cybersecurity Module by **5 November 2026**, using their current risk profile. Test the entity’s status on the relevant date, the submitted form and timestamped acknowledgement. Record one dated exercise. The notice supplies no annual recurrence. [Local page](library/Web-pages/S06_sec-submission-of-cybersecurity-risk-assessment-reports_44de2d.html) · [S06 source](https://sec.gov.ng/for-investors/keep-track-of-circulars/submission-of-cybersecurity-risk-assessment-reports/)

### SEC fintech rule index

This page points users to rule families for fintech activities. Use it to discover the rule for the licensed activity and verify its title. A broad index entry cannot establish that a rule applies to a specific firm or that a linked draft was adopted. [Local page](library/Web-pages/S02-S03_sec-fintech-rule-index_b740d7.html) · [S02,S03 source](https://www.sec.gov.ng/our-mandate/regulation/rules-and-regulations/sec-rules-for-fintechs/)

### SEC rules and regulations catalogue

The catalogue distinguishes dated rule releases and batches of sundry amendments. Use the release date and affected rule number to locate a final instrument. A newly listed amendment concerning a different rule is insufficient to replace an entire earlier rulebook. [Local page](library/Web-pages/index_sec-final-rules-catalogue_586626.html) · [Directory source](https://sec.gov.ng/our-mandate/regulation/rules-and-regulations/)

## Digital consumer lending

### FCCPC digital and non-traditional consumer lending regulations 2025

Regulations 3–4 and the definitions establish the lending perimeter. Regulation 21 addresses data protection and privacy, and regulation 22 handles complaints. Follow the customer’s loan, permissions and use of data through lender and service-provider roles. The local cover has placeholder gazette identifiers and regulation 32 refers to publication. An authenticated gazette is still needed to settle a disputed commencement date. [Local PDF](library/PDFs/F01_fccpc-digital-electronic-online-or-non-traditional-consumer-lending-regulation_ba17a7.pdf) · [F01 source](https://fccpc.gov.ng/wp-content/uploads/2025/11/Digital-Electronic-Online-or-Non-Traditional-Consumer-Lending-Regulations-2025.pdf)

### FCCPC digital consumer lending guidelines 2025

Paragraphs 19–22 address disclosure and approval of individual lending applications. Build the evidence set per lending app, operator and partnership. Reconcile the app list and its ownership or usage rights with the organisation’s approval documents and privacy materials. Entity-level approval alone leaves the status of a newly added app unresolved. [Local PDF](library/PDFs/F02_fccpc-deon-consumer-lending-guidelines_6613b7.pdf) · [F02 source](https://admin.fccpc.gov.ng/app/webroot/uploads/consumers/files/2026/04/deon-consumer-lending-guidelines-2025_69d60b52910ce.pdf)

### FCCPC announcement issuing the lending regulations

The September 2025 announcement explains the consumer harms that prompted the regulation and identifies its intended reach. Use it as issuance history and as a lead for privacy and debt-collection checks. Derive the actual test and its commencement from the instrument and enforcement history. [Local page](library/Web-pages/F03_issuance-notice_20aa29.html) · [F03 source](https://fccpc.gov.ng/digital-lending-fccpc-tackles-abuses-issues-landmark-regulations/)

### FCCPC suspension notice in WASPAN v FCCPC

On 22 May 2026 FCCPC reported an interim restraint made on 15 April 2026 and suspended implementation and enforcement. Link the suit number and both dates to assessments covering that period. Preserve the underlying regulation and record the enforcement event separately. [Local page](library/Web-pages/F03_earlier-suspension_b222c4.html) · [F03 source](https://fccpc.gov.ng/wireless-application-service-providers-association-of-nig-ltd-gte-waspan-v-fccpc/)

### FCCPC resumption notice in WASPAN v FCCPC

On 20 July 2026 FCCPC reported that the court dismissed the challenge, discharged the interim order and that implementation had resumed. Link this event to the May notice and the 2025 regulation. Check any later court order before deciding a disputed case. [Local page](library/Web-pages/F03_fccpc-resumption-of-deon-implementation_33ad40.html) · [F03 source](https://fccpc.gov.ng/fccpc-resumes-digital-lending-regulation/)

### FCCPC digital lender registration page

The page brings together registration information, regulations and lists of undertakings or apps. Use a dated listing to corroborate an identity and listed status. Reconcile entity names, app names and approval scope before using it as evidence about a particular lending service. [Local page](library/Web-pages/F01_issuer-listing_b2b43a.html) · [F01 source](https://fccpc.gov.ng/registration-of-digital-money-lenders/)

### FCCPC regulations index

The index identifies FCCPC instruments and links. Use it to find a publication or compare titles during an update review. Resolve the actual wording, scope and commencement from the instrument and relevant notices. [Local page](library/Web-pages/index_fccpc-regulations-index_93bd78.html) · [Directory source](https://fccpc.gov.ng/resources-library/regulations/)

## Standards and assurance

### NIST Cybersecurity Framework 2.0

The Core groups cybersecurity outcomes into Govern, Identify, Protect, Detect, Respond and Recover. Sections 2–4 explain the Core, organisational profiles and tiers. Use a current and target profile to organise evidence and prioritise gaps. A missed outcome supports a gap against the adopted profile. To call it a legal breach, identify the separate obligation that incorporates it. [Local PDF](library/PDFs/T04_nist-cybersecurity-framework_8a2c52.pdf) · [T04 source](https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf)

### NIST publication record for CSF 2.0

The publication record identifies the final CSWP 29 edition, publisher and release information. Use it for provenance and edition checks. The local CSF PDF provides the outcomes for a control mapping. [Local page](library/Web-pages/T04_nist-cybersecurity-framework_0a9ba7.html) · [T04 source](https://csrc.nist.gov/pubs/cswp/29/the-nist-cybersecurity-framework-csf-20/final)

### NIST CSF informative references catalogue

These references map CSF outcomes to other publications. A mapping can help find evidence relevant to two frameworks. Review the source and destination clauses and mapping versions before asserting equivalent requirements. A catalogue update can change a mapping while the CSF Core retains its edition. [Local page](library/Web-pages/T04_informative-reference-catalogue_e19642.html) · [T04 source](https://www.nist.gov/cyberframework/informative-references)

### PCI SSC document library

The saved page lists PCI DSS v4.0.1 and a separate summary of changes. Use it as an edition and acquisition record. For a card-data assessment, identify the cardholder-data environment and basis for compliance, then use the actual standard for a numbered requirement. The full text is missing locally. [Local page](library/Web-pages/T01_pci-ssc-payment-card-industry-data-security-standard_0653d7.html) · [T01 source](https://www.pcisecuritystandards.org/document_library/?class=pcidss&doc=pci_dss)

### PCI SSC publication announcement for v4.0.1

The issuer describes a limited revision that clarified existing requirements, the December 2024 retirement of v4.0, and the existing March 2025 implementation date for future-dated requirements. Use the notice for transition history. Keep the commercial standard’s edition and the version named in the CBN blueprint as separate facts. [Local page](library/Web-pages/T01_pci-ssc-payment-card-industry-data-security-standard_d618fd.html) · [T01 source](https://blog.pcisecuritystandards.org/just-published-pci-dss-v4-0-1)

### PCI SSC request for comments on v4.0.1

The 3 June 2026 announcement invited stakeholders to comment through 20 July. This establishes a consultation period. It provides no adopted replacement text or new merchant deadline. Retain the event for version monitoring. [Local page](library/Web-pages/T01_2026-request-for-comments_cd0f72.html) · [T01 source](https://blog.pcisecuritystandards.org/request-for-comments-pci-data-security-standard-pci-dss-v4.0.1)

### ISO/IEC 27001:2022 catalogue

The record identifies the information security management systems requirements standard. Use the edition, organisational scope, certificate and contract to determine why it matters to the firm. Clause-level assessment requires the authorised standard text. The publisher page can verify bibliographic facts. [Local page](library/Web-pages/T02_iso-27001-2022-catalogue_15aa4c.html) · [T02 source](https://committee.iso.org/standard/82875.html)

### ISO/IEC 27001:2022 Amendment 1 catalogue

The catalogue identifies the 2024 climate-action amendment to the ISMS standard. Link it to the 2022 base. Record whether the organisation’s supplied copy incorporates the amendment. The local catalogue alone cannot establish how the organisation addressed the amended clauses. [Local page](library/Web-pages/T02_iso-27001-amendment-1-catalogue_b1c171.html) · [T02 source](https://committee.iso.org/standard/88435.html)

### ISO 22301:2019 catalogue

This is the business continuity management systems standard. Match the contracted or certified scope to the legal entity, sites and services. Business impact analyses and recovery exercises are useful evidence candidates. Verify individual normative requirements against the authorised text. [Local page](library/Web-pages/T03_iso-22301-2019-catalogue_bef6ec.html) · [T03 source](https://committee.iso.org/standard/75106.html)

### ISO 22301:2019 Amendment 1 catalogue

This record identifies the 2024 climate-action amendment to the continuity standard. Link it specifically to ISO 22301. The similarly titled amendment to ISO/IEC 27001 belongs to a different management system. Keep separate edition records even when one organisation operates both. [Local page](library/Web-pages/T03_amendment-1-2024_4b8da2.html) · [T03 source](https://committee.iso.org/standard/88412.html)

### CIS Controls v8.1 release page

The release describes revisions to safeguards and glossary terminology and alignment with CSF 2.0. It supports version selection for an organisation that adopts CIS. Record the selected implementation group and edition before evaluating safeguards. The downloaded release page supplies no complete safeguard catalogue. [Local page](library/Web-pages/T05_center-for-internet-security-critical-security-controls_35a208.html) · [T05 source](https://www.cisecurity.org/insights/white-papers/cis-critical-security-controls-v8-1)

### CIS Controls programme overview

The overview describes the prioritised control set and points to v8.1 and supporting resources. Use it to explain why an organisation selected CIS and to locate resources. A reference to CIS in a policy by itself supplies no evidence of implementation. [Local page](library/Web-pages/T05_cis-identifies-v8-1-as-its-latest-version_c15a56.html) · [T05 source](https://www.cisecurity.org/controls)

### AICPA Trust Services Criteria download page

The listing identifies the 2017 criteria with 2022 revisions to points of focus, and the five trust services categories. Record the categories, described system and period covered by the engagement. This copy contains the publication description. The criteria document and an independent assurance report are separate evidence items. [Local page](library/Web-pages/T06_aicpa-trust-services-criteria_791f96.html) · [T06 source](https://www.aicpa-cima.com/resources/download/2017-trust-services-criteria-with-revised-points-of-focus-2022?Jid=CppDev20110217)

### AICPA system and organisation controls resource directory

The page distinguishes SOC offerings and associated materials. Use the engagement type and intended use to ask for the appropriate report. The directory itself gives no assurance about a fintech or service provider. [Local page](library/Web-pages/T06_drafts-and-current-resources_81b283.html) · [T06 source](https://www.aicpa-cima.com/resources/landing/system-and-organization-controls-soc-suite-of-services/)

### AICPA proposed Trust Services Criteria update

The October 2026 announcement requests feedback by 15 January 2027. Its proposals identify a potential future change to the assurance criteria. Keep the consultation date and edition under review. Apply changed criteria only when a final publication and transition terms support them. [Local page](library/Web-pages/T06_proposed-2027-update_c3f64f.html) · [T06 source](https://www.aicpa-cima.com/news/article/aicpa-proposes-update-of-soc-2-r-trust-services-criteria-to-enhance-the-relevance-usability-and-value-of-cpas-reports)

## Sources still needed for specific decisions

- **Critical national information infrastructure.** The 2024 designation order is listed in the research register, but a complete local copy was unavailable. An automated designation decision needs the gazetted order, its schedule and facts linking the particular asset or operator to it. [National Library gazette record](https://nigeriareposit.nln.gov.ng/items/dc4b6ee8-5165-4108-b985-bf6fdff58274)
- **SEC digital-asset amendments.** The December 2024 exposure PDF was unavailable from the registered download address. The downloaded 2022 rules and 2024 incubation framework answer different questions. Establish which subsequent amendments were final and their effective dates before relying on a consolidated SEC rule. [SEC rules catalogue](https://sec.gov.ng/our-mandate/regulation/rules-and-regulations/)
- **Standards texts.** PCI DSS 4.0.1, ISO/IEC 27001, ISO 22301 and their amendments, the full CIS Controls v8.1 publication and the full AICPA Trust Services Criteria were represented locally by publisher pages. NIST CSF 2.0 was available in full. Use authorised texts for exact requirements and confirm the intended commercial reuse rights before indexing them.
- **Case-specific evidence.** The FCCPC copy has incomplete gazette fields. The lender notices document the regulator’s account of the court proceedings. A disputed historic finding may require the gazette and court order. Institution-specific licences, supervisory variations, CSAT questionnaires and portal receipts must come from the covered entity.
