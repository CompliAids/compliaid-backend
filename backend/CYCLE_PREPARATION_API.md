# Guided cycle preparation (BA02)

These APIs require native workspace membership. Contributors/reviewers may propose; approval requires a different native reviewer and recent authentication. External engagement grants do not grant company setup authority. Existing workspace closure, operational, source, evidence and legal-review controls remain authoritative.

## Discovery

- `GET /v1/workspace-setup/discovery`: optional `audit_cycle_id`, `organisation_id`, `control_id`. Returns labelled company/licence/owner choices, control/evidence contracts, published source passages, approved inputs and binding prerequisites. Discovery does not determine applicability.
- `GET /v1/audit-cycles/{cycle_id}/setup-status`: optional `organisation_id`. Returns planning gaps and next API actions. Requirement counts cover the cycle, without inferring company identity or a legal-compliance percentage.

## Proposal APIs

GET lists proposals. POST requires a workspace-scoped `Idempotency-Key` and exactly `base_cycle_revision`, `source_cycle_id`, `command`, `reason`. Source cycle is null except for carry-forward.

| Endpoint under `/v1/audit-cycles/{cycle_id}` | Command |
| --- | --- |
| `/setup-proposals` | `organisation_id`, `name`, `activity`, `application`, `environment`, `licence_version_ids`, `controls` |
| `/carry-forward-proposals` | `items` from an earlier nonoverlapping source cycle in the same workspace |
| `/owner-assignment-proposals` | `items` with exact target revisions and proposed owners |

Each setup control has `control_id`, `source_passage_ids`, `owner_user_id`, `cadence`, `cadence_basis`, `due_date`, `evidence_requests`. Approval creates the cycle-period plan and planned controls. Existing validation applies; applicability remains pending. Initial assessments use existing APIs with discovery's required bindings.

Carry items have `ref`, `kind`, `source_id`, `options`, and require active source-cycle links:

- `plan`: options `name`, `licence_version_ids`. Creates fresh configuration; resets owners, deadlines, cadence and applicability.
- `assessment`: options `bindings`, `source_passage_id`, `title`. Creates a fresh target-cycle assessment and optional requirement through existing validators. No facts, confirmation, runs, reviews, tasks or Met are copied. Fresh control-specific publication/register/response bindings are required.
- `evidence`: option `target_requirement_id` or null. Reuses exact current, released, processed, nonsuperseded evidence bytes; optionally links an existing target-cycle requirement with matching entity/application/environment. Historical coverage is warned. Linking does not confirm facts or prove the new period. The same version can support separate requirement links, with separate decisions.

Signed reports are not copied. New carry assessments use the full target-cycle dates; use an appropriately scoped cycle or existing APIs for other periods.

Owner items have `ref`, `kind` (`requirement` or `planned_control`), `id`, `base_revision`, `owner_user_id` (or null). Targets must link to the cycle; assigned owners must be active eligible native members. All assignments apply atomically. Planned-control assignment creates a configuration revision, requiring fresh applicability under existing planning rules; old decisions remain in history.

## Review

`GET /v1/cycle-preparations/{id}` exposes the preview, digest, warnings and history. POST to that endpoint uses:

```json
{
  "base_revision": 1,
  "sha256": "digest returned by preview",
  "action": "approve",
  "accept_refs": ["setup"],
  "acknowledge_warnings": true,
  "reason": "Reviewed the source records and proposed changes"
}
```

Setup uses reference `setup`. Carry permits a selected subset; owner batches require every item. Reject with `action: reject` and empty `accept_refs`. The proposer cannot approve. Proposals expire after 24 hours and are single-use. Approval rechecks scope, cycles, sources, profiles, members, bindings, revisions and evidence bytes; stale inputs require a fresh proposal, including when an unselected carry item changes. Revision CAS and transactions prevent partial application. Hashes bind actual workspace/cycle/creator/kind fields.

Limits: 30 setup controls, 50 carry items, 100 owner assignments, 2 MiB proposal payload. Duplicate references are rejected. Preview creates no operational planning/assessment records.

Offboarding exports include proposal history. Evidence references appear in deletion previews without becoming implicit legal holds. Deleted/quarantined/superseded evidence cannot be applied later. Shared evidence linking retains existing holds/recovery journaling. Restore cancels pending proposals while preserving their digest and history.

## Verification and boundaries

161 targeted Django tests passed across preparation, planning, cycles, shared compliance, offboarding, recovery and delegated access (`var/ba02-final-regressions.log`). Migration 0037 adds proposal/history records. Guided frontend setup, AI, provider selection, the full suite and combined live manual testing remain deferred. Professional/legal decisions remain pending.
