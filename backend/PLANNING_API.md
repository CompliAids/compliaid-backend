# Compliance plans and applicability API

All endpoints use Django session authentication, CSRF protection for writes, and the selected **X-Workspace-ID** header. Use the account workflow in [AUTH_API.md](AUTH_API.md) first. Run with the virtual environment activated.

~~~powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
~~~

A plan records a company, its activity, application, environment and assessment period. Its company and selected licence snapshots are preserved by revision. Planned controls pin catalogue wording and exact indexed source passages. Cadences come from the supplied policy or schedule basis. C08's periodic review provision supplies no fixed quarterly interval.

## Endpoints

| Method and path | Purpose |
|---|---|
| GET or POST /v1/plans | List workspace plans or create a plan. |
| GET or PUT /v1/plans/{id} | Read the current scope or save a replacement with base_revision. |
| GET /v1/plans/{id}/history | Read earlier scopes, company snapshots and licence snapshots. |
| GET /v1/plans/{id}/candidates | Inspect the indexed control catalogue before choosing controls. |
| GET or POST /v1/plans/{id}/items | List planned controls or add a control. |
| GET or PUT /v1/plans/{id}/items/{item} | Read or revise ownership, schedule, evidence requests and source passages. |
| GET /v1/plans/{id}/items/{item}/history | Read control revisions and applicability decisions. |
| POST /v1/plans/{id}/items/{item}/applicability | Record a human applies, excluded or unresolved decision for exact plan and item revisions. |
| GET /v1/plans/{id}/summary | Read applicability counts, readiness, due dates, stale inputs and overdue flags. |

## Create a plan

Send JSON with the organisation UUID, name, activity, application, environment, start and end dates. Select licence **version IDs** from the **version_id** field in the company licence responses, rather than licence record UUIDs. An empty list leaves licence support unresolved. The company and licences must belong to the selected workspace.

~~~json
{
  "organisation_id": "REPLACE_WITH_COMPANY_UUID",
  "name": "Settlement Desk Q2 review",
  "activity": "Payment service banking",
  "application": "Settlement Desk",
  "environment": "production",
  "start": "2026-04-01",
  "end": "2026-06-30",
  "licence_version_ids": [1]
}
~~~

Company and licence snapshots contain their verification state at capture time. Plan replacement requires the same fields plus **base_revision**. Updated company details, verification, relevant licence revisions, a changed control catalogue or an out-of-period review date flag stale inputs. Refresh the scope or control revision and request a new applicability decision. A licence revision beginning after the entire plan period preserves the historical snapshot for that period.

## Add a planned control

~~~json
{
  "control_id": "C08",
  "owner_user_id": 1,
  "cadence": "quarterly",
  "cadence_basis": "Customer access policy AP-4 effective 1 April 2026",
  "due_date": "2026-06-30",
  "evidence_requests": [
    "Dated full account and permission population",
    "Reviewer decisions with business justification",
    "Effective-access evidence for requested removals"
  ]
}
~~~

Owner IDs must identify active workspace members with permission to contribute. Ownership may be left null. Cadence accepts unknown, ad_hoc, monthly, quarterly, annually or custom. A known cadence requires a basis. Due dates must lie within the current assessment period and may be left null while planning.

C08 initially attaches B02's access-review provision and bank-scope passage. For other controls, provide **source_passage_ids** from the library. Sources must have indexed text and match the control's catalogue references. Unverified FAQ editions are ineligible as a resolved decision's source. The catalogue list provides candidates for human selection. Read **execution_supported** from the current catalogue; all 29 control IDs now have bounded assessment contracts, with control-specific source publication, input and independent-review prerequisites. Research coverage alone does not satisfy those prerequisites.

New items return **applicability: unresolved**, **legal_review: pending**, and **licence_mapping: confirm by licence**. These are planning decisions for the selected source passages, entity, activity and period. A verified company or licence alone does not resolve applicability.

## Authorise an applicability reviewer

The workspace owner explicitly grants the permission to an owner, admin or reviewer through:

~~~text
PATCH /v1/workspaces/{workspace}/members/{user_id}
~~~

~~~json
{"can_review_applicability": true}
~~~

Owner/admin roles alone carry no automatic applicability authority. A contributor or viewer cannot receive this permission. Revoking membership prevents access immediately. A reviewer qualification is recorded as the human reviewer's declaration. The API does not independently check professional accreditation.

## Record the applicability decision

~~~json
{
  "plan_revision": 1,
  "item_revision": 1,
  "outcome": "applies",
  "rationale": "Explain how the selected provision covers this legal entity, licence, activity and period.",
  "reviewer_qualification": "Record the responsible legal or regulatory reviewer's professional capacity."
}
~~~

An applies or excluded decision requires a verified company and exact source passages. Resolved CBN decisions require a verified selected licence covering the whole period. For a C08 applies decision, the bank class must match the reviewed bank-framework scope and the indexed edition must cover the whole period. Earlier dates or a revision boundary inside the period require further review or a split plan. Unresolved decisions can record the remaining uncertainty.

Decisions are retained once recorded. To reconsider one, create a new scope or control revision. Stale revision submissions return HTTP 409. Unavailable cross-workspace resources return HTTP 404. Permission failures return HTTP 403. Invalid dates, owners or source references return HTTP 400.

## Read the plan status

**ready_for_evidence** requires a current applies decision, an active contributing owner, a known cadence, a due date and evidence requests. **overdue** compares that due date with today's local date. It is a planning calendar flag, and requires operational evidence to establish whether the review was performed. This release stores planning requests and their owners. Existing C08 assessment runs and their saved legal-review status retain their own evidence and review records.

## Run the backend tests

For a guided manual HTTP test with Windows PowerShell, start Django in another terminal and run:

~~~powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\test-planning.ps1 -Port 8766
~~~

Use the port where your Django server is listening. The script creates a fresh fictional account and prompts for one verification code from the server terminal. It creates fictional company and licence verification records, checks applicability authority, adds the licence and review schedule, records a test decision and verifies summary counts and revision history. All verification and qualification assertions in this script are fictional test fixtures saved in your test database.

~~~powershell
python manage.py test tests.test_planning
python manage.py test
~~~

Tests cover planning, source and scope snapshots, schedules, applicability authority, licence validity, stale revisions, source changes, tenant isolation and owner revocation.
