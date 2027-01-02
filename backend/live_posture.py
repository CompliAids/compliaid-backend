"""Server-only normalisation of bounded collector observations into posture checks.
Public uploaded snapshots still cannot assert live provenance or control approval.
"""
import hashlib
import re
from collections import Counter
from datetime import datetime, timezone
from . import security_posture as posture

BPA={"BlockPublicAcls":"block_public_acls","IgnorePublicAcls":"ignore_public_acls","BlockPublicPolicy":"block_public_policy","RestrictPublicBuckets":"restrict_public_buckets"}

def management_coverage(selectors):
    if not isinstance(selectors,dict) or selectors.get("AdvancedEventSelectors"):
        return None,None
    basic=selectors.get("EventSelectors")
    if not isinstance(basic,list):return None,None
    read=write=False;incomplete=False
    for item in basic:
        if not isinstance(item,dict) or type(item.get("IncludeManagementEvents")) is not bool:
            incomplete=True;continue
        if not item["IncludeManagementEvents"]:continue
        mode=item.get("ReadWriteType");excluded=item.get("ExcludeManagementEventSources")
        if mode not in ("All","ReadOnly","WriteOnly") or not isinstance(excluded,list) or excluded:
            incomplete=True;continue
        read|=mode in ("All","ReadOnly");write|=mode in ("All","WriteOnly")
    return (True if read else None if incomplete else False,True if write else None if incomplete else False)

def report(snapshot,kind):
    value=posture.evaluate(snapshot)
    value.update(source_mode="live",live_collection=True,freshness="fresh_collected",source_claims_verified=False,
        collector=kind,requires_human_review=True,compliance_status="not_evaluated",
        limitation="Bounded collector observations only. Not a signed source-authenticity receipt, estate-wide assurance or compliance approval.")
    for scope in value["domain_scope"]:
        scope.update(ownership="verified_for_collection",monitoring_authorization="verified_before_collection")
    if value["aws_scope"] is not None:
        value["aws_scope"]["authorized_account_verified"]=True
    for check in value["checks"]:
        check["reason"]=check["reason"].replace("Declared","Collected").replace("declared","collected")
    return value

def domain_evaluation(value):
    tls=value.get("tls",{});http=value.get("http",{})
    domain={"hostname":value["host"],"dns":{"state":"observed","public_address_present":bool(value["addresses"])} if value.get("addresses") else {"state":"unknown"}}
    if tls.get("certificate_verified") is True:
        domain["tls"]={"state":"observed","hostname_valid":True,"chain_valid":True,"not_after":tls.get("certificate_expires_at")}
    else:domain["tls"]={"state":"unknown"}
    hsts=http.get("hsts")
    match=re.search(r"(?:^|;)\s*max-age\s*=\s*([0-9]+)\s*(?:;|$)",hsts or "",re.I)
    domain["https"]={"state":"unknown"}
    if 200<=http.get("status_code",0)<300:
        if hsts is None:domain["https"]={"state":"observed","hsts_max_age":0}
        elif match and int(match[1])<=2**31-1:domain["https"]={"state":"observed","hsts_max_age":int(match[1])}
    return report({"schema_version":posture.VERSION,"source_mode":"uploaded","captured_at":value.get("captured_at") or datetime.now(timezone.utc).isoformat(),"domains":[domain]},"verified_domain")

def aws_evaluation(value):
    records=value.get("records",[])
    bpa=next((r.get("observation",{"state":"unknown"}) for r in records if r.get("kind")=="s3_account_guardrails"),{"state":"unknown"})
    account=value.get("identity",{}).get("account_id","")
    ref="account-"+hashlib.sha256(account.encode()).hexdigest()[:16]
    trails=[r for r in records if r.get("kind")=="cloudtrail"] or [{}]
    combined=None
    for index,trail in enumerate(trails):
        observation={"state":trail.get("observation_state","observed" if trail else "unknown")}
        if observation["state"]=="observed":
            observation.update({key:trail.get(source) if type(trail.get(source)) is bool else None for key,source in (("is_logging","is_logging"),("is_multi_region","multi_region"),("management_read","management_read"),("management_write","management_write"))})
        aws={"account_ref":ref,"s3_bpa":bpa,"trail":{"trail_ref":"trail-"+str(index+1),"observation":observation}}
        current=report({"schema_version":posture.VERSION,"source_mode":"uploaded","captured_at":value.get("collected_at") or datetime.now(timezone.utc).isoformat(),"aws":aws},"authorised_aws")
        if combined is None:combined=current
        else:combined["checks"].extend(c for c in current["checks"] if c["check_id"]=="AWS-04")
    counts=Counter(c["outcome"] for c in combined["checks"])
    combined["counts"]={key:counts[key] for key in posture.OUTCOMES}
    combined["coverage"]="partial" if any(counts[key] for key in ("Unknown","Unavailable","Error")) else "selected_checks_only"
    return combined
