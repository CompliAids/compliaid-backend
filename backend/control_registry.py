"""Executable control catalogue, shared by intake, planning, queues and reporting."""
from . import iam_rules, assurance_rules, privacy_rules, processing_rules, dpia_rules, processor_rules, incident_rules, security_rules, continuity_rules, catalogue_rules
from .evidence import Invalid

MODULES = {"C09":iam_rules, "C17":iam_rules, "C14":assurance_rules, "C15":assurance_rules,
           "C12":continuity_rules,"C27":continuity_rules,"C10":security_rules,"C26":security_rules,"C06":privacy_rules,"C07":privacy_rules,"C02":processing_rules,"C03":dpia_rules,"C04":processor_rules,"C11":incident_rules}
PROVISIONS = {**iam_rules.PROVISIONS, **assurance_rules.PROVISIONS}
if set(MODULES) & set(catalogue_rules.REQUIREMENTS):
    raise RuntimeError("Catalogue controls must not replace specialised control modules")
MODULES.update({control:catalogue_rules for control in catalogue_rules.REQUIREMENTS})
SUPPORTED = frozenset(PROVISIONS)|frozenset(MODULES)
# C08 is an independent contract, never inferred by subtracting other modules' kinds.
C08_FIELDS = {
    "licence": ("class",), "schedule": ("cadence",), "full_roster": (),
    "grant": ("account", "permission"), "decision": ("account", "permission", "action", "reason", "reviewer"),
    "ticket_closed": ("account", "permission"), "effective_state": ("account", "permission", "state"),
    "role_ended": ("account", "permission"), "review_skipped": ("reason",),
}
# Explicit reuse only: the receiving module still validates its own requirements.
SHARED_FIELDS = {"licence": C08_FIELDS["licence"],
                 "processing_activity": processing_rules.FIELDS["processing_activity"]}
KINDS = {"C08": frozenset(C08_FIELDS),
         **{control: frozenset(module.KINDS[control]) for control, module in MODULES.items()}}
KNOWN_KINDS = frozenset().union(*KINDS.values())


def fields_for(control, kind):
    """Resolve by (control, kind); no global last-writer-wins field dictionary."""
    if kind not in KINDS.get(control, ()):
        raise Invalid("Fact kind does not belong to this assessment control")
    if control == "C08":
        return C08_FIELDS[kind]
    fields = MODULES[control].FIELDS
    if kind in fields:
        return fields[kind]
    return SHARED_FIELDS[kind]


def allows_preperiod(control, kind):
    # Only the selected module may grant an exception, and only for its own kinds.
    return (kind in KINDS.get(control, ()) and control in MODULES
            and kind in getattr(MODULES[control], "PREPERIOD", ()))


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
