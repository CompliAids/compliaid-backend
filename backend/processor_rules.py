"""C04/1: scoped agreement design and evidenced supplier reviews remain separate."""
from collections import defaultdict
from datetime import timedelta, timezone
from .evidence import Invalid, iso_day
from .processing_rules import known

REQUIREMENTS={"processor_contract","processor_review"}
# Section 29(1)(a-e), then GAID Article 34(2)(b-t). These are evidence keys,
# not automated legal interpretations of the sufficiency of a contract clause.
CLAUSES=("s29_compliance","s29_rights_assistance","s29_security","s29_demonstration","s29_subprocessor_notification",
    "party_names","party_addresses","principal_agreement","purpose","location","scope","lawful_bases","responsibilities",
    "technical_measures","dpia_outcome","potential_risks","ndpa_compliance","confidentiality","tenure","restrictions",
    "indemnity","insurance","force_majeure","dispute_resolution")
REVIEW_TOPICS={"ndpa_accountability","security","rights_assistance","subprocessor_compliance","incident_protocol","dpia_involvement"}
FIELDS={
    "processor_population":("scope_basis","subprocessor_scope"),
    "processor_engagement":("activity","processor","legal_name","identity_ref","relationship","parent_processor","processing_role","activity_scope","register_basis","processing_starts_on"),
    "processor_agreement":("activity","processor","agreement_ref","engaging_party","engaged_party","execution_status","signed_on","effective_from","effective_until","reviewed_by","reviewed_on"),
    "processor_clause":("activity","processor","agreement_ref","clause","section_ref","assessment","rationale","reviewed_by","reviewed_on"),
    "processor_review":("activity","processor","agreement_ref","review_ref","scope_basis","performed_on","review_due_on","reviewed_by","result"),
    "processor_review_check":("activity","processor","review_ref","topic","outcome","evidence_ref","rationale"),
    "processor_review_issue":("activity","processor","review_ref","issue","description","owner","due_on","disposition","action_ref","verification_ref","verified_by","resolved_on"),
}
FOCUS={"processor_contract":{"processor_population","processor_engagement","processor_agreement","processor_clause"},
       "processor_review":{"processor_population","processor_engagement","processor_review","processor_review_check","processor_review_issue"}}
KINDS={"C04":set(FIELDS)|{"processing_activity"}}


def validate(fact,raw,case):
    from . import processing_register, processing_rules
    from .rules import instant
    kind=fact["kind"]
    if kind=="processing_activity": return processing_rules.validate(fact,raw,case)
    if kind not in FOCUS[case["requirement_key"]]: raise Invalid("Fact belongs to a different C04 requirement; keep contract design and review evidence separate")
    if "activity" in fact and fact["activity"] not in processing_register.current(case)["rows"]:
        raise Invalid("Activity is not in the pinned approved processing register")
    for key in ("processing_starts_on","signed_on","effective_from","effective_until","reviewed_on","performed_on","review_due_on","due_on","resolved_on"):
        if key in fact and not (key in ("resolved_on","signed_on") and not known(fact[key])) and not (key=="effective_until" and fact[key]=="open_ended"): iso_day(fact[key])
    day=instant(fact["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
    for key in ("signed_on","reviewed_on","performed_on","resolved_on"):
        if key in fact and known(fact[key]) and fact[key]>day: raise Invalid("Evidence event is later than its observation")
    if "effective_from" in fact and fact["effective_until"]!="open_ended" and fact["effective_from"]>fact["effective_until"]: raise Invalid("Reversed agreement coverage dates")
    if kind in ("processor_population","processor_review"):
        key="engagement_count" if kind=="processor_population" else "issue_count"
        count=raw.get(key)
        if isinstance(count,str) and count.isascii() and count.isdigit(): count=int(count)
        if type(count) is not int or not 0<=count<=5000: raise Invalid("Confirm a bounded integer "+key)
        fact[key]=count
    choices={"subprocessor_scope":{"included","none_confirmed","unknown"},"relationship":{"direct","subprocessor"},
        "processing_role":{"controller","processor","uncertain"},"execution_status":{"executed","draft","pending"},
        "assessment":{"present","missing","not_applicable","uncertain"},"result":{"clear","gaps","uncertain"},
        "outcome":{"supported","gap","not_applicable","uncertain"},"disposition":{"open","resolved"}}
    for key,options in choices.items():
        if key in fact and fact[key] not in options: raise Invalid("Invalid "+key)
    if "clause" in fact and fact["clause"] not in CLAUSES: raise Invalid("Unknown C04 clause key")
    if "topic" in fact and fact["topic"] not in REVIEW_TOPICS: raise Invalid("Unknown C04 review topic")
    if kind=="processor_clause" and fact["assessment"]=="not_applicable" and fact["clause"]!="dpia_outcome":
        raise Invalid("Only the conditional DPIA clause permits an explicit reviewed not-applicable rationale")
    if kind=="processor_review_check" and fact["outcome"]=="not_applicable" and fact["topic"] not in {"dpia_involvement","subprocessor_compliance"}:
        raise Invalid("Only conditional review topics permit a reviewed not-applicable rationale")
    return fact


def evaluate(control,facts,case):
    from .processing_register import current
    groups=defaultdict(list)
    for f in facts: groups[f["kind"]].append(f)
    findings=[]
    def emit(check,status,message,rows,target=None,**extra):
        findings.append(dict(check=check,status=status,message=message,citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in rows})],**({"target":target} if target else {}),**extra))
    def complete(rows,keys): return bool(rows) and all(all(known(f[k]) for k in keys) for f in rows)
    def consistent(rows,keys): return len({tuple(f[k] for k in keys) for f in rows})==1
    expected=set(current(case)["rows"])
    activities=groups["processing_activity"]
    emit("register_coverage","evidenced" if {f["activity"] for f in activities}==expected else "unknown","Confirm the pinned register activities. Its processor text is not an automatically complete supplier population.",activities)
    engagements=defaultdict(list)
    for f in groups["processor_engagement"]: engagements[f["activity"],f["processor"]].append(f)
    pops=groups["processor_population"]
    popok=complete(pops,("scope_basis",)) and consistent(pops,FIELDS["processor_population"]+("engagement_count",)) and pops[0]["engagement_count"]==len(engagements)>0
    sub=any(f["relationship"]=="subprocessor" for f in groups["processor_engagement"])
    subok=bool(pops) and all(f["subprocessor_scope"]==("included" if sub else "none_confirmed") for f in pops)
    emit("processor_population","evidenced" if popok and subok else "unknown","Confirm engagement IDs, their scope and explicit subprocessor coverage. Zero processors or unknown chain scope require applicability review, not an automatic pass.",pops+groups["processor_engagement"])
    orphan=[f for f in facts if "processor" in f and f["kind"]!="processor_engagement" and (f["activity"],f["processor"]) not in engagements]
    if orphan: emit("processor_reconciliation","conflict","Reconcile evidence naming a processor outside the selected engagement population.",orphan)
    for (aid,pid),rows in sorted(engagements.items()):
        target=dict(activity=aid,processor=pid)
        scoped=lambda kind:[f for f in groups[kind] if (f["activity"],f["processor"])==(aid,pid)]
        context=complete(rows,FIELDS["processor_engagement"]) and consistent(rows,FIELDS["processor_engagement"])
        context=context and rows[0]["processing_role"]!="uncertain" and rows[0]["processing_starts_on"]<=case["end"]
        if rows[0]["relationship"]=="direct": context=context and all(f["parent_processor"]=="none_confirmed" for f in rows)
        else:
            visited={pid}; parent=rows[0]["parent_processor"]
            if parent=="none_confirmed": context=False
            while parent!="none_confirmed":
                ancestors=engagements.get((aid,parent),[])
                if parent in visited or not ancestors or not consistent(ancestors,FIELDS["processor_engagement"]): context=False; break
                ancestor=ancestors[0]
                if (ancestor["relationship"]=="direct") != (ancestor["parent_processor"]=="none_confirmed"): context=False; break
                if ancestor["processing_starts_on"]>rows[0]["processing_starts_on"]: context=False; break
                visited.add(parent); parent=ancestors[0]["parent_processor"]
        emit("processor_scope","evidenced" if context else "conflict" if not consistent(rows,FIELDS["processor_engagement"]) else "unknown","Human-confirm the supplier identity, processing role, activity mapping and complete parent chain. A vendor name or certificate alone does not establish scope.",rows,target)
        if case["requirement_key"]=="processor_contract":
            agreements=scoped("processor_agreement")
            agok=context and complete(agreements,FIELDS["processor_agreement"]) and consistent(agreements,FIELDS["processor_agreement"])
            norm=lambda v:" ".join(v.split()).casefold()
            engager=case["entity"] if rows[0]["relationship"]=="direct" else engagements.get((aid,rows[0]["parent_processor"]),[{}])[0].get("legal_name","")
            agok=agok and all(f["execution_status"]=="executed" and norm(f["engaging_party"])==norm(engager) and norm(f["engaged_party"])==norm(rows[0]["legal_name"])
                and f["signed_on"]<=max(case["start"],rows[0]["processing_starts_on"]) and f["signed_on"]<=f["reviewed_on"]
                and f["effective_from"]<=max(case["start"],rows[0]["processing_starts_on"]) and (f["effective_until"]=="open_ended" or f["effective_until"]>=case["end"]) for f in agreements)
            emit("written_agreement","evidenced" if agok else "conflict" if agreements and not consistent(agreements,FIELDS["processor_agreement"]) else "unknown","Obtain the executed written agreement for the correct parties, processing scope and coverage dates. Execution and legal sufficiency are separate human judgments.",agreements+rows,target)
            clauses=scoped("processor_clause")
            if clauses and (not agreements or any(f["agreement_ref"]!=agreements[0]["agreement_ref"] for f in clauses)):
                emit("agreement_reconciliation","conflict","Clause assessments must refer to the selected agreement version.",clauses,target)
            for clause in CLAUSES:
                entries=[f for f in clauses if f["clause"]==clause]
                ok=agok and complete(entries,FIELDS["processor_clause"]) and consistent(entries,FIELDS["processor_clause"])
                ok=ok and all(f["agreement_ref"]==agreements[0]["agreement_ref"] and f["reviewed_on"]>=agreements[0]["signed_on"] and f["assessment"] in ("present","not_applicable") for f in entries)
                emit("contract_clause","evidenced" if ok else "conflict" if entries and not consistent(entries,FIELDS["processor_clause"]) else "observed_gap" if any(f["assessment"]=="missing" for f in entries) else "unknown",
                    "Human-review the cited contract section and rationale; a recorded clause supports design only, not operating performance or legal enforceability.",entries,{**target,"clause":clause})
        else:
            reviews=scoped("processor_review")
            reviewok=context and complete(reviews,FIELDS["processor_review"]) and consistent(reviews,FIELDS["processor_review"]+("issue_count",))
            reviewok=reviewok and all(case["start"]<=f["performed_on"]<=case["end"] and f["performed_on"]>=rows[0]["processing_starts_on"] and f["review_due_on"]>=case["end"] and f["result"]!="uncertain" for f in reviews)
            emit("review_performance","evidenced" if reviewok else "conflict" if reviews and not consistent(reviews,FIELDS["processor_review"]+("issue_count",)) else "unknown","Obtain a dated scoped review actually performed in the selected period, named reviewer and customer-supplied next-review date. No universal cadence is inferred; a contract audit right is not a completed review.",reviews,target)
            checks=scoped("processor_review_check"); issues=scoped("processor_review_issue")
            matched=bool(reviews) and all(f["review_ref"]==reviews[0]["review_ref"] for f in checks+issues)
            if checks+issues and not matched: emit("review_reconciliation","conflict","Checks and follow-up issues must reference the selected review record.",checks+issues,target)
            for topic in sorted(REVIEW_TOPICS):
                entries=[f for f in checks if f["topic"]==topic]
                ok=reviewok and matched and complete(entries,FIELDS["processor_review_check"]) and consistent(entries,FIELDS["processor_review_check"])
                ok=ok and all(f["outcome"] in ("supported","not_applicable") for f in entries)
                if topic=="subprocessor_compliance" and any(f["outcome"]=="not_applicable" for f in entries):
                    ok=ok and bool(pops) and all(f["subprocessor_scope"]=="none_confirmed" for f in pops)
                emit("review_topic","evidenced" if ok else "conflict" if entries and not consistent(entries,FIELDS["processor_review_check"]) else "observed_gap" if any(f["outcome"]=="gap" for f in entries) else "unknown",
                    "Review actual cited check results, including registration/accountability scope and conditional DPIA/subprocessor rationale. Certification or contract wording alone does not establish performance.",entries,{**target,"topic":topic})
            by_issue=defaultdict(list)
            for f in issues: by_issue[f["issue"]].append(f)
            issueok=reviewok and matched and reviews[0]["issue_count"]==len(by_issue) and ((reviews[0]["result"]=="clear" and not by_issue) or (reviews[0]["result"]=="gaps" and bool(by_issue)))
            emit("review_issue_population","evidenced" if issueok else "unknown","Reconcile the review's explicit issue count and result; an unexplained empty issue list is not a clean review.",reviews+issues,target)
            for issue,entries in sorted(by_issue.items()):
                stable=consistent(entries,FIELDS["processor_review_issue"])
                ok=issueok and stable and complete(entries,FIELDS["processor_review_issue"]) and all(f["disposition"]=="resolved" and reviews[0]["performed_on"]<=f["resolved_on"]<=case["end"] for f in entries)
                emit("processor_followup","evidenced" if ok else "conflict" if not stable else "observed_gap" if any(f["disposition"]=="open" for f in entries) else "unknown",
                    "Keep the issue, accountable owner and due date; resolution needs actual action and verification evidence, not a closed ticket label alone.",entries,{**target,"issue":issue})
    emit("operation","evidenced" if findings and all(f["status"]=="evidenced" for f in findings) else "partial" if any(f["status"]=="evidenced" for f in findings) else "unknown",
        "Only this C04 requirement, population and period are assessed. Design, performed reviews, legal applicability and other controls retain separate decisions.",facts)
    return findings


def requests(facts,findings):
    return [dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})) for f in findings if f["check"]!="operation" and f["status"]!="evidenced"]


def resolution(task,baseline,snapshot):
    keys=("entity","application","environment","start","end","control","requirement_key")
    if any(baseline["case"][k]!=snapshot["case"][k] for k in keys): return False,"Retest the same C04 requirement, scope and period."
    role=baseline["case"]["requirement_key"]
    if any(baseline["regulatory_basis"][role][k]!=snapshot["regulatory_basis"][role][k] for k in ("id","edition_sha256")): return False,"Review a changed source edition before retesting."
    identities={"processing_activity":("activity",),"processor_engagement":("activity","processor","processing_starts_on"),"processor_review_issue":("activity","processor","issue")}
    protected={"processing_activity":("name","purposes","data_categories","data_subjects"),"processor_engagement":("legal_name","identity_ref","relationship","parent_processor","processing_role","activity_scope"),"processor_review_issue":("description","due_on")}
    for kind,identity in identities.items():
        for old in (f for f in baseline["facts"] if f["kind"]==kind):
            candidates=[f for f in snapshot["facts"] if f["kind"]==kind and all(f[k]==old[k] for k in identity)]
            if not any(all(not known(old[k]) or old[k]=="uncertain" or old[k]==f[k] for k in protected[kind]) for f in candidates):
                return False,"Do not drop/repurpose known activities, processors, chain mappings, dates or review issues to hide the original gap."
    from .rules import instant
    for old in (f for f in baseline["facts"] if f["kind"]=="processor_review_issue" and f["disposition"]=="open"):
        resolved=[f for f in snapshot["facts"] if f["kind"]=="processor_review_issue" and f["disposition"]=="resolved"
            and all(f[k]==old[k] for k in ("activity","processor","issue"))]
        day=instant(old["at"]).astimezone(timezone(timedelta(hours=1))).date().isoformat()
        if any(f["resolved_on"]<day or instant(f["at"])<=instant(old["at"]) for f in resolved):
            return False,"Resolution needs a later verified observation and a completion date no earlier than the evidenced open state; do not backdate a fix."
    for kind,key,scope in (("processor_population","engagement_count",()),("processor_review","issue_count",("activity","processor"))):
        populations=defaultdict(list)
        for f in baseline["facts"]:
            if f["kind"]==kind: populations[tuple(f[k] for k in scope)].append(f[key])
        for identity,counts in populations.items():
            after=[f[key] for f in snapshot["facts"] if f["kind"]==kind and tuple(f[k] for k in scope)==identity]
            if max(counts)>0 and (not after or min(after)<max(counts)): return False,"A smaller replacement population cannot resolve the baseline gap."
    gap=task.gap_snapshot
    matches=[f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    return bool(matches) and all(f["status"]=="evidenced" for f in matches),"Same C04 requirement and target retested; contract design and operating review remain separate."
