"""C02/1: separate record, schedule and handling evidence decisions; no retention clock inference."""
from collections import defaultdict
from datetime import timedelta, timezone
from .evidence import Invalid, iso_day

ACTIVITY_FIELDS=("name","purposes","lawful_basis","data_categories","data_subjects","recipients","processors","transfers","retention_basis","retention_period","owner","review_due_on")
FIELDS={
    "processing_activity":("activity",)+ACTIVITY_FIELDS,
    "processing_population":("scope_basis",),
    "retention_schedule":("activity","record_class","trigger","duration","basis","reviewed_by","reviewed_on","valid_from","valid_until","review_status"),
    "retention_cohort":("activity","cohort","record_class","retention_due_on","due_basis","schedule_ref","review_status"),
    "cohort_population":("scope_basis",),
    "copy_population":("activity","cohort","scope_basis","backup_scope","processor_scope"),
    "retention_copy":("activity","cohort","copy","location","holder","route"),
    "disposal_action":("activity","cohort","copy","method","outcome","performed_by","performed_on","ticket_ref"),
    "disposal_observation":("activity","cohort","copy","state","observed_on","check_ref"),
    "retention_exception":("activity","cohort","copy","reference","reason","authorised_by","valid_from","valid_until","review_status"),
}
FOCUS={"processing_records":{"processing_activity","processing_population"},
    "retention_schedule":{"processing_activity","retention_schedule"},
    "retention_disposal":{"processing_activity","retention_cohort","cohort_population","copy_population","retention_copy","disposal_action","disposal_observation","retention_exception"}}
KINDS={"C02":set(FIELDS)}
COUNTS={"processing_population":"activity_count","cohort_population":"cohort_count","copy_population":"copy_count"}


def known(value): return value.casefold().strip() not in {"not_stated","unknown","pending","not_provided"}


def validate(fact,raw,case):
    from . import processing_register
    from .rules import instant
    kind=fact["kind"]
    if case["control"]=="C02" and kind not in FOCUS[case["requirement_key"]]: raise Invalid("Fact belongs to a different C02 requirement; keep decisions separate")
    rows=processing_register.current(case)["rows"]
    if "activity" in fact and fact["activity"] not in rows: raise Invalid("Activity is not in the pinned approved processing register")
    if kind=="processing_activity":
        row=rows[fact["activity"]]
        if any(fact[k]!=(row[k] if row[k] is not None else "not_stated") for k in ACTIVITY_FIELDS): raise Invalid("Register facts must match the approved input version exactly")
        source=processing_register.current(case)["input"]
        if not any(r["field"]=="processing_activities" and (r["version"],r["locator"])==(fact["version"],fact["locator"]) for r in source.payload["citations"]):
            raise Invalid("Register facts must cite an original approved processing_activities reference")
        if instant(fact["at"])!=instant(case["register_observed_at"]): raise Invalid("Use the pinned reviewer-supplied register observation time")
    if kind in COUNTS:
        field=COUNTS[kind]; value=raw.get(field)
        if isinstance(value,str) and value.isascii() and value.isdigit(): value=int(value)
        if type(value) is not int or not 0<=value<=5000: raise Invalid("Confirm a bounded integer "+field)
        fact[field]=value
    if kind=="processing_population" and instant(fact["at"])!=instant(case["register_observed_at"]):
        raise Invalid("Population declaration must describe the pinned register observation")
    choices={"review_status":{"confirmed","pending"},"backup_scope":{"included","none_confirmed","unknown"},
        "processor_scope":{"included","none_confirmed","unknown"},"route":{"primary","backup","processor"},
        "method":{"deleted","irreversibly_deidentified"},"outcome":{"completed","failed","pending"},
        "state":{"absent","present","irreversibly_deidentified","unknown"}}
    for field,options in choices.items():
        if field in fact and fact[field] not in options: raise Invalid("Invalid "+field)
    for field in ("reviewed_on","valid_from","valid_until","retention_due_on","performed_on","observed_on"):
        if field in fact: iso_day(fact[field])
    if "valid_from" in fact and fact["valid_from"]>fact["valid_until"]: raise Invalid("Reversed evidence coverage dates")
    day=instant(fact["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
    for field in ("reviewed_on","performed_on","observed_on"):
        if field in fact and fact[field]>day: raise Invalid("Evidence event is later than its observation")
    return fact


def evaluate(control,facts,case):
    from . import processing_register
    from .rules import instant
    focus=case["requirement_key"]; expected=set(processing_register.current(case)["rows"])
    groups=defaultdict(list)
    for f in facts: groups[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,rows,target=None,**extra):
        findings.append(dict(check=check,status=status,message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],
            **({"target":target} if target else {}),**extra))
    activities=defaultdict(list)
    for f in groups["processing_activity"]: activities[f["activity"]].append(f)
    present=set(activities)
    emit("register_coverage","evidenced" if present==expected else "unknown",
        "Reconcile confirmed activity IDs to the pinned register. This is the selected register, not proof of the organisation's entire processing population.",groups["processing_activity"])
    if focus=="processing_records":
        pops=groups["processing_population"]
        signatures={(f["activity_count"],f["scope_basis"],instant(f["at"])) for f in pops}
        ok=bool(pops) and len(signatures)==1 and known(pops[0]["scope_basis"]) and pops[0]["activity_count"]==len(expected)>0 and present==expected
        emit("processing_population","evidenced" if ok else "conflict" if len(signatures)>1 or pops and pops[0]["activity_count"]!=len(expected) else "unknown",
            "Obtain a dated, explicitly confirmed activity population and its scope basis; register length alone does not establish completeness.",pops)
        for aid in sorted(expected):
            rows=activities[aid]
            missing=[k for k in ACTIVITY_FIELDS if not rows or any(not known(f[k]) for f in rows)]
            observation_day=instant(case["register_observed_at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
            stale=bool(rows) and any(known(f["review_due_on"]) and f["review_due_on"]<observation_day for f in rows)
            emit("processing_record","evidenced" if not missing and not stale else "unknown",
                "Review the declared activity fields and review date; a recorded lawful basis is a customer statement, not legal validation.",rows,
                dict(activity=aid),missing_fields=missing,review_overdue=stale)
    elif focus=="retention_schedule":
        for aid in sorted(expected):
            rows=[f for f in groups["retention_schedule"] if f["activity"]==aid]
            by_class=defaultdict(list)
            for f in rows: by_class[f["record_class"]].append(f)
            if not rows: emit("retention_schedule","unknown","Obtain an attributable, reviewed retention schedule, trigger, duration and basis for this activity.",[],dict(activity=aid))
            for cls,policies in sorted(by_class.items()):
                signatures={tuple(f[k] for k in FIELDS["retention_schedule"] if k!="review_status") for f in policies}
                recorded=bool(activities[aid]) and all(known(a["retention_period"]) and known(a["retention_basis"]) for a in activities[aid])
                aligned=recorded and all(f["duration"]==a["retention_period"] and f["basis"]==a["retention_basis"] for f in policies for a in activities[aid])
                covered=all(f["valid_from"]<=case["start"] and f["valid_until"]>=case["end"] and f["review_status"]=="confirmed" for f in policies)
                covered=covered and all(all(known(f[k]) for k in ("record_class","trigger","duration","basis","reviewed_by")) for f in policies)
                emit("retention_schedule","conflict" if len(signatures)>1 or recorded and not aligned else "evidenced" if aligned and covered else "unknown",
                    "Match the reviewed schedule to the register and period. Duration is supplied evidence; no universal retention period or disposal date is inferred.",policies+activities[aid],dict(activity=aid,record_class=cls))
    else:
        cohorts=defaultdict(list)
        for f in groups["retention_cohort"]: cohorts[f["activity"],f["cohort"]].append(f)
        pops=groups["cohort_population"]
        signatures={(p["cohort_count"],p["scope_basis"],instant(p["at"])) for p in pops}
        popok=bool(pops) and len(signatures)==1 and known(pops[0]["scope_basis"]) and pops[0]["cohort_count"]==len(cohorts)>0
        emit("cohort_population","evidenced" if popok else "conflict" if len(signatures)>1 or pops and pops[0]["cohort_count"]!=len(cohorts) else "unknown",
            "Confirm the selected due-cohort population; no omitted record classes or zero population are assumed safe.",pops)
        extras=[f for f in facts if f["kind"] in {"copy_population","retention_copy","disposal_action","disposal_observation","retention_exception"} and (f["activity"],f["cohort"]) not in cohorts]
        if extras: emit("cohort_reconciliation","conflict","Reconcile records naming a cohort outside the supplied due population.",extras)
        for (aid,cid),cohort in sorted(cohorts.items()):
            target=dict(activity=aid,cohort=cid)
            signatures={tuple(f[k] for k in FIELDS["retention_cohort"]) for f in cohort}
            eligible=len(signatures)==1 and cohort[0]["review_status"]=="confirmed" and cohort[0]["retention_due_on"]<=case["end"] and all(known(cohort[0][k]) for k in ("record_class","due_basis","schedule_ref"))
            emit("cohort_due","evidenced" if eligible else "conflict" if len(signatures)>1 else "not_due" if cohort[0]["retention_due_on"]>case["end"] else "unknown",
                "Use an explicitly reviewed due date and schedule reference. A future-due cohort does not demonstrate handling of expired records.",cohort,target)
            scoped=lambda kind:[f for f in groups[kind] if (f["activity"],f["cohort"])==(aid,cid)]
            copies=defaultdict(list)
            for f in scoped("retention_copy"): copies[f["copy"]].append(f)
            cp=scoped("copy_population")
            signatures={(p["copy_count"],p["scope_basis"],p["backup_scope"],p["processor_scope"],instant(p["at"])) for p in cp}
            scopeok=bool(cp) and len(signatures)==1 and known(cp[0]["scope_basis"]) and cp[0]["copy_count"]==len(copies)>0
            routes={f["route"] for rows in copies.values() for f in rows}
            scopeok=scopeok and "primary" in routes
            for field,route in (("backup_scope","backup"),("processor_scope","processor")):
                scopeok=scopeok and bool(cp) and (cp[0][field]=="included" and route in routes or cp[0][field]=="none_confirmed" and route not in routes)
            orphan=[f for kind in ("disposal_action","disposal_observation","retention_exception") for f in scoped(kind) if f["copy"] not in copies]
            emit("copy_population","evidenced" if scopeok and not orphan else "conflict" if orphan or len(signatures)>1 else "unknown",
                "Reconcile primary, backup and processor copies and explicit absence claims. Deleting a primary copy alone does not establish complete handling.",cp+scoped("retention_copy")+orphan,target)
            disposed=preserved=unresolved=0
            for copy,rows in sorted(copies.items()):
                t={**target,"copy":copy}; actions=[f for f in scoped("disposal_action") if f["copy"]==copy]
                observations=[f for f in scoped("disposal_observation") if f["copy"]==copy]
                exceptions=[f for f in scoped("retention_exception") if f["copy"]==copy]
                active=[f for f in exceptions if f["review_status"]=="confirmed" and all(known(f[k]) for k in ("reference","reason","authorised_by")) and f["valid_from"]<=max(cohort[0]["retention_due_on"],case["start"]) and f["valid_until"]>=case["end"]]
                claimed_completed=[f for f in actions if f["outcome"]=="completed"]
                completed=[f for f in claimed_completed if known(f["performed_by"]) and known(f["ticket_ref"])]
                latest=[f for f in observations if (f["observed_on"],instant(f["at"]))==max((x["observed_on"],instant(x["at"])) for x in observations)] if observations else []
                states={f["state"] for f in latest}
                copy_conflict=len({(f["route"],f["location"],f["holder"]) for f in rows})>1
                copyok=not copy_conflict and all(known(f["location"]) and known(f["holder"]) for f in rows)
                conflict=len(states)>1 or copy_conflict or bool(active and (claimed_completed or states in ({"absent"},{"irreversibly_deidentified"}))) or len({(f["reference"],f["reason"],f["valid_from"],f["valid_until"]) for f in active})>1
                corroborated=bool(completed and latest) and all(any(
                    a["method"]==("deleted" if o["state"]=="absent" else "irreversibly_deidentified" if o["state"]=="irreversibly_deidentified" else "unsupported")
                    and known(o["check_ref"]) and o["observed_on"]>=max(a["performed_on"],cohort[0]["retention_due_on"],case["start"])
                    and instant(o["at"])>=instant(a["at"]) for a in completed) for o in latest)
                route="unresolved"; status="unknown"
                if conflict: status="conflict"
                elif eligible and copyok and active and states=={"present"} and all(known(o["check_ref"]) and o["observed_on"]>=max(cohort[0]["retention_due_on"],case["start"]) for o in latest): status="evidenced"; route="preservation"; preserved+=1
                elif eligible and copyok and corroborated: status="evidenced"; route="disposal"; disposed+=1
                elif eligible and (states=={"present"} and not exceptions or any(f["outcome"]=="failed" for f in actions)): status="observed_gap"
                if route=="unresolved": unresolved+=1
                emit("copy_handling",status,"Require completed action plus a matching subsequent observation, or an attributable in-scope reviewed preservation basis. Preservation is not deletion; conflicting evidence needs reconciliation.",rows+actions+observations+exceptions,t,resolution=route)
            emit("handling_coverage","evidenced" if eligible and scopeok and not orphan and unresolved==0 else "unknown",
                "Counts distinguish evidenced disposal, supported preservation and unresolved copies. Legal necessity, exception authority and irreversible de-identification remain human judgments.",cohort+cp,target,
                disposed_count=disposed,preserved_count=preserved,unresolved_count=unresolved)
    core=[f for f in findings]
    emit("operation","evidenced" if core and all(f["status"]=="evidenced" for f in core) else "partial" if any(f["status"]=="evidenced" for f in core) else "unknown",
        "Only this C02 requirement and supplied period/population are assessed. Other C02 requirements and legal applicability retain separate decisions.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings if f["check"]!="operation" and f["status"]!="evidenced"]


def resolution(task,baseline,snapshot):
    keys=("entity","application","environment","start","end","control","requirement_key")
    if any(baseline["case"][k]!=snapshot["case"][k] for k in keys): return False,"Retest the same C02 requirement, scope and period."
    role=baseline["case"]["requirement_key"]
    if any(baseline["regulatory_basis"][role][k]!=snapshot["regulatory_basis"][role][k] for k in ("id","edition_sha256")):
        return False,"Source edition changed; review the rule mapping before retesting."
    for kind,keys in {"processing_activity":("activity",),"retention_cohort":("activity","cohort","record_class","retention_due_on","schedule_ref"),"retention_copy":FIELDS["retention_copy"]}.items():
        values=lambda fs:{tuple(f[k] for k in keys) for f in fs if f["kind"]==kind}
        if not values(baseline["facts"])<=values(snapshot["facts"]): return False,"Do not drop activities, rename copies or move an evidenced due date to hide the original gap."
    for old in (f for f in baseline["facts"] if f["kind"]=="processing_activity"):
        matching=[f for f in snapshot["facts"] if f["kind"]=="processing_activity" and f["activity"]==old["activity"]]
        if not any(all(not known(old[k]) or old[k]==f[k] for k in ("name","purposes","data_categories","data_subjects")) for f in matching):
            return False,"A known activity identity cannot be repurposed to hide the original gap."
    for kind,field in COUNTS.items():
        old=max((f[field] for f in baseline["facts"] if f["kind"]==kind),default=0)
        new={f[field] for f in snapshot["facts"] if f["kind"]==kind}
        if old and (not new or min(new)<old): return False,"A smaller replacement population cannot resolve a baseline gap."
    gap=task.gap_snapshot
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    if gap["kind"]=="copy_handling" and any(f.get("resolution")=="disposal" for f in matches):
        scoped=lambda fs:[f for f in fs if f["kind"]=="disposal_observation" and all(f.get(k)==v for k,v in gap.get("target",{}).items())]
        from .rules import instant
        old=scoped(baseline["facts"]); new=scoped(snapshot["facts"])
        stamp=lambda f:(f["observed_on"],instant(f["at"]))
        if old and any(f["state"] in ("present","unknown") for f in old) and (not new or max(map(stamp,new))<=max(map(stamp,old))):
            return False,"A disposal retest cannot replace a later observed unresolved state with an older or same-time absence claim."
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Same C02 requirement/target retested; preservation and disposal remain distinct and history is retained."
