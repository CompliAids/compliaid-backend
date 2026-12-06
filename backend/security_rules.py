"""C10/C26 evidence checks: supporting NDPA security methods, never legal certification."""
from collections import defaultdict
from datetime import timezone, timedelta
from .evidence import Invalid, iso_day

REQUIREMENTS={"C10":{"protection_design","protection_operation"},"C26":{"risk_assessment","risk_treatment"}}
FIELDS={
    "security_scope":("processing_role","owner","scope_basis"),
    "security_population":("scope_basis",),
    "security_asset":("asset","classification","location_kind","owner"),
    "protection_requirement":("asset","measure","requirement","rationale","reviewed_by","reviewed_on","valid_from","valid_until"),
    "protection_configuration":("asset","measure","state","configuration_ref","observed_on"),
    "protection_test":("asset","measure","result","tester","test_ref","checked_on"),
    "risk_population":("scope_basis",),
    "security_risk":("risk","asset","threat","impact","likelihood","owner","identified_on","review_due_on"),
    "risk_assessment":("risk","assessor","reviewed_on","rationale","review_status"),
    "risk_decision":("risk","route","authorised_by","authority_ref","rationale","decided_on","review_due_on","review_status"),
    "risk_action":("risk","action","owner","resource_ref","due_on","status","completed_on","evidence_ref"),
    "risk_verification":("risk","action","verifier","result","checked_on","evidence_ref"),
    "risk_residual":("risk","rating","decision","decided_by","authority_ref","rationale","decided_on","review_due_on"),
}
KINDS={"C10":{"security_scope","security_population","security_asset","protection_requirement","protection_configuration","protection_test"},
       "C26":{"security_scope","risk_population","security_risk","risk_assessment","risk_decision","risk_action","risk_verification","risk_residual"}}
COUNTS={"security_population":"asset_count","security_asset":"measure_count","risk_population":"risk_count","risk_decision":"action_count"}
CHOICES={"processing_role":{"controller","processor","uncertain"},"location_kind":{"store","transport"},
    "requirement":{"required","not_required","uncertain"},"state":{"enabled","disabled","unknown"},
    "result":{"supported","gap","uncertain"},"impact":{"critical","high","medium","low","unknown"},
    "likelihood":{"likely","possible","unlikely","unknown"},"review_status":{"confirmed","uncertain"},
    "route":{"treat","accept","escalate","uncertain"},"status":{"planned","in_progress","completed"},
    "rating":{"critical","high","medium","low","unknown"},"decision":{"accepted","escalated","pending"}}


def known(value): return str(value).strip().casefold() not in {"unknown","not_stated","not_supplied","uncertain","none","not_completed",""}


def day(fact):
    from .rules import instant
    return instant(fact["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()


def validate(fact,raw,case):
    kind=fact["kind"]
    if case["requirement_key"]=="protection_design" and kind in {"protection_configuration","protection_test"}:
        raise Invalid("Operating observations belong to the separate protection_operation requirement")
    if case["requirement_key"]=="risk_assessment" and kind in {"risk_decision","risk_action","risk_verification","risk_residual"}:
        raise Invalid("Treatment and residual decisions belong to the separate risk_treatment requirement")
    for key in FIELDS[kind]:
        if key in CHOICES and fact[key] not in CHOICES[key]: raise Invalid("Invalid "+key)
    if kind in COUNTS:
        key=COUNTS[kind]; value=raw.get(key)
        if isinstance(value,str) and value.isascii() and value.isdigit(): value=int(value)
        if type(value) is not int or not 0<=value<=5000: raise Invalid("Confirm an integer "+key+" from 0 to 5000")
        fact[key]=value
    for key in ("identified_on","review_due_on","reviewed_on","valid_from","valid_until","observed_on","checked_on","decided_on","due_on","completed_on"):
        if key not in fact or key=="completed_on" and fact[key]=="not_completed": continue
        iso_day(fact[key])
        if key in {"identified_on","reviewed_on","observed_on","checked_on","decided_on","completed_on"} and fact[key]>day(fact):
            raise Invalid("Event date is later than its observation")
    if kind=="protection_requirement" and fact["valid_from"]>fact["valid_until"]: raise Invalid("Reversed requirement coverage")
    if kind=="security_risk" and fact["identified_on"]>fact["review_due_on"]: raise Invalid("Risk review predates identification")
    if kind=="risk_action" and (fact["status"]=="completed")!=(fact["completed_on"]!="not_completed"):
        raise Invalid("Completed actions require a completion date; unfinished actions use not_completed")
    return fact


def evaluate(control,facts,case):
    from .rules import instant
    g=defaultdict(list)
    for f in facts: g[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,rows,target=None):
        findings.append(dict(check=check,status=status,message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],
            **({"target":target} if target else {})))
    def latest(rows,keys):
        if not rows: return [],False
        newest=max(instant(f["at"]) for f in rows); current=[f for f in rows if instant(f["at"])==newest]
        return current,len({tuple(f[k] for k in keys) for f in current})>1
    def valid_text(row,keys): return all(known(row[k]) for k in keys)
    scopes=g["security_scope"]
    scope_ok=bool(scopes) and len({(f["processing_role"],f["owner"],f["scope_basis"]) for f in scopes})==1 and all(f["processing_role"]!="uncertain" and valid_text(f,("owner","scope_basis")) for f in scopes)
    emit("security_scope","evidenced" if scope_ok else "conflict" if len({f["processing_role"] for f in scopes})>1 else "unknown","Obtain one named, reviewed processing-role and selected-service boundary. Legal applicability remains separate and pending; SEC, CBN, ISO and NIST routes are not implemented by this supporting NDPA slice.",scopes)
    pop_kind,row_kind,count_field,identifier=("security_population","security_asset","asset_count","asset") if control=="C10" else ("risk_population","security_risk","risk_count","risk")
    pops,rows=g[pop_kind],g[row_kind]; names={r[identifier] for r in rows}
    population=bool(names) and {p[count_field] for p in pops}=={len(names)} and len({instant(p["at"]) for p in pops})==1 and all(known(p["scope_basis"]) for p in pops)
    population=population and all(instant(r["at"])==instant(pops[0]["at"]) for r in rows)
    emit("population","evidenced" if population else "unknown","Reconcile a single dated full selected population, every identifier and its declared count. A zero population or a sample alone does not prove complete operation.",pops+rows)
    complete=scope_ok and population
    if control=="C10":
        pairs={(f["asset"],f["measure"]) for f in g["protection_requirement"]}
        orphan=[f for k in ("protection_requirement","protection_configuration","protection_test") for f in g[k] if f["asset"] not in names or k!="protection_requirement" and (f["asset"],f["measure"]) not in pairs]
        if orphan: emit("population_reconciliation","conflict","Reconcile orphan requirements/configuration/tests with the selected asset and measure.",orphan)
        complete=complete and not orphan; required_count=0
        for asset in sorted(names):
            assets=[f for f in rows if f["asset"]==asset]
            requirements=[f for f in g["protection_requirement"] if f["asset"]==asset]
            measures={f["measure"] for f in requirements}
            asset_ok=len({tuple(f[k] for k in FIELDS["security_asset"]+("measure_count",)) for f in assets})==1 and all(valid_text(f,("owner","classification")) for f in assets)
            design=asset_ok and bool(measures) and {f["measure_count"] for f in assets}=={len(measures)}
            emit("asset_scope","evidenced" if design else "conflict" if not asset_ok else "unknown","Reconcile the store/transport path, data classification, owner and declared measure population.",assets+requirements,{"asset":asset})
            complete=complete and design
            for measure in sorted(measures):
                target=dict(asset=asset,measure=measure)
                source=[f for f in requirements if f["measure"]==measure]
                current,conflict=latest(source,FIELDS["protection_requirement"])
                r=current[0]
                reviewed=not conflict and r["valid_from"]<=case["start"] and r["valid_until"]>=case["end"] and r["reviewed_on"]<=day(r) and valid_text(r,("measure","rationale","reviewed_by"))
                status="conflict" if conflict else "evidenced" if reviewed and r["requirement"]=="required" else "not_required_candidate" if reviewed and r["requirement"]=="not_required" else "unknown"
                emit("protection_requirement",status,"Require a scoped human-reviewed measure and rationale covering this period. No algorithm, universal encryption duty or legal sufficiency is inferred.",source,target)
                complete=complete and status in {"evidenced","not_required_candidate"}
                if r["requirement"]=="required": required_count+=1
                if case["requirement_key"]!="protection_operation" or r["requirement"]=="not_required": continue
                configs=[f for f in g["protection_configuration"] if (f["asset"],f["measure"])==(asset,measure)]
                config,bad_config=latest(configs,FIELDS["protection_configuration"])
                tests=[f for f in g["protection_test"] if (f["asset"],f["measure"])==(asset,measure)]
                selected=[f for f in tests if config and instant(f["at"])>=instant(config[0]["at"]) and f["checked_on"]>=config[0]["observed_on"]]
                tested,bad_test=latest(selected,FIELDS["protection_test"])
                state=config[0]["state"] if config else "unknown"
                outcome=tested[0]["result"] if tested else "uncertain"
                supported=reviewed and r["requirement"]=="required" and state=="enabled" and outcome=="supported" and valid_text(config[0],("configuration_ref",)) and valid_text(tested[0],("tester","test_ref"))
                status="conflict" if bad_config or bad_test else "observed_gap" if reviewed and r["requirement"]=="required" and (state=="disabled" or outcome=="gap") else "evidenced" if supported else "unknown"
                emit("protection_observation",status,"Match the latest scoped configuration to a subsequent attributable test of the same measure. A policy/provider default alone cannot establish operating protection or continuous effectiveness.",source+configs+tests,target)
                complete=complete and status=="evidenced"
        if not required_count: complete=False
    else:
        extras=[f for k in ("risk_assessment","risk_decision","risk_action","risk_verification","risk_residual") for f in g[k] if f["risk"] not in names]
        action_pairs={(f["risk"],f["action"]) for f in g["risk_action"]}
        extras += [f for f in g["risk_verification"] if (f["risk"],f["action"]) not in action_pairs]
        if extras: emit("population_reconciliation","conflict","Reconcile orphan assessments, decisions, actions and verification with the same risk/action.",extras)
        complete=complete and not extras
        for rid in sorted(names):
            source=[f for f in rows if f["risk"]==rid]; risk=source[0]; target=dict(risk=rid)
            identity_ok=len({tuple(f[k] for k in FIELDS["security_risk"]) for f in source})==1
            reviews=[f for f in g["risk_assessment"] if f["risk"]==rid]
            current,conflict=latest(reviews,FIELDS["risk_assessment"])
            review=current[0] if current else None
            assessed=identity_ok and valid_text(risk,("asset","threat","owner","impact","likelihood")) and review and review["review_status"]=="confirmed" and valid_text(review,("assessor","rationale")) and risk["identified_on"]<=review["reviewed_on"]<=risk["review_due_on"] and review["reviewed_on"]<=day(review)<=risk["review_due_on"]
            status="conflict" if conflict or not identity_ok else "evidenced" if assessed else "unknown"
            emit("risk_assessment",status,"Require a dated scoped risk, harm/likelihood rationale, named owner, human review and current customer-defined review date. A risk policy/certificate alone is not a reviewed risk record.",source+reviews,target)
            complete=complete and status=="evidenced"
            if case["requirement_key"]!="risk_treatment": continue
            decisions=[f for f in g["risk_decision"] if f["risk"]==rid]
            selected,bad=latest(decisions,FIELDS["risk_decision"]+("action_count",))
            d=selected[0] if selected else None
            decision_ok=bool(assessed and d and not bad and d["review_status"]=="confirmed" and valid_text(d,("authorised_by","authority_ref","rationale")) and instant(d["at"])>=instant(review["at"]) and review["reviewed_on"]<=d["decided_on"]<=day(d)<=d["review_due_on"])
            actions=[f for f in g["risk_action"] if f["risk"]==rid]; ids={f["action"] for f in actions}
            count_ok=bool(d and d["action_count"]==len(ids) and (bool(ids) if d["route"]=="treat" else not ids if d["route"]=="accept" else False))
            status="conflict" if bad else "evidenced" if decision_ok and count_ok else "unknown"
            emit("risk_decision",status,"Require a named authorised treatment/acceptance decision and reconciled action count. Escalation or uncertain decisions remain open; no universal risk appetite or statutory deadline is imposed.",decisions+actions,target)
            complete=complete and status=="evidenced"
            for aid in sorted(ids):
                same=[f for f in actions if f["action"]==aid]
                current,bad_action=latest(same,FIELDS["risk_action"])
                action=current[0]
                evidence=[f for f in g["risk_verification"] if (f["risk"],f["action"])==(rid,aid)]
                valid=[f for f in evidence if action["status"]=="completed" and f["checked_on"]>=action["completed_on"] and instant(f["at"])>=instant(action["at"])]
                verified,bad_verification=latest(valid,FIELDS["risk_verification"])
                v=verified[0] if verified else None
                action_ok=bool(decision_ok and d["route"]=="treat" and action["status"]=="completed" and instant(action["at"])>=instant(d["at"]) and action["completed_on"]>=d["decided_on"] and valid_text(action,("owner","resource_ref","evidence_ref")) and v and v["result"]=="supported" and valid_text(v,("verifier","evidence_ref")))
                status="conflict" if bad_action or bad_verification else "observed_gap" if v and v["result"]=="gap" else "evidenced" if action_ok else "unknown"
                emit("risk_action",status,"Trace the same action through an assigned/resourced plan, completion evidence and later verification. A closed ticket alone does not prove effective treatment.",decisions+same+evidence,dict(risk=rid,action=aid))
                original_due=min(f["due_on"] for f in same)
                late=action["completed_on"]>original_due if action["status"]=="completed" else day(action)>original_due
                emit("action_timing","unknown" if not decision_ok else "observed_gap" if late else "evidenced","Compare action completion/observation with the original recorded customer due date. Late historical action is retained; this is not a statutory-lateness determination.",same,dict(risk=rid,action=aid))
                complete=complete and status=="evidenced" and not late
            residuals=[f for f in g["risk_residual"] if f["risk"]==rid]
            current,bad_residual=latest(residuals,FIELDS["risk_residual"])
            residual=current[0] if current else None
            last_action=max((f["checked_on"] for f in g["risk_verification"] if f["risk"]==rid),default=d["decided_on"] if d else case["start"])
            last_observation=max((instant(f["at"]) for f in g["risk_verification"] if f["risk"]==rid),default=instant(d["at"]) if d else instant(case["start"]+"T00:00:00+01:00"))
            supported=bool(decision_ok and count_ok and residual and residual["decision"]=="accepted" and instant(residual["at"])>=max(last_observation,instant(d["at"])) and valid_text(residual,("rating","decided_by","authority_ref","rationale")) and max(last_action,d["decided_on"])<=residual["decided_on"]<=day(residual)<=residual["review_due_on"])
            status="conflict" if bad_residual else "evidenced" if supported else "unknown"
            emit("residual_decision",status,"Require the named, authorised residual-risk decision after the decision and action checks. High risk is not automatically acceptable or unacceptable; unresolved/escalated risk stays open for human judgment.",decisions+residuals,target)
            complete=complete and status=="evidenced"
    emit("operation","evidenced" if complete else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown",
        "Supports only this separate requirement, declared population and dated evidence. Full-period effectiveness, legal applicability and Met require independent human review.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings
            if f["check"] not in {"applicability","operation"} and f["status"] not in {"evidenced","not_required_candidate"}]


def resolution(task,baseline,snapshot):
    from .rules import instant
    if any(baseline["case"].get(k)!=snapshot["case"].get(k) for k in ("entity","application","environment","start","end","control","requirement_key")):
        return False,"Retest the same control, requirement and period."
    keys={"security_asset":("asset","classification","location_kind"),"protection_requirement":("asset","measure"),"security_risk":("risk","asset","threat","identified_on"),
          "risk_action":("risk","action","due_on"),"risk_decision":("risk","route","decided_on","review_due_on","action_count")}
    for kind,fields in keys.items():
        signatures=lambda facts:{tuple(f[k] for k in fields) for f in facts if f["kind"]==kind}
        if not signatures(baseline["facts"])<=signatures(snapshot["facts"]): return False,"Retain baseline scope, risk identity, route, action and due dates; do not hide gaps by changing the population or schedule."
    for old in baseline["facts"]:
        if old["kind"]=="risk_decision" and old["route"]!="uncertain":
            if any(f["kind"]=="risk_decision" and f["risk"]==old["risk"] and f["route"]!=old["route"] for f in snapshot["facts"]):
                return False,"A different risk route needs separate human reconsideration, not automatic closure of the original treatment task."
        if old["kind"]=="protection_requirement" and old["requirement"]=="required":
            if any(f["kind"]=="protection_requirement" and (f["asset"],f["measure"])==(old["asset"],old["measure"]) and f["requirement"]!="required" for f in snapshot["facts"]):
                return False,"Do not remove a previously required measure to close its evidence gap."
    for kind,key in COUNTS.items():
        if kind not in {"security_population","risk_population"}: continue
        before=max((f[key] for f in baseline["facts"] if f["kind"]==kind),default=0)
        after=max((f[key] for f in snapshot["facts"] if f["kind"]==kind),default=0)
        if after<before: return False,"A smaller population cannot close the original evidence gap."
    gap=task.gap_snapshot; target=gap.get("target",{})
    if gap["kind"] in {"protection_observation","risk_action","residual_decision"}:
        kinds={"protection_observation":{"protection_configuration","protection_test"},"risk_action":{"risk_action","risk_verification"},"residual_decision":{"risk_residual"}}[gap["kind"]]
        selected=lambda facts:[f for f in facts if f["kind"] in kinds and all(f.get(k)==v for k,v in target.items())]
        old=selected(baseline["facts"]); new=selected(snapshot["facts"])
        if old and (not new or max(instant(f["at"]) for f in new)<max(instant(f["at"]) for f in old)):
            return False,"Replacement observations must not predate the baseline."
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==target]
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Retest the same target; retain historical findings and human legal review."
