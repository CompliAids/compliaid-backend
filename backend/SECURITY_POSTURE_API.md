# Security posture: internal integration increment

The existing Django backend now accepts a **bounded, normalized, declared snapshot** and evaluates selected domain and AWS conditions. Morgan can integrate the UI with fictional data and exercise the same evidence vault used by the rest of the product. This is not a live domain-monitoring service, a verified AWS connector, or a compliance decision. The endpoint never performs DNS, HTTP, STS or AWS requests, and there is no automatic scheduling or remediation.

## Start / run

Use the existing local backend setup in the repository README. The addition has no new backend dependency or migration. The existing auth, CSRF, workspace, assessment, audit, quarantine and worker infrastructure remains in place. For upload testing, use the team's configured local scanner; automated tests use an explicitly test-only scanner, not production antivirus.

Generate a fresh fictional snapshot (no credentials, paid APIs or external traffic):

```sh
python scripts/security_posture_fixture.py mixed > posture.json
```

`good` yields five snapshot passes; `mixed` yields one Passed, one Failed, one Error, one Unavailable and one Unknown; `stale` yields five Unknown. The UI must label every result **simulated** and **unverified**, including the good fixture. Five passes do not mean the estate is secure. No real asset is contacted.

## API

All paths are relative to `/v1/assessments/{assessment_id}/security-posture`. Use authenticated session and `X-Workspace-ID`, plus existing CSRF token/header on POST. Native non-viewer members can preview and package evidence. Delegated/DPCO accounts cannot use these endpoints. The assessment and workspace are resolved by the backend: do not send them in snapshot fields.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/schema` | Supported rule IDs, source modes, states and limits |
| POST | `/preview` | Evaluate supplied snapshot; nothing is uploaded or approved |
| POST | `/bundle` | Same evaluation plus normalized evidence ZIP/base64 and existing collector preview receipt; nothing is uploaded |

Use one JSON object with `schema_version: security-posture/1`, `source_mode: simulated` or `uploaded`, offset-bearing `captured_at` (past or current, not future), and one or both of `domains` and `aws`. Example:

```json
{
  "schema_version": "security-posture/1",
  "source_mode": "simulated",
  "captured_at": "2026-12-30T10:00:00Z",
  "domains": [{
    "hostname": "demo.example.test",
    "dns": {"state": "observed", "public_address_present": true},
    "tls": {"state": "observed", "hostname_valid": true, "chain_valid": true, "not_after": "2027-03-01T10:00:00Z"},
    "https": {"state": "observed", "hsts_max_age": 31536000}
  }],
  "aws": {
    "account_ref": "fictional-account",
    "s3_bpa": {"state": "observed", "block_public_acls": true, "ignore_public_acls": true, "block_public_policy": true, "restrict_public_buckets": true},
    "trail": {"trail_ref": "fictional-trail", "observation": {"state": "observed", "is_logging": true, "is_multi_region": true, "management_read": true, "management_write": true}}
  }
}
```

Generate a current fixture rather than copying the timestamp above. `domains` supports up to ten unique exact ASCII hostnames; no URLs, IP literals, wildcard or automatic scope inheritance. Account and trail references are opaque local identifiers (not credentials, ARNs or client secrets). The API accepts only the listed fields and rejects duplicate JSON keys, unexpected fields, non-finite numbers and malformed observations. `state` is one of `observed`, `unknown`, `unavailable`, `error`; the latter three must not contain technical fields. Missing/null observed fields produce Unknown, not Pass. Omit an observation to leave it unknown. `hsts_max_age=0` represents a declared disabled/missing HSTS header; null means it was not observed. This is a snapshot of declared observations, not a proof that the caller actually collected them.

### Results and UI

- `checks[]`: check ID, title, exact selected asset, individual outcome, reason, missing fields, normalized observation, rule limitation. `counts` has the six outcome labels.
- `coverage`: `partial` if any check is Unknown, Unavailable or Error; otherwise `selected_checks_only`. Do not display “all infrastructure checked” or a global green score.
- `freshness`: older than 24 hours is `stale`; stale observed evidence is Unknown. `source_claims_verified=false`, `live_collection=false`, `compliance_status=not_evaluated`, `requires_human_review=true` always. `last_complete_collection=null` because the endpoint has not run a collector.
- Domain ownership and monitoring authorization are separate and never established by an uploaded declaration. AWS account authorization and region coverage are never verified by this endpoint. Do not turn these into “Connected” or “Ownership verified” badges.
- This rule set does not manufacture Not applicable outcomes: no selected check has established non-applicability in this increment. Missing evidence is not N/A.

| Check | Interpretation of declared evidence |
| --- | --- |
| EXT-01 | DNS resolution included a public address, not service availability or discovered assets |
| EXT-02 | TLS hostname and chain validity and expiry; certificate renewal window <=30 days is a failed advisory threshold, not compromise |
| EXT-03 | Positive HSTS max-age, only with declared valid, unexpired TLS; not a complete HTTP security assessment |
| AWS-01 | Four account-level S3 Block Public Access flags; a disabled flag is a protective setting gap, not proven public bucket/object exposure |
| AWS-04 | One selected trail's logging status, multi-region setting and management read/write selectors; no actual delivery, regional inventory, data-event or retention proof |

### Persist using existing intake

1. POST snapshot to `/bundle`. Display the report and request explicit approval to upload the resulting bytes. It returns `manifest`, `archive_base64`, `preview`, and `upload_url`. Do not upload without customer approval.
2. Decode base64 into raw ZIP bytes. On approval POST exactly those bytes to `upload_url`, with `Content-Type: application/zip`, `X-Customer-Upload-Approved: true`, `X-Collector-Bundle-ID: preview.bundle_id`, `X-Bundle-SHA256: preview.archive_sha256`, `X-Manifest-SHA256: preview.manifest_sha256`, `X-Preview-SHA256: preview.preview_sha256`, existing session/CSRF/workspace headers. The existing [collector API](COLLECTOR_BUNDLES_API.md) handles actual intake.
3. HTTP 202 creates a job. Poll returned status URL and run the normal worker (`python manage.py process_jobs --help` for deployment options). Parent success alone is not ready for review: wait for the child extraction/scan to complete. The normalized summary and observation rows carry declared source mode, limitations and provenance. No automatic Met, requirement approval or source authenticity assertion is made.
4. Review extracted evidence via the existing evidence UI. Use separate approval and requirement linkage where appropriate; security preview records are not recognized legal compliance facts by default.

## Optional customer-run AWS sandbox adapter

For after initial in-house fixture testing, the separate `scripts/capture_aws_posture.py` collects narrow metadata from one **explicitly authorized sandbox account and one pre-existing trail** using the operator's local AWS SDK profile. The script is not imported by the Django app, does not upload, list accounts/buckets, read objects/log events, create resources, change permissions or enable logging. Install `boto3` separately in the collector environment. Do not use a production profile or run without account owner approval.

```sh
python scripts/capture_aws_posture.py --profile YOUR_SANDBOX_PROFILE \
  --account YOUR_12_DIGIT_SANDBOX_ACCOUNT --region YOUR_TRAIL_HOME_REGION \
  --trail-arn YOUR_APPROVED_TRAIL_ARN --account-ref test-account \
  --trail-ref test-trail --approved-sandbox > captured-posture.json
```

The account ID and selected commercial AWS trail ARN/home region must agree, and STS must confirm the caller account before the script invokes service APIs. It uses only `GetCallerIdentity`, S3 Control `GetPublicAccessBlock`, CloudTrail `GetTrail`, `GetTrailStatus`, `GetEventSelectors`. Proposed read-only permission review: `s3:GetAccountPublicAccessBlock` with resource `*` (account-level), and `cloudtrail:GetTrail`, `cloudtrail:GetTrailStatus`, `cloudtrail:GetEventSelectors` limited to the exact approved trail ARN. `sts:GetCallerIdentity` does not require an identity permission grant. Verify effective permissions in the actual sandbox; these calls are not proof that the caller has no other permissions. Do not add broad administrative access. No static credentials are placed in the JSON; raw provider responses, identity ARN, account ID and trail ARN are omitted in favor of caller-selected opaque references. An output file is still private evidence, not a signed source-authenticity receipt.

The adapter supports only basic event selectors with full unexcluded management-event coverage. Advanced selectors or ambiguous/excluded coverage stays Unknown rather than making assumptions. Denied reads become Unavailable; execution failures become Error. The account mismatch stops collection. A permitted read may still show a misconfiguration rather than a confirmed exposure. SDK calls were exercised with fake clients only; no AWS account was contacted and no live sandbox run is claimed.

Official references: [S3 account-level settings](https://docs.aws.amazon.com/AmazonS3/latest/API/API_control_GetPublicAccessBlock.html), [CloudTrail selectors](https://docs.aws.amazon.com/awscloudtrail/latest/APIReference/API_GetEventSelectors.html), [STS identity](https://docs.aws.amazon.com/cli/latest/reference/sts/get-caller-identity.html).

## In-house acceptance checklist

- Owner/contributor: schema, good, mixed, stale; see expected count and source-mode warning. Viewer, foreign tenant, delegated/DPCO: reject unauthorized requests.
- Make a required field missing and confirm it is Unknown; unauthorized collection and failed execution must remain distinct. Duplicate normalized host and URL/IP/wildcard input rejected.
- Preview and package must not create a compliance decision or persist evidence. Explicit approved bundle upload goes through existing scanner, job and child review states; a failed scan must not expose it.
- Stop here before claiming live monitoring. Domain TXT challenge and authorization, isolated/pinned outbound domain worker, revocation/deadline/quotas, persisted last attempt/last complete run, AWS sandbox verification and actual frontend wiring remain release gates. No production or customer testing is authorized by this branch.

## Automated checks

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests.test_security_posture tests.test_aws_posture_capture --noinput
python manage.py test tests.test_collector_bundles --noinput
```


## Live worker integration (31 December 2026)

Public preview/bundle endpoints still accept only uploaded/simulated snapshots.
Authorised domain and AWS workers now normalise their collected observations
through the same five-rule evaluator using `backend/live_posture.py`. Live
provenance is assigned inside the worker only, never accepted from a submitted
snapshot. Results retain `requires_human_review: true`,
`compliance_status: not_evaluated` and `source_claims_verified: false` (not an
independent signed authenticity receipt). Observed authority is recorded separately
in the live scope metadata. Domain checks evaluate EXT-01/02/03; AWS checks evaluate
AWS-01 once per account and AWS-04 for each bounded observed trail. Missing,
ambiguous or denied observations remain Unknown or Unavailable. Live results are
stored with the original observation and evidence, and displayed in Security.

AWS read-only templates now include `s3:GetAccountPublicAccessBlock` and
`cloudtrail:GetEventSelectors`. Existing customer roles need a reviewed policy
update to enable these reads; the application never changes cloud-side roles.
Missing permission produces an explicit coverage gap rather than a pass.

Security observation history and latest summaries accept `audit_year=2024`, using
the UTC collection-request year before sorting/limiting. Asset and connection
inventory/authorisation remain workspace-wide. AWS account declarations link to
connections with `asset_id` at creation and become verified only after STS identity
matches that declaration. Directly authorised connections create/reuse the matching
native declaration. Disconnecting removes the derived verified state unless
another matching connected connection remains.

`POST /v1/posture/assets/{id}/revoke` requires native owner/admin authority, active
workspace, CSRF, current `base_revision` and a nonblank `reason`. It revokes domain
authority, disables its schedule, rotates its DNS challenge, cancels active runs
and fences old publication. Prior observations/evidence remain available. Reverify
requires proving the newly issued DNS challenge; schedules do not resume implicitly.
Migration 0045 adds authority/link fields and backfills existing connected AWS
accounts without contacting AWS.

See `../SECURITY_POSTURE_GAPS_IMPLEMENTATION.md` for current validation receipts.
