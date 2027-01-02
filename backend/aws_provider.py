"""Bounded AWS read-only collection through STS AssumeRole with a tenant ExternalId."""
import json
import os
import re
import secrets
import time
from datetime import datetime,timezone
import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError,ClientError

SERVICES={"IAM","S3","RDS","KMS","CloudTrail","Config","Security Hub","Inspector"}
ACTIONS=["sts:GetCallerIdentity","iam:ListUsers","iam:ListMFADevices","s3:ListAllMyBuckets","s3:GetAccountPublicAccessBlock","s3:GetEncryptionConfiguration","s3:GetBucketPublicAccessBlock","rds:DescribeDBInstances","kms:ListKeys","kms:GetKeyRotationStatus","cloudtrail:DescribeTrails","cloudtrail:GetTrailStatus","cloudtrail:GetEventSelectors","config:DescribeConfigurationRecorderStatus","securityhub:GetFindings","inspector2:ListCoverage","ec2:DescribeInstances"]
POLICY={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":ACTIONS,"Resource":"*"}]}
SERVICE_PREFIXES={"IAM":("iam:",),"S3":("s3:",),"RDS":("rds:",),"KMS":("kms:",),"CloudTrail":("cloudtrail:",),"Config":("config:",),"Security Hub":("securityhub:",),"Inspector":("inspector2:","ec2:")}
SDK=Config(connect_timeout=3,read_timeout=7,retries={"max_attempts":1,"mode":"standard"})

class CollectionError(Exception):
    def __init__(self,code,retryable=False):self.code=code;self.retryable=retryable


def principal_arn():
    arn=os.environ.get("COMPLIAID_AWS_PRINCIPAL_ARN","")
    if not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,128}",arn): raise CollectionError("aws_collector_principal_not_configured")
    return arn


def policy_for(services=None):
    # Before service selection retain the existing all-supported-service template.
    # Once scope is selected, both deployment and STS session use that same subset.
    if not services:return POLICY
    if not isinstance(services,(list,tuple)) or any(s not in SERVICES for s in services):raise CollectionError("aws_scope_required")
    prefixes=tuple(prefix for service in services for prefix in SERVICE_PREFIXES[service])
    return {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":[a for a in ACTIONS if a=="sts:GetCallerIdentity" or a.startswith(prefixes)],"Resource":"*"}]}


def template(external_id,services=None):
    return {"AWSTemplateFormatVersion":"2010-09-09","Description":"CompliAid bounded evidence collection role. Review before deploying.","Resources":{"CompliAidEvidenceRole":{"Type":"AWS::IAM::Role","Properties":{"AssumeRolePolicyDocument":{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":principal_arn()},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"sts:ExternalId":external_id}}}]},"Policies":[{"PolicyName":"CompliAidEvidenceReadOnly","PolicyDocument":policy_for(services)}]}}},"Outputs":{"RoleArn":{"Value":{"Fn::GetAtt":["CompliAidEvidenceRole","Arn"]}}}}


def session(connection,validate_external_id=False):
    arn=connection.config.get("role_arn","")
    if not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,128}",arn): raise CollectionError("aws_role_arn_required")
    principal=principal_arn()
    try:
        base=boto3.Session();sts=base.client("sts",region_name="us-east-1",config=SDK)
        caller=sts.get_caller_identity()
        account=principal.split(":")[4];role=principal.rsplit("/",1)[-1]
        if caller.get("Arn")!=principal and not caller.get("Arn","").startswith(f"arn:aws:sts::{account}:assumed-role/{role}/"): raise CollectionError("aws_collector_identity_mismatch")
        if validate_external_id:
            try:
                sts.assume_role(RoleArn=arn,RoleSessionName="compliaid-trust-check",ExternalId="compliaid-"+secrets.token_urlsafe(24),DurationSeconds=900,Policy=json.dumps({"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"sts:GetCallerIdentity","Resource":"*"}]}))
            except ClientError as exc:
                if exc.response.get("Error",{}).get("Code") not in ("AccessDenied","AccessDeniedException"): raise
            else: raise CollectionError("aws_role_must_require_connection_external_id")
        response=sts.assume_role(RoleArn=arn,RoleSessionName="compliaid-"+str(connection.pk).replace("-","")[:24],ExternalId=connection.external_id,DurationSeconds=900,Policy=json.dumps(policy_for(connection.config.get("resources"))))
        creds=response["Credentials"]
        client_session=boto3.Session(aws_access_key_id=creds["AccessKeyId"],aws_secret_access_key=creds["SecretAccessKey"],aws_session_token=creds["SessionToken"])
        identity=client_session.client("sts",region_name="us-east-1",config=SDK).get_caller_identity()
        if identity.get("Account")!=arn.split(":")[4]: raise CollectionError("aws_customer_account_mismatch")
        return client_session,{"account_id":identity["Account"],"role_arn":arn,"principal_arn":identity["Arn"],"session_policy":"CompliAidEvidenceReadOnly/1"}
    except ClientError as exc:
        code=exc.response.get("Error",{}).get("Code","")
        if code in ("ExpiredToken","ExpiredTokenException","InvalidClientTokenId","UnrecognizedClientException","RequestExpired"):raise CollectionError("aws_collector_credentials_expired") from None
        raise CollectionError("aws_access_denied" if "Denied" in code or "Invalid" in code else "aws_authorization_failed") from None
    except BotoCoreError: raise CollectionError("aws_collector_credentials_unavailable",True) from None


def collect(connection,check_authority=None):
    if check_authority:check_authority()
    aws,identity=session(connection);start=time.monotonic();records=[];findings=[];coverage=[];inventory=[]
    regions=connection.config.get("regions",[]);selected=connection.config.get("resources",[])
    if not regions or not selected: raise CollectionError("aws_scope_required")
    def record(kind,resource,region,**values):
        value=dict(kind=kind,resource=str(resource),region=region,**values);records.append(value);inventory.append(dict(resource=str(resource),service=kind,region=region));return value
    def finding(resource,region,title,severity,source): findings.append(dict(id=str(len(findings)+1),resource=str(resource),region=region,title=title,severity=severity,source=source,status="needs_review",compliance_status="not_assessed"))
    def check(service,region,fn):
        if time.monotonic()-start>65: coverage.append(dict(service=service,region=region,status="not_collected",reason="collection_deadline"));return
        try:
            truncated=bool(fn());coverage.append(dict(service=service,region=region,status="partial" if truncated else "collected",reason="record_limit" if truncated else ""))
        except ClientError as exc:
            code=exc.response.get("Error",{}).get("Code","")
            reason="access_denied" if "Denied" in code or "Unauthorized" in code else "service_disabled_or_unavailable"
            coverage.append(dict(service=service,region=region,status="not_collected",reason=reason))
        except (BotoCoreError,KeyError,TypeError,ValueError): coverage.append(dict(service=service,region=region,status="not_collected",reason="provider_response_unavailable"))
    def client(service,region):
        value=aws.client(service,region_name=region,config=SDK)
        if check_authority:
            # A request already on the wire may finish. Recheck the lease and
            # connection before every subsequent service request, not only publication.
            value.meta.events.register_first("before-call.*.*",lambda **kwargs:check_authority())
        return value
    if "IAM" in selected:
        def iam():
            c=client("iam","us-east-1");data=c.list_users(MaxItems=50)
            incomplete=bool(data.get("IsTruncated",False))
            for user in data.get("Users",[]):
                mfa=c.list_mfa_devices(UserName=user["UserName"],MaxItems=100)
                incomplete|=bool(mfa.get("IsTruncated",False))
                record("iam_user",user["Arn"],"global",name=user["UserName"],created_at=str(user.get("CreateDate","")),mfa_devices=len(mfa.get("MFADevices",[])),mfa_coverage_complete=not mfa.get("IsTruncated",False))
                if not mfa.get("MFADevices"): finding(user["Arn"],"global","No MFA device returned for IAM user","medium","IAM ListMFADevices")
                if time.monotonic()-start>55:return True
            return incomplete
        check("IAM","global",iam)
    if "S3" in selected:
        def account_guardrails():
            from .live_posture import BPA
            try:
                flags=client("s3control",regions[0]).get_public_access_block(AccountId=identity["account_id"]).get("PublicAccessBlockConfiguration",{})
                observation={"state":"observed",**{dst:flags.get(src) if type(flags.get(src)) is bool else None for src,dst in BPA.items()}}
            except ClientError as exc:
                observation={"state":"unavailable"}
                record("s3_account_guardrails",identity["account_id"],"global",observation=observation)
                raise
            record("s3_account_guardrails",identity["account_id"],"global",observation=observation)
            if any(observation.get(key) is False for key in BPA.values()):finding(identity["account_id"],"global","S3 account public-access guardrails need review","medium","S3 Control GetPublicAccessBlock")
            return False
        check("S3 account guardrails","global",account_guardrails)
    if "S3" in selected:
        def s3():
            c=client("s3",regions[0]);data=c.list_buckets(MaxBuckets=100)
            for bucket in data.get("Buckets",[])[:100]:
                name=bucket["Name"]
                try:
                    encryption=c.get_bucket_encryption(Bucket=name)
                    blocked=c.get_public_access_block(Bucket=name).get("PublicAccessBlockConfiguration",{})
                    record("s3_bucket",name,"global",encryption_rules=encryption.get("ServerSideEncryptionConfiguration",{}).get("Rules",[]),public_access_block=blocked)
                    if not all(blocked.get(k) is True for k in ("BlockPublicAcls","IgnorePublicAcls","BlockPublicPolicy","RestrictPublicBuckets")):finding(name,"global","Bucket public-access-block settings need review","medium","S3 configuration")
                except ClientError: coverage.append(dict(service="S3",resource=name,status="not_collected",reason="bucket_configuration_unavailable"))
                if time.monotonic()-start>55:return True
            return bool(data.get("ContinuationToken"))
        check("S3","global",s3)
    for region in regions:
        if "RDS" in selected:
            def rds():
                data=client("rds",region).describe_db_instances(MaxRecords=100)
                for db in data.get("DBInstances",[]):
                    record("rds_instance",db["DBInstanceIdentifier"],region,encrypted=db.get("StorageEncrypted"),publicly_accessible=db.get("PubliclyAccessible"),kms_key_id=db.get("KmsKeyId"))
                    if db.get("StorageEncrypted") is False:finding(db["DBInstanceIdentifier"],region,"RDS storage encryption is disabled","high","RDS DescribeDBInstances")
                    if db.get("PubliclyAccessible") is True:finding(db["DBInstanceIdentifier"],region,"RDS instance is configured as publicly accessible","high","RDS DescribeDBInstances")
                return bool(data.get("Marker"))
            check("RDS",region,rds)
        if "KMS" in selected:
            def kms():
                c=client("kms",region);data=c.list_keys(Limit=100)
                for key in data.get("Keys",[])[:20]:
                    try:
                        rotation=c.get_key_rotation_status(KeyId=key["KeyId"])
                        record("kms_key",key["KeyId"],region,rotation_enabled=rotation.get("KeyRotationEnabled"))
                        if rotation.get("KeyRotationEnabled") is False:finding(key["KeyId"],region,"KMS automatic key rotation is disabled; review key policy","medium","KMS GetKeyRotationStatus")
                    except ClientError:coverage.append(dict(service="KMS",resource=key["KeyId"],status="not_collected",reason="rotation_not_supported_or_access_denied"))
                    if time.monotonic()-start>55:return True
                return bool(data.get("Truncated")) or len(data.get("Keys",[]))>20
            check("KMS",region,kms)
        if "CloudTrail" in selected:
            def trails():
                c=client("cloudtrail",region);data=c.describe_trails(includeShadowTrails=False)
                for trail in data.get("trailList",[])[:20]:
                    if time.monotonic()-start>55:return True
                    value=c.get_trail_status(Name=trail["TrailARN"])
                    from .live_posture import management_coverage
                    observation_state="observed"
                    try:read,write=management_coverage(c.get_event_selectors(TrailName=trail["TrailARN"]))
                    except ClientError:
                        read=write=None;observation_state="unavailable"
                        coverage.append(dict(service="CloudTrail selectors",region=region,status="not_collected",reason="selectors_unavailable"))
                    record("cloudtrail",trail["TrailARN"],region,is_logging=value.get("IsLogging"),multi_region=trail.get("IsMultiRegionTrail"),management_read=read,management_write=write,observation_state=observation_state)
                    if observation_state=="observed" and (read is None or write is None):coverage.append(dict(service="CloudTrail selectors",region=region,status="not_collected",reason="selectors_ambiguous"))
                    if read is False or write is False or trail.get("IsMultiRegionTrail") is False:finding(trail["TrailARN"],region,"CloudTrail scope or management-event coverage needs review","medium","CloudTrail configuration")
                    if value.get("IsLogging") is False:finding(trail["TrailARN"],region,"CloudTrail trail is not logging","high","CloudTrail GetTrailStatus")
                if not data.get("trailList"):coverage.append(dict(service="CloudTrail",region=region,status="needs_review",reason="no_trails_returned"))
                return len(data.get("trailList",[]))>20
            check("CloudTrail",region,trails)
        if "Config" in selected:
            def config():
                data=client("config",region).describe_configuration_recorder_status()
                for recorder in data.get("ConfigurationRecordersStatus",[]):record("config_recorder",recorder["name"],region,recording=recorder.get("recording"),last_status=recorder.get("lastStatus"))
                if not data.get("ConfigurationRecordersStatus"):coverage.append(dict(service="Config",region=region,status="not_collected",reason="no_recorders_returned"))
                return False
            check("Config",region,config)
        if "Security Hub" in selected:
            def hub():
                data=client("securityhub",region).get_findings(MaxResults=100,Filters={"RecordState":[{"Value":"ACTIVE","Comparison":"EQUALS"}]})
                for value in data.get("Findings",[]):
                    resource=next((r.get("Id") for r in value.get("Resources",[]) if r.get("Id")),value.get("Id","unknown"));severity=value.get("Severity",{}).get("Label","INFORMATIONAL").lower()
                    record("securityhub_finding",resource,region,title=value.get("Title",""),native_compliance_status=value.get("Compliance",{}).get("Status"),severity=severity,observed_at=value.get("UpdatedAt"))
                    if severity in ("medium","high","critical") and value.get("Workflow",{}).get("Status") not in ("RESOLVED","SUPPRESSED"):finding(resource,region,value.get("Title","Security Hub finding"),severity,"AWS Security Hub")
                return bool(data.get("NextToken"))
            check("Security Hub",region,hub)
        if "Inspector" in selected:
            def inspector():
                data=client("inspector2",region).list_coverage(maxResults=100)
                for resource in data.get("coveredResources",[]):
                    state=resource.get("scanStatus",{});record("inspector_coverage",resource.get("resourceId","unknown"),region,scan_status=state)
                    if state.get("status")!="ACTIVE":finding(resource.get("resourceId","unknown"),region,"Inspector scan coverage is not active","medium","AWS Inspector coverage")
                if not data.get("coveredResources"):coverage.append(dict(service="Inspector",region=region,status="not_collected",reason="no_covered_resources_returned"))
                try:
                    estate=client("ec2",region).describe_instances(MaxResults=1000,Filters=[{"Name":"instance-state-name","Values":["pending","running","stopping","stopped"]}])
                    expected={v["InstanceId"] for group in estate.get("Reservations",[]) for v in group.get("Instances",[])}
                    covered={v.get("resourceId") for v in data.get("coveredResources",[]) if v.get("resourceType")=="AWS_EC2_INSTANCE"}
                    if data.get("nextToken") or estate.get("NextToken"):coverage.append(dict(service="Inspector EC2 population",region=region,status="partial",reason="population_or_coverage_truncated"))
                    else:
                        for instance in expected-covered:finding(instance,region,"Inspector coverage was not returned for this discovered EC2 instance","medium","EC2 inventory / Inspector ListCoverage")
                        coverage.append(dict(service="Inspector EC2 population",region=region,status="collected",instances=len(expected),coverage_records=len(covered)))
                    coverage.append(dict(service="Inspector non-EC2 population",region=region,status="not_collected",reason="lambda_and_container_population_not_enumerated"))
                except ClientError:coverage.append(dict(service="Inspector EC2 population",region=region,status="not_collected",reason="inventory_access_denied"))
                return bool(data.get("nextToken"))
            check("Inspector",region,inspector)
    return dict(schema="compliaid.aws-snapshot/1",identity=identity,collected_at=datetime.now(timezone.utc).isoformat(),records=records,findings=findings,coverage=coverage,inventory=inventory,complete=all(c["status"]=="collected" for c in coverage),controls_approved=False)
