"""C03/1: evidence screening, assessment and residual-risk checks, never legal clearance."""
from collections import defaultdict
from datetime import timedelta, timezone
from .evidence import Invalid, iso_day
from .processing_rules import known

REQUIREMENTS={"dpia_screening","dpia_assessment","dpia_risk"}
FIELDS={
    "processing_change":("activity","change","nature","scope","context","purposes","processing_role","processing_starts_on"),
    "change_population":("scope_basis",),
    "dpia_screening":("activity","change","trigger_basis","rationale","outcome","reviewed_by","reviewed_on"),
    "dpia_assessment":("activity","change","dpia_ref","description","necessity_proportionality","rights_risks","safeguards","stakeholder_consultation","completed_on","reviewed_by","reviewed_on"),
    "dpia_risk_population":("activity","change","dpia_ref","scope_basis"),
    "dpia_risk":("activity","change","dpia_ref","risk","harm","mitigation","implementation_ref","residual_level","residual_basis","decision","decision_basis","decision_owner","reviewed_by","reviewed_on"),
    "dpia_consultation":("activity","change","dpia_ref","reference","submitted_on","response_ref","outcome"),
}
KINDS={"C03":set(FIELDS)|{"processing_activity"}}
FOCUS={"dpia_screening":{"processing_change","change_population","dpia_screening"},
    "dpia_assessment":{"processing_change","change_population","dpia_screening","dpia_assessment"},
    "dpia_risk":set(FIELDS)}


def validate(fact,raw,case):
    from . import processing_register, processing_rules
    from .rules import instant
    kind=fact["kind"]
    if kind=="processing_activity": return processing_rules.validate(fact,raw,case)
    if kind not in FOCUS[case["requirement_key"]]: raise Invalid("Fact belongs to a different C03 requirement; keep decisions separate")
    if "activity" in fact and fact["activity"] not in processing_register.current(case)["rows"]:
        raise Invalid("Activity is not in the pinned approved processing register")
    for field in ("processing_starts_on","reviewed_on","completed_on","submitted_on"):
        if field in fact: iso_day(fact[field])
    day=instant(fact["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
    for field in ("reviewed_on","completed_on","submitted_on"):
        if field in fact and fact[field]>day: raise Invalid("Evidence event is later than its observation")
    if kind in ("change_population","dpia_risk_population"):
        key="change_count" if kind=="change_population" else "risk_count"
        count=raw.get(key)
        if isinstance(count,str) and count.isascii() and count.isdigit(): count=int(count)
        if type(count) is not int or not 0<=count<=5000: raise Invalid("Confirm a bounded integer "+key)
        fact[key]=count
    options={"processing_role":{"controller","processor","joint_controller","uncertain"},
        "outcome":({"required","not_required","uncertain"} if kind=="dpia_screening" else {"pending","responded"}),
        "residual_level":{"high","not_high","uncertain"},"decision":{"proceed","defer","stop","pending"}}
    for key,choices in options.items():
        if key in fact and fact[key] not in choices: raise Invalid("Invalid "+key)
    return fact


def evaluate(control,facts,case):
    from .processing_register import current
    groups=defaultdict(list)
    for fact in facts: groups[fact["kind"]].append(fact)
    findings=[]
    def emit(check,status,message,rows,target=None):
        findings.append(dict(check=check,status=status,message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],
            **({"target":target} if target else {})))
    def complete(rows,keys): return bool(rows) and all(all(known(f[k]) for k in keys) for f in rows)
    def consistent(rows,keys): return len({tuple(f[k] for k in keys) for f in rows})==1
    expected=set(current(case)["rows"])
    present={f["activity"] for f in groups["processing_activity"]}
    emit("register_coverage","evidenced" if expected==present else "unknown","Confirm the pinned register activities; register length is not proof of the change population.",groups["processing_activity"])
    changes=defaultdict(list)
    for f in groups["processing_change"]: changes[f["activity"],f["change"]].append(f)
    populations=groups["change_population"]
    popok=complete(populations,("scope_basis",)) and consistent(populations,("scope_basis","change_count")) and populations[0]["change_count"]==len(changes)>0
    emit("change_population","evidenced" if popok else "unknown","Obtain an explicit dated change/processing population and reconcile IDs; zero changes do not establish screening coverage.",populations)
    orphan=[f for f in facts if "change" in f and f["kind"]!="processing_change" and (f["activity"],f["change"]) not in changes]
    if orphan: emit("change_reconciliation","conflict","Reconcile evidence naming changes outside the supplied population.",orphan)
    for (activity,change),rows in sorted(changes.items()):
        target=dict(activity=activity,change=change)
        scoped=lambda kind:[f for f in groups[kind] if (f["activity"],f["change"])==(activity,change)]
        stable=consistent(rows,FIELDS["processing_change"])
        context=complete(rows,FIELDS["processing_change"]) and stable
        emit("processing_context","evidenced" if context else "conflict" if not stable else "unknown","Describe nature, scope, context, purpose, role and the evidenced processing start date.",rows,target)
        screen=scoped("dpia_screening")
        screenok=context and complete(screen,FIELDS["dpia_screening"]) and consistent(screen,FIELDS["dpia_screening"]) and screen[0]["outcome"]!="uncertain" and rows[0]["processing_role"] in ("controller","joint_controller")
        timely=bool(screen) and all(f["reviewed_on"]<rows[0]["processing_starts_on"] for f in screen)
        emit("trigger_review","evidenced" if screenok and timely else "conflict" if screen and not consistent(screen,FIELDS["dpia_screening"]) else "observed_gap" if screenok and not timely else "unknown",
            "Human-confirm the trigger rationale and role before processing. Attributable source decisions remain proposed until independent run review; no automatic trigger or processor exemption is inferred.",screen+rows,target)
        if case["requirement_key"]=="dpia_screening": continue
        if not screenok or not timely or screen[0]["outcome"]!="required":
            emit("dpia_scope","needs_review","A required DPIA must be established by timely human screening; a not-required decision does not satisfy assessment or risk requirements.",screen,target)
            continue
        assessments=scoped("dpia_assessment")
        assessmentok=complete(assessments,FIELDS["dpia_assessment"]) and consistent(assessments,FIELDS["dpia_assessment"])
        assessmentok=assessmentok and all(f["completed_on"]<=f["reviewed_on"]<rows[0]["processing_starts_on"] for f in assessments)
        emit("dpia_content","evidenced" if assessmentok else "conflict" if assessments and not consistent(assessments,FIELDS["dpia_assessment"]) else "unknown",
            "Require a dated scoped DPIA, description, necessity/proportionality, rights risks, safeguards and stakeholder consultation rationale, completed and reviewed before processing. A title or policy alone is insufficient.",assessments,target)
        if case["requirement_key"]!="dpia_risk": continue
        if not assessmentok: continue
        ref=assessments[0]["dpia_ref"]
        riskrows=scoped("dpia_risk"); pops=scoped("dpia_risk_population")
        risks=defaultdict(list)
        for f in riskrows: risks[f["risk"]].append(f)
        matched=all(f["dpia_ref"]==ref for kind in ("dpia_risk","dpia_risk_population","dpia_consultation") for f in scoped(kind))
        riskpop=complete(pops,("scope_basis",)) and consistent(pops,FIELDS["dpia_risk_population"]+("risk_count",)) and pops[0]["risk_count"]==len(risks)>0
        emit("risk_population","evidenced" if riskpop and matched else "conflict" if not matched else "unknown","Reconcile the DPIA reference and explicit risk population; an empty risk list does not demonstrate a completed risk assessment.",riskrows+pops+scoped("dpia_consultation"),target)
        for risk,rr in sorted(risks.items()):
            ok=matched and complete(rr,FIELDS["dpia_risk"]) and consistent(rr,FIELDS["dpia_risk"])
            ok=ok and all(f["reviewed_on"]>=assessments[0]["reviewed_on"] and f["reviewed_on"]<rows[0]["processing_starts_on"] and f["decision"]!="pending" for f in rr)
            high=any(f["residual_level"]=="high" for f in rr)
            status="escalation_required" if high else "evidenced" if ok and all(f["residual_level"]=="not_high" for f in rr) else "unknown"
            emit("risk_decision",status,"Human-review harm, implemented mitigation evidence, residual rationale and accountable decision. Acceptance does not waive section 28(2); remaining high risk requires professional escalation and prior Commission consultation.",rr,{**target,"risk":risk})
        if any(f["residual_level"]=="high" for f in riskrows):
            consultations=scoped("dpia_consultation")
            ok=matched and complete(consultations,FIELDS["dpia_consultation"]) and consistent(consultations,FIELDS["dpia_consultation"]) and all(f["submitted_on"]<rows[0]["processing_starts_on"] and f["outcome"]=="responded" for f in consultations)
            emit("prior_consultation","recorded_requires_legal_review" if ok else "escalation_required","Record submission and response evidence before processing. A receipt, response or internal acceptance does not automatically clear continuing high risk or authorise launch.",consultations,target)
    emit("operation","evidenced" if findings and all(f["status"]=="evidenced" for f in findings) else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown",
        "Only the selected C03 requirement is checked. Findings need independent human run review; legal applicability and launch authority remain separate.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings if f["check"]!="operation" and f["status"]!="evidenced"]


def resolution(task,baseline,snapshot):
    keys=("entity","application","environment","start","end","control","requirement_key")
    if any(baseline["case"][k]!=snapshot["case"][k] for k in keys): return False,"Retest the same C03 requirement, scope and period."
    role=baseline["case"]["requirement_key"]
    if any(baseline["regulatory_basis"][role][k]!=snapshot["regulatory_basis"][role][k] for k in ("id","edition_sha256")): return False,"Review a changed source edition before retesting."
    identities={"processing_activity":("activity",),"processing_change":("activity","change","processing_starts_on"),"dpia_risk":("activity","change","risk")}
    protected={"processing_activity":("name","purposes","data_categories","data_subjects"),
        "processing_change":("nature","scope","context","purposes","processing_role"),"dpia_risk":("dpia_ref","harm")}
    for kind,fields in identities.items():
        values=lambda fs:{tuple(f[k] for k in fields) for f in fs if f["kind"]==kind}
        if not values(baseline["facts"])<=values(snapshot["facts"]): return False,"Do not drop or repurpose activities, changes, launch dates or known risks to hide a gap."
        for old in (f for f in baseline["facts"] if f["kind"]==kind):
            candidates=[f for f in snapshot["facts"] if f["kind"]==kind and all(f[k]==old[k] for k in fields)]
            if not any(all(not known(old[k]) or old[k]=="uncertain" or f[k]==old[k] for k in protected[kind]) for f in candidates):
                return False,"Preserve known activity/change identities and risk context; missing information may be completed with reviewed evidence."
    for kind,key in (("change_population","change_count"),("dpia_risk_population","risk_count")):
        old=max((f[key] for f in baseline["facts"] if f["kind"]==kind),default=0)
        new=[f[key] for f in snapshot["facts"] if f["kind"]==kind]
        if old and (not new or min(new)<old): return False,"A shrinking population cannot resolve the baseline gap."
    gap=task.gap_snapshot
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Same C03 requirement and target retested; unresolved high risk still requires escalation."
