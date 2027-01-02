"""Opt-in local startup STS verification in the actual API/worker process.

No credential values or session ARN are persisted. No AWS infrastructure is changed.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.configure_local_aws import configure

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('component',choices=['api','worker'])
    component=parser.parse_args().component
    receipt=dict(component=component,pid=os.getpid(),captured_at=datetime.now(timezone.utc).isoformat(),
                 profile=os.environ.get('AWS_PROFILE'),region=os.environ.get('AWS_DEFAULT_REGION'),
                 analyst_enabled=os.environ.get('ANALYST_ENABLED')=='1',inference_enabled=os.environ.get('LFM3_ENABLE_INFERENCE')=='1')
    try:
        receipt.update(configure(os.environ.get('COMPLIAID_AWS_PRINCIPAL_ARN',''),os.environ.get('AWS_PROFILE',''),os.environ.get('AWS_DEFAULT_REGION','eu-north-1')))
    except Exception as exc:
        receipt.update(identity_verified=False,error_type=type(exc).__name__,credentials_saved=False)
    target=ROOT/'var'/('aws-identity-'+component+'.json')
    target.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    if not receipt['identity_verified']:
        raise SystemExit('AWS startup identity verification failed; see the sanitized local identity receipt.')
    if component=='api':
        sys.argv=['scripts/run_connected_api.py'];runpy.run_path(str(ROOT/'scripts/run_connected_api.py'),run_name='__main__')
    else:
        sys.argv=['manage.py','process_jobs','--watch','--poll-seconds','1'];runpy.run_path(str(ROOT/'manage.py'),run_name='__main__')

if __name__=='__main__':main()
