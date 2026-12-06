"""Customer recovery/assurance evidence; never platform restore execution or certification."""
from collections import defaultdict
from .evidence import Invalid, iso_day
from .security_rules import known, day

REQUIREMENTS={"C12":{"recovery_design","recovery_exercise"},"C27":{"backup_coverage","assurance_review"}}
COMMON={"continuity_scope","continuity_population","continuity_service","continuity_component"}
FIELDS={
    "continuity_scope":("owner","scope_basis","basis_type"),
    "continuity_population":("scope_basis",),
    "continuity_service":("service","criticality","owner"),
    "continuity_component":("service","component","role","location"),
    "recovery_plan":("service","plan_ref","approved_by","approved_on","review_due_on","valid_from","valid_until"),
    "recovery_plan_component":("service","component","plan_ref","strategy"),
    "recovery_schedule":("service","window_start","window_end","basis","reviewed_by"),
    "recovery_exercise":("service","exercise","plan_ref","exercise_kind","status","started_at","completed_at","executor","result_ref"),
    "recovery_component_result":("service","exercise","component","state","recovered_at","checked_at","checker","evidence_ref"),
    "recovery_issue":("service","exercise","issue","severity","detail"),
    "recovery_issue_fix":("service","exercise","issue","ticket","verification_ref","verified_by","result","checked_at"),
    "backup_policy":("service","component","policy_ref","requirement","retention_basis","reviewed_by","reviewed_on","valid_from","valid_until"),
    "backup_observation":("service","component","policy_ref","snapshot","completed_at","observed_at","result","monitor_ref"),
    "backup_restore_check":("service","component","snapshot","checked_at","restore_result","integrity_result","checker","check_ref"),
    "assurance_engagement":("service","engagement","framework","criteria_ref","required_kind","assessor_requirement","period_start","period_end","reviewed_by","reviewed_on","scope_basis"),
    "continuity_assurance_report":("service","engagement","report","report_kind","system_ref","assessor","assessor_role","report_ref","period_start","period_end","as_of_on","issued_on","reviewed_by","reviewed_on","review_result","exclusions"),
    "assurance_component_coverage":("service","engagement","report","component","coverage","rationale"),
    "assurance_exception":("service","engagement","report","exception","owner","detail"),
    "assurance_exception_followup":("service","engagement","report","exception","result","checked_on","reviewer","evidence_ref"),
}
PLAN={"recovery_plan","recovery_plan_component"}
EXERCISE={"recovery_schedule","recovery_exercise","recovery_component_result","recovery_issue","recovery_issue_fix"}
BACKUP={"backup_policy","backup_observation","backup_restore_check"}
ASSURANCE={"assurance_engagement","continuity_assurance_report","assurance_component_coverage","assurance_exception","assurance_exception_followup"}
KINDS={"C12":COMMON|PLAN|EXERCISE,"C27":COMMON|BACKUP|ASSURANCE}
FOCUS={"recovery_design":COMMON|PLAN,"recovery_exercise":COMMON|PLAN|EXERCISE,"backup_coverage":COMMON|BACKUP,"assurance_review":COMMON|ASSURANCE}
COUNTS={"continuity_population":("service_count",),"continuity_service":("component_count",),
    "recovery_plan":("rto_minutes","rpo_minutes"),"recovery_schedule":("exercise_count",),
    "recovery_exercise":("measured_loss_minutes","issue_count"),"backup_policy":("max_age_minutes",),"continuity_assurance_report":("exception_count",)}
CHOICES={"basis_type":{"ndpa_supporting","voluntary","contractual","uncertain"},"role":{"primary","backup","dependency"},
    "strategy":{"restore","failover","manual"},"exercise_kind":{"restore","failover","tabletop"},
    "status":{"completed","failed","partial"},"state":{"recovered","not_recovered","uncertain"},
    "severity":{"high","medium","low"},"requirement":{"required","not_required","uncertain"},
    "restore_result":{"restored","failed","uncertain"},"integrity_result":{"matched","mismatch","uncertain"},
    "required_kind":{"design_as_of","operating_period"},"report_kind":{"design_as_of","operating_period"},
    "assessor_requirement":{"independent","internal_acceptable","uncertain"},"assessor_role":{"independent","internal","unknown"},
    "coverage":{"included","excluded","uncertain"},"review_result":{"supported","gaps","uncertain"}}


def validate(fact,raw,case):
    from .rules import instant
    kind=fact["kind"]
    if kind not in FOCUS[case["requirement_key"]]: raise Invalid("Keep recovery design/exercise, backup coverage and assurance review in separate requirements")
    for field in FIELDS[kind]:
        if field in CHOICES and fact[field] not in CHOICES[field]: raise Invalid("Invalid "+field)
    if kind=="continuity_scope" and fact["basis_type"] not in ({"ndpa_supporting","uncertain"} if case["control"]=="C12" else {"voluntary","contractual","uncertain"}):
        raise Invalid("C12 uses the supporting NDPA slice; C27 requires an explicit voluntary/contractual baseline")
    if "result" in fact:
        choices={"successful","failed","uncertain"} if kind=="backup_observation" else {"resolved","still_present","uncertain"}
        if fact["result"] not in choices: raise Invalid("Invalid result")
    for field in COUNTS.get(kind,()):
        value=raw.get(field)
        if isinstance(value,str) and value.isascii() and value.isdigit(): value=int(value)
        maximum=5256000 if field in {"rto_minutes","rpo_minutes","measured_loss_minutes","max_age_minutes"} else 5000
        if type(value) is not int or not 0<=value<=maximum: raise Invalid("Confirm a bounded nonnegative integer "+field)
        fact[field]=value
    for field in ("approved_on","review_due_on","reviewed_on","valid_from","valid_until","window_start","window_end","period_start","period_end","as_of_on","issued_on","checked_on"):
        if field not in fact: continue
        if field=="as_of_on" and fact[field]=="not_applicable" and fact.get("report_kind")=="operating_period": continue
        iso_day(fact[field])
        if field in {"approved_on","reviewed_on","as_of_on","issued_on","checked_on"} and fact[field]>day(fact): raise Invalid("Event date is later than its observation")
    for a,b in (("valid_from","valid_until"),("window_start","window_end"),("period_start","period_end")):
        if a in fact and b in fact and fact[a]>fact[b]: raise Invalid("Reversed coverage dates")
    for field in ("started_at","completed_at","checked_at","observed_at","recovered_at"):
        if field not in fact or field=="recovered_at" and fact[field]=="not_recovered": continue
        if instant(fact[field])>instant(fact["at"]): raise Invalid("Source event timestamp is later than its observation")
    if kind=="recovery_component_result":
        if (fact["state"]=="recovered")!=(fact["recovered_at"]!="not_recovered"): raise Invalid("Recovered states require recovered_at; other states use not_recovered")
        if fact["state"]=="recovered" and instant(fact["recovered_at"])>instant(fact["checked_at"]): raise Invalid("Recovery follows its verification")
    if kind=="recovery_exercise" and instant(fact["started_at"])>instant(fact["completed_at"]): raise Invalid("Exercise completion precedes start")
    if kind=="backup_observation" and instant(fact["completed_at"])>instant(fact["observed_at"]): raise Invalid("Backup completion follows monitoring observation")
    if kind=="backup_observation" and not case["start"]<=day(dict(at=fact["observed_at"]))<=case["end"]:
        raise Invalid("Monitoring observation is outside the selected assessment window")
    return fact


def evaluate(control,facts,case):
    from .rules import instant
    g=defaultdict(list)
    for f in facts: g[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,rows,target=None,**extra):
        findings.append(dict(check=check,status=status,message=message,citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],**({"target":target} if target else {}),**extra))
    def unique(rows,fields): return len({tuple(f[k] for k in fields) for f in rows})==1
    def latest(rows,fields,clock="at"):
        if not rows: return [],False
        effective=lambda f:f[clock] if clock.endswith("_on") else instant(f[clock])
        stamp=max(effective(f) for f in rows); selected=[f for f in rows if effective(f)==stamp]
        return selected,not unique(selected,fields)
    def text(row,fields): return all(known(row[k]) for k in fields)
    def matching(kind,**keys): return [f for f in g[kind] if all(f.get(k)==v for k,v in keys.items())]
    scope=g["continuity_scope"]
    scope_ok=bool(scope) and unique(scope,FIELDS["continuity_scope"]) and all(text(f,("owner","scope_basis")) and f["basis_type"]!="uncertain" for f in scope)
    emit("continuity_scope","evidenced" if scope_ok else "unknown","Confirm the named customer service boundary and supporting/voluntary engagement basis. Legal applicability remains pending; publisher context is not certification or licensed clause validation.",scope)
    services=g["continuity_service"]; names={f["service"] for f in services}; pops=g["continuity_population"]
    population=bool(names) and {p["service_count"] for p in pops}=={len(names)} and len({instant(p["at"]) for p in pops})==1 and all(known(p["scope_basis"]) for p in pops)
    population=population and all(instant(f["at"])==instant(pops[0]["at"]) for f in services)
    emit("population","evidenced" if population else "unknown","Reconcile one dated selected service population and component inventory. A sample or zero population cannot establish service-wide recovery/assurance.",pops+services)
    complete=scope_ok and population
    all_components={(f["service"],f["component"]) for f in g["continuity_component"]}
    orphan=[f for kind in KINDS[control]-COMMON for f in g[kind] if f.get("service") not in names or "component" in f and (f["service"],f["component"]) not in all_components]
    orphan += [f for f in g["continuity_component"] if f["service"] not in names]
    if orphan: emit("population_reconciliation","conflict","Reconcile orphan service/component records with the declared inventory.",orphan)
    complete=complete and not orphan
    for sid in sorted(names):
        target=dict(service=sid); service=matching("continuity_service",service=sid); components=matching("continuity_component",service=sid)
        ids={f["component"] for f in components}
        inventory=unique(service,FIELDS["continuity_service"]+("component_count",)) and all(text(f,("owner","criticality")) for f in service) and bool(ids) and {f["component_count"] for f in service}=={len(ids)}
        inventory=inventory and all(instant(f["at"])==instant(service[0]["at"]) for f in components)
        inventory=inventory and all(unique([f for f in components if f["component"]==cid],FIELDS["continuity_component"]) and all(text(f,("location",)) for f in components if f["component"]==cid) for cid in ids)
        emit("service_inventory","evidenced" if inventory else "unknown","Reconcile the critical service, owner and every declared primary/backup/dependency component.",service+components,target)
        complete=complete and inventory
        if control=="C12":
            plans=matching("recovery_plan",service=sid); selected,bad=latest(plans,FIELDS["recovery_plan"]+COUNTS["recovery_plan"]); plan=selected[0] if selected else None
            bad=bad or any(not unique([f for f in plans if f["plan_ref"]==ref],("rto_minutes","rpo_minutes","valid_from","valid_until")) for ref in {f["plan_ref"] for f in plans})
            strategies=matching("recovery_plan_component",service=sid)
            design=bool(plan and not bad and text(plan,("plan_ref","approved_by")) and plan["approved_on"]<=day(plan)<=plan["review_due_on"] and plan["valid_from"]<=case["start"] and plan["valid_until"]>=case["end"])
            design=design and {f["component"] for f in strategies}==ids and all(f["plan_ref"]==plan["plan_ref"] for f in strategies) and all(unique([f for f in strategies if f["component"]==cid],FIELDS["recovery_plan_component"]) for cid in ids)
            emit("recovery_plan","conflict" if bad else "evidenced" if design else "unknown","Require a named approved plan, customer RTO/RPO objectives and a strategy for every component. Design is not a performed restore or a statutory recovery deadline.",plans+strategies,target)
            complete=complete and design
            if case["requirement_key"]=="recovery_design": continue
            schedule=matching("recovery_schedule",service=sid); exercises=matching("recovery_exercise",service=sid); exercise_ids={f["exercise"] for f in exercises}
            scheduled=bool(schedule and unique(schedule,FIELDS["recovery_schedule"]+COUNTS["recovery_schedule"]) and {f["exercise_count"] for f in schedule}=={len(exercise_ids)} and exercise_ids and all(text(f,("basis","reviewed_by")) and f["window_start"]==case["start"] and f["window_end"]==case["end"] for f in schedule))
            emit("exercise_population","evidenced" if scheduled else "unknown","Reconcile the customer-reviewed exercise window and full selected exercise count; no universal cadence is imposed.",schedule+exercises,target)
            complete=complete and scheduled
            extra=[f for kind in EXERCISE-{"recovery_exercise","recovery_schedule"} for f in matching(kind,service=sid) if f["exercise"] not in exercise_ids]
            if extra: emit("population_reconciliation","conflict","Child observations or issues refer to an undeclared exercise.",extra,target); complete=False
            for eid in sorted(exercise_ids):
                source=matching("recovery_exercise",service=sid,exercise=eid); exercise=source[0]; et=dict(service=sid,exercise=eid)
                consistent=unique(source,FIELDS["recovery_exercise"]+COUNTS["recovery_exercise"])
                observations=matching("recovery_component_result",service=sid,exercise=eid)
                results=[]; bad_component=False
                for cid in sorted(ids):
                    candidates,conflict=latest([f for f in observations if f["component"]==cid],FIELDS["recovery_component_result"],"checked_at")
                    if conflict: bad_component=True
                    if candidates: results.append(candidates[0])
                start,end=instant(exercise["started_at"]),instant(exercise["completed_at"])
                in_period=case["start"]<=day(dict(at=exercise["started_at"]))<=day(dict(at=exercise["completed_at"]))<=case["end"]
                scope_match=bool(design and exercise["plan_ref"]==plan["plan_ref"] and plan["approved_on"]<=day(dict(at=exercise["started_at"])) and plan["review_due_on"]>=day(dict(at=exercise["completed_at"])) and text(exercise,("executor","result_ref")) and in_period)
                recovered=len(results)==len(ids) and all(f["state"]=="recovered" and instant(f["recovered_at"])>=start and text(f,("checker","evidence_ref")) for f in results)
                finish=max([end]+[instant(f["recovered_at"]) for f in results if f["state"]=="recovered"])
                measured=(finish-start).total_seconds()
                scope_match=bool(scope_match and plan["review_due_on"]>=day(dict(at=finish.isoformat())))
                technical=scope_match and exercise["exercise_kind"]!="tabletop" and exercise["status"]=="completed" and recovered
                explicit_failure=scope_match and exercise["exercise_kind"]!="tabletop" and (exercise["status"]=="failed" or any(f["state"]=="not_recovered" for f in results))
                emit("recovery_result","conflict" if not consistent or bad_component else "observed_gap" if explicit_failure else "evidenced" if technical else "unknown","Require a performed restore/failover and corroborated recovery for every component. A tabletop or a single recovered component cannot establish service recovery.",source+observations,et)
                objective_ok=bool(technical and measured<=plan["rto_minutes"]*60 and exercise["measured_loss_minutes"]<=plan["rpo_minutes"])
                emit("recovery_objectives","evidenced" if objective_ok and consistent and not bad_component else "observed_gap" if technical and consistent and not bad_component else "unknown","Compare precise elapsed time through the last recovered component and evidenced data loss against the original approved customer RTO/RPO. No minute rounding or legal deadline is inferred.",plans+source+observations,et,measured_recovery_seconds=measured if technical and consistent and not bad_component and inventory else None)
                issues=matching("recovery_issue",service=sid,exercise=eid); issue_ids={f["issue"] for f in issues}
                fixes=matching("recovery_issue_fix",service=sid,exercise=eid)
                issue_ok=exercise["issue_count"]==len(issue_ids) and not any(f["issue"] not in issue_ids for f in fixes)
                for iid in issue_ids:
                    original=[f for f in issues if f["issue"]==iid]; checked=[f for f in fixes if f["issue"]==iid and instant(f["checked_at"])>=max(instant(r["at"]) for r in original)]
                    current,bad_fix=latest(checked,FIELDS["recovery_issue_fix"],"checked_at")
                    issue_ok=issue_ok and unique(original,FIELDS["recovery_issue"]) and bool(current) and not bad_fix and current[0]["result"]=="resolved" and text(current[0],("ticket","verification_ref","verified_by"))
                emit("exercise_followup","evidenced" if issue_ok else "unknown","Reconcile declared issues and trace each through dated verification; a closed change ticket alone is insufficient.",source+issues+fixes,et)
                complete=complete and technical and objective_ok and consistent and not bad_component and issue_ok
        elif case["requirement_key"]=="backup_coverage":
            for cid in sorted(ids):
                ct=dict(service=sid,component=cid); policies=matching("backup_policy",**ct); selected,bad=latest(policies,FIELDS["backup_policy"]+COUNTS["backup_policy"]); policy=selected[0] if selected else None
                bad=bad or any(not unique([f for f in policies if f["policy_ref"]==ref],("requirement","max_age_minutes","valid_from","valid_until")) for ref in {f["policy_ref"] for f in policies})
                reviewed=bool(policy and not bad and text(policy,("policy_ref","retention_basis","reviewed_by")) and policy["valid_from"]<=case["start"] and policy["valid_until"]>=case["end"])
                emit("backup_policy","conflict" if bad else "evidenced" if reviewed and policy["requirement"]=="required" else "not_required_candidate" if reviewed and policy["requirement"]=="not_required" else "unknown","Require reviewed per-component backup need, customer age objective and retention basis. An exclusion is only a candidate for human review.",policies,ct)
                observations=matching("backup_observation",**ct); current,bad_observation=latest(observations,FIELDS["backup_observation"],"observed_at"); observation=current[0] if current else None
                snapshot_conflict=any(not unique([f for f in observations if f["snapshot"]==snap],("snapshot","completed_at","result","policy_ref")) for snap in {f["snapshot"] for f in observations})
                age=(instant(observation["observed_at"])-instant(observation["completed_at"])).total_seconds() if observation else None
                captured=bool(reviewed and policy["requirement"]=="required" and observation and observation["policy_ref"]==policy["policy_ref"] and text(observation,("snapshot","monitor_ref")))
                recent=captured and observation["result"]=="successful" and age<=policy["max_age_minutes"]*60
                emit("backup_observation","conflict" if bad_observation or snapshot_conflict else "evidenced" if recent else "observed_gap" if captured and (observation["result"]=="failed" or age>policy["max_age_minutes"]*60) else "unknown","Require a matching successful identified backup and monitoring observation within the reviewed customer age objective. Job success alone does not establish restore usability.",policies+observations,ct,observed_age_seconds=age)
                checks=matching("backup_restore_check",**ct); selected=[f for f in checks if observation and f["snapshot"]==observation["snapshot"] and instant(f["checked_at"])>=instant(observation["completed_at"])]; tested,bad_test=latest(selected,FIELDS["backup_restore_check"],"checked_at")
                usable=bool(recent and tested and tested[0]["restore_result"]=="restored" and tested[0]["integrity_result"]=="matched" and text(tested[0],("checker","check_ref")))
                emit("backup_usability","conflict" if bad_test else "evidenced" if usable else "observed_gap" if tested and captured and (tested[0]["restore_result"]=="failed" or tested[0]["integrity_result"]=="mismatch") else "unknown","Corroborate restore and integrity of the exact backup snapshot; a different snapshot or successful backup job is not a restore test.",observations+checks,ct)
                complete=complete and recent and usable and not bad and not bad_observation and not snapshot_conflict and not bad_test
        else:
            engagements=matching("assurance_engagement",service=sid); engagement_ids={f["engagement"] for f in engagements}
            if not engagement_ids: emit("assurance_engagement","unknown","Identify the explicitly selected voluntary/contractual engagement, criteria, scope, report type and period.",[],target); complete=False
            extra=[f for kind in ASSURANCE-{"assurance_engagement"} for f in matching(kind,service=sid) if f["engagement"] not in engagement_ids]
            if extra: emit("population_reconciliation","conflict","Assurance rows refer to an undeclared engagement.",extra,target); complete=False
            for eid in sorted(engagement_ids):
                selected=matching("assurance_engagement",service=sid,engagement=eid); engagement=selected[0]; et=dict(service=sid,engagement=eid)
                engaged=unique(selected,FIELDS["assurance_engagement"]) and text(engagement,("framework","criteria_ref","reviewed_by","scope_basis")) and engagement["assessor_requirement"]!="uncertain"
                engaged=engaged and (engagement["period_start"]==engagement["period_end"] if engagement["required_kind"]=="design_as_of" else True)
                engaged=engaged and case["start"]<=engagement["period_start"]<=engagement["period_end"]<=case["end"]
                emit("assurance_engagement","evidenced" if engaged else "unknown","Confirm the chosen engagement and source/criteria reference; no engagement, SOC report or ISO certification is created by this check.",selected,et)
                reports=matching("continuity_assurance_report",service=sid,engagement=eid); report_ids={f["report"] for f in reports}
                if not report_ids: emit("assurance_report","unknown","Obtain the scoped report and named review, including period and exclusions.",[],et); complete=False
                extras=[f for kind in ASSURANCE-{"assurance_engagement","continuity_assurance_report"} for f in matching(kind,service=sid,engagement=eid) if f["report"] not in report_ids]
                if extras: emit("population_reconciliation","conflict","Coverage/exception rows refer to an undeclared report.",extras,et); complete=False
                complete=complete and engaged
                for rid in sorted(report_ids):
                    source=matching("continuity_assurance_report",service=sid,engagement=eid,report=rid); report=source[0]; rt=dict(service=sid,engagement=eid,report=rid)
                    consistent=unique(source,FIELDS["continuity_assurance_report"]+COUNTS["continuity_assurance_report"])
                    period=report["report_kind"]==engagement["required_kind"] and (report["period_start"]==report["period_end"]==report["as_of_on"]==engagement["period_start"]==engagement["period_end"] if engagement["required_kind"]=="design_as_of" else report["period_start"]<=engagement["period_start"] and report["period_end"]>=engagement["period_end"])
                    chronology=report["issued_on"]>= (report["as_of_on"] if report["report_kind"]=="design_as_of" else report["period_end"]) and report["issued_on"]<=report["reviewed_on"]
                    reviewed=engaged and consistent and period and chronology and report["review_result"]=="supported" and text(report,("system_ref","assessor","assessor_role","report_ref","reviewed_by","exclusions")) and (engagement["assessor_requirement"]!="independent" or report["assessor_role"]=="independent")
                    emit("assurance_report","conflict" if not consistent else "evidenced" if reviewed else "unknown","Match the report kind, system, assessor, period, issue/review dates and exclusions to the selected engagement. A design-as-of report cannot establish operating effectiveness over a period.",selected+source,rt)
                    coverage=matching("assurance_component_coverage",**rt)
                    covered={f["component"] for f in coverage}==ids and all(unique([f for f in coverage if f["component"]==cid],FIELDS["assurance_component_coverage"]) and all(f["coverage"]=="included" and known(f["rationale"]) for f in coverage if f["component"]==cid) for cid in ids)
                    emit("assurance_coverage","evidenced" if covered else "unknown","Reconcile every selected service component to explicit report coverage; exclusions and unknown coverage remain open for human judgment.",source+coverage,rt)
                    exceptions=matching("assurance_exception",**rt); exception_ids={f["exception"] for f in exceptions}; followups=matching("assurance_exception_followup",**rt)
                    resolved=report["exception_count"]==len(exception_ids) and not any(f["exception"] not in exception_ids for f in followups)
                    for xid in exception_ids:
                        original=[f for f in exceptions if f["exception"]==xid]; checks=[f for f in followups if f["exception"]==xid and f["checked_on"]>=max(day(r) for r in original) and instant(f["at"])>=max(instant(r["at"]) for r in original)]
                        current,bad=latest(checks,FIELDS["assurance_exception_followup"],"checked_on")
                        resolved=resolved and unique(original,FIELDS["assurance_exception"]) and bool(current) and not bad and current[0]["result"]=="resolved" and text(current[0],("reviewer","evidence_ref"))
                    emit("assurance_followup","evidenced" if resolved else "unknown","Reconcile the exception register and attributable follow-up; a certificate, opinion label or closed ticket alone cannot clear unresolved exceptions.",source+exceptions+followups,rt)
                    complete=complete and reviewed and covered and resolved
    emit("operation","evidenced" if complete else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown","Supports only this requirement, declared population and dated evidence. Legal applicability, licensed standard interpretation and Met remain human decisions; no provider is contacted or customer restore executed.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings if f["check"]!="operation" and f["status"] not in {"evidenced","not_required_candidate"}]


def resolution(task,baseline,snapshot):
    from .rules import instant
    if any(baseline["case"].get(k)!=snapshot["case"].get(k) for k in ("entity","application","environment","control","requirement_key","start","end")):
        return False,"Retest the same customer scope, period and separate continuity requirement."
    immutable={"continuity_service":("service","criticality"),"continuity_component":FIELDS["continuity_component"],
        "recovery_plan":("service","plan_ref","rto_minutes","rpo_minutes","valid_from","valid_until"),
        "recovery_exercise":FIELDS["recovery_exercise"]+COUNTS["recovery_exercise"],"recovery_issue":FIELDS["recovery_issue"],
        "backup_policy":("service","component","policy_ref","requirement","max_age_minutes"),
        "assurance_engagement":FIELDS["assurance_engagement"],
        "continuity_assurance_report":("service","engagement","report","report_kind","system_ref","period_start","period_end","as_of_on","issued_on","exception_count"),
        "assurance_exception":FIELDS["assurance_exception"]}
    for kind,keys in immutable.items():
        values=lambda facts:{tuple(f[k] for k in keys) for f in facts if f["kind"]==kind}
        if not values(baseline["facts"])<=values(snapshot["facts"]): return False,"Retain baseline service/components, original objectives, exercise/report identity, period and exception history. A relaxed objective or different report cannot erase the historical gap."
    old=max((f["service_count"] for f in baseline["facts"] if f["kind"]=="continuity_population"),default=0)
    new=max((f["service_count"] for f in snapshot["facts"] if f["kind"]=="continuity_population"),default=0)
    if new<old: return False,"A smaller population cannot resolve the baseline gap."
    for original in baseline["facts"]:
        if original["kind"]=="backup_policy" and original["requirement"]=="required":
            candidates=[f for f in snapshot["facts"] if f["kind"]=="backup_policy" and (f["service"],f["component"])==(original["service"],original["component"])]
            if candidates:
                latest_at=max(instant(f["at"]) for f in candidates)
                if any(f["requirement"]!="required" or f["max_age_minutes"]>original["max_age_minutes"] for f in candidates if instant(f["at"])==latest_at):
                    return False,"A relaxed backup objective or removed requirement needs separate human reconsideration, not automatic closure."
    for kind,key,identity in (("continuity_service","component_count",("service",)),("recovery_schedule","exercise_count",("service",))):
        for original in (f for f in baseline["facts"] if f["kind"]==kind):
            rows=[f for f in snapshot["facts"] if f["kind"]==kind and all(f[k]==original[k] for k in identity)]
            if not rows or max(f[key] for f in rows)<original[key]: return False,"Do not shrink component/exercise counts to conceal incomplete coverage."
    # Latest records may add proof, but never move their effective observation backwards.
    for kind,clock,identity in (("backup_observation","observed_at",("service","component")),("backup_restore_check","checked_at",("service","component","snapshot")),
        ("recovery_component_result","checked_at",("service","exercise","component")),("recovery_issue_fix","checked_at",("service","exercise","issue"))):
        for original in (f for f in baseline["facts"] if f["kind"]==kind):
            rows=[f for f in snapshot["facts"] if f["kind"]==kind and all(f[k]==original[k] for k in identity)]
            if not rows or max(instant(f[clock]) for f in rows)<instant(original[clock]): return False,"Replacement observation cannot predate the baseline."
    gap=task.gap_snapshot
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Same continuity requirement and target retested; historical failures and pending legal review remain."
