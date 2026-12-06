# Fictional IAM batch evidence

These are invented development packets, never customer records or proof of regulatory applicability. Combined manual testing is deferred.

Create a separate assessment for each packet:

| Field | Value |
|---|---|
| entity | Fictional IAM Bank |
| application | Admin Console |
| environment | production |
| start | 2026-04-01 |
| end | 2026-06-30 |
| control | C09 for C09-complete.json; C17 for C17-complete.json |

Use the existing API upload and reviewer-confirmation workflow. Prior to confirmation, the packet is a proposal, not an assessment result. After confirmation, each has an evidenced supplied population/operation, no missing-evidence requests, and `legal_review: pending`, `applicability: confirm by licence`. C09 demonstrates one critical employee path, not every access route. C17 demonstrates one event, not full-period logging/retention effectiveness.

For incomplete variants, remove the final `auth_test` (C09) or `log_review` (C17) record before uploading under a new version. Expected: the corresponding check is unknown, operation is partial, and a targeted evidence request is generated. Setting C09 `outcome` to `bypassed` or C17 review `outcome` to `exception` produces an observed gap; the latter requires follow-up evidence. No variant establishes legal non-compliance by itself.

See [control definitions and API contract](../../../backend/CONTROL_BATCH_1_API.md).
