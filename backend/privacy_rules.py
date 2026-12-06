"""Reviewed C06/C07 evidence workflows, with designation and deadline decisions kept human."""
from collections import defaultdict
from datetime import date, timedelta
from .evidence import Invalid, iso_day
from .assurance_rules import add_months

FIELDS = {
    "privacy_entity":("registered_name","established_on","business_started_on"),
    "privacy_classification":("tier","role","rationale","valid_from","valid_until"),
    "privacy_change":("change","significant","detail"),
    "registration_receipt":("registered_name","tier","registration_id","receipt_type","valid_from","valid_until","status","authority"),
    "registration_change_receipt":("registered_name","change","receipt_ref","status","authority"),
    "privacy_obligation_plan":("audit_period_start","audit_period_end","audit_due_on","filing_due_on","deadline_review","audit_cycle","filing_cycle","deadline_basis"),
    "privacy_audit":("registered_name","audit_period_start","audit_period_end","report_ref","workpapers_ref","audit_scope","auditor","status"),
    "privacy_filing":("audit_period_start","audit_period_end","registered_name","tier","receipt_ref","channel","provider","status","authority"),
    "dpco_credential":("provider","licence_ref","valid_from","valid_until","checked_by","verification_basis"),
    "filing_exception":("approval_ref","approved_by","valid_from","valid_until"),
}
COMMON={"privacy_entity","privacy_classification","privacy_change","registration_receipt"}
KINDS={"C06":COMMON|{"registration_change_receipt"},
       "C07":COMMON|{"privacy_obligation_plan","privacy_audit","privacy_filing","dpco_credential","filing_exception"}}
PREPERIOD=frozenset(FIELDS)-{"privacy_change","registration_change_receipt"}
TIERS=("UHL","EHL","OHL","non_major","exempt","unknown")


def validate(fact,raw,case):
    k=fact["kind"]
    choices={
        "privacy_classification":{"tier":TIERS,"role":("controller","processor","both")},
        "privacy_change":{"significant":("yes","no")},
        "registration_receipt":{"tier":("UHL","EHL","OHL"),"receipt_type":("initial","renewal"),"status":("acknowledged","payment_only","rejected")},
        "registration_change_receipt":{"status":("acknowledged","payment_only","rejected")},
        "privacy_obligation_plan":{"deadline_review":("confirmed","pending"),"audit_cycle":("first","annual"),"filing_cycle":("first","annual")},
        "privacy_audit":{"status":("completed","draft","incomplete")},
        "privacy_filing":{"tier":("UHL","EHL","OHL"),"channel":("dpco_portal","portal","approved_alternative"),"status":("acknowledged","payment_only","rejected")},
    }
    for field,options in choices.get(k,{}).items():
        if fact[field] not in options: raise Invalid(f"{field} must be one of: {', '.join(options)}")
    for field in FIELDS[k]:
        if field in ("valid_from","valid_until","established_on","business_started_on","audit_period_start","audit_period_end","audit_due_on","filing_due_on"):
            if k=="privacy_obligation_plan" and field=="filing_due_on" and fact[field]=="not_required":
                continue
            if k=="registration_receipt" and field=="valid_until" and fact[field]=="not_stated":
                if fact["tier"]=="OHL": raise Invalid("OHL needs an evidenced annual coverage end")
                continue
            iso_day(fact[field])
    for start,end in (("valid_from","valid_until"),("audit_period_start","audit_period_end")):
        if start in fact and fact.get(end)!="not_stated" and fact[start]>fact[end]:
            raise Invalid("Evidence dates are reversed")
    if k=="registration_receipt" and fact["tier"]=="OHL":
        if date.fromisoformat(fact["valid_until"]) >= add_months(date.fromisoformat(fact["valid_from"]),12):
            raise Invalid("OHL annual receipt coverage cannot exceed twelve months")
    if k=="privacy_obligation_plan" and (fact["audit_due_on"]<fact["audit_period_end"] or fact["filing_due_on"]!="not_required" and fact["filing_due_on"]<fact["audit_period_end"]):
        raise Invalid("Review the audit/filing period and due dates")
    return fact


def normal(s): return " ".join(s.casefold().split())


def evaluate(control,facts,case):
    from .rules import instant
    groups=defaultdict(list)
    for f in facts: groups[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,evidence,target=None,**extra):
        findings.append(dict(check=check,status=status,message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in evidence})],
            **({"target":target} if target else {}),**extra))
    def day(f): return instant(f["at"]).astimezone(instant(case["end"]+"T00:00:00+01:00").tzinfo).date().isoformat()
    entities=groups["privacy_entity"]
    identity={tuple(f[k] for k in FIELDS["privacy_entity"]) for f in entities}
    entity_ok=len(identity)==1 and all(normal(f["registered_name"])==normal(case["entity"]) and
        f["established_on"]<=case["end"] and f["business_started_on"]<=case["end"] for f in entities)
    emit("entity","evidenced" if entity_ok else "conflict" if entities else "unknown",
         "Confirm the assessed legal entity, establishment date and actual business commencement; a partner's registration cannot substitute.",entities)
    classes=groups["privacy_classification"]
    valid=[f for f in classes if f["valid_from"]<=case["start"] and f["valid_until"]>=case["end"]]
    keys={(f["tier"],f["role"],f["rationale"],f["valid_from"],f["valid_until"]) for f in classes}
    changes=[f for f in groups["privacy_change"] if f["significant"]=="yes"]
    reviewed_after_change=not changes or bool(valid) and min(instant(f["at"]) for f in valid)>=max(instant(f["at"]) for f in changes)
    classified=entity_ok and len(keys)==1 and len(valid)==len(classes) and bool(valid) and valid[0]["tier"]!="unknown" and reviewed_after_change
    tier=valid[0]["tier"] if classified else "unknown"
    emit("designation","evidenced" if classified else "conflict" if len(keys)>1 else "unknown",
         "Use a reasoned, period-specific controller/processor designation. Reopen it after significant changes; do not infer a tier from customer counts or a fintech name.",classes+changes)
    emit("applicability","pending_legal_review","Source publication and fact review do not approve legal designation, exemptions or deadline interpretation.",classes)

    def registration(renewal=False):
        rows=groups["registration_receipt"]
        foreign=[f for f in rows if normal(f["registered_name"])!=normal(case["entity"]) or normal(f["authority"])!="ndpc" or tier!="unknown" and f["tier"]!=tier]
        eligible=[f for f in rows if f["status"]=="acknowledged" and normal(f["authority"])=="ndpc" and normal(f["registered_name"])==normal(case["entity"]) and f["tier"]==tier
            and f["valid_from"]<=case["start"] and (f["valid_until"]=="not_stated" or f["valid_until"]>=case["end"])
            and day(f)<=case["end"] and (not renewal or f["receipt_type"]=="renewal")]
        # A receipt observed before the coverage starts may be an advance renewal.
        status="conflict" if foreign or len({f["registration_id"] for f in eligible})>1 else "evidenced" if eligible and classified else "observed_gap" if any(f["status"]=="rejected" for f in rows) else "unknown"
        return status,rows,eligible

    if control=="C06":
        if tier in ("non_major","exempt"):
            emit("registration","not_required_candidate","The supplied designation proposes an exclusion/exemption; obtain human legal confirmation rather than automatically declaring compliance.",classes)
            complete=False
        else:
            status,rows,_=registration()
            emit("registration",status,"Match an NDPC acknowledgement to this entity, tier and period. Payment evidence alone does not verify registration. UHL/EHL registration is not automatically renewed annually; OHL needs annual coverage.",rows)
            complete=classified and status=="evidenced"
        ids={c["change"] for c in changes}
        orphan=[f for f in groups["registration_change_receipt"] if f["change"] not in ids]
        if orphan:
            complete=False
            emit("change_reconciliation","conflict","Match each change acknowledgement to an evidenced significant change.",orphan)
        for cid in sorted(ids):
            source=[f for f in changes if f["change"]==cid]
            receipts=[f for f in groups["registration_change_receipt"] if f["change"]==cid]
            usable=[f for f in receipts if f["status"]=="acknowledged" and normal(f["authority"])=="ndpc" and normal(f["registered_name"])==normal(case["entity"])
                    and instant(f["at"])>=max(instant(c["at"]) for c in source)]
            conflict=len({(c["at"],c["detail"]) for c in source})!=1 or any(normal(f["registered_name"])!=normal(case["entity"]) or normal(f["authority"])!="ndpc" for f in receipts)
            late=usable and min(date.fromisoformat(day(f)) for f in usable)>date.fromisoformat(day(source[0]))+timedelta(days=60)
            status="conflict" if conflict else "observed_gap" if late else "evidenced" if usable else "unknown"
            emit("change_notification",status,"Trace the significant registration change to its acknowledgement and the source's 60-day interval. Missing receipt is unverified notification, not proof it was never sent.",source+receipts,{"change":cid})
            complete=complete and status=="evidenced"
    else:
        plans=groups["privacy_obligation_plan"]
        pkeys={tuple(f[k] for k in FIELDS["privacy_obligation_plan"]) for f in plans}
        plan=plans[0] if len(pkeys)==1 else None
        emit("obligation_plan","evidenced" if plan else "conflict" if plans else "unknown",
             "Review the audit period, first/annual route and current deadline directions. Audit completion, CAR and OHL renewal are separate obligations.",plans)
        complete=classified and bool(plan)
        audits=groups["privacy_audit"]
        matching=[f for f in audits if plan and (f["audit_period_start"],f["audit_period_end"])==(plan["audit_period_start"],plan["audit_period_end"])]
        finished=[f for f in matching if f["status"]=="completed" and day(f)>=f["audit_period_end"]]
        conflict=len({(f["report_ref"],f["status"]) for f in matching})>1 or any(normal(f["registered_name"])!=normal(case["entity"]) for f in audits)
        status="conflict" if conflict else "evidenced" if finished and entity_ok else "observed_gap" if matching and any(f["status"]=="incomplete" for f in matching) else "unknown"
        emit("audit_completion",status,"Obtain the completed, attributable audit and workpaper reference for the exact reporting period. A filing receipt does not demonstrate an audit was completed.",audits+plans)
        complete=complete and status=="evidenced"
        obligations=groups["privacy_filing"]
        reg_status,renewals,renewed=registration(renewal=True)
        route="ohl_renewal" if tier=="OHL" and reg_status=="evidenced" else "not_required_candidate" if tier in ("non_major","exempt") else "car"
        if route=="ohl_renewal":
            filing_status="evidenced"
            used=renewed
            emit("filing","evidenced","OHL annual renewal is supported: do not demand annual CAR for this renewed route. Audit completion is still assessed separately.",renewals,route=route)
        elif route=="not_required_candidate":
            filing_status="not_required_candidate"; used=[]
            emit("filing",filing_status,"The designation proposes no major-importance annual CAR route; legal review remains pending. The general audit workflow still needs evidence.",classes,route=route)
            complete=False
        else:
            foreign=[f for f in obligations if normal(f["registered_name"])!=normal(case["entity"]) or normal(f["authority"])!="ndpc" or tier!="unknown" and f["tier"]!=tier]
            matched=[f for f in obligations if plan and f["tier"]==tier and normal(f["registered_name"])==normal(case["entity"]) and
                     (f["audit_period_start"],f["audit_period_end"])==(plan["audit_period_start"],plan["audit_period_end"])]
            used=[]
            for f in matched:
                credentials=[d for d in groups["dpco_credential"] if d["provider"]==f["provider"] and d["valid_from"]<=day(f)<=d["valid_until"]]
                exception=[d for d in groups["filing_exception"] if normal(d["approved_by"])=="ndpc" and d["valid_from"]<=day(f)<=d["valid_until"]]
                allowed=(f["channel"]=="dpco_portal" and bool(credentials) or f["channel"]=="approved_alternative" and bool(exception)
                         or tier=="OHL" and f["channel"]=="portal")
                if f["status"]=="acknowledged" and normal(f["authority"])=="ndpc" and allowed and day(f)>=f["audit_period_end"]: used.append(f)
            filing_status="conflict" if foreign or len({f["receipt_ref"] for f in used})>1 else "evidenced" if used and classified else "observed_gap" if any(f["status"]=="rejected" for f in matched) else "unknown"
            emit("filing",filing_status,"Match the NDPC acknowledgement to this entity, tier and audit period. For UHL/EHL, verify the filing DPCO's dated licence evidence or an explicit NDPC-approved alternative; a partner grant or payment receipt is insufficient.",obligations+groups["dpco_credential"]+groups["filing_exception"],route=route)
        complete=complete and filing_status=="evidenced"
        deadline_confirmed=bool(plan) and plan["deadline_review"]=="confirmed" and entity_ok
        clocks={}
        if entity_ok:
            clocks["nominal_first_audit_due"]=add_months(date.fromisoformat(entities[0]["business_started_on"]),15).isoformat()
            clocks["nominal_first_post_act_car_due"]=add_months(date.fromisoformat(entities[0]["established_on"]),15).isoformat() if entities[0]["established_on"]>"2023-06-12" else None
        for check,records,field in (("audit_timing",finished,"audit_due_on"),("filing_timing",used,"filing_due_on")):
            if check=="filing_timing" and route=="not_required_candidate":
                emit(check,"not_required_candidate","No filing clock is automatically assigned to the proposed non-major/exempt route; legal review remains pending.",classes)
                continue
            status="unknown"
            if deadline_confirmed and records and plan[field]!="not_required":
                status="evidenced" if min(day(f) for f in records)<=plan[field] else "observed_gap"
            emit(check,status,"Compare the evidenced date with the explicitly reviewed schedule, including first-cycle rules and any current directions/extensions. This is not an automatic finding of statutory lateness.",records+plans,nominal_clocks=clocks,deadline_basis="human_reviewed_schedule" if deadline_confirmed else "pending_deadline_review")
            complete=complete and status=="evidenced"
    emit("operation","evidenced" if complete else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown",
         "Only the supplied, reviewed workflow evidence is assessed; legal applicability, designation, audit quality and deadline interpretation remain under human review.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{}))
            for f in findings if f["check"] not in ("applicability","operation") and f["status"] not in ("evidenced","not_required_candidate")]


def resolution(task,baseline,snapshot):
    from .rules import instant
    if any(snapshot["case"][k]!=baseline["case"][k] for k in ("start","end","control","entity","application","environment")):
        return False,"Retest the same registration/audit scope and period; a new period cannot erase a historical workflow gap."
    required={"privacy_obligation_plan":tuple(k for k in FIELDS["privacy_obligation_plan"] if k!="deadline_review"),
              "privacy_change":("change","significant","detail","at")}
    if any(f["check"]=="entity" and f["status"]=="evidenced" for f in baseline["findings"]):
        required["privacy_entity"]=FIELDS["privacy_entity"]
    for kind,keys in required.items():
        signatures=lambda fs:{tuple(instant(f[k]) if k=="at" else f[k] for k in keys) for f in fs if f["kind"]==kind}
        if not signatures(baseline["facts"])<=signatures(snapshot["facts"]):
            return False,"Retain baseline entity, designation, reviewed schedule and significant change identity; do not hide a gap by changing the route or deadline."
    known={(f["tier"],f["role"]) for f in baseline["facts"] if f["kind"]=="privacy_classification" and f["tier"]!="unknown"}
    new={(f["tier"],f["role"]) for f in snapshot["facts"] if f["kind"]=="privacy_classification"}
    if not known<=new: return False,"Do not change a known designation to bypass the baseline filing/registration route."
    gap=task.gap_snapshot
    rows=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    return bool(rows) and all(f["status"]=="evidenced" for f in rows),"The same scoped workflow check is supported; historical snapshots and pending legal review remain."
