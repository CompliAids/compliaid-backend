"""Verify a local assumed-role profile and save non-secret collector settings.
No credentials, root sign-ins or cloud permission changes are performed here.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError,ClientError

ROOT=Path(__file__).resolve().parents[1]

def matches_role(caller,expected):
    match=re.fullmatch(r"arn:aws:iam::([0-9]{12}):role/(?:[A-Za-z0-9+=,.@_-]+/)*([A-Za-z0-9+=,.@_-]+)",expected)
    return bool(isinstance(caller,str) and match and (caller==expected or caller.startswith(f"arn:aws:sts::{match[1]}:assumed-role/{match[2]}/")))

def configure(expected,profile,region="us-east-1",write=False,session_factory=None):
    if not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,128}",expected):
        raise ValueError("Supply the actual IAM collector ROLE ARN, not an account ID, root/user ARN or an STS session ARN")
    if not re.fullmatch(r"[A-Za-z0-9_.@+=,-]{1,128}",profile):raise ValueError("Supply a valid local profile name")
    if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+",region):raise ValueError("Supply a commercial AWS region")
    # Local setup must not search EC2 instance metadata when credentials are absent.
    os.environ.setdefault("AWS_EC2_METADATA_DISABLED","true")
    session=(session_factory or boto3.Session)(profile_name=profile)
    identity=session.client("sts",region_name="us-east-1",config=Config(connect_timeout=3,read_timeout=7,retries={"max_attempts":1})).get_caller_identity()
    if not matches_role(identity.get("Arn",""),expected):raise ValueError("The profile is not assuming the configured collector role; configuration was not saved")
    settings={"COMPLIAID_AWS_PRINCIPAL_ARN":expected,"AWS_PROFILE":profile,"AWS_DEFAULT_REGION":region}
    if write:
        target=ROOT/"var"/"aws-connection.local.json";target.parent.mkdir(exist_ok=True)
        temporary=target.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(settings,indent=2)+"\n",encoding="utf-8");temporary.replace(target)
    return {"identity_verified":True,"configuration_saved":write,"credentials_saved":False,
            "account_id":identity.get("Account"),"collector_role_arn":expected,
            "http_status":identity.get("ResponseMetadata",{}).get("HTTPStatusCode")}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collector-role-arn",required=True)
    parser.add_argument("--profile",required=True)
    parser.add_argument("--region",default="us-east-1")
    parser.add_argument("--save",action="store_true",help="Save only after the profile identity matches")
    args=parser.parse_args()
    try:result=configure(args.collector_role_arn,args.profile,args.region,args.save)
    except ValueError as error:print(json.dumps({"ready":False,"error":str(error)}));return 2
    except ClientError:print(json.dumps({"ready":False,"error":"AWS rejected the identity request; check sign-in, role trust and profile permissions"}));return 2
    except BotoCoreError:print(json.dumps({"ready":False,"error":"AWS profile/credentials unavailable or expired; sign in locally and retry"}));return 2
    print(json.dumps(result));return 0

if __name__=="__main__":raise SystemExit(main())
