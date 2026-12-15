# Customer compliance operations

Implemented API-only, 10 December 2026. These additions address the customer feedback about retrieving older evidence, tracking regulatory changes, data subject requests, consent records and day-to-day privacy incidents. They reuse the account/workspace, private evidence, independent review, notification, report, retention and recovery foundations. No model is called and no page is added.

Remaining customer-requested work is tracked in the [customer-feedback checklist](../CUSTOMER_FEEDBACK_CHECKLIST.md). Completed API foundations, monitoring/drafting extensions, optional integrations and deployment/testing acceptance have separate checkboxes. The full suite and combined manual testing remain deferred.

## Feedback coverage

| Requested capability | Implementation |
|---|---|
| Retrieve evidence from an earlier year or audit period | New workspace evidence catalogue with historical versions, labels, categories, tags, period overlap and permission-checked original URLs |
| Regulatory updates relevant to the business | New explicit official-URL watches, content hashes and human impact/action review records, associated with selected controls |
| Explain obligations, assess gaps and track fixes | Existing planning, source-bound requirements, assessment findings, remediation and retests |
| Policies and documentation | Existing approved templates, versioned drafts, processing inputs and independent final approval |
| DPIAs and third-party/processor assessments | Existing C03 and C04 evidence workflows; not rebuilt as a duplicate decision system |
| Data subject requests | New versioned request register, identity-check references, response disposition, ownership, deadline and independently reviewed closure |
| Consent history | New versioned receipts, notice/purpose references, withdrawal and expiry, opaque subject search and evidence citations |
| Privacy incidents | New operational incident register, awareness/occurrence dates, separate authority/subject notice decisions and dates, containment/resolution references |
| Follow-up and reminders | New records participate in existing reminder inboxes and opt-in email delivery |
| Safeguards | Existing session/CSRF/MFA/workspace gates, private quarantine and audit history remain; new privacy operations require native working membership |

Checked implementation is not legal approval or production acceptance. Provider-specific collectors, AI analyst quality/security work, production database/storage/encryption setup, combined manual testing and the full suite remain separate pending work.

## Authentication and visibility

Use the existing verified session, CSRF token on writes and `X-Workspace-ID`. Owners/admins/reviewers can see all operational records. Contributors can see records they created or own. Viewers cannot read these privacy records. New privacy records and watches are deliberately unavailable through delegated partner/support grants until explicit privacy permissions are designed; a broad pre-existing grant does not acquire access. Reports containing these records are also denied through delegated access.

The evidence catalogue follows existing workspace evidence metadata visibility, including viewers; classification changes require a working member. Original downloads still use existing permission, integrity and quarantine checks. Catalogue metadata never supplies an object key or bypasses download checks.

## Historical evidence catalogue

| Method | Route | Purpose |
|---|---|---|
| GET | `/v1/evidence-catalogue` | Workspace search over current and historical versions |
| POST | `/v1/evidence-catalogue/{evidence_id}/classification` | Versioned human labels, period and tags |

Search accepts `q`, `category`, `tag`, `entity`, `application`, `control_id`, `period_start`, `period_end`, `current=true|false`, `limit=1..100` and `offset=0..1000000`. `q` searches filename, label and entity, not document bodies. Dates use inclusive overlap. Unclassified evidence uses its assessment period and is identified by `classification_revision: 0`; this is not a claim that its document content proves that period. No year filter silently discards historical versions. `current` means latest version for that assessment/filename, not legally current evidence.

Example classification:

```json
{
  "base_revision": 0,
  "category": "access-review",
  "label": "2024 Q1 Portal access review",
  "period_start": "2024-01-01",
  "period_end": "2024-03-31",
  "tags": ["annual-audit", "portal"]
}
```

This keeps the uploaded filename, bytes, version ID and hash unchanged. Each update preserves a classification revision and audit reference. Use consistent labels such as `year — process — document type` as a team naming convention. The backend does not rename originals. Quarantined, held or purged records remain discoverable as metadata without a usable download URL. The existing original endpoint remains authoritative even when a previously returned URL becomes unavailable.

## Privacy and regulatory work records

| Method | Route | Purpose |
|---|---|---|
| GET | `/v1/operational-records/schema` | Exact kind fields, enums, nullable dates and states |
| GET/POST | `/v1/operational-records` | List or create work |
| GET/POST | `/v1/operational-records/{id}` | Read history or submit a new complete version |
| POST | `/v1/operational-records/{id}/transitions` | Start, submit, close, return or reopen |
| GET | `/v1/operational-records/summary` | Visible work counts, overdue items and review queue |

List filters: `kind`, `status`, exact opaque `subject_reference`, `limit` and `offset`. Status counts describe recorded workflow state; they are not counts of legally compliant controls. A closed record whose cited support changes is returned as `stale` in detail/list output. Its stored `closed` status remains in history and needs explicit reopening/review.

Creation accepts `kind`, an external `reference` unique within workspace/kind and a `version` object:

```json
{
  "kind": "data_subject_request",
  "reference": "DSR-2026-001",
  "version": {
    "base_revision": 0,
    "owner_user_id": 12,
    "due_date": "2026-12-20",
    "deadline_basis": "Internal target; legal deadline checked separately by the reviewer",
    "data": {
      "subject_reference": "subject-opaque-001",
      "request_type": "access",
      "received_on": "2026-12-10",
      "identity_verified": false,
      "identity_check_reference": "identity-check-ticket-001",
      "disposition": "pending",
      "responded_on": null
    },
    "citations": [],
    "reason": "New request received through the customer support channel"
  }
}
```

Use an actual active verified working member ID; `12` is illustrative. Revisions send the same full version shape to the detail route with the current `base_revision`. Every version freezes owner, due date, deadline basis, typed data, evidence references and reason with a SHA-256 hash. Unknown fields, bad enums, future event dates and impossible chronology are rejected. Future work deadlines are allowed.

Keep subject references pseudonymous. Do not place identity documents, sensitive request contents, incident payloads or raw personal records into reference/reason fields. Upload necessary supporting files through the existing quarantined evidence workflow and cite `{ "version": "existing-evidence-id", "locator": "page:2" }`. Citations are pinned to source bytes, locator text and scan revision, checked again on submission/closure. Privacy work can deliberately cite older evidence; a newer upload does not rewrite the historical citation. Human review must establish semantic support, scope and relevance.

### Kind-specific data

All listed keys are required; nullable dates may be `null`. Strings are non-empty, with a 200-character limit except reasons (2,000). Exact enums are also returned by the schema endpoint.

| Kind | Fields |
|---|---|
| `data_subject_request` | `subject_reference`, `request_type` (access/rectification/erasure/restriction/portability/objection/other), `received_on`, boolean `identity_verified`, `identity_check_reference`, `disposition` (pending/fulfilled/partially_fulfilled/refused), nullable `responded_on` |
| `consent` | `subject_reference`, `notice_version`, `purpose`, `declared_state` (granted/withdrawn/expired), `granted_on`, nullable `withdrawn_on`, nullable `expires_on` |
| `privacy_incident` | `incident_reference`, `occurred_on`, `aware_on`, `authority_notice`, `authority_reason`, nullable `authority_due_on`, nullable `authority_sent_on`, `subject_notice`, `subject_reason`, nullable `subject_due_on`, nullable `subject_sent_on`, `containment_reference`, `resolution_reference` |
| `regulatory_change` | Monitor-created only: `watch_id`, `previous_sha256`, `sha256`, `control_ids`, `impact` (pending/relevant/not_relevant/uncertain), `impact_reason`, `action_reference` |

Notice decisions are `pending`, `required` or `not_required`. Separate authority and subject decisions remain human decisions. Required notices need a reviewed deadline and sent date before closure; pending decisions prevent closure. No universal deadline, regulator submission or recipient notification is inferred or sent. Calendar-day fields do not calculate deadlines measured in hours; retain exact notice timestamps in the cited evidence and have the reviewer set the appropriate target.

Consent withdrawals become visible immediately in the declared data without waiting for review, including for a previously closed/awaiting-review receipt. This constrained withdrawal revision reopens review without permitting identity, ownership, other date or deadline changes. Withdrawn or expired records cannot be reactivated; a new consent needs a separate reference. Subject, purpose, notice version and grant date cannot be changed in place. `effective_declared_state` reports expiry when a declared grant reaches its expiry date, without rewriting the saved receipt. This register does not prove valid consent, automatically stop downstream processing, or act as a cookie banner/consent collection SDK.

### Human workflow

```json
{"base_revision": 1, "action": "submit", "reason": "Ready for independent review"}
```

`start`: open → in_progress. `submit`: open/in_progress → awaiting_review. `close`: awaiting_review → closed. `return`: awaiting_review → open. `reopen`: closed → open. Transitions increment the revision so delayed review requests cannot act on an older state. Awaiting-review and closed work must be returned/reopened before editing.

Close/return/reopen require reviewer authority. Closure additionally excludes all version authors, the creator, current owner and cited uploaders. Closure needs current supporting citations for privacy records, plus the kind-specific identity/response/notice checks. Regulatory changes require a resolved human impact decision. Closing work never sets a requirement to Met or approves legal applicability. No destructive erasure, consent enforcement or regulator communication happens from an operational transition.

## Official regulatory source monitoring

| Method | Route | Purpose |
|---|---|---|
| GET/POST | `/v1/regulatory-watches` | Reviewer-managed official URL watches |
| GET/PATCH | `/v1/regulatory-watches/{id}` | Inspect observations; enable/disable or change owner |

Creation fields: `url`, `title`, `control_ids` and `owner_user_id`. Controls are an explicit human-selected relevance scope, not an inferred legal mapping. URLs must use HTTPS on `ndpc.gov.ng`, `www.ndpc.gov.ng`, `cbn.gov.ng` or `www.cbn.gov.ng`, with no credentials, query, fragment or nonstandard port. Use the final official URL; redirects are not followed.

```powershell
python manage.py check_regulatory_updates --limit 20
```

Optional `--workspace <UUID>` scopes the sweep; limit is 1..100. This is an operator-run command for a deployment scheduler, not a network call inside an API request. No recurring job is scheduled by this implementation. Each source runs in an isolated Python process with a 20-second wall deadline, public-address-only pinned DNS resolution, TLS certificate validation, a 5 MiB cap and no decompression or fetched-content execution. Unsupported responses, redirects, incomplete declared-length responses and network errors preserve the last good baseline and expose a generic error code. Operational job pauses and workspace closure are rechecked before publication.

The first successful fetch establishes a baseline, not a newly discovered obligation. A subsequent different hash stores previous/current hashes, size and retrieval time and creates assigned `regulatory_change` work with a seven-day **internal triage target**, pending impact and selected control IDs. Repeated unchanged checks create no duplicate work. A later return to an earlier hash is a separate observed change. Source/currentness and clause interpretation still go through existing reviewed library publication. No archived source is replaced, no rules are rewritten and legal applicability remains pending.

You can watch regulator listing pages to flag changed announcements as well as specific documents. This checks exact watched URLs: it does not discover every new publication, extract amendment-only legal changes, identify changed clauses or guarantee that an HTML change is material. The reviewer follows the source link, acquires the relevant original through the existing library process, reviews its clauses and records business impact and follow-up. Dynamic website changes may generate review noise. Hash-only observations do not replace retained regulatory originals. Live official-site reachability and production scheduling remain deployment checks.

## Reminders, reporting and lifecycle

The existing `python manage.py remind_deadlines` and workspace reminder API include an `operations` result. Open work notifies the owner; work awaiting review targets independent reviewer candidates. Reminders use existing preferences, daily deduplication and opt-in email outboxes. Delivery rechecks revision, membership, workspace state and current recipient authority; messages contain only references and deadlines, not subject or incident data. External email remains disabled unless explicitly enabled through the existing preference workflow and deployment configuration.

Report creation accepts optional `operational_record_ids` (up to 20). Only independently closed records with current source support can enter an approved final pack. The report freezes payload/history and carries all cited evidence dependencies and source authors into existing independent report review. Packs contain `records/operational_records.json`. Reopening/changing/holding support blocks subsequent export/download until a new reviewed report is created. No operational annex is silently added to existing reports. Reviewer audit history is available through `/v1/records/operation/{id}/audit`.

Reports with privacy operational annexes are restricted to native reviewers, including after approval; ordinary report/download grants do not expand this authority.

Workspace exports include operational records/versions/events, evidence classifications/history and watch observations. Existing retention previews disclose operational citation dependencies. Purging files does not silently erase retained operational metadata; it makes referenced support unavailable/stale. Legal holds and existing controlled deletion remain authoritative. Full personal-record erasure remains separate from binary evidence purge, as with other existing retained review records.

Coordinated backups include the new database tables. Isolated restore preparation reopens closed/awaiting-review work with a new revision and disables regulatory watches. Fresh review and explicit watch re-enablement are required after restore. Existing deletion journals, disabled credentials/grants and workspace closure protections remain in place.

## Run and test

From the existing activated environment:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

Use the existing account PowerShell helpers or API client with session/CSRF and workspace headers. Use fictional evidence until production deployment safeguards are accepted.

Targeted automated checks:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests.test_customer_operations tests.test_notifications tests.test_offboarding tests.test_recovery tests.test_retention tests.test_reporting tests.test_record_coverage --noinput
```

These tests use fictional records, isolated file roots, a test-only scanner and mocked regulator responses. They cover tenant/role/CSRF boundaries, chronology, consent withdrawal, independent closure, citation integrity, historical retrieval, SSRF restrictions, process deadlines, source observation deduplication, reminder delivery, real local audit ZIPs and isolated restore resets. They do not establish live regulator monitoring, actual email delivery, legal correctness, production encryption, penetration-test approval or frontend behavior. The full suite and combined manual testing remain deferred.

Recorded verification on 10 December 2026:

- Affected-workflow integration: 149 tests passed in 133.410 seconds (`var/customer-operations-targeted-final.log`).
- Final privacy-report permission follow-up: 45 tests passed in 23.534 seconds (`var/customer-operations-permissions-final.log`).
- Final reviewed-consent withdrawal follow-up: 3 tests passed in 0.832 seconds (`var/customer-consent-withdrawal-final.log`). These follow-ups overlap the integration run and are not additive unique-test counts.
- Django system check and development security configuration passed; migration dry-run found no missing model changes.
- Migrations 0027 and 0028 were applied to the development database. Existing counts for accounts, workspaces, assessments, evidence, organisations, notifications and reports were unchanged. No test work or live source watches were added to that database. Receipt: `var/customer-operations-migration-validation.json`.
- No full-suite run, live regulator fetch, deployment schedule, production deployment, commit or push was performed.
