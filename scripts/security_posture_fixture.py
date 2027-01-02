#!/usr/bin/env python3
"""Print a fictional security-posture/1 request for the integration UI. No network."""
import argparse
from datetime import datetime, timedelta, timezone
import json


def fixture(scenario):
    now = datetime.now(timezone.utc)
    data = dict(schema_version="security-posture/1", source_mode="simulated", captured_at=now.isoformat(),
        domains=[dict(hostname="demo.example.test", dns=dict(state="observed", public_address_present=True),
            tls=dict(state="observed", hostname_valid=True, chain_valid=True, not_after=(now+timedelta(days=60)).isoformat()),
            https=dict(state="observed", hsts_max_age=31536000))],
        aws=dict(account_ref="fictional-account", s3_bpa=dict(state="observed", block_public_acls=True,
            ignore_public_acls=True, block_public_policy=True, restrict_public_buckets=True),
            trail=dict(trail_ref="fictional-trail", observation=dict(state="observed", is_logging=True,
                is_multi_region=True, management_read=True, management_write=True))))
    if scenario == "mixed":
        data["domains"][0]["tls"]["not_after"] = (now+timedelta(days=5)).isoformat()
        data["domains"][0]["https"] = {"state":"error"}
        data["aws"]["s3_bpa"] = {"state":"unavailable"}
        data["aws"]["trail"]["observation"].pop("management_read")
    elif scenario == "stale":
        data["captured_at"] = (now-timedelta(hours=25)).isoformat()
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("good", "mixed", "stale"))
    print(json.dumps(fixture(parser.parse_args().scenario), indent=2))
