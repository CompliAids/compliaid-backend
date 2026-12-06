"""Deterministic checks over human-confirmed C08 facts, independent of filenames and case IDs."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from .evidence import Invalid, string
from . import control_registry as registry

VERSION = "C08/1"
FIELDS = {
    "licence": ("class",), "schedule": ("cadence",), "full_roster": (),
    "grant": ("account", "permission"), "decision": ("account", "permission", "action", "reason", "reviewer"),
    "ticket_closed": ("account", "permission"), "effective_state": ("account", "permission", "state"),
    "role_ended": ("account", "permission"), "review_skipped": ("reason",),
}
FIELDS.update(registry.FIELDS)


def version(control):
    return VERSION if control == "C08" else control + "/1"


def instant(value):
    try:
        stamp = datetime.fromisoformat(string(value, "timestamp"))
    except ValueError as exc:
        raise Invalid("Use an ISO timestamp with UTC offset") from exc
    if stamp.utcoffset() is None:
        raise Invalid("Timestamp requires a UTC offset")
    return stamp


def validate_fact(raw, case, available):
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str) or raw["kind"] not in FIELDS:
        raise Invalid("Unrecognised fact kind")
    kind = raw["kind"]
    allowed = set(FIELDS) - set(registry.FIELDS) if case.get("control", "C08") == "C08" else registry.KINDS.get(case["control"], set())
    if kind not in allowed:
        raise Invalid("Fact kind does not belong to this assessment control")
    eid = string(raw.get("version"), "evidence version")
    loc = string(raw.get("locator"), "locator")
    if (eid, loc) not in available:
        raise Invalid("Citation must resolve to a current evidence version and locator in this assessment")
    fact = {"kind": kind, "version": eid, "locator": loc, "at": string(raw.get("at"), "timestamp")}
    stamp = instant(fact["at"])
    # The assessment date interval uses Lagos local time.
    day = stamp.astimezone(timezone(timedelta(hours=1))).date().isoformat()
    if day > case["end"] or day < case["start"] and kind not in registry.PREPERIOD:
        raise Invalid("Fact is outside the assessment period; use the effective observation within scope")
    for field in FIELDS[kind]:
        fact[field] = string(raw.get(field), field, 8000 if case["control"]=="C11" and kind=="response_plan_field" and field=="value" else 2000 if case["control"] in ("C02","C03","C04","C11") else 1000)
    if kind == "full_roster":
        count = raw.get("pair_count")
        if type(count) is not int or not 0 <= count <= 5000:
            raise Invalid("Confirm the number of distinct account-permission pairs in the source population")
        fact["pair_count"] = count
    if kind == "decision" and fact["action"] not in ("retain", "remove"):
        raise Invalid("Decision action must be retain or remove")
    if kind == "effective_state" and fact["state"] not in ("present", "absent"):
        raise Invalid("Effective state must be present or absent")
    return registry.validate(fact, raw, case) if kind in registry.FIELDS else fact


def evaluate(facts, control="C08", case=None):
    if control != "C08":
        return registry.evaluate(control, facts, case)
    groups = defaultdict(list)
    for fact in facts:
        groups[fact["kind"]].append(fact)
    findings = []

    def finding(check, status, message, evidence):
        cites = sorted({(f["version"], f["locator"]) for f in evidence})
        findings.append(dict(check=check, status=status, message=message,
                             citations=[dict(version=v, locator=l) for v, l in cites]))

    licences = groups["licence"]
    classes = {f["class"].casefold().strip() for f in licences}
    bank_classes = {"commercial bank","merchant bank","non-interest bank","payment service bank"}
    if classes and classes <= bank_classes:
        scope = "Bank class identified. Refer this candidate mapping to counsel."
    elif classes and classes <= {"non-bank pssp","pssp","payment solution service provider"}:
        scope = "Non-bank provider identified. Withhold a B02 legal finding and confirm the governing instrument."
    else:
        scope = "Request or clarify the assessed entity's dated licence record."
    finding("licence", "pending_legal_review", scope + " Classes recorded: " +
            (", ".join(sorted(classes)) or "unknown"), licences)
    cadences = {f["cadence"] for f in groups["schedule"]}
    finding("schedule", "conflict" if len(cadences)>1 else ("evidenced" if cadences else "unknown"),
            ", ".join(sorted({f["cadence"] for f in groups["schedule"]})) or "Request the applicable review schedule.",
            groups["schedule"])
    rosters = groups["full_roster"]
    dates = {instant(f["at"]) for f in rosters}
    if len(dates) > 1:
        raise Invalid("Select a single review population snapshot for each run")
    grants = defaultdict(list)
    decisions = defaultdict(list)
    for f in groups["grant"]:
        if dates and instant(f["at"]) not in dates:
            raise Invalid("Grant time must match the confirmed population snapshot")
        grants[f["account"], f["permission"]].append(f)
    for f in groups["decision"]:
        decisions[f["account"], f["permission"]].append(f)
    supported = 0
    removals = []
    for key, population in sorted(grants.items()):
        after = max(instant(f["at"]) for f in population)
        reviews = [f for f in decisions[key] if instant(f["at"]) >= after]
        label = " / ".join(key)
        if not reviews:
            finding("decision", "unknown", f"Request a dated, justified review decision for {label}.", population)
        elif len({f["action"] for f in reviews}) > 1:
            finding("decision", "conflict", f"Reconcile inconsistent review decisions for {label}.", population + reviews)
        else:
            supported += 1
            action = reviews[0]["action"]
            finding("decision", "evidenced", f"{label}: {action}.", population + reviews)
            if action == "remove":
                removals.append((key, reviews))
    skips = groups["review_skipped"]
    if skips:
        status = "conflict" if groups["decision"] else "documented_missed"
    elif rosters and {r["pair_count"] for r in rosters} == {len(grants)} and grants and supported == len(grants) and set(decisions) <= set(grants):
        status = "evidenced"
    elif supported:
        status = "partial"
    else:
        status = "unknown"
    coverage = f"{supported} of {len(grants)} supplied account-permission pairs have supported decisions."
    if not rosters:
        coverage += " Request confirmation of the complete population."
    elif {r["pair_count"] for r in rosters} != {len(grants)} or set(decisions) - set(grants):
        coverage += " Reconcile reviewed accounts and permissions to the full source population."
    if not grants:
        coverage += " Request a dated roster and the corresponding decisions."
    finding("operation", status, coverage, rosters + groups["grant"] + groups["decision"] + skips)

    def matching(kind, key):
        return [f for f in groups[kind] if (f["account"], f["permission"]) == key]

    for key, reviews in removals:
        start = min(instant(r["at"]) for r in reviews)
        states = [f for f in matching("effective_state", key) if instant(f["at"]) >= start]
        tickets = matching("ticket_closed", key)
        state = "unknown"
        if states:
            newest = max(instant(f["at"]) for f in states)
            values = {f["state"] for f in states if instant(f["at"]) == newest}
            state = "conflict" if len(values) > 1 else ("confirmed" if values == {"absent"} else "still_present")
        finding("removal", state, " / ".join(key) + ": verify effective access after the removal decision.",
                reviews + tickets + states)
    for event in groups["role_ended"]:
        key = (event["account"], event["permission"])
        observed = [f for f in matching("effective_state", key) if instant(f["at"]) >= instant(event["at"])]
        present = [f for f in observed if f["state"] == "present"]
        finding("role_change", "observed_present" if present else "verify_timing",
                "Compare the role end with the effective grant history for " + " / ".join(key) + ".",
                [event] + observed)
    return findings

