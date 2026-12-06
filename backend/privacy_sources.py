"""The archived editions and page boundaries for the first NDPA/GAID milestone."""
P01 = "5bfb22cf7b344e92ecca9b80decf73db694a0d1000c4f42188f46e047d8df075"
P02 = "e4359e90c9a11cd772f9605c797d6f36af000c58a27bfba251fa37a89824cc5a"
T03 = "0fa9028cfe5a3b3c2ede06685b392a9dcee625e0529faaa6de2cd23d51d80ad2"
T06 = "e843a18d6867d67a544b9831bd5a6fc67b199d8bb18586b94e004e6294a1c147"
REFERENCE = "NDPC/NDP ACT-GAID/01/2025"
COMMON = {"act_commencement":P01+"/page:7", "act_registration":P01+"/page:29",
          "gaid_reference":P02+"/page:1", "gaid_issue":P02+"/page:117", "designation":P02+"/page:15",
          "registration_routes":P02+"/page:16"}
SOURCES = {
    "C12":{"act_scope":P01+"/page:7","gaid_reference":P02+"/page:1","gaid_issue":P02+"/page:117",
        "recovery_design":P01+"/page:25","recovery_exercise":P01+"/page:25"},
    "C27":{"backup_coverage":T03+"/web","assurance_review":T06+"/web",
        "voluntary_bc_context":T03+"/web","voluntary_tsc_context":T06+"/web"},
    **{c:{"act_scope":P01+"/page:7","gaid_reference":P02+"/page:1","gaid_issue":P02+"/page:117",
         **{key:P01+"/page:25" for key in keys}} for c,keys in {"C10":("protection_design","protection_operation"),"C26":("risk_assessment","risk_treatment")}.items()},
    "C02": {"act_scope":P01+"/page:7","act_storage":P01+"/page:16","gaid_reference":P02+"/page:1",
        "gaid_issue":P02+"/page:117","processing_records":P01+"/page:16",
        "retention_schedule":P02+"/page:61","retention_disposal":P02+"/page:61","retention_context":P02+"/page:60"},
    "C03": {"act_scope":P01+"/page:7","gaid_reference":P02+"/page:1","gaid_issue":P02+"/page:117",
        **{k:P01+"/page:19" for k in ("dpia_screening","dpia_assessment","dpia_risk")},
        **{f"schedule4_{p}":P02+f"/page:{p}" for p in range(82,101)}},
    "C04": {"act_scope":P01+"/page:7","gaid_reference":P02+"/page:1","gaid_issue":P02+"/page:117",
        "s29_start":P01+"/page:19","s29_continuation":P01+"/page:20",
        "processor_contract":P02+"/page:39","processor_review":P02+"/page:40",
        "processor_due_diligence":P02+"/page:79","processor_followup_context":P02+"/page:80"},
    "C11": {"act_scope":P01+"/page:7","gaid_reference":P02+"/page:1","gaid_issue":P02+"/page:117",
        "privacy_readiness":P01+"/page:25","privacy_exercise":P01+"/page:25","privacy_notification":P01+"/page:26",
        "processor_escalation":P01+"/page:25","breach_records":P01+"/page:27",
        "gaid_notification_start":P02+"/page:37","gaid_notification_continuation":P02+"/page:38"},
    "C06": {**COMMON, "registration_continuation":P02+"/page:17",
            **{f"schedule7_{p}":P02+f"/page:{p}" for p in range(105,110)}},
    "C07": {**COMMON, "audit_measures":P02+"/page:13", "audit_returns":P02+"/page:17",
            "audit_routes":P02+"/page:18",
            **{f"schedule2_{p}":P02+f"/page:{p}" for p in range(64,81)}},
}


from .catalogue_contracts import SOURCES as CATALOGUE_SOURCES
SOURCES.update(CATALOGUE_SOURCES)

def required(controls):
    return {k:v for c in controls for k,v in SOURCES[c].items()}
