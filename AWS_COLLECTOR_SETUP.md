# Connect a real CompliAid AWS collector

The current error is an operator setup prerequisite. A customer account ID is not
an authenticated collector identity; do not put a made-up ARN in the environment.
No AWS account, role, credentials or cloud access was created by these local files.

## Account and collector role

1. Create the AWS account through https://aws.amazon.com/ and enable root MFA.
   Use a day-to-day IAM/Identity Center identity rather than root for this setup.
   No EC2 server is required just to establish the collector identity.
2. In the intended operator account, review and deploy
   `config/aws-collector-bootstrap.json` through CloudFormation. Supply the exact
   existing IAM user/role ARN as `OperatorPrincipalArn`, not an STS session ARN.
   The template requires acknowledgement of named IAM resource creation.
3. Initially leave `CustomerRoleArn` empty. The bootstrap grants no customer
   resource-read permissions and no wildcard AssumeRole access. Its output
   `CollectorRoleArn` is the value needed by CompliAid.
4. Install AWS CLI v2 from the official AWS instructions and configure a local
   assumed-role profile named `compliaid-collector`. Its role ARN must match the
   bootstrap output. Use an existing authenticated source/SSO profile with
   permission to assume that role. Complete sign-in locally; do not paste
   credentials into chat or into the project.

Official installation: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
Role profiles: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-role.html
Third-party roles: https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_common-scenarios_third-party.html

## Verify and save the local identity

Replace the placeholder with the actual collector ROLE ARN:

```powershell
.venv\Scripts\python.exe scripts/configure_local_aws.py --collector-role-arn YOUR_ACTUAL_COLLECTOR_ROLE_ARN --profile compliaid-collector --region us-east-1 --save
.\start-connected.ps1 -Restart
```

The helper performs only `GetCallerIdentity`. It rejects a different role/account,
root/user ARNs and unavailable profiles, and saves configuration only after a
match. It never saves credentials. The ignored file
`var/aws-connection.local.json` contains only collector ARN, profile and default
region. The new launcher loads that file into both API and worker and keeps AI
paused. It validates all tracked processes before restarting them.

No AWS configuration is fabricated if the account/profile is not ready. Normal
local operation without AWS still works. The launcher does not load arbitrary
`.env` files. An expired SSO/source session needs a fresh local sign-in.

## Customer-account connection

1. Open Security & posture > AWS hybrid posture > Connect AWS. The actual
   collector ARN now lets CompliAid generate the customer role template.
2. Review/deploy that generated read-only template in the customer account; its
   trust policy names the collector and that connection's unique ExternalId.
3. Take the resulting customer evidence-role ARN and update the collector
   bootstrap stack's `CustomerRoleArn` parameter to that exact ARN. For multiple
   customers, manage additional narrowly scoped approved role grants; this
   single-target bootstrap is deliberately not a wildcard multi-tenant policy.
4. Enter the customer role ARN in CompliAid and test authorisation. CompliAid
   checks actual source identity, ExternalId enforcement and destination account.
5. Select the real customer regions, services and assessment; run one collection
   and review its coverage/evidence. The SDK default region does not replace the
   service-region selection in the wizard.

The operator/customer roles can be in the same account for a pilot. These local
files do not deploy them, grant IAM access, enable paid AWS services or constitute
live AWS acceptance. AWS CLI was not installed during this preparation.

Validation: five offline setup/identity/template checks passed
(`var/local-aws-setup-tests.log`); the launcher passed PowerShell syntax parsing.
CloudFormation deployment and real STS authentication await the real account.
