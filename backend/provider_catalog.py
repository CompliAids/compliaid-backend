"""AWS is live. The remaining named integrations are explicitly coming soon."""
import os
from .evidence import Invalid
CATALOG={
 "aws":dict(name="AWS",priority="P0",summary="Read-only configuration, Security Hub, Config and coverage evidence",permissions=["Assume an approved IAM role with a unique tenant ExternalId","Read selected account configuration and native findings","No resource changes or long-lived customer keys"],assets=["IAM","S3","RDS","KMS","CloudTrail","Config","Security Hub","Inspector"]),
 "github":dict(name="GitHub",priority="P1",summary="Repository access, protected branches and security metadata"),
 "google_workspace":dict(name="Google Workspace",priority="P1",summary="User accounts, MFA enforcement and admin logs"),
 "entra":dict(name="Microsoft Entra ID",priority="P1",summary="Identity, conditional access and MFA posture"),
 "jira":dict(name="Jira",priority="P2",summary="Corrective work and linked remediation tickets"),
 "azure_gcp":dict(name="Azure / Google Cloud",priority="P2",summary="Cloud identity, storage, network and logging configuration"),
 "slack":dict(name="Slack",priority="P3",summary="Selected workspace settings and security notifications"),
 "payment":dict(name="Nigerian payment infrastructure",priority="P3",summary="Provider-specific authorisation and evidence collection")}

def get(provider):
    if provider not in CATALOG: raise Invalid("Unsupported integration provider")
    return CATALOG[provider]

def public(provider):
    p=get(provider)
    return dict(provider=provider,**p,availability="live" if provider=="aws" else "coming_soon",configured=bool(os.environ.get("COMPLIAID_AWS_PRINCIPAL_ARN")) if provider=="aws" else False,missing_configuration=["COMPLIAID_AWS_PRINCIPAL_ARN"] if provider=="aws" and not os.environ.get("COMPLIAID_AWS_PRINCIPAL_ARN") else [])
