"""Version-one bounded contracts for the final catalogue batch; source gaps stay explicit."""
EDITIONS={
 "P01":"5bfb22cf7b344e92ecca9b80decf73db694a0d1000c4f42188f46e047d8df075",
 "P02":"e4359e90c9a11cd772f9605c797d6f36af000c58a27bfba251fa37a89824cc5a",
 "B02":"057d6c205c03a37ab03ea761fb51ac2e7c4c6eff454cbae1d182cacd73031ade",
 "B04":"ec445f854ea5bc9336021533943e8388d232a95467587fd8831fdb96901d99f9",
 "B05":"16ad66854db338b756df74a8f589ae88f864c0dbf99552d6f7bc3f4d6446d6e0",
 "B06":"ab524e0bb2908376986f54c5197180e0ee87edf6343d890dd4e7b6ad09fc2f36",
 "B07":"84bf19e9465684d02f6c838310ded4a2214a6b031f2c5ffd6a6500c3fcfab298",
 "B09":"ca58851ef32ba6c25a8ba27c85148fd63b541632f5f40b97552575124e868734",
 "S01":"a90036ed02613bc34be872767b0f71879edf56f989e653dcba718ef3bf008a0b",
 "S03":"5b4efa63018238d410c3da4f0a785b6a338fabd59129aec5fc5360360246cc64",
 "S04":"1e13c6505b47796a660e8d2c8f041801fe0efae6c4015cdbb5d44bdd14916cee",
 "S06":"3de2f341d8d1ccc6084ca3c7edc544a0500721df82ee962e69a7521487228d22",
 "F01":"88a7d28752d716077479f53ef507143f8e03674e135928863518a2744ead442e",
 "T01":"06b69b0517db786ecd7cc406c042b72d538b733dbe09f5f0b8153243bebdacbb",
 "T03":"0fa9028cfe5a3b3c2ede06685b392a9dcee625e0529faaa6de2cd23d51d80ad2",
 "T06":"e843a18d6867d67a544b9831bd5a6fc67b199d8bb18586b94e004e6294a1c147"}
def page(code,n): return EDITIONS[code]+("/web" if n=="web" else "/page:"+str(n))

REQUIREMENTS={
 "C01":("perimeter_inventory","permission_reconciliation"),"C05":("transfer_map","transfer_basis"),
 "C13":("supplier_design","supplier_operation"),"C16":("self_assessment_design","self_assessment_submission"),
 "C18":("api_data_handling","endpoint_protection"),"C19":("algorithm_testing","algorithm_monitoring"),
 "C20":("platform_capacity","platform_assurance","communications_backup"),"C21":("platform_risk_review","platform_monitoring"),
 "C22":("lending_privacy","customer_requests"),"C23":("channel_responsibility","channel_operation"),
 "C24":("new_product_review","existing_product_review"),"C25":("card_scope","segmentation_review"),
 "C28":("retention_preservation","record_release"),"C29":("custody_scope","supplier_safeguards")}
PRIMARY={"C01":"perimeter_service","C05":"transfer_flow","C13":"supplier_dependency","C16":"regulatory_request",
 "C18":"api_path","C19":"algorithm_release","C20":"platform_service","C21":"asset_platform_risk","C22":"lending_service",
 "C23":"payment_channel","C24":"scheme_product","C25":"card_data_path","C28":"record_class","C29":"custody_dependency"}
ACTORS={"C01":{"regulated_entity"},"C05":{"controller","processor"},"C13":{"bank","payment_service_bank"},
 "C16":{"bank","payment_service_bank","selected_ofi","capital_market_operator"},"C18":{"api_provider","api_consumer"},
 "C19":{"robo_adviser"},"C20":{"digital_investment_platform","controller","processor"},"C21":{"daop"},
 "C22":{"lender","covered_service_provider"},"C23":{"atm_operator","acquirer","ptsp","terminal_owner","merchant"},
 "C24":{"scheme_board"},"C25":{"card_environment_owner"},"C28":{"controller","processor"},"C29":{"custodian"}}
AUTHORITIES={"C01":{"SEC","NDPC"},"C05":{"NDPC"},"C13":{"CBN"},"C16":{"CBN","SEC"},
 "C18":{"CBN"},"C19":{"SEC"},"C20":{"customer_security"},"C21":{"SEC"},"C22":{"FCCPC"},"C23":{"CBN"},
 "C24":{"CBN"},"C25":{"customer_card_scope"},"C28":{"NDPC"},"C29":{"SEC"}}
BOUNDARIES={
 "C01":"Evidence-based NDPA/SEC entity/service permission reconciliation only; licence legality and statutory perimeter remain pending human legal review. The B06 CBN payment-category branch is held because its indexed text is unreviewed OCR.",
 "C05":"NDPA 41-43 and GAID Schedule 5 evidence; adequacy, safeguards, exceptions and onward-flow legality require human review. Encryption alone is not a transfer basis.",
 "C13":"B02 bank/PSB third-party route only; confirm by licence. Certificates are not joint recovery exercises.",
 "C16":"Separate CBN/SEC request, questionnaire, approval and receipt identity. No filing is executed and no universal annual deadline is inferred.",
 "C18":"Open-banking provider/consumer evidence only; participant and licence mapping pending. No live endpoint testing.",
 "C19":"Robo-adviser S03 testing/monitoring slice. S02 Rule 76 sub-broker route is held: the archived page lacks reviewed text.",
 "C20":"Supporting NDPA security/voluntary capacity, assurance and communications-backup methods. S02 Rule 76(g-j) is held pending reviewed transcription; no direct SEC finding.",
 "C21":"S04 Part B DAOP slice only; custody-only actors and S05 consultation proposals are not activated. Operative SEC edition/approval remains pending.",
 "C22":"F01 lending/privacy and usage-statement evidence. Gazette authenticity, BOFIA boundary, role and reviewed deadlines remain pending; not a universal DSAR clock.",
 "C23":"Actor/channel-specific selected requirements and evidence. Later circulars, operative subclauses and licence scope need professional review; obsolete cryptographic requirements are not hard-coded.",
 "C24":"Scheme-board new/existing product risk-review evidence only; ordinary participants do not inherit board duties.",
 "C25":"Voluntary/contractual card-scope and segmentation evidence using PCI publisher context. No licensed clause validation, PAN collection or QSA/PCI certification. B10 supervisory incorporation is not activated.",
 "C28":"Privacy-side retention, preservation and authorised-release evidence only. Cybercrimes provider durations are held pending review of the amendment OCR; no blanket two-year retention is imposed.",
 "C29":"S04 Part C custody client-data/supplier-access safeguards only; confirm custodian approval and operative edition. No private keys, seed phrases or signing material are required."}

BASE_SOURCES={"C01":[("P01",7),("S01",157)],
 "C05":[("P01",7),*(('P01',p) for p in (27,28,29)),*(('P02',p) for p in (1,52,101,102,103,117))],
 "C13":[("B02",5),("B02",16)],"C16":[("B04",1),("B02",5),("B02",17),("S06","web")],
 "C18":[("B09",5),("B09",8),("B09",53),("B09",54)],"C19":[("S03",4),("S03",5),("S03",6),("S03",7)],
 "C20":[("P01",7),("P01",25),("T03","web"),("T06","web")],"C21":[("S04",12),("S04",14),("S04",16)],
 "C22":[("F01",4),("F01",5),("F01",16),("F01",17),("F01",20)],
 "C23":[*(('B07',p) for p in (6,7,8,9,10,13,14,15,16,17,18,19,20,21,22))],
 "C24":[("B05",14)],"C25":[("T01","web"),("P01",25)],"C28":[("P01",7),("P01",16)],
 "C29":[("S04",26),("S04",27),("S04",28),("P01",25)]}
KEY_SOURCES={"C01":("P01",7),"C05":("P01",27),"C13":("B02",16),"C16":("B04",1),"C18":("B09",53),
 "C19":("S03",6),"C20":("P01",25),"C21":("S04",14),"C22":("F01",17),"C23":("B07",14),
 "C24":("B05",14),"C25":("T01","web"),"C28":("P01",16),"C29":("S04",28)}
CHANNEL_SOURCES={role:{page('B07',n) for n in pages} for role,pages in {
 'atm_operator':(8,9,10),'acquirer':(14,15,16),'ptsp':(16,17),'terminal_owner':(18,),'merchant':(20,21)}.items()}
SOURCES={c:{**{f"{c.lower()}_context_{i}":page(code,n) for i,(code,n) in enumerate(BASE_SOURCES[c])},
             **{key:page(*KEY_SOURCES[c]) for key in keys}} for c,keys in REQUIREMENTS.items()}

FACTS={}
def fact(kind,fields,ints="",**choices):
    FACTS[kind]=dict(fields=tuple(fields.split()),ints=tuple(ints.split()),choices={k:set(v.split()) for k,v in choices.items()})

fact("catalogue_scope","actor authority owner scope_basis reviewed_by reviewed_on review_status valid_from valid_until",review_status="confirmed uncertain")
fact("catalogue_population","scope_basis",ints="item_count")
fact("perimeter_service","item entity activity territory authority")
fact("permission_record","item entity authority licence_ref activity territory valid_from valid_until")
fact("permission_review","item reviewer reviewed_on outcome legal_basis",outcome="within_scope outside_scope uncertain")
fact("transfer_flow","item recipient destination data_categories purpose occurred_at onward_scope",ints="onward_count",onward_scope="included none_confirmed unknown")
fact("transfer_onward","item onward recipient destination data_categories purpose occurred_at")
fact("transfer_basis_record","item recipient destination purpose route instrument_ref authority_ref reviewed_by reviewed_on review_status valid_from valid_until",route="adequacy safeguard exception uncertain",review_status="confirmed uncertain")
fact("transfer_onward_basis","item onward recipient destination purpose route instrument_ref authority_ref reviewed_by reviewed_on review_status valid_from valid_until",route="adequacy safeguard exception uncertain",review_status="confirmed uncertain")
fact("supplier_dependency","item supplier critical_service relationship")
fact("supplier_terms","item supplier signed_on valid_from valid_until sla_ref assurance_rights resilience_basis reviewed_by reviewed_on",ints="objective_seconds",assurance_rights="present missing uncertain")
fact("supplier_review","item supplier reviewer reviewed_on result report_ref",ints="issue_count",result="supported gap uncertain")
fact("supplier_exercise","item supplier service performed_at participation result report_ref",ints="measured_seconds",participation="joint vendor_only uncertain",result="recovered failed uncertain")
fact("supplier_exception","item issue detail")
fact("supplier_followup","item issue checked_on result reviewer evidence_ref",result="resolved still_present uncertain")
fact("regulatory_request","item authority addressee period_start period_end questionnaire_sha256 request_ref requested_at due_at deadline_review deadline_basis",deadline_review="confirmed uncertain")
fact("self_assessment_review","item authority entity period_start period_end questionnaire_sha256 payload_sha256 evidence_index_ref approved_by approved_at")
fact("regulatory_submission","item authority entity period_start period_end questionnaire_sha256 payload_sha256 acknowledgement_ref submitted_at channel status",status="acknowledged draft rejected")
fact("api_path","item path participant_role data_classification",ints="field_count",participant_role="api_provider api_consumer uncertain")
fact("api_handling","item path data_classification transport_protection storage_protection retention_basis disposal_ref reviewed_by reviewed_on",transport_protection="implemented gap uncertain",storage_protection="implemented gap uncertain")
fact("api_field_trace","item field classification transport_ref storage_ref disposal_ref synthetic reviewer result",synthetic="yes no",result="supported gap uncertain")
fact("api_protection","item path configured configuration_ref observed_at tested_at result test_ref reviewer",configured="implemented gap uncertain",result="supported gap uncertain")
fact("algorithm_release","item algorithm release_version deployed_at",ints="test_count monitor_count")
fact("algorithm_test","item algorithm release_version test approved_by approved_at tested_at expected actual result report_ref",result="supported gap uncertain")
fact("algorithm_schedule","item window_start window_end basis reviewed_by",ints="expected_samples")
fact("algorithm_monitor","item algorithm release_version sample observed_at reviewed_at human_reviewer reviewer_role qualification_ref result evidence_ref",reviewer_role="independent_qualified internal uncertain",result="supported gap uncertain")
fact("platform_service","item system criticality communications_scope",communications_scope="included none_confirmed uncertain")
fact("capacity_population","item scope_basis",ints="metric_count")
fact("capacity_target","item metric units reviewed_by valid_from valid_until",ints="target_min target_max")
fact("capacity_result","item metric units tested_at reviewer report_ref result",ints="measured",result="completed failed uncertain")
fact("platform_assurance_target","item scope_ref required_kind period_start period_end reviewed_by",required_kind="design_as_of operating_period")
fact("platform_assurance_review","item system scope_ref report_kind assessor assessor_role period_start period_end issued_on reviewed_on reviewed_by report_ref exclusions result",report_kind="design_as_of operating_period",assessor_role="independent internal uncertain",result="supported gap uncertain")
fact("asset_platform_risk","item platform service_role risk threat owner",service_role="daop custodian vasp uncertain")
fact("platform_risk_assessment","item platform risk reviewed_by reviewed_on mitigation_ref result",result="supported gap uncertain")
fact("platform_risk_monitor","item platform risk detection_ref detected_at reviewed_at reviewer outcome mitigation_ref verification_ref",outcome="clear mitigated open uncertain")
fact("lending_service","item entity channel processing_scope covered_role",covered_role="lender covered_service_provider uncertain")
fact("lending_privacy_review","item processing_scope data_map_ref privacy_notice_ref minimisation_ref security_ref reviewed_by reviewed_on result",result="supported gap uncertain")
fact("lending_request_population","item scope_basis",ints="request_count")
fact("usage_statement_request","item request request_type received_at deadline_review deadline_basis",ints="max_hours",request_type="usage_statement other",deadline_review="confirmed uncertain")
fact("usage_statement_response","item request request_type sent_at delivery_ref completeness reviewed_by",request_type="usage_statement other",completeness="complete incomplete uncertain")
fact("payment_channel","item channel operator_role entity",channel="ATM POS web mobile",operator_role="atm_operator acquirer ptsp terminal_owner merchant uncertain")
fact("channel_assignment","item channel operator_role entity subclause_ref responsibility_ref signed_by valid_from valid_until")
fact("channel_population","item scope_basis",ints="asset_count topic_count")
fact("channel_asset","item asset asset_ref")
fact("channel_requirement","item topic subclause_ref reviewed_by reviewed_on")
fact("channel_check","item channel operator_role asset topic performed_at result evidence_ref reviewer",result="supported gap uncertain")
fact("scheme_product","item scheme board product_version change_kind launched_at",change_kind="new existing")
fact("scheme_schedule","item window_start window_end basis reviewed_by",ints="review_count")
fact("scheme_review","item scheme board product_version review reviewed_at minutes_ref risk_register_ref result",ints="action_count",result="supported gap uncertain")
fact("scheme_action","item review action owner due_on status completed_on verification_ref verified_by",status="planned completed uncertain")
fact("card_data_path","item path system relation tokenised",relation="stores processes transmits can_affect excluded",tokenised="yes no uncertain")
fact("card_scope_review","item path system scope_status exclusion_basis impact_review criteria_ref reviewed_by reviewed_on",scope_status="included excluded uncertain",exclusion_basis="none tokenisation_only reviewed_cde_analysis uncertain",impact_review="confirmed uncertain")
fact("segmentation_decision","item segmentation_required rationale criteria_ref reviewed_by reviewed_on",segmentation_required="yes no uncertain")
fact("segmentation_population","item scope_basis",ints="boundary_count")
fact("segmentation_boundary","item boundary source_zone target_zone changed_at")
fact("segmentation_test","item boundary source_zone target_zone tested_at result synthetic test_ref reviewer",result="isolated reachable uncertain",synthetic="yes no")
fact("record_class","item record_type holder processing_purpose")
fact("records_retention_rule","item trigger retention_basis duration_label authority_ref actor_review reviewed_by reviewed_on valid_from valid_until",actor_review="confirmed uncertain")
fact("preservation_hold","item hold_ref status started_on ends_on authority_ref reviewed_by",status="active released uncertain")
fact("record_hold_population","item scope_basis",ints="hold_count")
fact("records_disposition","item disposition occurred_at ticket reviewer",disposition="preserved deleted uncertain")
fact("release_population","item scope_basis",ints="release_count")
fact("release_authority","item release recipient scope_ref purpose authorised_by authority_ref authorised_at record_sha256",ints="custody_count")
fact("record_delivery","item release recipient scope_ref record_sha256 released_at minimised delivery_ref actor",minimised="yes no uncertain")
fact("custody_event","item release record_sha256 prior_sha256 event_sha256 operator event_ref",ints="sequence")
fact("custody_dependency","item custodian service supplier access_scope")
fact("custody_approval","item entity service role approval_ref reviewed_by valid_from valid_until",role="custodian daop uncertain")
fact("custody_access_population","item scope_basis",ints="entitlement_count")
fact("custody_entitlement","item account permission audience granted_at",audience="supplier internal")
fact("custody_access_review","item account permission reviewer action reason decided_at",action="retain remove uncertain")
fact("custody_removal","item account permission effective_at observed_state",observed_state="absent present uncertain")
fact("custody_safeguard","item supplier confidentiality_state access_review_ref security_review_ref reviewed_by reviewed_on",confidentiality_state="implemented gap uncertain")
fact("custody_risk_population","item scope_basis",ints="risk_count")
fact("custody_risk","item risk threat owner")
fact("custody_risk_review","item risk assessed_on reviewer result mitigation_ref",ints="issue_count",result="supported gap uncertain")
fact("custody_exception","item risk issue detail")
fact("custody_exception_followup","item risk issue checked_on result reviewer evidence_ref",result="resolved still_present uncertain")

FOCUS={
 "perimeter_inventory":(),"permission_reconciliation":("permission_record","permission_review"),
 "transfer_map":("transfer_onward",),"transfer_basis":("transfer_onward","transfer_basis_record","transfer_onward_basis"),
 "supplier_design":("supplier_terms",),"supplier_operation":("supplier_terms","supplier_review","supplier_exercise","supplier_exception","supplier_followup"),
 "self_assessment_design":("self_assessment_review",),"self_assessment_submission":("self_assessment_review","regulatory_submission"),
 "api_data_handling":("api_handling","api_field_trace"),"endpoint_protection":("api_protection",),
 "algorithm_testing":("algorithm_test",),"algorithm_monitoring":("algorithm_schedule","algorithm_monitor"),
 "platform_capacity":("capacity_population","capacity_target","capacity_result"),"platform_assurance":("platform_assurance_target","platform_assurance_review"),"communications_backup":(),
 "platform_risk_review":("platform_risk_assessment",),"platform_monitoring":("platform_risk_assessment","platform_risk_monitor"),
 "lending_privacy":("lending_privacy_review",),"customer_requests":("lending_request_population","usage_statement_request","usage_statement_response"),
 "channel_responsibility":("channel_assignment",),"channel_operation":("channel_assignment","channel_population","channel_asset","channel_requirement","channel_check"),
 "new_product_review":("scheme_review","scheme_action"),"existing_product_review":("scheme_schedule","scheme_review","scheme_action"),
 "card_scope":("card_scope_review",),"segmentation_review":("card_scope_review","segmentation_decision","segmentation_population","segmentation_boundary","segmentation_test"),
 "retention_preservation":("records_retention_rule","record_hold_population","preservation_hold","records_disposition"),"record_release":("release_population","release_authority","record_delivery","custody_event"),
 "custody_scope":("custody_approval","custody_access_population","custody_entitlement","custody_access_review","custody_removal"),
 "supplier_safeguards":("custody_approval","custody_safeguard","custody_risk_population","custody_risk","custody_risk_review","custody_exception","custody_exception_followup")}
