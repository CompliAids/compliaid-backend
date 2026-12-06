# Backend architecture for the Nigerian fintech compliance platform

**Design proposal · 27 November 2026.** A startup creates a private workspace, establishes who can act for it, records the legal entity and services under assessment, and manages its compliance work there. Customers, their invited DPCOs, and platform regulatory editors have different authority. The backend owns those boundaries, the regulatory library, the evidence vault, the decisions, and the history behind every report.

## 1. System layout

Start with one modular backend, a background worker, PostgreSQL, private file storage and an identity provider. The API and worker share application code and migrations. A checked-in project should start on a developer machine and deploy as ordinary services. Codex, a chat session and a model provider are outside the runtime dependencies. The implemented local backend uses Python and Django 5.2 LTS with SQLite. Identity vendor, hosting region and cloud provider remain implementation decisions.

```
Customer / invited partner / platform staff
                 |
       Identity provider → authenticated API
                               |
              membership, active workspace, permitted action
                               |
        +----------------------+-----------------------+
        |                      |                       |
 Organisation and people   Compliance operations   Library editorial
 Entity profile, invites   Evidence, assessments,  Sources, provisions,
 and partner engagements   tasks, reports, drafts  rules and releases
        |                      |                       |
        +------------------ PostgreSQL ----------------+
                               |
                       durable job queue
                               |
                    background worker → private file storage
                               |        regulatory originals,
                               |        tenant evidence and exports
                               +------→ notifications and delivery log
```

The library has a shared, published read surface. Customer files, search results, assessments, comments and exports belong to a tenant. Derive tenant context from authenticated membership on every request. Carry it into database queries, worker jobs, storage access and downloads. A client-supplied workspace ID identifies a requested resource and grants no rights by itself.

## 2. Who can do what

| Actor | Authority |
|---|---|
| Workspace owner / administrator | Manages membership, organisation details, partner engagements, settings and closure. The owner can transfer ownership to an active member after reauthentication. Prevent removal of the last owner. |
| Compliance lead / DPO | Sets assessment scope, requests evidence, assigns owners, reviews findings and approves customer reports when granted sign-off rights. |
| Contributor / technical owner | Submits evidence, answers assigned requests and records remediation. Uploading proof does not approve the submitter’s own fix. |
| Executive / auditor | Reads permitted summaries or a specified report and its approved exhibits. An auditor grant can expire at the end of the engagement. |
| Partner / DPCO | Accepts a customer invitation to a specific workspace with explicit review, comment or export permissions and an expiry. A client switch rechecks membership. Revocation ends access to that client. |
| Regulatory editor / legal reviewer | An editor prepares source and rule changes. An authorised reviewer records rationale and approves release or returns the change. A tenant review role alone cannot publish global rules. |
| Platform operator / support | Manages service health, job failures and account support. Exceptional access to customer material requires a time-limited, scoped grant, a reason and a customer-visible access event. |

### Registration, verification and account recovery

1. **Account.** Register through the identity provider, verify the email address, enrol MFA for privileged roles and establish a session. The API validates identity, session expiry and active membership. Support invitation acceptance, sign-in, sign-out, password or factor recovery, session revocation and deactivation. Invitations are single-use, expiring and bound to the invited address.
2. **Organisation.** A verified account creates a draft workspace or accepts an invitation. Collect the legal name, registration identifier, operating activities, accountable contact and supporting proof of the representative’s authority. For the pilot, an authorised verifier checks the supplied records and records the basis, reviewer, time and outcome. Allow correction and resubmission. Verified email alone establishes control of a mailbox.
3. **Operating permissions.** Model each licence claim against a legal entity, activity, issuer, identifier, dates and evidence. Track declared, under review, verified, rejected, expired or superseded claims. Record what was checked and as of when. An institution’s partner may hold a different licence. A verified licence fact and counsel’s interpretation of which provision binds that licence are separate records.
4. **Product access.** A draft workspace can finish onboarding. For the proposed pilot, open live evidence intake after organisation verification. Invite and role changes, ownership transfer, user suspension and partner expiry take effect at the next authorisation check. On account recovery, invalidate affected sessions and record the event.

## 3. Backend modules and records

| Module | Records it owns | Operations it serves |
|---|---|---|
| Identity and tenancy | User identity reference, workspace, membership, invitation, role, partner grant | Authenticate, authorise, switch workspace, revoke access, list a partner’s active clients |
| Company onboarding | Legal entity, representative verification, licence claim, business activity, processing profile, verification decision | Submit, request clarification, verify, amend and retain dated profile versions |
| Regulatory library | Source retrieval, binary hash, edition, provision version, amendment link, control, requirement-to-control mapping, rule release | Import, compare, search, review, publish and retrieve an edition as of a date |
| Compliance planning | Assessment scope, entity, application or business process, period, assigned control, owner, customer policy cadence, evidence request | Build a scoped control list, show pending applicability, assign work and schedule reviews |
| Evidence vault | Evidence item and version, stored object, upload session, origin, capture time, hash, control links, extracted fact and locator | Accept uploads, validate, extract, review, reuse the same exhibit across controls and record access |
| Assessments and findings | Rule run, input snapshot, per-check finding, citations, evidence request, reviewer decision | Evaluate typed facts, flag gaps or contradictions, request information and sign off on a bounded conclusion |
| Remediation | Task, assignee, due date, discussion, submitted fix, retest link | Assign, remind, submit new evidence, retest, close or reopen with history |
| Documents and reporting | Template version, generated draft, approving reviewer, report snapshot, export manifest, download grant | Prepare privacy policies, processing registers and breach response plans from approved facts. Export audit packs with reviewed results, outstanding work and evidence references |
| Notifications and dashboards | Event outbox, delivery attempt, preference, scheduled reminder, workspace summary | Notify the responsible person, show due and overdue work, evidence coverage, unresolved scope and findings awaiting review. Keep sensitive exhibits behind authenticated links |
| Platform administration and commercial access | Service audit event, support grant, incident, job attempt, retention policy, pilot entitlement | Manage pilot access, limits, retries, retention, recovery and offboarding. Paid plans can later add subscriptions and verified, deduplicated payment events to this boundary |

Give every customer-owned record a tenant key. Preserve the chain from a report item to its reviewer decision, assessment run, evidence version and exact provision. An evidence version can support several requirements through a link table. Each requirement retains its own applicability and assessment decision.

## 4. How the regulatory library becomes fast to use

**At import.** Read the existing source manifest, retain successful retrievals with their original URL, resolved URL, retrieval date, filename and SHA-256, and verify the bytes. Track failures as acquisition gaps. Extract text once per distinct file hash, using OCR for scanned pages. Split it by instrument, section, paragraph and schedule. Store each passage with its exact text, printed page, PDF page and file reference so a reviewer can open the original. Flag uncertain extraction and tables for review. [Existing source manifest](research/library/sources.json) · [Source verification](research/05-source-verification.md)

**At publication.** A reviewer verifies the passage. An editor links it to an obligation and defines the evidence fields, scope conditions, effective dates and checks. Version the interpretation and the executable check separately from the source text. Store whether a mapped item is a direct obligation, supporting method, voluntary baseline or pending review. Publication of an accurately transcribed passage does not confer legal approval on its licence mapping. [Existing control catalogue](research/03-controls.md)

**At assessment time.** Resolve the provision and rule by indexed IDs, jurisdiction, activity, period and release. Retrieve the linked passages in the same request. Full-text search supports discovery when a user knows terms such as “access review” but lacks a rule ID. PostgreSQL supports indexed full-text search through GIN. This supplies the retrieval portion of a future RAG feature. A later assistant can use the same citation-bearing passages to draft an explanation. The deterministic assessment path needs neither embeddings nor text generation. [PostgreSQL text search indexes](https://www.postgresql.org/docs/current/textsearch-indexes.html)

**When the regulator updates a file.** The same bytes at a new URL add a retrieval record. A new hash triggers comparison of affected passages. An editor records whether a change alters an obligation, updates formatting, or supersedes an edition, and records the supported effective date. Review and publish affected rule mappings together. If a change takes effect mid-assessment, split the period or refer it for review. Keep previous reports pinned to the release used and queue impacted open assessments for reconsideration.

## 5. What happens when a startup uploads documents

1. **Establish scope.** The customer selects the entity, activity or application, assessment period and an evidence request, or places the file in the workspace inbox for classification. The backend resolves candidate controls from the published library and dated company profile. Unknown applicability creates a review item.
2. **Receive and inspect.** The API checks upload permission and issues a short-lived upload grant. The worker verifies size, actual file type and checksum, scans in quarantine and stores a private immutable version. Show received, processing, ready, needs attention or rejected, with an actionable reason. Repeating an upload completion request must yield the same version.
3. **Turn documents into facts.** Parse supported CSV/JSON records using explicit field mappings. Extract text or OCR from PDFs and scans with page locators. A reviewer confirms ambiguous prose, missing dates, field meanings or uncertain extraction. Persist each fact with entity, period, value, origin, source version, page or row, and confirmation state. Users can correct a fact through a new revision. Unresolved facts remain unknown. Instructions printed inside evidence are data.
4. **Evaluate.** Execute a versioned check against the eligible facts for the same tenant, entity, application and period. Capture coverage, contradictions, missing inputs, relevant source passages and the next evidence request. Report evidence sufficiency, operating performance and legal applicability separately. A failed parsing job is a processing error and cannot establish a compliance gap.
5. **Review and act.** The customer or assigned DPCO can accept, return or override a finding with a reason. A gap can create a task with an owner, deadline and expected proof. New evidence produces a linked retest. Close the task only after the authorised reviewer accepts the result.
6. **Report.** Snapshot the approved findings, scope, library release, evidence versions, limitations, open tasks and sign-offs. Generate a private export and manifest. Recheck permission at download and log access. The dashboard can show newer work alongside the date of the last approved report.

**One example.** A startup uploads its access-review policy. The intake process can establish the review schedule. A C08 run that receives only that fact returns “operation unknown” and requests the dated account roster and reviewer decisions. The result cites the policy row for the schedule and the library provision for the requirement. A verified company profile still leaves the CBN mapping at `applicability: confirm by licence` pending human legal review. [C08 rule](research/C08-access-review.md) · [Development packet D02](research/evaluation/C08/packets/development/D02.json)

The customer-run collector can later submit a manifest and selected evidence through the same intake contract. Customers run it in their environment, preview the bundle and choose what to send. Record collector version, capture time and source. Cloud or identity provider credentials stay in the customer environment.

## 6. Interfaces and responsibility for changes

Proposed resources below use `/v1`. Workspace routes are under `/workspaces/{id}`. A web client, CLI and a future approved integration all use the same application permissions.

| Boundary | Representative operations |
|---|---|
| Account and workspace | Identity-provider callback, `GET /me`, `POST /workspaces`, create or accept an invitation, change or revoke a membership or partner grant |
| Verification | Submit an organisation profile or licence claim, attach proof, request corrections and record a verifier decision |
| Library | Search provisions, get a rule and its citations as of a date, submit an editorial revision, approve and publish a versioned release |
| Evidence | Create upload session, finalise upload, get processing status, inspect extracted facts, confirm or correct facts, authorise download |
| Compliance | Open an assessment, request evidence, enqueue a run, fetch its findings, record an independent reviewer decision and create a remediation task |
| Operations | Update a task, request retest, approve a draft, create a report snapshot, get export status, read workspace audit history and summary |

Long-running requests return a job ID and status. Finalising uploads, starting runs, exporting reports and accepting external events take idempotency keys scoped to tenant and operation. Record state and its queued event in one transaction. Retry transient worker failures, expose terminal errors to the responsible user, and allow authorised replay. Use a revision check on concurrent sign-offs so a reviewer sees when someone has already changed the record.

## 7. Security, operations and end of service

- **Isolation and confidentiality.** Check resource ownership and role at both API and storage boundaries. Apply tenant-aware database policies, storage scopes and encryption keys. Encrypt data in transit and at rest. Keep raw evidence, tokens and extracted personal data out of application logs and notification bodies. Keep any future evidence search tenant-scoped.
- **Auditability.** Record actor, tenant, action, resource version, reason, time and request ID for sensitive reads and changes. Limit access to audit records and use tamper-evident storage. Expose customer access history, including partner and support access.
- **Deployment and recovery.** Separate development, test and production data, secrets and keys. Version database migrations and rule releases. Monitor request errors, queue age, stuck uploads and failed extraction. Test backup restoration of both metadata and files, including citation links. Provide an operator switch to pause intake, assessment or external processing during an incident.
- **Retention and offboarding.** Support account removal, partner revocation, workspace export and closure. Apply the agreed tenant retention and hold policies to originals, derived facts, search indexes, generated exports and backups. Record what was purged and when remaining backup copies expire. Select storage region, subprocessors and retention terms with the customer before live evidence intake.

## 8. Build sequence and proof for each stage

| Order | Deliverable | Acceptance test |
|---|---|---|
| 1. Identity and company foundation | API, migrations, authentication, invitations, tenant roles, organisation and licence verification, audit trail | Two fictional startups sign up. One invites and revokes a reviewer. Cross-workspace reads and downloads are denied. Correcting a licence preserves both versions. |
| 2. Regulatory library service | Import the current manifest, preserve originals, publish verified passages, index them, and expose exact lookup and search | Retrieve a cited provision by ID and by words. Simulate an amendment and reproduce both editions by date. Measure median and 95th-percentile lookup latency with corpus size and concurrency recorded. Confirm assessment lookup opens zero PDF files. |
| 3. Evidence vault and intake | Upload jobs, quarantine, typed imports, manual fact confirmation, evidence requests and row/page citations | Upload a policy and an account export. Trace each accepted fact to its evidence version. Retry an interrupted job without duplicating facts. An unreadable file leaves a visible processing issue. |
| 4. Deterministic assessments | Scope resolution, evaluation functions, run snapshots, review queue and reproducible findings | Run the C08 development packets through the normal intake contract. Keep answer keys outside the service. Freeze mappings and rules before scoring held-out packets. Replaying pinned inputs returns the same findings and citations. Verify that unresolved legal scope never produces a binding conclusion. |
| 5. Compliance operations | Partner review, tasks, reminders, retests, dashboard, document drafts and audit-pack export | A contributor submits a fix, a reviewer approves the retest, and a report includes both findings and the open limitations. Revoking partner access prevents new downloads. |
| 6. Pilot operations and later AI | Exercise recovery, retention, support access and monitoring. Add model-assisted extraction or explanation as a separately evaluated capability when useful | Restore a workspace and reproduce its report. When a model is added, measure extraction and citation accuracy against reviewed fixtures and compare its output with the deterministic baseline. |

The existing research and fictional packets are inputs to this build. The first implementation milestone is a running backend where two organisations can register, verify their profiles and exercise isolated access. Its result is independently testable before the first document or model is introduced.
