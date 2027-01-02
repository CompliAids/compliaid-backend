"""Assessment-scoped dry-run and evidence packaging; existing intake handles persistence."""
import base64
import json
from uuid import uuid4
from . import collector_format as fmt, delegation, jobs, security_posture, service, shared_evidence
from .evidence import Invalid
from .views import api


def native(request, case, write=False):
    jobs.member(request, write=write)
    if delegation.current():
        raise PermissionError("Native workspace membership required for security posture previews")
    shared_evidence.require_access(case["id"])


def snapshot(request):
    # Smaller boundary than generic evidence uploads; reject duplicate keys and non-finite numbers.
    if len(request.body) > 65536:
        raise Invalid("Security posture snapshot exceeds 64 KiB")
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise Invalid("Duplicate JSON keys are not allowed")
            value[key] = item
        return value
    def reject_constant(_):
        raise Invalid("Non-finite JSON constants are not allowed")
    try:
        return json.loads(request.body, object_pairs_hook=unique, parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Invalid("Expected a bounded JSON snapshot") from None


@api("GET")
def schema(request, case):
    native(request, case)
    return dict(schema_version=security_posture.VERSION, live_collection=False, source_modes=["simulated", "uploaded"],
                observation_states=list(security_posture.STATE), max_domains=security_posture.MAX_DOMAINS,
                max_age_hours=24, rules=[dict(check_id=k, title=v[0], limitation=v[1]) for k,v in security_posture.RULES.items()],
                requires_human_review=True, source_claims_verified=False)


@api("POST", audit=True)
def preview(request, case):
    native(request, case, write=True)
    return {**security_posture.evaluate(snapshot(request)), "assessment_id": case["id"], "workspace_id": case["workspace"]}


@api("POST", audit=True)
def bundle(request, case):
    native(request, case, write=True)
    report = security_posture.evaluate(snapshot(request))
    # Keep contextual caveats in each record so extraction/review cannot lose the source mode.
    context = {k: report[k] for k in ("schema_version", "source_mode", "captured_at", "evaluated_at", "freshness", "coverage",
        "source_claims_verified", "live_collection", "compliance_status", "requires_human_review", "limitation")}
    rows = [{**context, "record_type": "security_posture_summary", "counts": report["counts"],
             "domain_scope": report["domain_scope"], "aws_scope": report["aws_scope"]}]
    rows.extend({**context, "record_type": "security_posture_observation", **{k: v for k, v in check.items() if k != "limitation"},
                 "check_limitation": check["limitation"]} for check in report["checks"])
    data = service.canonical(rows).encode()
    scope = {k: case[k] for k in ("entity", "application", "environment", "start", "end")}
    captured = report["captured_at"]
    manifest = dict(schema_version=fmt.VERSION, bundle_id=str(uuid4()), workspace_id=case["workspace"],
        collector=dict(name="security_posture", version="1.0", provider="unselected", mode="read_only", permissions=["read:declared-snapshot"]),
        scope=scope, capture=dict(started_at=captured, completed_at=captured),
        files=[dict(file_id="posture", path="files/posture.json", sha256=service.digest(data), size=len(data),
                    media_type="application/json", evidence_kind="configuration", captured_at=captured)],
        warnings=["source_unverified", "selected_checks_only", "simulated_evidence" if report["source_mode"] == "simulated" else "uploaded_evidence"]
        + (["partial_collection"] if report["coverage"] == "partial" else []))
    fmt.validate(manifest, case)
    archive = fmt.build(manifest, {"posture": data})
    receipt = fmt.preview(manifest, case, service.digest(archive), len(archive))
    return dict(report=report, manifest=manifest, archive_base64=base64.b64encode(archive).decode("ascii"),
                preview=receipt, upload_url=f"/v1/assessments/{case['id']}/collector-bundles",
                uploaded=False, requires_customer_upload_approval=True)
