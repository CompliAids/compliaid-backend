#!/usr/bin/env python3
"""Customer-run, read-only AWS sandbox snapshot. Does not upload or alter AWS.

Requires optional boto3 in the customer's environment. The web backend never calls this script.
"""
import argparse
from datetime import datetime, timezone
import json
import re
import sys

BPA_FIELDS = {"BlockPublicAcls":"block_public_acls", "IgnorePublicAcls":"ignore_public_acls",
              "BlockPublicPolicy":"block_public_policy", "RestrictPublicBuckets":"restrict_public_buckets"}


class ScopeError(ValueError):
    pass


def scope(account, region, trail_arn, account_ref, trail_ref):
    if not re.fullmatch(r"[0-9]{12}", account) or not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+", region):
        raise ScopeError("Specify the exact approved AWS account ID and home region")
    if not re.fullmatch(rf"arn:aws:cloudtrail:{re.escape(region)}:{account}:trail/[A-Za-z0-9_.-]{{3,128}}", trail_arn):
        raise ScopeError("Selected trail must be in the approved account and home region (commercial AWS only)")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", ref) for ref in (account_ref, trail_ref)):
        raise ScopeError("Use opaque account and trail references")


def checked_bool(source, key):
    value = source.get(key) if isinstance(source, dict) else None
    return value if type(value) is bool else None


def failure(exc):
    # Never return provider exception strings, credentials, ARNs or raw responses.
    response = getattr(exc,"response", None)
    code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
    if code in ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnrecognizedClientException", "ExpiredToken", "ExpiredTokenException", "InvalidClientTokenId", "TrailNotFoundException"):
        return {"state":"unavailable"}
    if code in ("NoSuchPublicAccessBlockConfiguration", "NoSuchPublicAccessBlockConfigurationException"):
        return {"state":"unknown"}
    return {"state":"error"}


def management_coverage(selectors):
    """Conservative basic-selector subset only. Advanced or ambiguous selectors remain unknown."""
    if not isinstance(selectors, dict) or selectors.get("AdvancedEventSelectors"):
        return None, None
    basic = selectors.get("EventSelectors")
    if not isinstance(basic, list) or not basic:
        return None, None
    read = write = False
    incomplete = False
    for selector in basic:
        if not isinstance(selector, dict) or type(selector.get("IncludeManagementEvents")) is not bool:
            incomplete = True
            continue
        if not selector["IncludeManagementEvents"]:
            continue
        mode = selector.get("ReadWriteType")
        excluded = selector.get("ExcludeManagementEventSources")
        if mode not in ("All", "ReadOnly", "WriteOnly") or not isinstance(excluded, list):
            incomplete = True
            continue
        if excluded:
            incomplete = True
            continue
        read |= mode in ("All", "ReadOnly")
        write |= mode in ("All", "WriteOnly")
    return (True if read else None if incomplete else False, True if write else None if incomplete else False)


def capture(session, *, account, region, trail_arn, account_ref, trail_ref, config=None):
    scope(account,region,trail_arn,account_ref,trail_ref)
    captured = datetime.now(timezone.utc).isoformat()
    def client(name):
        return session.client(name, region_name=region, config=config)
    # Verify the credential's account before any service-specific operation.
    try:
        identity = client("sts").get_caller_identity()
    except Exception:
        raise ScopeError("Unable to verify AWS caller account; no posture checks ran") from None
    if not isinstance(identity, dict) or identity.get("Account") != account:
        raise ScopeError("AWS caller account differs from the approved account; no posture checks ran")
    try:
        response = client("s3control").get_public_access_block(AccountId=account)
        flags = response.get("PublicAccessBlockConfiguration", {})
        bpa = dict(state="observed", **{dst: checked_bool(flags,src) for src,dst in BPA_FIELDS.items()})
    except Exception as exc:
        bpa = failure(exc)
    try:
        cloudtrail = client("cloudtrail")
        trail = cloudtrail.get_trail(Name=trail_arn).get("Trail", {})
        if trail.get("TrailARN") != trail_arn or trail.get("HomeRegion") != region:
            trail_observation = {"state":"unknown"}
        else:
            status = cloudtrail.get_trail_status(Name=trail_arn)
            selectors = cloudtrail.get_event_selectors(TrailName=trail_arn)
            if selectors.get("TrailARN") != trail_arn:
                trail_observation = {"state":"unknown"}
            else:
                read, write = management_coverage(selectors)
                trail_observation = dict(state="observed", is_logging=checked_bool(status,"IsLogging"),
                    is_multi_region=checked_bool(trail,"IsMultiRegionTrail"), management_read=read, management_write=write)
    except Exception as exc:
        trail_observation = failure(exc)
    return dict(schema_version="security-posture/1", source_mode="uploaded", captured_at=captured,
                aws=dict(account_ref=account_ref, s3_bpa=bpa, trail=dict(trail_ref=trail_ref, observation=trail_observation)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="Existing approved local AWS CLI/SDK profile")
    parser.add_argument("--account", required=True); parser.add_argument("--region", required=True)
    parser.add_argument("--trail-arn", required=True); parser.add_argument("--account-ref", required=True)
    parser.add_argument("--trail-ref", required=True)
    parser.add_argument("--approved-sandbox", action="store_true", required=True, help="Confirm authorization for this sandbox account and selected trail")
    args = parser.parse_args()
    try:
        scope(args.account,args.region,args.trail_arn,args.account_ref,args.trail_ref)
        import boto3
        from botocore.config import Config
        config = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 1}, ignore_configured_endpoint_urls=True)
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        result = capture(session, account=args.account, region=args.region, trail_arn=args.trail_arn,
                         account_ref=args.account_ref, trail_ref=args.trail_ref, config=config)
        print(json.dumps(result, indent=2))
    except ScopeError as exc:
        print(str(exc), file=sys.stderr); return 1
    except ImportError:
        print("Install boto3 in the separate customer-run collector environment", file=sys.stderr); return 1
    except Exception:
        print("Cannot initialise AWS collector; check local profile and SDK configuration", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
