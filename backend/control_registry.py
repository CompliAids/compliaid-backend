"""Executable control catalogue, shared by intake, planning, queues and reporting."""
from . import iam_rules, assurance_rules, privacy_rules, processing_rules, dpia_rules, processor_rules, incident_rules, security_rules, continuity_rules, catalogue_rules

MODULES = {"C09":iam_rules, "C17":iam_rules, "C14":assurance_rules, "C15":assurance_rules,
           "C12":continuity_rules,"C27":continuity_rules,"C10":security_rules,"C26":security_rules,"C06":privacy_rules,"C07":privacy_rules,"C02":processing_rules,"C03":dpia_rules,"C04":processor_rules,"C11":incident_rules}
PROVISIONS = {**iam_rules.PROVISIONS, **assurance_rules.PROVISIONS}
MODULES.update({control:catalogue_rules for control in catalogue_rules.REQUIREMENTS})
SUPPORTED = frozenset(PROVISIONS)|frozenset(MODULES)
FIELDS = {**iam_rules.FIELDS, **assurance_rules.FIELDS, **privacy_rules.FIELDS, **processing_rules.FIELDS, **dpia_rules.FIELDS, **processor_rules.FIELDS, **incident_rules.FIELDS, **security_rules.FIELDS, **continuity_rules.FIELDS}
KINDS = {**iam_rules.KINDS, **assurance_rules.KINDS, **privacy_rules.KINDS, **processing_rules.KINDS, **dpia_rules.KINDS, **processor_rules.KINDS, **incident_rules.KINDS, **security_rules.KINDS, **continuity_rules.KINDS}
FIELDS.update(catalogue_rules.FIELDS)
KINDS.update(catalogue_rules.KINDS)
PREPERIOD = assurance_rules.PREPERIOD|privacy_rules.PREPERIOD


def applicability(control):
    if control in catalogue_rules.REQUIREMENTS: return "human legal review pending; confirm by licence/processing role and selected requirement. "+catalogue_rules.BOUNDARIES[control]
    if control=="C12": return "confirm by processing role; CBN licence applicability and legal review pending; supporting NDPA recovery evidence only"
    if control=="C27": return "voluntary/contractual assurance baseline; legal applicability and licensed source interpretation pending human review"
    if control in ("C10","C26"): return "confirm by processing role and reviewed security scope; supporting NDPA method, legal review pending"
    if control=="C11": return "confirm by processing role, breach risk, awareness and notification route; human legal review pending"
    if control=="C04": return "confirm by engaging/engaged processing role and activity; NDPA/GAID only, legal review pending"
    if control=="C03": return "confirm by processing role, likely high-risk triggers and residual risk; human legal review pending"
    if control=="C02": return "confirm by processing role, purpose and retention basis"
    return "confirm by processing role and designation" if control in privacy_rules.KINDS else "confirm by licence"


def evaluate(control, facts, case):
    module = MODULES[control]
    return module.evaluate(control,facts) if module is iam_rules else module.evaluate(control,facts,case)


def validate(fact, raw, case):
    return MODULES[case["control"]].validate(fact,raw,case)


def requests(control, facts, findings):
    return MODULES[control].requests(facts,findings)


def resolution(task, baseline, snapshot):
    return MODULES[baseline["case"]["control"]].resolution(task,baseline,snapshot)
