# Shared evidence and workspace compliance summaries

Implemented 4 December 2026. API-only; combined manual testing is deferred.

An immutable evidence version can support several requirements without copying its file, extracted exhibits or confirmed facts. Each requirement has its own assessment, source passage, owner, review date and review history. Confirm facts separately in each assessment; a shared citation does not carry a decision across requirements.

## Authentication and permissions

Use the existing session authentication, CSRF token and `X-Workspace-ID` header. Native owners, admins and reviewers can create requirements, link evidence and record reviews. Contributors and viewers can read within their existing workspace access. Owner assignments must be to an active eligible member.

Delegated grants need explicit `compliance.read`, `compliance.manage` or `compliance.review` capabilities as appropriate, plus `evidence.read` and `assessments.read` for requirement details and mutations. Linking/detaching additionally requires `evidence.upload`. Existing grants gain no capabilities automatically. Support grants remain read-only. Both the receiving assessment and every historical source assessment must be in scope, including after detachment. Collection and summary endpoints omit inaccessible requirements rather than exposing their metadata or counts. Revocation, expiry, MFA and recent-authentication rules continue to apply.

## Routes

All routes start with `/v1/compliance` and use the existing JSON response envelope.

| Route | Methods | Purpose |
|---|---|---|
| `/requirements` | GET, POST | List visible requirements or register a requirement. |
| `/requirements/{id}` | GET, PATCH | Current inputs, source, evidence state, last review and metadata updates. |
| `/requirements/{id}/evidence-links` | GET, POST | Historical links or attach one exact original version. |
| `/requirements/{id}/evidence-links/{link_id}/revoke` | POST | Detach from future assessment inputs. |
| `/requirements/{id}/reviews` | GET, POST | Separate append-only evidence assertion reviews. |
| `/requirements/{id}/history` | GET | Requirement revisions and mutation history. |
| `/summary` | GET | Reconciled counts for the visible, filtered requirement collection. |

## Register a requirement

Create an assessment using the existing assessment API, then select a `source_passage_id` from that assessment's current `regulatory_basis`. C06/C07 still require a reviewed, published library package. Send all six fields:

```json
{
  "assessment_id": "<existing assessment ID>",
  "source_passage_id": "<exact indexed passage ID from its rule basis>",
  "title": "Review the access-review evidence for this application",
  "owner_user_id": null,
  "due_date": "2026-12-18",
  "reason": "Register the selected requirement for this scope"
}
```

One assessment belongs to one requirement. Create separate assessments for different requirements or scopes. Source and assessment bindings are immutable; only title, owner and due date can be patched. A review due date is a customer-selected planning date, not an inferred statutory deadline.

Updates, link changes and reviews require the latest integer `base_revision` and a reason. A stale revision returns HTTP 409; refresh before retrying. For example:

```json
{"base_revision": 1, "owner_user_id": 7, "reason": "Assign evidence coordination"}
```

## Attach and assess shared evidence

Upload and process a document through the existing intake/quarantine APIs once. Link its current, processed, released version to each relevant requirement:

```json
{"base_revision": 2, "evidence_id": "<original version ID>", "reason": "Contains the roster for this application and period"}
```

The source must be in the same workspace. Both assessment scopes are checked, and original bytes are hash-verified. Existing native evidence stays in its originating assessment; attaching a native version does not reinsert an older native upload into current inputs.

Use the existing receiving assessment's evidence, proposal, fact-confirmation and assessment/job endpoints. Shared exhibits retain the original evidence ID and locator. Each receiving assessment allows only its own fact kinds and scope and stores its own confirmation and run. Adding/removing/relinking a foreign version invalidates the prior confirmation and queued assessment inputs, even when the evidence ID is reused.

Foreign links pin an exact version. Replacing an original does not silently move other requirements to the replacement. A superseded shared version blocks new confirmations/runs until the reviewer detaches it and links the new version. Previous runs and citations remain historical records. Quarantine, purge, hash failures and access revocation still govern downloads. Storage mutations such as rescan/quarantine use the original assessment.

Detach with `{"base_revision": 3, "reason": "Replace with the corrected version"}`. Detachment removes future input inclusion; it is not permission revocation or erasure of historical citations. Historical reads still require source and receiving assessment access.

## Record a separate evidence review

Specify precisely what the evidence supports. For example, the presence of an access-review policy does not establish that the review was performed.

```json
{
  "base_revision": 4,
  "assertion": "The cited policy requires quarterly access reviews for the assessed application",
  "outcome": "supported",
  "reason": "The cited section states this schedule; operating completion is assessed separately",
  "citations": [{"version": "<linked original version ID>", "locator": "<existing exhibit locator>"}],
  "run_id": null
}
```

Outcomes are `supported`, `insufficient_evidence`, `conflicting_evidence` and `not_assessed`. Citation references must be distinct locators on active linked current inputs. Supported assertions require citations, released evidence, a current source mapping and a reviewer independent of the cited uploader and, when a run is selected, its fact confirmer. An optional run must belong to this requirement's assessment, include its source and match current inputs.

Reviews store reference IDs, locators, hashes and the input snapshot; they do not copy customer exhibit text. Prior reviews remain intact. Changed inputs, source availability, owner/due metadata, assessment review state or restoration can make the displayed review status `review_stale`. With no review it is `unreviewed`.

Requirement evidence review, deterministic findings, assessment acceptance, remediation progress and legal applicability remain separate. A supported evidence assertion sets neither whole-control effectiveness nor **Met**. Licence and legal interpretation remain pending human review.

## Summaries and filters

Both collection and summary accept `control`, `regulation` (`NDPA`, `GAID`, `CBN`), `owner_user_id` (positive integer or `unassigned`), `status` (review status), `evidence_status` (`none`, `released`, `blocked`, `source_superseded`), `assessment_id`, `due_before`, `due_after` and `overdue` (`true`/`false`). Date bounds are inclusive. Due calculations use the project's local date, returned as `as_of_date`.

Collection additionally accepts `limit` (1–100, default 50) and `offset`. Its `count` is the full filtered count. Summary deliberately rejects pagination and unknown filters. For the same filters and access scope, `summary.requirements` equals collection `count`.

Summary returns separate review, evidence, assessment acceptance, legal-review, task, source-currentness, owner and due-date counters. `active_evidence_links` counts relationships; `distinct_linked_evidence_versions` counts originals once. Only explicitly registered requirements are counted. There is no organisation-wide compliance percentage or assumption that unregistered controls were assessed.

## Exports, holds and recovery

Audit packs freeze selected requirements, link history and independent review histories and include `requirements.json`. Shared originals are included once. Existing packs remain unchanged. Workspace offboarding exports include the new records.

Retention previews identify shared recipients, links, review references and historical runs. A hold on a receiving assessment protects its referenced original. When a link is added under an existing assessment hold, preservation intent is journalled; restoring a backup from before the link existed still protects that original without inventing the missing business link. Journal failure rolls back the new link. Restored requirement reviews are retained but marked for fresh review through a system recovery event and review epoch.

## Backend verification

```powershell
python manage.py test tests.test_shared_compliance tests.test_recovery --noinput
python manage.py test --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

Tests cover shared originals, separate facts and outcomes, stale inputs/jobs, independent review, both-case permissions, grant expiry, cross-workspace denial, scope-filtered totals, quarantine/hash enforcement, approved packs, offboarding, holds and restore preservation. These are automated backend checks; combined manual testing and deployment verification remain separate.
