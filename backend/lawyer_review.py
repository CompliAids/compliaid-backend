"""Substantive review proposals, never adopted legal interpretations or source corrections."""
import re
from . import models, service, catalogue_contracts as cc, review_pack

CARDS={}
def card(code,applicability,reading,checks,questions,refs):
    CARDS[code]=dict(proposed_applicability=applicability,proposed_reading=reading,backend_checks=checks,
        specific_questions=questions,refs=refs)
def ref(code,loc,anchor,words=60,label=None): return (code,loc,anchor,words,label)

card('C01','Potential NDPA controllers/processors and SEC-regulated businesses, subject to the actual activity, territory and permission instrument. The CBN payments-category branch is held.',
 'A service/permission map is an evidence method. NDPA territorial scope and SEC rule-making powers do not themselves prove that a company holds a financial licence.',
 'Matches entity, service, territory, authority, dated permission record and a named scope review. It does not decide whether a missing licence means unlawful operation.',
 ['Which operative instrument authorises each actual service and licence class?','Does SEC section 355 supply only rule-making context, requiring another registration provision? Confirm NDPA section 2 territorial scope and section 3 exceptions; reconcile the 2020 categories with later CBN changes.'],
 [ref('S01',157,'The Commission shall make rules',35,'ISA section 355 (context, not a company licence)'),ref('P01',7,'This Act shall apply',70,'NDPA section 2, excerpt'),('visual','B06',1,0,'CBN categories letter, paragraph 1')])
card('C02','Controllers/processors within the applicable NDPA processing scope; major-importance designation is not assumed to be the only trigger for basic processing duties.',
 'Retention must follow the purpose and controlling legal basis. The exact register format, due-cohort reconciliation and copy checks are engineering methods proposed to evidence the duty.',
 'Three separate requirements: processing_records, retention_schedule and retention_disposal. Uses an approved processing register, complete selected populations, reviewed schedules, holds and corroborated disposal/preservation.',
 ['Which record classes, triggers, durations, exceptions and retained copies are legally justified?','Is this register sufficient accountability evidence? Confirm that the open-banking route is separate and not automatically satisfied by the NDPA slice.'],
 [ref('P01',16,'retained for not longer',42,'NDPA section 24(1)(d)'),ref('P02',61,'A data controller or a data processor must have a clear',75,'GAID retention-policy guidance')])
card('C03','A controller proposing processing likely to create high risk, assessed by nature, scope, context and purpose. A processor role alone is not treated as an automatic identical DPIA duty.',
 'Screening, DPIA content and residual-risk/consultation decisions are distinct. A technology label alone does not establish the trigger or authorise commencement.',
 'Separate dpia_screening, dpia_assessment and dpia_risk cases reuse approved register data. Checks named trigger decisions, pre-processing assessment, mitigations and residual-risk escalation.',
 ['Which specific high-risk triggers apply to this activity, and who is accountable?','Does the DPIA cover section 28(4) and GAID Schedule 4? When is consultation required, and what evidence permits proceeding?'],
 [ref('P01',19,'Where the processing of personal data may likely',125,'NDPA section 28(1)-(3), excerpt')])
card('C04','An engaging controller or processor using another processor/subprocessor for the actual processing activity. Bank outsourcing duties need a separate licence/relationship analysis.',
 'An executed written agreement and actual review performance are different propositions. A contract, certificate or supplier logo does not prove ongoing compliance.',
 'processor_contract checks scoped engagements, agreement and selected terms; processor_review reconciles supplier chains, review checks, issues and verified follow-up. Uses approved register data.',
 ['What mandatory clauses and flow-down duties must the written agreement cover?','Does the party act as processor, subprocessor or independent controller? Does a separate CBN outsourcing route apply, and what review frequency/sufficiency is justified?'],
 [ref('P01',19,'Where a data controller engages',65,'NDPA section 29(1), excerpt'),ref('P01',20,'The measures under subsection',26,'NDPA section 29(2), written agreement')])
card('C05','Controllers/processors transferring or permitting personal-data transfer from Nigeria to another country, for the actual direct and onward recipient/purpose.',
 'The record must identify the actual legal transfer route and its coverage. Encryption, an overseas provider name or a country label alone is not a transfer basis.',
 'transfer_map reconciles direct/onward flows. transfer_basis matches recipient, destination, purpose, reviewed mechanism, validity and pre-transfer review; missing onward support stays open.',
 ['Which section 41/42 protection basis or section 43 condition covers each flow?','Do remote access, processors and onward recipients change the analysis? Confirm instrument scope, adequacy/exception conditions and applicable GAID Schedule 5 requirements.'],
 [ref('P01',27,'A data controller or data processor shall not transfer',115,'NDPA section 41; read sections 42-43 in full')])
card('C06','Entities actually designated as controllers/processors of major importance, with a reviewed tier and exemption/transition analysis. Not every startup is presumed registrable.',
 'Registration, annual OHL renewal and significant-change notification depend on the applicable route. Registration fees and CAR filing fees must remain distinct.',
 'Matches legal entity, tier and acknowledged registration. UHL/EHL are not automatically renewed annually; OHL needs annual coverage. Significant-change evidence is checked against a 60-day interval.',
 ['Which designation, tier, exemption and date apply under section 44, GAID and the Guidance Notice?','Confirm the one-off/annual treatment, the significant-change trigger and 60-day start; is the backend annual-coverage limit legally appropriate?'],
 [ref('P01',29,'Data controllers and data processors of major importance shall register',48,'NDPA section 44(1)'),ref('P02',16,'A data controller or a data processor in the category of UHL',110,'GAID Article 9(2)-(4), excerpt')])
card('C07','Controllers/processors for compliance-audit duties, with the major-importance tier and applicable CAR/renewal route reviewed separately.',
 'Audit completion, CAR filing and OHL renewal are not interchangeable. A renewed OHL route must not automatically be treated as missing annual CAR.',
 'Uses human-reviewed audit/filing periods and deadlines, workpapers, completed audit and the appropriate acknowledgement. Computes nominal 15-month first-period hints; it does not replace current directions.',
 ['Confirm Article 10 audit duties, establishment/business-start dates and controlling filing directions.','Confirm Article 9 OHL treatment, UHL/EHL DPCO filing, annual/first routes and fees. Are the 15-month hints and chosen deadline triggers correct for this entity?'],
 [ref('P02',17,'A data controller or a data processor shall carry out periodic',50,'GAID Article 10(1)-(3), excerpt'),ref('P02',18,'In the case of a data controller or data processor of major importance established',54,'GAID Article 10(8), first CAR timing')])
card('C08','The B02 named bank/PSB supervised-institution scope: commercial, merchant, non-interest and payment service banks. Do not automatically extend it to every payment company.',
 'Periodic access review and role-change revocation are distinct evidence questions. The cited access-review sentence does not prescribe a quarterly interval.',
 'Reconciles a dated complete account-permission roster with attributable decisions, reasons and effective removal/state evidence. A policy or closed ticket alone is insufficient.',
 ['Which licence binds the entity to B02, and what governs a non-bank PSP instead?','What review cadence and meaning of immediate revocation apply? Is the population and effective-removal evidence sufficient, including least privilege?'],
 [ref('B02','III.1.1.b','a review of user access',45,'B02 III.1.1(b)'),ref('B02',34,'c. access modification or revocation',17,'B02 III.1.1(c)')])
card('C09','The confirmed B02 bank/PSB scope and the actual employee, customer and third-party access paths, criticality and sensitivity.',
 'Authentication coverage and operating enforcement require evidence. A count of enrolled MFA users does not establish required-path enforcement.',
 'Checks selected path population, criticality/sensitivity, MFA, RBAC/layered configuration and observed authentication outcomes. No live sign-in or penetration test is run.',
 ['How do paragraphs (d) and (e) apply to each path and critical system?','What exceptions, compensating controls and evidence establish enforcement? Confirm that any voluntary CIS mapping is not represented as a licensed mandatory clause.'],
 [ref('B02','III.1.1.d','multifactor authentication',65,'B02 III.1.1(d)'),ref('B02','III.1.1.e','authentication mechanisms',40,'B02 III.1.1(e)')])
card('C10','Controllers/processors with personal data in possession or control; any direct SEC or other sector-specific duty is a separate route.',
 'Protection design and observed operation support an appropriate-measures assessment. The chosen typed measures are not a universal statutory technology checklist.',
 'Separately checks declared assets/measures, reviewed requirements, configuration and corroborating test evidence under the supporting NDPA security slice.',
 ['Which security outcomes and measures are proportionate to this processing and risk?','Are the supplied design/test references sufficient? Which SEC Rule 76 or other sector duties need additional criteria beyond this NDPA method?'],
 [ref('P01',25,'A data controller and data processor shall implement',100,'NDPA section 39(1), excerpt')])
card('C11','Processor awareness/upstream notification, controller risk-based NDPC notification and high-risk data-subject communication require separate role and trigger decisions.',
 'Do not apply one universal 72-hour clock to every incident or recipient. Awareness, risk/high-risk assessment and any permitted alternative communication or phased information need human decisions.',
 'Separate readiness, exercise and actual-notification workflows use an approved plan and human-reviewed routes/triggers/deadlines, content, delivery, timing and follow-up.',
 ['Who became aware, when, of what breach, and in which role?','Confirm the processor upstream duty, section 40(2) risk threshold/72-hour start and section 40(3) high-risk/immediate route, exceptions and current GAID requirements.'],
 [ref('P01',25,'Where a personal data breach has occurred',68,'NDPA section 40(1), excerpt'),ref('P01',26,'A data controller shall, within 72 hours',110,'NDPA section 40(2)-(3), excerpt')])
card('C12','The supporting NDPA security/recovery method for relevant controller/processor processing. Direct CBN bank/PSB continuity duties remain a separately held route.',
 'A customer-approved recovery objective and successful exercise may evidence resilience, but no universal statutory RTO/RPO or recovery-test cadence is inferred.',
 'recovery_design checks plan/objective/component coverage; recovery_exercise checks performed recovery, measured time/data loss, all components and verified issue follow-up.',
 ['Which legal/contractual recovery outcomes apply to this scope?','Are the chosen objectives, exercises and retained evidence sufficient? Which additional CBN route must be separately mapped and reviewed?'],
 [ref('P01',25,'A data controller and data processor shall implement',78,'NDPA section 39, supporting method only')])
card('C13','The confirmed B02 bank/PSB scope and a critical third-party dependency. Processor governance may also apply, but is not assumed identical to outsourcing scope.',
 'Contractual resilience and performed assurance must be assessed separately. A vendor certificate or vendor-only exercise does not establish a joint recovery exercise.',
 'supplier_design matches supplier/service, signed SLA, assurance rights and objective; supplier_operation checks review, joint exercise, measured recovery and reconciled exception resolution.',
 ['Which third-party scope, contract rights and review requirements bind this entity?','Does testing with providers require the strict joint-exercise label used by the backend, or can other participation evidence suffice? Confirm frequency/objectives, C04 overlap and requirements outside this selected slice.'],
 [ref('B02',16,'iv. Third parties',140,'B02 section 2.3(iv)-(vii); read all subparagraphs')])
card('C14','The B02 named bank/PSB supervised scope and selected information assets, with each assurance activity and institutional cycle identified.',
 'Yearly vulnerability assessment/threat analysis, third-party penetration testing and quarterly internal scans are distinct. Failed collection cannot be a clean result.',
 'Reconciles activity, selected asset coverage, a declared twelve-month cycle and its quarters, performed results, findings, fixes and retests. No active scan is performed.',
 ['Confirm the annual/quarterly requirements, cycle boundaries and assessor qualifications/independence.','Does third-party status require more than a separate entity? What exclusions, failed collection handling and retest evidence are acceptable?'],
 [ref('B02','2.2.ii','SFIs shall ensure',42,'B02 2.2(ii)'),ref('B02','2.2.iii','A third-party shall',24,'B02 2.2(iii)'),ref('B02','2.2.iv','SFIs shall ensure',24,'B02 2.2(iv)')])
card('C15','The confirmed B02 bank/PSB scope for newly deployed technology-based products. A separate SEC sub-broker risk-policy route is not implemented by this check.',
 'Assessment and sign-off must relate to the actual version and precede deployment. SEC Rule 76(b) should not be silently equated with the same pre-release sign-off wording.',
 'Matches release inventory, product/version, assessment and named sign-off before deployment. A later approval cannot establish timely historical sign-off.',
 ['What counts as a new technology-based product or material released change?','Which function/authority may sign off, and what evidence establishes adequate assessment? Confirm whether the SEC citation is merely supporting rather than the same direct duty.'],
 [ref('B02','2.2.i','The information security function',45,'B02 2.2(i)')])
card('C16','The specific CBN request covers its named institutions, including PSPs; SEC S06 addresses capital-market operators for its dated exercise. B02 bank scope must not narrow or broaden either request by accident.',
 'Distinguish B04/S06 dated exercises from the separate B02 annual SFI route. B02 section 2.5 contains a February 28 submission provision; current request checks do not automatically enforce it.',
 'Matches request, addressee, reporting period, questionnaire/payload hashes, approval and receipt against a human-reviewed due time. Uses bank/PSB, selected_ofi and CMO actor labels; PSP-specific labelling needs review.',
 ['Reconcile B04 3/5-week triggers/cut-off with B02 annual prior-year reporting, February 28 and CISO/executive endorsement; which route applies?','Confirm SEC exercise dates and actor/source binding. Is selected_ofi adequate for B04-listed PSPs, MFBs, finance companies and DFIs?'],
 [ref('B04',1,'Institutions are required to submit their completed CSAT',64,'B04 timelines and reporting cut-off'),ref('B02',17,'Self-assessment for coverage period',65,'B02 section 2.5: separate annual SFI route'),ref('S06','web','Accordingly, all CMOs are required',34,'S06 dated exercise: November 2026 submission')])
card('C17','The confirmed B02 bank/PSB scope and privileged-user activities covered by the institution security policy.',
 'Log collection, retention and actual review are distinct. The cited paragraph does not itself establish one universal retention period or review interval.',
 'Reconciles selected privileged events to retained logs, attributable review and exception closure; requires a stated policy cadence/retention basis.',
 ['Which events, review cycle and retention basis are required for this institution?','What demonstrates genuine review and issue resolution? Distinguish this policy-based log duty from the separately held statutory provider-record route in C28.'],
 [ref('B02','III.1.2.d','ensure that all logs',55,'B02 III.1.2(d)')])
card('C18','The relevant open-banking participants and specific provider/consumer paths; licence/participant status and any other participant roles need confirmation.',
 'Classification, protection and retention/destruction are separate duties. A generic protected-endpoint test may not establish updated anti-malware and anti-ransomware coverage.',
 'Reconciles provider/consumer path, classification, complete synthetic field traces and handling references. Endpoint protection uses configured/test evidence; it does not execute live probes or inspect a malware product.',
 ['Confirm participants covered by sections 5.1 and 5.2 and the controlling retention rules.','Do the generic endpoint fields capture both anti-malware and anti-ransomware and their update mode, or are more specific criteria/evidence required?'],
 [ref('B09',53,'5.1 Malware Protection',95,'Open Banking Operations Security 5.1-5.2, excerpt')])
card('C19','The applicable S03 robo-adviser function. S02 digital sub-broker algorithm duties require their own role/operative-edition decision.',
 'Versioned expected/actual testing and monitoring are evidence methods. Passing a generic test does not necessarily demonstrate the source-required risk-profiling/advice outcomes.',
 'Checks declared release tests before deployment, expected/actual equality and post-release samples with independent qualified human review. Uses a reviewed window/count rather than an invented universal interval.',
 ['Do approved test cases cover the source-required client classification and investment/advice outcomes?','What reviewer qualification, independence and size/complexity-based frequency are required? Decide the distinct S02 Rule 76(a) route after verifying the attached original.'],
 [ref('S03',6,'testing, prior to the launch',80,'S03 section 8 testing, excerpt'),ref('S03',7,'compliance checks on the quality',66,'S03 section 8 monitoring, excerpt')])
card('C20','Direct SEC Rule 76 applies to the verified digital sub-broker role/edition. Current executable C20 instead uses supporting NDPA/voluntary platform evidence and is not a direct SEC compliance decision.',
 'Capacity stress tests, independent infrastructure/security review and secured ECN backup are separate. Rule 76(i) digital signing/encryption is not established by a backup check.',
 'Separate capacity bounds/results, assurance scope/type/period and communications backup freshness/restore/integrity. It does not validate every SEC subclause or licensed standard.',
 ['Confirm Rule 76(g), (h) and (j), role, frequency and independent-review requirements from the original page.','What ECN scope and security are required? Does Rule 76(i) need a separate criterion? Is the current supporting slice clearly labelled and insufficient for direct SEC approval?'],
 [('visual','S02',9,0,'Rule 76(g), (h), (j): draft visual transcription')])
card('C21','An approved DAOP within the operative S04 Part B scope. A custody-only role and consultation/proposed S05 changes do not automatically use this route.',
 'The selected risk method is intended to evidence platform-specific identification, monitoring, management and mitigation; it does not implement all DAOP duties.',
 'Matches DAOP/platform/risk, named assessment, mitigation, detection and verified monitoring outcome; unresolved risks remain open.',
 ['Confirm the operative S04 edition, DAOP approval and applicability of 16.2(n)(iii).','Are the threat population, monitoring/mitigation evidence and treatment decisions sufficient, and what additional requirements are outside this selected slice?'],
 [ref('S04',14,'n) establish and maintain policies and procedures',75,'S04 Part B 16.2(n), excerpt')])
card('C22','The lender/service-provider role actually covered by the operative F01 instrument, subject to authenticity and the BOFIA/sector-regulator boundary.',
 'The usage-statement entitlement is distinct from a privacy DSAR. F01 privacy compliance language potentially reaches more NDPA duties than one data-handling checklist.',
 'Separate lending-privacy references and complete selected usage-request/response population. Computes elapsed time against a human-reviewed max_hours; no universal DSAR clock is set.',
 ['Confirm F01 authority, operative version, covered role/exemption and the usage-statement 24-hour requirement.','Must max_hours be constrained to that source for this route? Which additional NDPA obligations and cross-control evidence must support the privacy finding?'],
 [ref('F01',17,'(a) the Lender/Service Provider',112,'F01 regulation 21(a)-(b), excerpt; read boundary provisions')])
card('C23','The actual ATM/POS actor: acquirer, PTSP, terminal owner or merchant. Overlapping roles can create multiple duties; web/mobile branches are outside the current contract.',
 'Responsibilities and mandatory security topics must follow the actor-specific operative subclause, not any page from the channel guideline.',
 'Checks signed responsibility assignment, actor-specific source pages, declared assets/topics and evidence for every selected asset/topic pair. Page-level binding does not itself prove every required topic was selected.',
 ['Which operative subclauses and later circulars bind each role, including entities with multiple roles?','Are page-level references and the selected topics sufficiently precise/complete? Specify omitted security criteria, clock requirements and any additional channel routes.'],
 [ref('B07',14,'2.4.1.4',100,'B07 POS merchant-acquirer responsibility agreement')])
card('C24','A scheme board with the relevant B05 responsibilities. An ordinary participant does not inherit those board duties solely by participating.',
 'The clause calls for a process/recommendation for new-product reviews and review of existing products. Board minutes and verified actions are proposed assurance methods, not automatically the literal statutory format.',
 'Separately matches new/existing product version, board review timing, customer-reviewed cycle, risk register/minutes and complete verified action population.',
 ['Confirm scheme-board status and the exact meaning of recommend/process versus direct approval of each release.','Which review frequency and evidence are sufficient for existing products? Which minutes/action requirements are legally required versus optional engineering assurance?'],
 [ref('B05',14,'iii. recommend a process',105,'B05 8.4(iii)-(iv), excerpt')])
card('C25','The actual card-data/security-impacting environment, contractual validation route and any reviewed supervisory incorporation. No automatic legal duty is inferred from a PCI publisher page.',
 'Publisher context is not the full licensed PCI text or a QSA opinion. Tokenisation alone does not decide exclusion; the applicable full requirements and version must be obtained.',
 'Checks included paths, human-reviewed scope, declared segmentation boundaries and synthetic isolation tests after changes. Excluded/not-required decisions do not automatically count as met operation.',
 ['Which full PCI edition/clauses, acquirer/scheme contract and validation requirements apply?','What justifies scope exclusion and segmentation sufficiency? Confirm B10 incorporation separately and specify required professional validation; do not request PANs in research examples.'],
 [ref('T01','web','PCI Data Security Standard (PCI DSS)',6,'Publisher listing only: no normative PCI clause supplied')])
card('C26','Controllers/processors within the relevant NDPA risk-based security scope; ISO/NIST adoption needs its own contractual/supervisory analysis.',
 'A risk register and treatment/acceptance workflow are supporting methods. They do not establish complete ISO/NIST conformity or create a universal risk-acceptance authority.',
 'Separate risk assessment and treatment checks cover selected risks, rationale, accountable decisions, funded actions/verification and residual review.',
 ['Are the risk scope, measures and acceptance/escalation authorities appropriate under section 39?','Which residual-risk decisions may be accepted, by whom and for how long? Identify any incorporated full-standard obligations outside this NDPA method.'],
 [ref('P01',25,'A data controller and data processor shall implement',115,'NDPA section 39(1), risk factors excerpt')])
card('C27','An expressly selected voluntary/contractual continuity or assurance engagement, unless a separate reviewed instrument incorporates particular requirements.',
 'ISO/AICPA publisher descriptions are context, not supplied full normative criteria, certification or a genuine SOC report. Report kind, period and exclusions determine what evidence can be reused.',
 'Checks backup component coverage/usability and assurance engagement/report identity, as-of versus operating-period scope, component coverage and exception follow-up.',
 ['Which authorised full criteria and engagement actually apply, and is independence required?','Does the supplied report cover the selected system, period, components and exclusions? What professional opinion or licensed-standard mapping remains unavailable?'],
 [ref('T03','web','ISO 22301:2019',7,'ISO publisher title only; not the licensed clauses'),ref('T06','web','2017 Trust Services Criteria',11,'AICPA publisher title only; not a supplied assurance report')])
card('C28','Privacy retention for the relevant processing, and separately any statutory service-provider/traffic-data duty after actor, data category and operative amendment are confirmed.',
 'The amended provider-record wording must be reconciled with NDPA duties and authority prescriptions. It is not a blanket two-year rule for every startup record.',
 'Checks reviewed retention basis, declared holds, actual disposition and authorised/minimised release with matching digest and ordered custody events. The statutory provider duration remains held; no deletion or release is executed.',
 ['Confirm the service-provider definition, covered traffic/subscriber data and applicable authority prescriptions.','Verify amendment section 9 replacing section 38(1), remaining subsections, duration, preservation/release powers and the interaction with ordinary retention and holds.'],
 [ref('P01',16,'retained for not longer',42,'NDPA section 24(1)(d)'),('visual','L02',4,0,'2024 amendment section 9 replacing section 38(1)')])
card('C29','An approved digital-asset custodian in the operative S04 Part C scope, plus applicable personal-data processing duties. DAOP evidence alone is not custodian approval.',
 'Supplier access review and exception verification are proposed ways to evidence the client-data and threat-management duties; the source does not itself prescribe this exact roster format.',
 'Separate custody scope/access and supplier safeguards/risk checks match approval, service, supplier, full entitlements, decisions/removal and verified risk-issue follow-up.',
 ['Confirm operative Part C duties, custodian approval and supplier/data scope.','What assurance, review frequency, confidentiality/access evidence and exception closure are sufficient? Identify duties beyond this slice without requesting private keys or signing material.'],
 [ref('S04',28,'(vi) manage clients',110,'S04 Part C (g)(vi)(A)-(C), excerpt; read (j) too')])

VISUAL={
 ('B06',1):dict(sha=cc.EDITIONS['B06'],annex='A',image='cbn-categories-original.png',
    quote='Payments system licensing has been streamlined according to permissible activities in four broad categories: a. Switching and Processing b. Mobile Money Operations (MMOs) c. Payment Solution Services (PSSs) d. Regulatory Sandbox',
    label='Draft transcription of B06 paragraph 1 from the original page image; Appendix 1 and later changes still need review.'),
 ('S02',9):dict(sha='de971991ce71e4c146d9ca33176445ecc0dcfd00429d8954df8cd31e97ba62b4',annex='B',image='sec-rule76-original.png',
    quote='All sub-brokers using digital platforms shall: g) periodically conduct capacity stress tests to determine the performance of its systems under a variety of simulated conditions; h) seek on a periodic basis the assessment of independent reviewer with regard to the adequacy of its infrastructure and security; j) be responsible for keeping a backup of all the ECN in a soft and secured form',
    label='Draft visual transcription of Rule 76(g), (h), (j). The native text index contains only a page number; compare Annex B and all neighbouring clauses, including (i).'),
 ('L02',4):dict(sha='f7b1a8cf2da126fd47bf8798f5e2ae836fb0dca5487a35f7ae9f06f880a919ec',annex='C',image='cybercrimes-amendment-original.png',
    quote='(1) A service provider shall keep and protect specific traffic data and subscriber information in accordance with the provision of the Nigeria Data Protection Act and as may be prescribed by the relevant authority for the time being, responsible for the regulation of communication services in Nigeria, for a period of two years.',
    label='Draft visual transcription of amendment section 9; verify against Annex C and the principal Act. This is not an adopted consolidation or a blanket retention instruction.')}

def assemble(snapshot):
    if {c['control'] for c in snapshot['controls']}!=set(CARDS): raise ValueError('All 29 review cards must be present')
    passages={p['id']:p for p in snapshot['passages']}
    sources={s['edition_sha256']:s for s in snapshot['source_inventory']}
    result=[]
    for row in snapshot['controls']:
        spec=CARDS[row['control']]; excerpts=[]
        for code,loc,anchor,words,label in spec['refs']:
            if code=='visual':
                visual=VISUAL[(loc,anchor)]; sha=visual['sha']; pid=sha+'/page:'+str(anchor)
                source=sources[sha]
                excerpts.append(dict(source_id=loc,passage_id=pid,edition_sha256=sha,pdf_page=anchor,clause=label,
                    excerpt=visual['quote'],extraction_method='visual_transcription_candidate_unreviewed',
                    source_quality='held',annex=visual['annex'],notice=visual['label'],source_record=source))
                continue
            sha=cc.EDITIONS[code]
            pid=sha+('/web' if loc=='web' else '/page:'+str(loc) if isinstance(loc,int) else '/'+loc)
            p=passages.get(pid)
            if not p:
                current=models.Passage.objects.filter(pk=pid).first()
                if not current: raise ValueError('Required review clause is missing: '+pid)
                p=dict(id=pid,text=current.text,quality=current.quality,pdf_page=current.page)
            normal=' '.join(p['text'].split()); start=normal.casefold().find(anchor.casefold())
            if start<0: raise ValueError('Review anchor not found: '+pid+' / '+anchor)
            match=list(re.finditer(r'\S+',normal[start:]))
            end=start+match[min(words,len(match))-1].end()
            stops={('P01',16,'retained for not longer'):'(e)',('P01',29,'Data controllers and data processors of major importance shall register'):'(2)',
                ('P02',18,'In the case of a data controller or data processor of major importance established'):'(9)',
                ('B02',16,'iv. Third parties'):'viii.'}
            marker=stops.get((code,loc,anchor))
            if marker:
                stop=normal.find(marker,start)
                if stop>=0: end=min(end,stop)
            excerpts.append(dict(source_id=code,passage_id=pid,edition_sha256=sha,pdf_page=p.get('pdf_page'),clause=label,
                excerpt=normal[start:end].rstrip(),normalised_start=start,normalised_end=end,normalised_page_text=normal,
                page_text_sha256=service.digest(p['text'].encode()),excerpt_is_partial=end<len(normal),
                extraction_method='indexed_text_excerpt',source_quality=p['quality'],source_record=sources[sha],
                notice='Excerpt only; line breaks collapsed. Original full provision and qualifications must be read.'))
        result.append(dict(control=row['control'],title=row['title'],requirement_keys=row['requirement_keys'],
            rule_version=row['rule_version'],source_clauses=excerpts,**{k:v for k,v in spec.items() if k!='refs'},
            legal_review='pending',reviewer=None,legal_decision=None,confirmed_entity_scope=None))
    return dict(schema='lawyer-review-material/1',prepared_on=snapshot['prepared_on'],legal_review='pending',
        status='Engineering proposals and source extracts for independent professional review; not adopted legal advice',
        scope=dict(entity=None,licence=None,processing_role=None,activity=None,territory=None,period=None),
        controls=result,source_page_exhibits=[dict(source_id=k[0],pdf_page=k[1],edition_sha256=v['sha'],annex=v['annex'],image_name=v['image']) for k,v in VISUAL.items()],
        note='Visual transcription candidates do not change the indexed source quality or activate held routes. All professional decisions remain pending.')

def markdown(material):
    lines=['# CompliAid: substantive legal review','', 'Prepared '+material['prepared_on']+'. Legal approval pending. This document contains actual archived clause extracts, engineering checks and proposed readings for review; it is not an adopted legal opinion.','',
        'Client entity, licence/role, activities, territory and assessment period: not supplied. The lawyer must confirm these before a scoped applicability decision.','',
        'Read the full original provisions and adjacent pages. Excerpts are partial; line breaks are collapsed. Visual transcription candidates remain unreviewed and are accompanied by original-page exhibits. Publisher context is not a licensed standard clause.','']
    for c in material['controls']:
        lines += ['## '+c['control']+' '+c['title'],'','Requirement keys: '+', '.join(k or '(whole control; omit API requirement_key)' for k in c['requirement_keys']), '', '### Source wording','']
        for q in c['source_clauses']:
            lines += ['**'+q['source_id']+'; '+q['clause']+'; '+('PDF page '+str(q['pdf_page']) if q['pdf_page'] else 'web context')+'**','',
                '> '+q['excerpt'], '',q['notice'] if 'notice' in q else '',
                'Edition SHA-256: `'+q['edition_sha256']+'`. Source: '+next((r['source_url'] for r in q['source_record']['retrievals']), '(URL unavailable)'), '']
        lines += ['### Proposed applicability','',c['proposed_applicability'],'','### Proposed reading for review','',c['proposed_reading'],'',
            '### What the backend checks','',c['backend_checks'],'','### Specific questions for the lawyer','']
        lines += [str(i)+'. '+question for i,question in enumerate(c['specific_questions'],1)]
        lines += ['', '**Decision:** Pending. Reviewer, authority/clause, confirmed scope, interpretation, conditions, effective/amending period, rationale and date: to be completed.','']
    return '\n'.join(lines).encode('utf-8')
