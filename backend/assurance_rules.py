"""C14/C15 checks over reviewed evidence; no active scanning or legal certification."""
from collections import defaultdict
from datetime import date, timedelta
from calendar import monthrange
from .evidence import Invalid, iso_day

PROVISIONS = {"C14": ("2.2.ii", "2.2.iii", "2.2.iv"), "C15": ("2.2.i",)}
FIELDS = {
    "assurance_population": (), "assurance_asset": ("asset", "classification"),
    "assurance_schedule": ("cycle_start", "cycle_end", "basis"),
    "assurance_result": ("exercise", "activity", "assessor", "assessor_role", "collection", "conclusion"),
    "assurance_coverage": ("exercise", "asset", "outcome"),
    "vulnerability_finding": ("finding", "exercise", "asset", "severity"),
    "vulnerability_fix": ("finding", "asset", "ticket"),
    "vulnerability_retest": ("finding", "asset", "tester", "outcome"),
    "release_population": (), "release": ("release", "product", "release_version"),
    "release_assessment": ("release", "product", "release_version", "assessor", "assessment_ref", "adequacy"),
    "release_signoff": ("release", "product", "release_version", "reviewer", "outcome"),
}
KINDS = {"C14": {"licence", "assurance_population", "assurance_asset", "assurance_schedule", "assurance_result",
                  "assurance_coverage", "vulnerability_finding", "vulnerability_fix", "vulnerability_retest"},
         "C15": {"licence", "release_population", "release", "release_assessment", "release_signoff"}}
ACTIVITIES = ("vulnerability_assessment", "threat_analysis", "penetration_test", "internal_scan")
PREPERIOD = frozenset(("release_assessment", "release_signoff"))


def add_months(day, months):
    year, month = divmod(day.year*12+day.month-1+months, 12)
    return date(year, month+1, min(day.day, monthrange(year, month+1)[1]))


def validate(fact, raw, case):
    kind = fact["kind"]
    counts = {"assurance_population":"asset_count", "release_population":"release_count", "assurance_result":"finding_count"}
    if kind in counts:
        field, count = counts[kind], raw.get(counts[kind])
        if isinstance(count, str) and count.isascii() and count.isdigit():
            count = int(count)
        if type(count) is not int or not 0 <= count <= 5000:
            raise Invalid(f"{field} must be an integer from 0 to 5000")
        fact[field] = count
    choices = {
        "assurance_result": {"activity":ACTIVITIES, "assessor_role":("internal","third_party"),
            "collection":("complete","partial","failed"), "conclusion":("findings","no_findings")},
        "assurance_coverage": {"outcome":("tested","not_tested","failed")},
        "vulnerability_finding": {"severity":("critical","high","medium","low","informational")},
        "vulnerability_retest": {"outcome":("resolved","still_present")},
        "release_assessment": {"adequacy":("supported","gap","unknown")},
        "release_signoff": {"outcome":("approved","rejected","pending")},
    }
    for field, options in choices.get(kind, {}).items():
        if fact[field] not in options:
            raise Invalid(f"{field} must be one of: {', '.join(options)}")
    if kind == "assurance_schedule":
        start, end = (date.fromisoformat(iso_day(fact[k])) for k in ("cycle_start","cycle_end"))
        if end != add_months(start,12)-timedelta(days=1):
            raise Invalid("Confirm one twelve-month assurance cycle; split multi-cycle assessments")
        if start.isoformat() < case["start"] or end.isoformat() > case["end"]:
            raise Invalid("Assurance cycle must be contained in the assessment period")
    return fact


def day(fact):
    from .rules import instant
    return instant(fact["at"]).astimezone(instant("2026-01-01T00:00:00+01:00").tzinfo).date()


def evaluate(control, facts, case):
    from .rules import evaluate as c08, instant
    groups = defaultdict(list)
    for f in facts:
        groups[f["kind"]].append(f)
    findings = [c08(groups["licence"])[0]]

    def emit(check, status, message, evidence, target=None):
        findings.append(dict(check=check, status=status, message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in evidence})],
            **({"target":target} if target else {})))

    def population(pop_kind, row_kind, count_field, key):
        pops, rows = groups[pop_kind], groups[row_kind]
        valid = bool(rows) and {p[count_field] for p in pops} == {len({r[key] for r in rows})} and len({instant(p["at"]) for p in pops}) == 1
        if valid:
            valid = all(instant(r["at"]) == instant(pops[0]["at"]) if control == "C14" else instant(r["at"]) <= instant(pops[0]["at"]) for r in rows)
        emit("population", "evidenced" if valid else "unknown",
             "Reconciled declared population snapshot." if valid else "Obtain one dated full-population snapshot and reconcile every supplied asset/release and its count. Zero population is not proof of operation.",pops+rows)
        return valid

    if control == "C14":
        complete = population("assurance_population","assurance_asset","asset_count","asset")
        assets = groups["assurance_asset"]
        names = {f["asset"] for f in assets}
        scope_ok = all(len({f["classification"] for f in assets if f["asset"] == name}) == 1 for name in names)
        emit("asset_scope", "evidenced" if names and scope_ok else "conflict" if names else "unknown",
             "Confirm the scoped asset inventory and reconcile conflicting classifications; supplied scope is not institution-wide assurance.",assets)
        complete = complete and scope_ok
        schedules = groups["assurance_schedule"]
        schedule_keys = {(f["cycle_start"],f["cycle_end"],f["basis"]) for f in schedules}
        schedule_ok = len(schedule_keys) == 1
        emit("assurance_schedule", "evidenced" if schedule_ok else "conflict" if schedules else "unknown",
             "Confirm the institution's twelve-month cycle and its quarterly boundaries; no calendar-year convention is imposed by this rule.",schedules)
        complete = complete and schedule_ok
        results = groups["assurance_result"]
        ids = {f["exercise"] for f in results}
        orphan = [f for k in ("assurance_coverage","vulnerability_finding") for f in groups[k] if f["exercise"] not in ids or f["asset"] not in names]
        finding_ids = {f["finding"] for f in groups["vulnerability_finding"]}
        orphan += [f for k in ("vulnerability_fix","vulnerability_retest") for f in groups[k] if f["finding"] not in finding_ids or f["asset"] not in names]
        orphan += [f for k in ("vulnerability_fix","vulnerability_retest") for f in groups[k]
                   if f["finding"] in finding_ids and not any(s["finding"]==f["finding"] and s["asset"]==f["asset"] for s in groups["vulnerability_finding"])]
        if orphan:
            complete = False
            emit("population_reconciliation","conflict","Reconcile orphan coverage, findings, fixes or retests with their source exercise, finding and asset.",orphan)
        valid_exercises = {}
        for eid in sorted(ids):
            rows = [r for r in results if r["exercise"] == eid]
            signatures = {(r["activity"],r["assessor"],r["assessor_role"],r["collection"],r["conclusion"],r["finding_count"],instant(r["at"])) for r in rows}
            coverage = [f for f in groups["assurance_coverage"] if f["exercise"] == eid]
            recorded = [f for f in groups["vulnerability_finding"] if f["exercise"] == eid]
            conflict = len(signatures) != 1 or any(len({f["outcome"] for f in coverage if f["asset"]==a})>1 for a in names)
            r = rows[0]
            count_ok = {r["finding_count"]} == {len({f["finding"] for f in recorded})} and ((r["conclusion"]=="no_findings") == (r["finding_count"]==0))
            coverage_ok = bool(names) and {f["asset"] for f in coverage} == names and all(f["outcome"] == "tested" and instant(f["at"]) >= instant(r["at"]) for f in coverage)
            chronology = bool(assets) and all(instant(r["at"]) >= instant(a["at"]) for a in assets) and all(instant(f["at"]) >= instant(r["at"]) for f in recorded)
            third_party = r["activity"] != "penetration_test" or r["assessor_role"] == "third_party"
            status = "conflict" if conflict else "observed_gap" if r["collection"]=="failed" or not third_party or any(f["outcome"] in ("failed","not_tested") for f in coverage) else "evidenced" if r["collection"]=="complete" and coverage_ok and count_ok and chronology and not orphan else "unknown"
            emit("exercise",status,f"{eid}: require a completed scoped report, reconciled asset coverage and finding register; penetration testing must identify a third-party assessor. Failed collection cannot establish a clean result.",rows+coverage+recorded,{"exercise":eid})
            valid_exercises[eid] = status == "evidenced"
        if schedule_ok:
            start_s, end_s, _ = next(iter(schedule_keys))
            start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
            covered = start_s == case["start"] and end_s == case["end"]
            emit("period_coverage","evidenced" if covered else "unknown","The configured cycle covers only its dated interval. Split or separately assess any remaining period.",schedules)
            complete = complete and covered
            windows = [(a,start,end) for a in ACTIVITIES[:3]] + [("internal_scan",add_months(start,i),add_months(start,i+3)-timedelta(days=1)) for i in (0,3,6,9)]
            for activity, begin, finish in windows:
                matching = [r for r in results if r["activity"] == activity and begin <= day(r) <= finish]
                ok = bool(matching) and all(valid_exercises[r["exercise"]] for r in matching)
                emit("assurance_window","evidenced" if ok else "unknown",f"Obtain supported {activity} evidence for {begin} to {finish}; annual activities and each quarterly internal scan are distinct.",matching,
                     {"activity":activity,"window_start":begin.isoformat(),"window_end":finish.isoformat()})
                complete = complete and ok
            outside = [r for r in results if not start <= day(r) <= end]
            if outside:
                complete = False
                emit("population_reconciliation","conflict","An exercise is outside the selected assurance cycle.",outside)
        for fid in sorted(finding_ids):
            source = [f for f in groups["vulnerability_finding"] if f["finding"] == fid]
            signatures = {(f["exercise"],f["asset"],f["severity"],instant(f["at"])) for f in source}
            fixes = [f for f in groups["vulnerability_fix"] if f["finding"]==fid and f["asset"]==source[0]["asset"] and instant(f["at"])>=max(instant(s["at"]) for s in source)]
            retests = [f for f in groups["vulnerability_retest"] if f["finding"]==fid and f["asset"]==source[0]["asset"] and fixes and instant(f["at"])>=max(instant(x["at"]) for x in fixes)]
            newest = max((instant(r["at"]) for r in retests),default=None)
            outcomes = {r["outcome"] for r in retests if instant(r["at"])==newest}
            status = "conflict" if len(signatures)!=1 or len(outcomes)>1 else "evidenced" if outcomes=={"resolved"} else "observed_gap" if outcomes=={"still_present"} else "unknown"
            emit("finding_followup",status,f"{fid}: trace the same source finding and asset through a dated fix and successful retest; a ticket alone is insufficient. No statutory remediation deadline is inferred.",source+fixes+retests,{"finding":fid})
            complete = complete and status=="evidenced"
    else:
        complete = population("release_population","release","release_count","release")
        releases = groups["release"]
        names = {f["release"] for f in releases}
        extras = [f for k in ("release_assessment","release_signoff") for f in groups[k] if f["release"] not in names]
        if extras:
            complete = False
            emit("population_reconciliation","conflict","Assessment or sign-off refers to a release outside the deployment population.",extras)
        for rid in sorted(names):
            deployments = [f for f in releases if f["release"]==rid]
            target = {"release":rid}
            sigs = {(f["product"],f["release_version"],instant(f["at"])) for f in deployments}
            release = deployments[0]
            scope_ok = len(sigs)==1
            evidence = {k:[f for f in groups[k] if f["release"]==rid] for k in ("release_assessment","release_signoff")}
            mismatched = [f for rows in evidence.values() for f in rows if (f["product"],f["release_version"]) != (release["product"],release["release_version"])]
            scope_ok = scope_ok and not mismatched
            emit("release_scope","evidenced" if scope_ok else "conflict",f"{rid}: reconcile the deployed product, immutable version and deployment instant to its assessment and approval.",deployments+mismatched,target)
            complete = complete and scope_ok
            assessments = [f for f in evidence["release_assessment"] if instant(f["at"]) < instant(release["at"])]
            newest = max((instant(f["at"]) for f in assessments),default=None)
            current = [f for f in assessments if instant(f["at"])==newest]
            values = {f["adequacy"] for f in current}
            status = "conflict" if not scope_ok or len(values)>1 else "evidenced" if values=={"supported"} else "observed_gap" if values=={"gap"} or not current and evidence["release_assessment"] else "unknown"
            emit("predeployment_assessment",status,f"{rid}: require a reviewer-supported adequate risk assessment for this exact version strictly before deployment; later evidence does not establish timely assessment.",deployments+evidence["release_assessment"],target)
            complete = complete and status=="evidenced"
            approvals = [f for f in evidence["release_signoff"] if current and newest <= instant(f["at"]) < instant(release["at"])]
            newest_signoff = max((instant(f["at"]) for f in approvals),default=None)
            outcomes = {f["outcome"] for f in approvals if instant(f["at"])==newest_signoff}
            status = "conflict" if not scope_ok or len(outcomes)>1 else "evidenced" if outcomes=={"approved"} and values=={"supported"} else "observed_gap" if outcomes in ({"rejected"},{"pending"}) or not approvals and evidence["release_signoff"] else "unknown"
            emit("predeployment_signoff",status,f"{rid}: require an attributable approval after the selected assessment and strictly before deployment; retroactive approval cannot repair historical timing.",deployments+current+evidence["release_signoff"],target)
            complete = complete and status=="evidenced"
    emit("operation","evidenced" if complete else "partial" if any(f["status"]=="evidenced" for f in findings[1:]) else "unknown",
         "Evidence supports the declared population and dated checks only. Legal applicability, evidence adequacy and any wider institution scope remain under human review.",facts)
    return findings


def requests(facts, findings):
    from .iam_rules import requests as common_requests
    return common_requests(facts,findings)


def resolution(task, baseline, snapshot):
    """Preserve baseline scope, exercises and findings during targeted retests."""
    from .rules import instant
    control, gap = baseline["case"]["control"], task.gap_snapshot
    if control=="C14":
        required = {"assurance_asset":("asset","classification"), "assurance_schedule":("cycle_start","cycle_end","basis"),
                    "vulnerability_finding":("finding","exercise","asset","severity","at")}
        population, field = "assurance_population", "asset_count"
    else:
        required = {"release":("release","product","release_version","at")}
        population, field = "release_population", "release_count"
    for kind, keys in required.items():
        signatures = lambda fs: {tuple(instant(f[k]) if k=="at" else f[k] for k in keys) for f in fs if f["kind"]==kind}
        if not signatures(baseline["facts"]) <= signatures(snapshot["facts"]):
            return False, "Retain the baseline asset/cycle, original finding or deployed release identity."
    old = max((f[field] for f in baseline["facts"] if f["kind"]==population),default=0)
    new = {f[field] for f in snapshot["facts"] if f["kind"]==population}
    if not new or min(new) < old:
        return False, "A smaller replacement population cannot resolve baseline coverage."
    matches = [f for f in snapshot["findings"] if f["check"]==gap["kind"] and f.get("target",{})==gap.get("target",{})]
    if control=="C14" and gap["kind"]=="exercise":
        exercise = gap["target"]["exercise"]
        before = [f for f in baseline["facts"] if f["kind"]=="assurance_result" and f["exercise"]==exercise]
        after = [f for f in snapshot["facts"] if f["kind"]=="assurance_result" and f["exercise"]==exercise]
        if before and not {(f["activity"],instant(f["at"])) for f in before} <= {(f["activity"],instant(f["at"])) for f in after}:
            return False, "Retain the original exercise activity and time. A new attempt is a different exercise, not a rewrite of the failed attempt."
    if control=="C14" and gap["kind"]=="finding_followup":
        fid = gap["target"]["finding"]
        old_times = [instant(f["at"]) for f in baseline["facts"] if f["kind"] in ("vulnerability_fix","vulnerability_retest") and f["finding"]==fid]
        new_times = [instant(f["at"]) for f in snapshot["facts"] if f["kind"]=="vulnerability_retest" and f["finding"]==fid]
        if old_times and (not new_times or max(new_times)<max(old_times)):
            return False, "A successful retest predating the baseline fix or observation cannot resolve the finding."
    return bool(matches) and all(f["status"]=="evidenced" for f in matches), "Retest the same scoped check; original timing and findings remain in history."
