# Security & posture backend review

Reviewed 31 December 2026 against the current local Django backend and frontend
contracts. Review only: no application code, customer data, DNS records, AWS
permissions or deployment configuration was changed. AI remains outside scope.

## Decision

The backend implements a usable bounded compliance-evidence workflow: claim a
domain, prove authority, collect limited observations, collect authorised AWS
configuration, attach evidence, create corrective actions and retain independent
review. It is not a full vulnerability scanner, penetration-testing service,
complete cloud-security assessment or automatic legal compliance approval.
The local implementation is testable; live customer collection is not yet proven.

## Findings to address

1. **FY filter does not scope security observation history.**
   `backend/posture_jobs.py:39` and `backend/integrations.py:128` return the last
   50 runs without accepting/applying `audit_year`. The shared frontend hook in
   `frontend/src/components/console/data.tsx` does not add the year to those run
   endpoints. Thus FY 24 can remain selected while the Security page shows runs
   from other years. Keep current asset/connection inventory workspace-wide, but
   apply an explicit observation/reporting-year policy to run history and expose
   that scope in the UI. This is a gap against the requested shared year filter.

2. **AWS declarations and authorised connections are separate, unlinked records.**
   `backend/posture.py:63` accepts an `aws_account` claim. Only domains can use
   the claim-verification endpoint. `backend/integrations.py:93` validates the
   assumed AWS role and updates ProviderConnection; it does not link/update the
   PostureAsset declaration. The external-assets UI filters its list to domains,
   so a cloud account declaration is also absent from that list. A claim should
   lead into the AWS wizard and display verified identity from its linked
   connection, or the separate declaration option should be removed. Declaring
   an account ID must never itself grant authority.

3. **No explicit domain-claim revocation workflow.**
   The API provides claim, verify, schedule and run operations, but no domain
   revoke/unclaim endpoint. Scheduling can be disabled; deleting the DNS proof
   stops future worker probes at their proof check, and verification ages out
   after 30 days. Add an explicit revocation action that cancels future work and
   fences in-flight publication while preserving historical evidence. Existing
   DNS proof checks are a useful boundary, not a complete lifecycle UI.

4. **The new snapshot evaluator and live AWS collector are separate paths.**
   `backend/security_posture.py` evaluates five declared-snapshot conditions:
   public DNS address, TLS/expiry, HSTS, account-level S3 public-access guardrails,
   selected CloudTrail logging/management-event configuration. It performs no
   network access. `backend/aws_provider.py` collects selected IAM, S3, RDS, KMS,
   CloudTrail, Config, Security Hub and Inspector observations using a different
   schema; it does not call that five-rule evaluator. The standalone capture
   adapter is not a scheduled production connector. Do not describe a successful
   live collection as automatically executing all snapshot checks. Decide whether
   to normalise live observations into that evaluator or keep the products
   explicitly distinct. In particular, live CloudTrail collection currently reads
   trail/logging state, not the full event-selector check used by the snapshot path.

## Capability and evidence

| Intended workflow | Current backend behavior | Verification boundary |
| --- | --- | --- |
| Domain claim/authority | Exact hostname DNS TXT challenge, native owner/admin writes, 30-day freshness, proof recheck before worker probe | Fixture DNS, real local API/model checks; no live customer DNS proof |
| Domain posture | Public-IP-only pinned TCP 443; DNS A/AAAA/MX/TXT/CAA/DMARC observations, verified TLS certificate/expiry, HEAD / HSTS/CSP observations; bounded time/output, no redirects | Code review and mocked boundary checks; no live domain probe run in this review |
| AWS authority | Operator collector principal plus customer AssumeRole/unique ExternalId; rejects a role accepting another ExternalId; read-only session policy and account-ID check | Mocked STS tests; no AWS sandbox acceptance |
| AWS collection | Selected services/regions, bounded inventory/findings, explicit missing/partial coverage; jobs fenced by connection revision and active authorisation | Mocked provider responses through real local queue/evidence processing |
| Uploaded snapshot | Strict bounded JSON, five declared checks, stale/unknown/unavailable/error distinctions; separate package approval and collector intake | Deterministic evaluator/API tests; inputs remain unverified |
| Evidence | Provider results go through the existing private upload/extraction child job; collecting does not approve a control | Local queue/storage/extraction regression tests |
| Remediation/risk | Finding-bound corrective tasks; independent task closure; separately versioned business-risk scores | Local API/model tests; no automatic retest of every provider corrective action |
| Recurrence/revocation | Worker enqueues due schedules; verifies authority and fences changed/disconnected provider results | Local scheduling/publication tests; requires a continuously operated worker |

## Current local prerequisites

The read-only database/configuration check found 1 asset claim, 0 currently
verified domains, 0 AWS connections, 0 AWS collection runs, 0 domain runs and
1 active worker heartbeat within two minutes. The review environment has no
`COMPLIAID_AWS_PRINCIPAL_ARN` configured. No secret values or asset identifiers
were printed. Receipt: `var/security-posture-review-runtime.json`.

To prove live acceptance, use a company-controlled exact hostname with its DNS
proof, then a separately authorised AWS sandbox/customer role with reviewed
read-only scope. Exercise run -> observations/coverage -> evidence processed ->
human review -> corrective action -> recollection, followed by disconnect and
revocation checks. No third-party domains or AWS accounts were contacted here.

## Tests run

Command:

```
python manage.py test tests.test_posture_assets tests.test_company_workflow_live tests.test_security_posture tests.test_aws_posture_capture --noinput
```

**61 passed**, no reported skips or failures. Receipt:
`var/security-posture-review-tests.log`.

Despite its filename, `test_company_workflow_live` uses fictional DNS/provider
responses and test-only security settings. Its queue, storage, tenant, revision
and API checks are real local application paths; it is not evidence of real AWS,
production MFA enforcement or a customer-domain deployment. This review did not
run a production deployment or certify the entire platform.


## Follow-up implementation

The four findings above describe the pre-fix review. They have now been addressed
locally; see [implementation and verification](SECURITY_POSTURE_GAPS_IMPLEMENTATION.md).
The live infrastructure verification boundary remains unchanged.
