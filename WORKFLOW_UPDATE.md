> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# CompliAid company workflow

Reference: the user-supplied compliaid_workflow_complete.html. Settings and the external DPCO portal were retained. AWS is the only provider being implemented now. HR is excluded; all other named provider cards are Coming soon.

## Available screens

- Overview: organisation setup wizard, scoped records and navigation.
- Compliance workflow: nine stages from scope and collection to independent review and archive export; audit cycle creation and explicit record linking.
- Controls: searchable control catalogue, scope and source mappings, assessments, requirement drawers, ownership, evidence conclusions, lifecycle decisions and business risk matrix.
- Evidence vault: originals, fingerprints, extraction and precheck inspection, single and bulk upload, replacement evidence and review actions.
- Integrations: seven-stage AWS connection wizard, template download, role authorization, selected regions and services, discovery, sync cadence, collection history and provenance.
- Security & posture: asset purpose, ownership claims, exact-domain DNS verification, bounded DNS/TLS/HTTPS monitoring, AWS snapshots, explicit coverage gaps and separate technical/business/compliance views.
- Regulatory radar: official-source watches, source checks, human impact reviews tied to the source hash, source categories and corrective tasks.
- Remediation: existing assessment/retest workflow plus owner-assigned action tasks with due dates, source findings and independent closure.
- Audit pack: existing internal release, archive signing, external DPCO handoff and export remain connected to the company journey.
- Help center: workflow guides, FAQs and the supplied product/technical reference brief with explicitly illustrative economics.

## AWS activation

The AWS path uses boto3, cross-account AssumeRole, a unique connection ExternalId, temporary credentials and a read-only session policy. Initial authorization rejects a role that accepts an unrelated ExternalId. Customer access keys are not saved in CompliAid. IAM, S3, RDS, KMS, CloudTrail, Config, Security Hub and Inspector have bounded collection adapters. Access denial, time/record limits and unobserved populations are coverage gaps, never passes.

1. Configure COMPLIAID_AWS_PRINCIPAL_ARN with the IAM role used by the CompliAid backend/worker. Supply its credentials through the standard AWS credential chain (prefer an instance/task role; locally use an assumed-role AWS profile).
2. Restart API and worker with the same AWS environment. See config/aws.env.example.
3. In Integrations, connect AWS and download the generated CloudFormation role template. Review and deploy it in the customer account, then paste its output RoleArn into the wizard.
4. Test authorization, select regions/services and an existing assessment, collect a first snapshot, inspect coverage and configure the schedule.
5. Review the resulting evidence through the existing private quarantine, malware scanning, extraction and human assessment workflow.

The operator role needs sts:AssumeRole permission on the approved customer roles. Each customer role must trust that exact operator role and require its generated connection ExternalId. Disconnect also requires removing the customer-side role/trust to revoke the cloud-side grant.

## Domain monitoring

The exact hostname must have current DNS TXT proof. Each background probe rechecks proof, rejects non-public DNS destinations, pins its HTTPS connection to a resolved public address, validates TLS, follows no redirects and reads no page body. Checks are bounded and do not perform exploit or port scans. Scheduling needs the worker. No live customer-owned domain has been verified during implementation.

## Verification

- Database migrations 0041–0043 applied; no pending model changes.
- TypeScript check passes.
- 37 workflow, asset and offboarding tests passed; 13 expanded workflow boundary tests passed, covering authorization, independent closure, business risk history and stale regulatory reviews.
- Provider tests use explicit fictional AWS responses; they verify tenant checks, authorization fences, scheduling and actual private evidence queue publication and successful child extraction into reviewable evidence. They do not establish real customer AWS connectivity.
- Browser inspected: integration catalogue, workflow layout and stages, planning dialog, populated control catalogue, AWS wizard and domain posture tabs. Fixed a duplicate sidebar margin found during inspection.
- 106 existing job, audit-cycle, lifecycle, monitoring and bulk-intake regression tests passed (var/company-workflow-regressions.log).
- Frontend, API and updated document/collection worker run locally. Real AWS acceptance remains pending operator/customer IAM configuration.
