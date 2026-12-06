# Control-status lifecycle

Implemented 5 December 2026 as an API-only extension of source-bound requirements. The lifecycle records scoped evidence progress; it does not approve legal applicability or certify regulatory compliance. Combined manual testing remains deferred.

## API and permissions

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/v1/compliance/requirements/{id}/lifecycle` | Effective status, recorded status, approval identity, review date and invalidation reasons |
| POST | `/v1/compliance/requirements/{id}/lifecycle` | Named human decision against the current requirement revision |
| GET | `/v1/compliance/requirements/{id}/lifecycle/history` | Immutable decisions and supporting metadata snapshots |

Use existing Django sessions, CSRF and `X-Workspace-ID`. A native owner/admin/reviewer can decide; writes require recent authentication under existing security configuration. Anonymous development principals cannot decide. Workspace closure still fences writes.

Delegated writes need explicit `compliance.lifecycle`, `compliance.read`, `evidence.read` and `assessments.read`; Met also requires `compliance.approve`. Delegated history reads additionally require `remediation.read`. Existing grants gain no permissions automatically. Scope includes original, receiving and related remediation/retest assessments, including historical decision dependencies. Expiry/revocation are enforced and support grants remain read-only.

## Request contract

Send exactly these fields, using the latest integer requirement revision:

```json
{
  "base_revision": 3,
  "status": "evidence_submitted",
  "reason": "Named human acknowledges the supplied packet for this scope",
  "run_id": null,
  "review_due_on": null,
  "review_basis": "",
  "acknowledge_scope": true
}
```

A successful decision advances the requirement revision and appends a lifecycle decision and requirement event. Stale revisions return 409. No update/delete endpoint or background auto-approval exists.

| Current effective status | Permitted next decisions |
|---|---|
| `not_assessed` | `evidence_submitted` |
| `evidence_submitted` | `not_assessed`, `gap_identified`, `met` |
| `gap_identified` | `not_assessed`, `evidence_submitted`, `remediation_in_progress`, `met` |
| `remediation_in_progress` | `evidence_submitted`, `gap_identified`, `pending_retest` |
| `pending_retest` | `evidence_submitted`, `gap_identified`, `remediation_in_progress`, `met` |
| `met` | `not_assessed`, `evidence_submitted`, `gap_identified` |
| `expired` | `not_assessed`, `evidence_submitted`, `gap_identified`, `met` |

Additional guards:

- New requirements start `not_assessed`. Uploading or accepting an assessment does not automatically change lifecycle status.
- `evidence_submitted` requires evidence; it does not establish sufficiency or clean release. `not_assessed` requires no current evidence.
- `gap_identified` requires the latest current run, its current source and an unsupported implemented non-licence check. It acknowledges an evidence gap, not a proven legal breach. Licence uncertainty alone cannot establish it.
- `remediation_in_progress` requires an open/in-progress related task.
- `pending_retest` requires an awaiting-review task with a submitted fix. Failed retests permit a human return to remediation and cannot establish Met.
- Only gap/Met decisions supply `run_id`. Only Met supplies review-cycle fields. `expired` is derived and cannot be posted.

This is the initial engineering transition contract. Product/cybersecurity acceptance of its business mapping is separate; implementation records no professional sign-off.

## Met approval

```json
{
  "base_revision": 8,
  "status": "met",
  "reason": "Accepted evidence supports the implemented checks for this application and period",
  "run_id": "<latest accepted run ID>",
  "review_due_on": "2027-01-05",
  "review_basis": "Customer-approved monthly evidence review schedule, revision 2",
  "acknowledge_scope": true
}
```

The backend requires:

1. The latest run includes this requirement's source and uses the current rule version, evidence and confirmed facts.
2. Independent assessment acceptance through the existing review API.
3. All implemented non-licence findings have `evidenced`/`confirmed` outcomes. Unknown, partial, contradictory, gap and exemption-candidate outcomes cannot pass.
4. A current supported evidence-assertion review explicitly bound to the accepted run. A policy-only assertion without that run is insufficient.
5. Processed, released, current originals and links, with actual hash verification.
6. All related remediation tasks independently closed with successful, current retests and accepted fixes.
7. A named approver independent of evidence uploaders, the selected fact confirmer and related fix submitters.
8. A future review date and a human-reviewed schedule basis. No universal regulatory interval is invented.

Support is rechecked before commit; conflicts roll back the decision and revision increment. History records the human, assessment, evidence review, input hash, task references and schedule. It does not copy customer exhibit text or confirmed fact values.

Met applies only to the implemented evidence checks for the stated scope and period. Legal applicability, exemptions, filings and unimplemented tests remain separate. Legal review stays pending.

## Expiry and changed support

GET derives effective status without rewriting human history. Recorded Met becomes effectively `expired` on the review date (Africa/Lagos), or when its support changes: source/rule, evidence/link, quarantine/purge, facts/review, requirement metadata, task/retest or restoration review epoch. Presenting Met also checks original bytes; tampering or unavailable content invalidates it.

The response retains the original recorded status and human decision while listing reasons such as `review_due`, `support_changed`, `source_not_current` or `evidence_unavailable`. Expiry is not proof of a legal breach. Renewal after the review date requires a new run and approval; extending the date against the same run is rejected.

Existing recovery reconciliation advances the requirement review epoch in an isolated restored copy. This invalidates old approval support while retaining lifecycle history and original human identities. No automatic human revocation is invented; source data remains unchanged by restore rehearsal.

## Summaries and exports

Requirement responses include a separate `lifecycle` object. Collection/summary accept `lifecycle_status` with any of the seven values. Existing `status` remains the evidence-review filter. `lifecycle_status_counts` reconcile to the visible filtered collection and remain distinct from evidence, assessment, task and legal counters.

New report snapshots freeze effective lifecycle state/history inside `requirements.json`. Existing reports retain their historical meaning. Workspace exports include `requirement_lifecycle_decisions`. There is no organisation-wide compliance score.

## Verification

```powershell
python manage.py test tests.test_control_lifecycle tests.test_recovery --noinput
python manage.py test --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

Fictional backend tests cover independent approval, stale revisions, atomic rollback, roles/CSRF/re-authentication, delegated scope/expiry, invalid transitions, expiry, source/rule/evidence changes, tampering/purge, failed/successful retests, reopening, summaries, exports and recovery preservation. Combined manual testing and deployment acceptance are deferred.
