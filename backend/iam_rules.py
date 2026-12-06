"""Bounded, human-confirmed C09/C17 evidence checks. Never a legal conclusion."""
from collections import defaultdict
from .evidence import Invalid

FIELDS = {
    "auth_population": (),
    "auth_path": ("path", "audience", "criticality", "sensitivity"),
    "auth_config": ("path", "mfa", "rbac", "layered"),
    "auth_test": ("path", "outcome"),
    "log_policy": ("cadence", "retention_basis"),
    "log_population": (),
    "privileged_event": ("event", "account", "action"),
    "retained_log": ("event", "account", "action", "event_at"),
    "log_review": ("event", "reviewer", "outcome"),
    "log_exception_closed": ("event", "reviewer", "reason"),
}
KINDS = {"C09": {"licence", "auth_population", "auth_path", "auth_config", "auth_test"},
         "C17": {"licence", "log_policy", "log_population", "privileged_event", "retained_log", "log_review", "log_exception_closed"}}
PROVISIONS = {"C08": ("III.1.1.b",), "C09": ("III.1.1.d", "III.1.1.e"), "C17": ("III.1.2.d",)}
SUPPORTED = frozenset(PROVISIONS)


def validate(fact, raw, case):
    from .rules import instant
    kind = fact["kind"]
    for field, values in {
        "auth_path": {"audience": ("employees", "customers", "third_party"), "criticality": ("critical", "noncritical")},
        "auth_config": {"mfa": ("enforced", "not_enforced", "unknown"), "rbac": ("implemented", "not_implemented", "unknown"),
                        "layered": ("implemented", "not_implemented", "unknown")},
        "auth_test": {"outcome": ("mfa_required", "bypassed")},
        "log_review": {"outcome": ("clear", "exception")},
    }.get(kind, {}).items():
        if fact[field] not in values:
            raise Invalid(f"{field} must be one of: {', '.join(values)}")
    if kind in ("auth_population", "log_population"):
        field = "path_count" if kind == "auth_population" else "event_count"
        count = raw.get(field)
        if isinstance(count, str) and count.isascii() and count.isdigit():
            count = int(count)
        if type(count) is not int or not 0 <= count <= 5000:
            raise Invalid(f"{field} must be an integer from 0 to 5000")
        fact[field] = count
    if kind == "retained_log":
        if instant(fact["event_at"]) > instant(fact["at"]):
            raise Invalid("Log observation must not precede the event")
        day = instant(fact["event_at"]).astimezone(instant(case["start"]+"T00:00:00+01:00").tzinfo).date().isoformat()
        if not case["start"] <= day <= case["end"]:
            raise Invalid("Logged event is outside the assessment period")
    return fact


def evaluate(control, facts):
    from .rules import evaluate as c08, instant
    groups = defaultdict(list)
    for fact in facts:
        groups[fact["kind"]].append(fact)
    findings = [c08(groups["licence"])[0]]

    def emit(check, status, message, evidence, target=None):
        findings.append(dict(check=check, status=status, message=message,
            citations=[dict(version=v, locator=l) for v,l in sorted({(f["version"],f["locator"]) for f in evidence})],
            **({"target":target} if target else {})))

    def latest(rows):
        return [f for f in rows if instant(f["at"]) == max(instant(r["at"]) for r in rows)] if rows else []

    def population(kind, field, rows, key):
        pops = groups[kind]
        counts = {f[field] for f in pops}
        # Multiple population snapshots are ambiguous, even when counts agree.
        valid = bool(rows) and counts == {len({f[key] for f in rows})} and len({instant(f["at"]) for f in pops}) == 1
        if valid:
            valid = all(instant(f["at"]) == instant(pops[0]["at"]) if kind == "auth_population" else instant(f["at"]) <= instant(pops[0]["at"]) for f in rows)
        emit("population", "evidenced" if valid else "unknown",
             "Reconciled supplied population snapshot." if valid else "Obtain one dated population snapshot and reconcile every supplied path/event and its count; zero or unknown coverage is not proof of operation.", pops+rows)
        return valid

    if control == "C09":
        paths = groups["auth_path"]
        complete = population("auth_population", "path_count", paths, "path")
        names = {f["path"] for f in paths}
        extras = [f for f in groups["auth_config"]+groups["auth_test"] if f["path"] not in names]
        if extras:
            complete = False
            emit("population_reconciliation", "conflict", "Configuration or test names a path outside the supplied inventory.", extras)
        for name in sorted(names):
            target = {"path":name}
            inventory = [f for f in paths if f["path"] == name]
            configs = latest([f for f in groups["auth_config"] if f["path"] == name and instant(f["at"]) >= max(instant(p["at"]) for p in inventory)])
            scope_conflict = len({(f["audience"],f["criticality"],f["sensitivity"]) for f in inventory}) != 1
            if scope_conflict:
                complete = False
                emit("path_scope", "conflict", f"Reconcile audience, criticality and sensitivity for {name}.", inventory, target)
            for field, good in (("mfa","enforced"), ("rbac","implemented"), ("layered","implemented")):
                values = {f[field] for f in configs}
                status = "conflict" if len(values)>1 else "evidenced" if values == {good} else "unknown" if not values or values == {"unknown"} else "observed_gap"
                if scope_conflict:
                    status = "conflict"
                emit(field, status, f"{name}: {field} configuration must be scoped to this path; exceptions do not automatically waive the source requirement.", inventory+configs, target)
                complete = complete and status == "evidenced"
            tests = [f for f in groups["auth_test"] if f["path"] == name and configs and instant(f["at"]) >= instant(configs[0]["at"])]
            values = {f["outcome"] for f in tests}
            status = "observed_gap" if "bypassed" in values else "evidenced" if values == {"mfa_required"} and not scope_conflict else "unknown"
            emit("authentication_test", status, f"{name}: corroborate MFA enforcement with a dated sign-in outcome after the configuration observation; enrolment alone is insufficient.", configs+tests, target)
            complete = complete and status == "evidenced"
    else:
        policies = groups["log_policy"]
        consistent = len({(f["cadence"],f["retention_basis"]) for f in policies}) == 1
        events = groups["privileged_event"]
        consistent = consistent and bool(events) and all(instant(p["at"]) <= min(instant(e["at"]) for e in events) for p in policies)
        emit("log_policy", "evidenced" if consistent else "conflict" if policies else "unknown",
             "Confirm the applicable review cadence and retention basis; no universal review interval or retention duration is inferred.", policies)
        complete = population("log_population", "event_count", events, "event") and consistent
        names = {f["event"] for f in events}
        extras = [f for kind in ("retained_log","log_review","log_exception_closed") for f in groups[kind] if f["event"] not in names]
        if extras:
            complete = False
            emit("population_reconciliation", "conflict", "Log or review names an event outside the supplied source population.", extras)
        for name in sorted(names):
            target = {"event":name}
            source = [f for f in events if f["event"] == name]
            logs = [f for f in groups["retained_log"] if f["event"] == name]
            signatures = {(f["account"],f["action"],instant(f["at"])) for f in source}
            matched = [f for f in logs if (f["account"],f["action"],instant(f["event_at"])) in signatures]
            status = "conflict" if len(signatures)!=1 or len(matched)!=len(logs) else "evidenced" if matched else "unknown"
            emit("log_preservation", status, f"{name}: reconcile source action, account and event time to an observed retained log. This sample does not establish full retention-period coverage.", source+logs, target)
            complete = complete and status == "evidenced"
            reviews = [f for f in groups["log_review"] if f["event"] == name and matched and instant(f["at"]) >= min(instant(l["at"]) for l in matched)]
            # Contradictions remain visible; a later clear review cannot erase an exception.
            outcomes = {f["outcome"] for f in reviews}
            closed = [f for f in groups["log_exception_closed"] if f["event"] == name and reviews and instant(f["at"]) >= max(instant(r["at"]) for r in reviews)]
            status = "unknown" if not reviews else "conflict" if len(outcomes)>1 else "observed_gap" if outcomes == {"exception"} and not closed else "evidenced"
            if len(signatures)!=1:
                status = "conflict"
            emit("log_review", status, f"{name}: require an attributable dated review and follow-up for any exception. Log collection alone does not establish review or regularity over the full period.", source+matched+reviews+closed, target)
            complete = complete and status == "evidenced"
    emit("operation", "evidenced" if complete else "partial" if any(f["status"]=="evidenced" for f in findings[1:]) else "unknown",
         "Evidence supports the supplied population and observations only; full-period effectiveness and legal applicability require human review.", facts)
    return findings


def requests(facts, findings):
    result = []
    if not any(f["kind"] == "licence" for f in facts):
        result.append(dict(kind="licence",request="Obtain the assessed entity's dated licence record.",citations=[]))
    for f in findings:
        if f["check"] not in ("licence","operation") and f["status"] != "evidenced":
            result.append(dict(kind=f["check"],request=f["message"],citations=f["citations"],target=f.get("target",{})))
    return result


def resolution(task, baseline, snapshot):
    from .rules import instant
    key = "path" if baseline["case"]["control"] == "C09" else "event"
    kind = "auth_path" if key == "path" else "privileged_event"
    old = {f[key] for f in baseline["facts"] if f["kind"] == kind}
    new = {f[key] for f in snapshot["facts"] if f["kind"] == kind}
    if not old <= new:
        return False, "The retest must retain the baseline population identifiers."
    signature = (lambda f: (f["path"],f["audience"],f["criticality"],f["sensitivity"])) if key == "path" else (lambda f: (f["event"],f["account"],f["action"],instant(f["at"])))
    if not {signature(f) for f in baseline["facts"] if f["kind"] == kind} <= {signature(f) for f in snapshot["facts"] if f["kind"] == kind}:
        return False, "The retest must preserve baseline path scope or the original privileged event identity."
    gap = task.gap_snapshot
    if gap["kind"] in ("population", "population_reconciliation"):
        population_kind, count_field = ("auth_population","path_count") if key == "path" else ("log_population","event_count")
        old_count = max((f[count_field] for f in baseline["facts"] if f["kind"] == population_kind), default=0)
        new_counts = {f[count_field] for f in snapshot["facts"] if f["kind"] == population_kind}
        if not new_counts or min(new_counts) < old_count:
            return False, "A smaller replacement count cannot resolve unknown baseline coverage."
    if key == "path" and gap.get("target"):
        target = gap["target"]["path"]
        old_times = [instant(f["at"]) for f in baseline["facts"] if f["kind"] in ("auth_config","auth_test") and f["path"] == target]
        current = [f for f in snapshot["facts"] if f["kind"] in ("auth_config","auth_test") and f["path"] == target]
        if old_times and (not current or min(instant(f["at"]) for f in current) < max(old_times)):
            return False, "Fix observations must not predate the baseline configuration or sign-in evidence."
    found = [f for f in snapshot["findings"] if f["check"] == gap["kind"] and f.get("target",{}) == gap.get("target",{})]
    return bool(found) and all(f["status"] == "evidenced" for f in found), "Retest the same scoped check and target; historical findings remain recorded."
