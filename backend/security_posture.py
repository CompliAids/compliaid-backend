"""Bounded, offline security posture preview. Never performs network or provider access.

A verdict describes the supplied snapshot, not independently verified infrastructure.
"""
from datetime import datetime, timedelta, timezone
from collections import Counter
import re

from .evidence import Invalid

VERSION = "security-posture/1"
MAX_AGE = timedelta(hours=24)
MAX_DOMAINS = 10
STATE = ("observed", "unknown", "unavailable", "error")
OUTCOMES = ("Passed", "Failed", "Unknown", "Not applicable", "Unavailable", "Error")
RULES = {
    "EXT-01": ("DNS public address", "Declared resolution for this exact hostname only."),
    "EXT-02": ("TLS identity and renewal", "Declared hostname/chain validity and certificate expiry; 30-day renewal threshold."),
    "EXT-03": ("HTTPS HSTS configuration", "Declared HSTS max-age on an HTTPS observation with valid TLS; no comprehensive header audit."),
    "AWS-01": ("S3 account public access guardrails", "Account-level Block Public Access flags only; not a bucket/object exposure assessment."),
    "AWS-04": ("CloudTrail selected trail configuration", "Selected trail logging, multi-region scope and management event selectors; not event delivery or entire account coverage."),
}
BPA = ("block_public_acls", "ignore_public_acls", "block_public_policy", "restrict_public_buckets")
TRAIL = ("is_logging", "is_multi_region", "management_read", "management_write")


def fields(value, required, allowed, label):
    if not isinstance(value, dict) or not set(required) <= value.keys() or not value.keys() <= set(allowed):
        raise Invalid(f"Unexpected or missing {label} fields")
    return value


def timestamp(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 40:
        raise Invalid("Use an ISO timestamp with UTC offset")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError
        return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise Invalid("Use an ISO timestamp with UTC offset") from None


def hostname(value):
    # ASCII DNS names only in this increment. Do not resolve or inherit scope.
    if not isinstance(value, str) or not 1 <= len(value) <= 254:
        raise Invalid("Supply an exact ASCII hostname")
    value = value.lower().removesuffix(".")
    parts = value.split(".")
    if len(value) > 253 or len(parts) < 2 or not re.fullmatch(r"[a-z][a-z0-9-]*[a-z0-9]|[a-z]", parts[-1]):
        raise Invalid("Supply an exact ASCII hostname")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in parts):
        raise Invalid("Supply an exact ASCII hostname")
    return value


def reference(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise Invalid("Use an opaque account or trail reference, not credentials or an ARN")
    return value


def observation(value, boolean_fields=(), numeric_fields=(), date_fields=()):
    if value is None:
        return {"state": "unknown"}
    names = tuple(boolean_fields) + tuple(numeric_fields) + tuple(date_fields)
    fields(value, ("state",), ("state", *names), "observation")
    state = value["state"]
    if state not in STATE or not isinstance(state, str):
        raise Invalid("Invalid observation state")
    if state != "observed" and set(value) != {"state"}:
        raise Invalid("Non-observed results cannot contain observation values")
    result = {"state": state}
    for name in names:
        val = value.get(name)
        if val is None:
            continue
        if name in boolean_fields:
            if type(val) is not bool:
                raise Invalid(f"{name} must be a boolean or null")
        elif name in numeric_fields:
            if type(val) is not int or not 0 <= val <= 2**31-1:
                raise Invalid(f"{name} must be a non-negative bounded integer or null")
        else:
            val = timestamp(val).isoformat()
        result[name] = val
    return result


def evaluate(snapshot, now=None):
    now = now or datetime.now(timezone.utc)
    fields(snapshot, ("schema_version", "source_mode", "captured_at"),
           ("schema_version", "source_mode", "captured_at", "domains", "aws"), "snapshot")
    if snapshot["schema_version"] != VERSION or snapshot["source_mode"] not in ("simulated", "uploaded"):
        raise Invalid("Use security-posture/1 and simulated or uploaded evidence; live collection is not supported")
    source = snapshot["source_mode"]
    captured = timestamp(snapshot["captured_at"])
    if captured > now:
        raise Invalid("Capture time cannot be in the future")
    stale = now - captured > MAX_AGE
    checks = []

    def result(rule, asset, obs, needed, assess):
        state = obs["state"]
        missing = [k for k in needed if k not in obs]
        if state == "unavailable":
            outcome, reason = "Unavailable", "Declared visibility or permission is unavailable."
        elif state == "error":
            outcome, reason = "Error", "Declared collection failed."
        elif stale:
            outcome, reason = "Unknown", "Capture is older than 24 hours; retest with fresh evidence."
        elif state != "observed" or missing:
            outcome, reason = "Unknown", "Required observation is missing or incomplete."
        else:
            outcome, reason = assess(obs)
        checks.append(dict(check_id=rule, asset=asset, title=RULES[rule][0], limitation=RULES[rule][1],
                           outcome=outcome, reason=reason, missing_fields=missing, observation=obs))

    def bools(names, passed, failed):
        return lambda obs: ("Passed", passed) if all(obs[n] for n in names) else ("Failed", failed)

    def tls_check(obs):
        if not obs["hostname_valid"] or not obs["chain_valid"]:
            return "Failed", "Declared TLS hostname or trust-chain validation failed."
        expiry = timestamp(obs["not_after"])
        if expiry <= now:
            return "Failed", "Declared certificate has expired."
        if expiry <= now + timedelta(days=30):
            return "Failed", "Certificate renewal advisory: declared expiry is within 30 days."
        return "Passed", "Declared identity, chain, and renewal window meet this check."

    domains = snapshot.get("domains", [])
    if not isinstance(domains, list) or len(domains) > MAX_DOMAINS:
        raise Invalid("Supply up to ten exact hostnames")
    seen = set()
    domain_scope = []
    for domain in domains:
        fields(domain, ("hostname",), ("hostname", "dns", "tls", "https"), "domain")
        host = hostname(domain["hostname"])
        if host in seen:
            raise Invalid("Duplicate hostname")
        seen.add(host)
        asset = {"kind": "domain", "hostname": host}
        domain_scope.append(dict(hostname=host, ownership="unverified", monitoring_authorization="not_established"))
        dns = observation(domain.get("dns"), ("public_address_present",))
        tls = observation(domain.get("tls"), ("hostname_valid", "chain_valid"), date_fields=("not_after",))
        https = observation(domain.get("https"), numeric_fields=("hsts_max_age",))
        result("EXT-01", asset, dns, ("public_address_present",), bools(("public_address_present",),
               "Declared DNS resolution includes a public address.", "Declared resolution has no public address."))
        result("EXT-02", asset, tls, ("hostname_valid", "chain_valid", "not_after"), tls_check)

        def hsts_check(obs):
            # The HSTS condition is meaningful only over validated, unexpired TLS.
            if not (tls["state"] == "observed" and tls.get("hostname_valid") is True
                    and tls.get("chain_valid") is True and "not_after" in tls and timestamp(tls["not_after"]) > now):
                return "Unknown", "Valid TLS was not established in the supplied snapshot."
            if obs["hsts_max_age"] == 0:
                return "Failed", "Declared HSTS max-age is zero (disabled)."
            return "Passed", "Declared HSTS max-age is positive."

        result("EXT-03", asset, https, ("hsts_max_age",), hsts_check)

    account_scope = None
    if "aws" in snapshot:
        aws = fields(snapshot["aws"], ("account_ref",), ("account_ref", "s3_bpa", "trail"), "AWS")
        account = reference(aws["account_ref"])
        account_scope = {"account_ref": account, "authorized_account_verified": False, "region_coverage_verified": False}
        bpa = observation(aws.get("s3_bpa"), BPA)
        result("AWS-01", {"kind": "aws_account", "account_ref": account}, bpa, BPA, bools(BPA,
               "All four declared account-level protective flags are enabled.",
               "At least one declared account-level protective flag is disabled; this does not establish public exposure."))
        trail = aws.get("trail")
        trail_ref = None
        trail_obs = None
        if trail is not None:
            fields(trail, ("trail_ref", "observation"), ("trail_ref", "observation"), "selected trail")
            trail_ref = reference(trail["trail_ref"])
            trail_obs = trail["observation"]
        result("AWS-04", {"kind": "aws_trail", "account_ref": account, "trail_ref": trail_ref},
               observation(trail_obs, TRAIL), TRAIL, bools(TRAIL,
               "Declared selected trail configuration meets these four settings.",
               "Declared selected trail configuration lacks one or more required settings."))
    if not checks:
        raise Invalid("Supply at least one hostname or selected AWS account")
    counts = Counter(c["outcome"] for c in checks)
    partial = any(c["outcome"] in ("Unknown", "Unavailable", "Error") for c in checks)
    return dict(schema_version=VERSION, source_mode=source, captured_at=captured.isoformat(), evaluated_at=now.isoformat(),
                freshness="stale" if stale else "fresh_declared", coverage="partial" if partial else "selected_checks_only",
                checks=checks, counts={o: counts[o] for o in OUTCOMES}, domain_scope=domain_scope, aws_scope=account_scope,
                source_claims_verified=False, live_collection=False, compliance_status="not_evaluated",
                requires_human_review=True, last_complete_collection=None,
                limitation="Preview of declared evidence only. No ownership, authorization, provider authenticity, estate completeness or compliance is established.")
