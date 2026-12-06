"""C11/1: privacy readiness, exercises and reviewed notification evidence, never auto-filing."""
from collections import defaultdict
from datetime import timedelta, timezone
from .evidence import Invalid, iso_day
from .processing_rules import known
REQUIREMENTS={"privacy_readiness","privacy_exercise","privacy_notification"}

ROUTES={"regulator","data_subject","upstream","authority_escalation"}
FIELDS={
    "response_plan_field":("field","value"),
    "response_plan_approval":("plan_ref","valid_from","valid_until","reviewed_by","reviewed_on","review_due_on"),
    "response_notification_rule":("route","processing_role","applicability","scope_basis","trigger_basis","recipient_basis","clock_basis","timing_basis","decision_owner","reviewed_by","reviewed_on"),
    "response_exercise_population":("scope_basis",),
    "response_exercise":("exercise","event_kind","plan_ref","occurred_on","participants","scenario","detection_ref","containment_ref","recovery_ref","trigger_review_ref","deadline_review_ref","evidence_ref","outcome","reviewed_by","reviewed_on"),
    "response_exercise_issue":("exercise","issue","description","owner","due_on","disposition","action_ref","verification_ref","resolved_on"),
    "privacy_incident_population":("scope_basis",),
    "privacy_incident":("incident","event_kind","processing_role","breach_status","record_ref","affected_scope","categories","subject_estimate","record_estimate","effects","remedial_action","detected_at","aware_at","awareness_basis","reviewed_by","reviewed_on"),
    "privacy_notification_trigger":("incident","route","decision","risk_level","trigger_basis","recipient_set","recipient_basis","reviewed_by","reviewed_on"),
    "privacy_notification_clock":("incident","route","timing_basis","deadline_at","as_of","deadline_rationale","timing_judgment","reviewed_by","reviewed_on"),
    "privacy_notification_receipt":("incident","route","phase","recipient_set","coverage","sent_at","delivery_ref","content_ref","delivery_status","channel","public_basis"),
    "privacy_notification_content":("incident","route","content_ref","nature","contact","consequences","measures","recipient_advice","plain_language","additional_content_basis","assessment","reviewed_by","reviewed_on"),
    "privacy_notification_phase":("incident","route","content_ref","unavailable_information","rationale","owner","followup_due_at","disposition","completion_ref","completed_at","delay_review"),
}
FOCUS={"privacy_readiness":{"response_plan_field","response_plan_approval","response_notification_rule"},
       "privacy_exercise":{"response_plan_field","response_exercise_population","response_exercise","response_exercise_issue"},
       "privacy_notification":{"response_plan_field","privacy_incident_population","privacy_incident","privacy_notification_trigger","privacy_notification_clock","privacy_notification_receipt","privacy_notification_content","privacy_notification_phase"}}
KINDS={"C11":set(FIELDS)}
COUNTS={"response_exercise_population":"exercise_count","response_exercise":"issue_count","privacy_incident_population":"incident_count"}


def validate(fact,raw,case):
    from .rules import instant
    from . import response_inputs
    kind=fact["kind"]
    if kind not in FOCUS[case["requirement_key"]]: raise Invalid("Fact belongs to a different C11 requirement; plans, exercises and actual notifications retain separate decisions")
    if kind=="response_plan_field":
        row=response_inputs.current(case)["input"]
        if fact["field"] not in response_inputs.FIELDS or row.payload["data"].get(fact["field"])!=fact["value"]: raise Invalid("Response-plan facts must match the pinned approved input exactly")
        if not any(r["field"]==fact["field"] and (r["version"],r["locator"])==(fact["version"],fact["locator"]) for r in row.payload["citations"]): raise Invalid("Cite an original approved response-plan field reference")
        if instant(fact["at"])!=instant(case["response_observed_at"]): raise Invalid("Use the pinned reviewer-supplied response-plan observation")
    stamp=instant(fact["at"]); day=stamp.astimezone(timezone(timedelta(hours=1))).date().isoformat()
    for key in ("valid_from","valid_until","review_due_on","reviewed_on","occurred_on","due_on","resolved_on"):
        if key in fact and known(fact[key]): iso_day(fact[key])
    for key in ("reviewed_on","occurred_on","resolved_on"):
        if key in fact and known(fact[key]) and fact[key]>day: raise Invalid("Evidence event is later than its observation")
    for key in ("detected_at","aware_at","deadline_at","as_of","sent_at","followup_due_at","completed_at"):
        if key in fact and known(fact[key]):
            event=instant(fact[key])
            if key not in ("deadline_at","followup_due_at") and event>stamp: raise Invalid("Evidence event is later than its observation")
            if key in ("aware_at","as_of") and not case["start"]<=event.astimezone(timezone(timedelta(hours=1))).date().isoformat()<=case["end"]:
                raise Invalid("Awareness and notification as-of dates must be in the assessed source period; review historical periods separately")
    if "valid_from" in fact and fact["valid_from"]>fact["valid_until"]: raise Invalid("Reversed response-plan coverage")
    if kind in COUNTS:
        key=COUNTS[kind]; count=raw.get(key)
        if isinstance(count,str) and count.isascii() and count.isdigit(): count=int(count)
        if type(count) is not int or not 0<=count<=5000: raise Invalid("Confirm a bounded integer "+key)
        fact[key]=count
    choices={"route":ROUTES,"processing_role":{"controller","processor","uncertain"},"applicability":{"applicable","not_applicable","uncertain"},
        "event_kind":{"actual","tabletop","simulation"},"breach_status":{"confirmed","ruled_out","uncertain"},"outcome":{"completed","partial","uncertain"},
        "decision":{"required","not_required","uncertain"},"risk_level":{"no_risk","risk","high","uncertain"},
        "timing_basis":{"ndpa_40_2_72h","human_interpretation"} if kind=="privacy_notification_clock" else None,
        "timing_judgment":{"supported","gap","uncertain"},"phase":{"initial","update"},"coverage":{"full","partial","unknown"},
        "delivery_status":{"acknowledged","delivered","sent","failed","pending"},"channel":{"direct","public","upstream","regulator","authority"},
        "plain_language":{"confirmed","uncertain","not_applicable"},"assessment":{"supported","phased","incomplete","uncertain"},
        "disposition":{"open","resolved","completed"},"delay_review":{"supported","gap","uncertain"}}
    for key,options in choices.items():
        if options and key in fact and fact[key] not in options: raise Invalid("Invalid "+key)
    if kind=="response_exercise_issue" and fact["disposition"] not in {"open","resolved"}: raise Invalid("Exercise issue disposition must be open or resolved")
    if kind=="privacy_notification_phase" and fact["disposition"] not in {"open","completed"}: raise Invalid("Notification phase disposition must be open or completed")
    return fact


def evaluate(control,facts,case):
    from .rules import instant
    from .response_inputs import FIELDS as PLAN_FIELDS
    groups=defaultdict(list)
    for f in facts: groups[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,rows,target=None,**extra):
        findings.append(dict(check=check,status=status,message=message,citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],**({"target":target} if target else {}),**extra))
    def complete(rows,keys): return bool(rows) and all(all(known(f[k]) for k in keys) for f in rows)
    def stable(rows,keys): return len({tuple(f[k] for k in keys) for f in rows})==1
    focus=case["requirement_key"]
    if focus=="privacy_readiness":
        for field in PLAN_FIELDS:
            rows=[f for f in groups["response_plan_field"] if f["field"]==field]
            ok=complete(rows,("value",)) and (field!="plan_review_date" or all(f["value"]>=case["end"] for f in rows))
            emit("plan_field","evidenced" if ok else "unknown","Obtain the approved, cited response-plan field; a plan is design evidence, not an exercise or notification.",rows,dict(field=field))
        approvals=groups["response_plan_approval"]
        ok=complete(approvals,FIELDS["response_plan_approval"]) and stable(approvals,FIELDS["response_plan_approval"]) and all(f["valid_from"]<=case["start"] and f["valid_until"]>=case["end"] and f["review_due_on"]>=case["end"] for f in approvals)
        emit("plan_approval","evidenced" if ok else "conflict" if approvals and not stable(approvals,FIELDS["response_plan_approval"]) else "unknown","Obtain attributable plan approval and customer-reviewed coverage/review dates. Input approval alone is not an operating-readiness decision.",approvals)
        for route in sorted(ROUTES):
            rows=[f for f in groups["response_notification_rule"] if f["route"]==route]
            ok=complete(rows,FIELDS["response_notification_rule"]) and stable(rows,FIELDS["response_notification_rule"]) and all(f["applicability"]!="uncertain" and f["processing_role"]!="uncertain" for f in rows)
            ok=ok and all(f["applicability"]=="not_applicable" or route=="authority_escalation" or f["processing_role"]==("processor" if route=="upstream" else "controller") for f in rows)
            emit("notification_rule","evidenced" if ok else "conflict" if rows and not stable(rows,FIELDS["response_notification_rule"]) else "unknown","Human-review this route's role, trigger, recipients, awareness/clock basis and timing. No universal 72-hour rule or low-risk subject exemption is inferred.",rows,dict(route=route))
    elif focus=="privacy_exercise":
        exercises=defaultdict(list)
        for f in groups["response_exercise"]: exercises[f["exercise"]].append(f)
        pops=groups["response_exercise_population"]
        ok=complete(pops,("scope_basis",)) and stable(pops,FIELDS["response_exercise_population"]+("exercise_count",)) and pops[0]["exercise_count"]==len(exercises)>0
        emit("exercise_population","evidenced" if ok else "unknown","Confirm the scoped exercise population; no exercises supplied is not proof that readiness was tested.",pops)
        orphans=[f for f in groups["response_exercise_issue"] if f["exercise"] not in exercises]
        if orphans: emit("exercise_reconciliation","conflict","Reconcile findings naming an exercise outside the supplied population.",orphans)
        for eid,rows in sorted(exercises.items()):
            ok=complete(rows,FIELDS["response_exercise"]) and stable(rows,FIELDS["response_exercise"]+("issue_count",)) and all(f["event_kind"] in {"tabletop","simulation"} and f["outcome"]=="completed" and case["start"]<=f["occurred_on"]<=f["reviewed_on"]<=case["end"] for f in rows)
            emit("exercise_performance","evidenced" if ok else "conflict" if not stable(rows,FIELDS["response_exercise"]+("issue_count",)) else "unknown","Require a dated performed tabletop/simulation, participants, detection/containment/recovery evidence and reviewed trigger/deadline checks. An exercise never establishes a real notification.",rows,dict(exercise=eid))
            issues=defaultdict(list)
            for f in groups["response_exercise_issue"]:
                if f["exercise"]==eid: issues[f["issue"]].append(f)
            popok=ok and rows[0]["issue_count"]==len(issues)
            emit("exercise_issue_population","evidenced" if popok else "unknown","Reconcile the explicit exercise issue count, including a confirmed zero result.",rows+[f for fs in issues.values() for f in fs],dict(exercise=eid))
            for iid,entries in sorted(issues.items()):
                good=popok and complete(entries,FIELDS["response_exercise_issue"]) and stable(entries,FIELDS["response_exercise_issue"]) and all(f["disposition"]=="resolved" and rows[0]["occurred_on"]<=f["resolved_on"]<=case["end"] for f in entries)
                emit("exercise_followup","evidenced" if good else "conflict" if not stable(entries,FIELDS["response_exercise_issue"]) else "observed_gap" if any(f["disposition"]=="open" for f in entries) else "unknown","Keep exercise findings, owners and deadlines. Resolution requires actual action and verification evidence.",entries,dict(exercise=eid,issue=iid))
    else:
        incidents=defaultdict(list)
        for f in groups["privacy_incident"]: incidents[f["incident"]].append(f)
        pops=groups["privacy_incident_population"]
        ok=complete(pops,("scope_basis",)) and stable(pops,FIELDS["privacy_incident_population"]+("incident_count",)) and pops[0]["incident_count"]==len(incidents)>0
        emit("incident_population","evidenced" if ok else "unknown","Confirm the selected actual-incident population; an empty list is not evidence of no breaches or fulfilled notifications.",pops)
        orphan=[f for f in facts if "incident" in f and f["kind"]!="privacy_incident" and f["incident"] not in incidents]
        if orphan: emit("incident_reconciliation","conflict","Reconcile records naming an incident outside the declared population.",orphan)
        for iid,rows in sorted(incidents.items()):
            scoped=lambda kind,route:[f for f in groups[kind] if f["incident"]==iid and f["route"]==route]
            valid=complete(rows,("incident","event_kind","processing_role","breach_status","record_ref","affected_scope","aware_at","awareness_basis","reviewed_by","reviewed_on")) and stable(rows,FIELDS["privacy_incident"]) and all(f["event_kind"]=="actual" and f["processing_role"]!="uncertain" and f["breach_status"]!="uncertain" for f in rows)
            aware_day=instant(rows[0]["aware_at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat() if valid else None
            valid=valid and all(f["reviewed_on"]>=aware_day for f in rows)
            emit("breach_record","evidenced" if valid and complete(rows,FIELDS["privacy_incident"]) else "conflict" if not stable(rows,FIELDS["privacy_incident"]) else "unknown","Keep actual breach facts, effects, remedial action and a human-selected awareness time/basis. Detection and upload times do not automatically start a notification clock; missing estimates do not postpone a qualified clock.",rows,dict(incident=iid))
            for route in sorted(ROUTES):
                target=dict(incident=iid,route=route); triggers=scoped("privacy_notification_trigger",route)
                tgood=valid and complete(triggers,FIELDS["privacy_notification_trigger"]) and stable(triggers,FIELDS["privacy_notification_trigger"])
                tgood=tgood and all(f["decision"]!="uncertain" and f["risk_level"]!="uncertain" and f["reviewed_on"]>=aware_day for f in triggers)
                incompatible=False
                if tgood:
                    role=rows[0]["processing_role"]; trig=triggers[0]
                    incompatible=trig["decision"]=="required" and (rows[0]["breach_status"]!="confirmed" or route!="authority_escalation" and role!=("processor" if route=="upstream" else "controller"))
                    incompatible=incompatible or (rows[0]["breach_status"]=="confirmed" and trig["decision"]=="not_required" and (route=="upstream" and role=="processor" or route=="regulator" and role=="controller" and trig["risk_level"] in {"risk","high"} or route=="data_subject" and role=="controller" and trig["risk_level"]=="high"))
                emit("notification_trigger","conflict" if incompatible or triggers and not stable(triggers,FIELDS["privacy_notification_trigger"]) else "evidenced" if tgood else "unknown","Human-review role, risk, trigger and recipient set for each route, including GAID Article 33's subject and containment provisions. Encryption or a low-risk label alone does not establish an exemption.",triggers+rows,target)
                clocks=scoped("privacy_notification_clock",route); receipts=scoped("privacy_notification_receipt",route); contents=scoped("privacy_notification_content",route); phases=scoped("privacy_notification_phase",route)
                if not tgood or incompatible: continue
                if triggers[0]["decision"]=="not_required":
                    if clocks or receipts or contents or phases: emit("notification_reconciliation","conflict","Reconcile notification/clock evidence against the recorded not-required decision; do not silently select a favourable interpretation.",clocks+receipts+contents+phases,target)
                    continue
                clockok=complete(clocks,FIELDS["privacy_notification_clock"]) and stable(clocks,FIELDS["privacy_notification_clock"])
                due=None; asof=None; arithmetic=True
                if clockok:
                    due=instant(clocks[0]["deadline_at"]); asof=instant(clocks[0]["as_of"]); aware=instant(rows[0]["aware_at"])
                    arithmetic=clocks[0]["timing_basis"]==("ndpa_40_2_72h" if route=="regulator" else "human_interpretation")
                    if route=="regulator": arithmetic=arithmetic and due==aware.astimezone(timezone.utc)+timedelta(hours=72)
                    clockok=arithmetic and asof>=aware and due>=aware and clocks[0]["reviewed_on"]>=aware_day and clocks[0]["timing_judgment"]=="supported"
                emit("notification_deadline","evidenced" if clockok else "conflict" if clocks and (not stable(clocks,FIELDS["privacy_notification_clock"]) or not arithmetic) else "unknown","Review the awareness, deadline, as-of time and timing judgment. Only a confirmed controller-to-NDPC route uses 72-hour arithmetic; other routes need an explicit human timing interpretation, never an invented fixed-hour allowance.",clocks+rows,target,calculation_basis="72 hours after reviewed awareness" if route=="regulator" else "human-reviewed timing; legal immediacy not inferred")
                accepted=[f for f in receipts if f["phase"]=="initial" and f["coverage"]=="full" and f["delivery_status"] in {"delivered","acknowledged"} and known(f["delivery_ref"]) and known(f["content_ref"]) and f["recipient_set"]==triggers[0]["recipient_set"]]
                def delivery_route(f):
                    return known(f["sent_at"]) and ((route=="data_subject" and f["channel"]=="public" and known(f["public_basis"])) or f["channel"]=={"regulator":"regulator","data_subject":"direct","upstream":"upstream","authority_escalation":"authority"}[route])
                accepted=[f for f in accepted if delivery_route(f)]
                chronology=bool(accepted) and clockok and all(instant(rows[0]["aware_at"])<=instant(f["sent_at"])<=asof for f in accepted)
                initial=min((instant(f["sent_at"]) for f in accepted),default=None)
                status="evidenced" if chronology and initial<=due else "documented_late" if chronology else "observed_gap" if clockok and not accepted and asof>due else "pending" if clockok and not accepted else "unknown"
                emit("notification_delivery",status,"Require verifiable initial delivery/acknowledgement to the reviewed full recipient set. Updates do not reset the awareness clock. A sent label or failed delivery is not proof of receipt; public subject communication needs a reviewed basis.",receipts,target)
                contentok=bool(accepted) and all(any(c["content_ref"]==f["content_ref"] and complete([c],("nature","contact","consequences","measures","additional_content_basis","reviewed_by","reviewed_on")) and c["assessment"] in {"supported","phased"} and (route!="data_subject" or known(c["recipient_advice"]) and c["plain_language"]=="confirmed") for c in contents) for f in accepted)
                if any(not stable([c for c in contents if c["content_ref"]==ref],FIELDS["privacy_notification_content"]) for ref in {c["content_ref"] for c in contents}): contentok=False
                emit("notification_content","evidenced" if contentok else "unknown","Human-review the actual content reference, nature, contact, consequences, measures and full applicable content checklist. Subject communications also need clear language and mitigation advice. This is cited human review, not automatic legal-content validation.",contents,target)
                if any(c["assessment"]=="phased" for c in contents) or phases:
                    phaseok=clockok and complete(phases,FIELDS["privacy_notification_phase"]) and stable(phases,FIELDS["privacy_notification_phase"])
                    phaseok=phaseok and all(f["disposition"]=="completed" and f["delay_review"]=="supported" and f["content_ref"] in {c["content_ref"] for c in contents} and instant(rows[0]["aware_at"])<=instant(f["completed_at"])<=min(asof,instant(f["followup_due_at"])) for f in phases)
                    phaseok=phaseok and all(any(r["phase"]=="update" and r["content_ref"]==p["completion_ref"] and r["recipient_set"]==triggers[0]["recipient_set"] and r["coverage"]=="full" and r["delivery_status"] in {"delivered","acknowledged"} and known(r["delivery_ref"]) and delivery_route(r) and instant(rows[0]["aware_at"])<=instant(r["sent_at"])<=instant(p["completed_at"]) for r in receipts)
                        and any(c["content_ref"]==p["completion_ref"] and c["assessment"]=="supported" and complete([c],("nature","contact","consequences","measures","additional_content_basis","reviewed_by")) and (route!="data_subject" or known(c["recipient_advice"]) and c["plain_language"]=="confirmed") for c in contents) for p in phases)
                    emit("notification_phase_followup","evidenced" if phaseok else "needs_review","Record unavailable information, rationale, owner, human-reviewed follow-up timing and completion proof. Phased information does not extend or replace the initial notification deadline, and undue delay remains a human legal judgment.",phases,target)
    emit("operation","evidenced" if findings and all(f["status"]=="evidenced" for f in findings) else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown","Only this C11 requirement and supplied scope/period are assessed. Readiness, exercises, actual notifications, human timing judgments and legal applicability remain separate.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings if f["check"]!="operation" and f["status"]!="evidenced"]


def resolution(task,baseline,snapshot):
    from .rules import instant
    keys=("entity","application","environment","start","end","control","requirement_key")
    if any(baseline["case"][k]!=snapshot["case"][k] for k in keys): return False,"Retest the same C11 requirement, scope and period."
    role=baseline["case"]["requirement_key"]
    if any(baseline["regulatory_basis"][role][k]!=snapshot["regulatory_basis"][role][k] for k in ("id","edition_sha256")): return False,"Review a changed source edition before retesting."
    identities={"response_exercise":("exercise",),"response_exercise_issue":("exercise","issue"),"privacy_incident":("incident",),"privacy_notification_trigger":("incident","route"),"privacy_notification_clock":("incident","route"),"privacy_notification_phase":("incident","route","content_ref")}
    protected={"response_exercise":("event_kind","occurred_on","scenario"),"response_exercise_issue":("description","due_on"),"privacy_incident":("event_kind","processing_role","breach_status","aware_at","awareness_basis","affected_scope"),"privacy_notification_trigger":("decision","risk_level","recipient_set"),"privacy_notification_clock":("timing_basis","deadline_at"),"privacy_notification_phase":("unavailable_information","followup_due_at")}
    def preserved(old,new,key):
        if not known(old[key]) or old[key]=="uncertain": return True
        if key in ("aware_at","deadline_at","followup_due_at"): return known(new[key]) and instant(old[key])==instant(new[key])
        return old[key]==new[key]
    for kind,identity in identities.items():
        for old in (f for f in baseline["facts"] if f["kind"]==kind):
            new=[f for f in snapshot["facts"] if f["kind"]==kind and all(f[k]==old[k] for k in identity)]
            if not any(all(preserved(old,n,k) for k in protected[kind]) for n in new): return False,"Do not drop incidents/exercises, move known awareness/deadlines, change recipients or downgrade notification duties to hide a gap."
            if kind=="privacy_notification_clock" and known(old["as_of"]) and any(known(n["as_of"]) and instant(n["as_of"])<instant(old["as_of"]) for n in new): return False,"Do not move the notification assessment backwards in time."
            if kind=="response_exercise_issue" and old["disposition"]=="open":
                day=instant(old["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
                if any(n["disposition"]=="resolved" and (n["resolved_on"]<day or instant(n["at"])<=instant(old["at"])) for n in new): return False,"A fix needs a later verified observation and cannot predate a recorded open issue."
            if kind=="privacy_notification_phase" and old["disposition"]=="open" and any(n["disposition"]=="completed" and (not known(n["completed_at"]) or instant(n["completed_at"])<=instant(old["at"]) or instant(n["at"])<=instant(old["at"])) for n in new):
                return False,"A phased follow-up fix cannot predate a recorded open state."
    for kind,key in COUNTS.items():
        scope=("exercise",) if kind=="response_exercise" else ()
        for old in (f for f in baseline["facts"] if f["kind"]==kind):
            new=[n[key] for n in snapshot["facts"] if n["kind"]==kind and all(n[k]==old[k] for k in scope)]
            if old[key] and (not new or min(new)<old[key]): return False,"A shrinking replacement population cannot resolve the original gap."
    gap=task.gap_snapshot
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Same C11 requirement and target retested; historical late notification and outstanding human judgments remain visible."
