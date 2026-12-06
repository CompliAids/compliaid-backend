# Versioned document drafting and approval

Implemented 5 December 2026. API-only deterministic drafting supports `privacy_policy`, `processing_register` and `breach_response_plan`. No Django pages, model calls, automatic legal text or regulatory filings were added. Combined manual testing remains deferred.

## Workflow and boundaries

1. A platform editor creates an immutable declarative template edition with indexed regulatory source references.
2. A different authorised platform reviewer approves that exact template hash.
3. A workspace author records versioned customer statements with citations against processed, released originals. Organisation identity comes from the latest human-verified company profile.
4. A different workspace reviewer approves the input version. Every populated customer field requires a citation; unknown values remain null.
5. An author generates a deterministic draft using an approved template and the latest approved input version.
6. A different named human approves that exact document version. Missing required fields block approval.
7. A permission-checked final export produces a ZIP containing text, JSON, provenance and file hashes.

Template review, customer-statement approval, document approval, legal applicability and control-status decisions remain separate. Generating or approving a policy does not establish that it operates, set Met or certify compliance. Source editions/current directions and the adequacy of template wording require professional review. This phase creates no real approved templates, professional sign-offs or customer approvals automatically.

## Templates

Global routes use authenticated verified accounts. Authoring requires active platform staff with `backend.add_documenttemplate`; review requires `backend.change_documenttemplate`. Both require enrolled MFA and recent authentication. An author cannot review their own edition. Delegated customer access cannot administer or expose draft global templates. Existing library permissions alone grant no new editorial permissions.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/v1/library/document-templates/schema` | Field schemas and neutral, unapproved section blueprints |
| GET / POST | `/v1/library/document-templates` | Visible editions / create immutable edition |
| GET | `/v1/library/document-templates/{id}` | Payload, hash and review history |
| POST | `.../{id}/approve` | Independent template approval |
| POST | `.../{id}/return` | Return for correction in a new edition |
| POST | `.../{id}/withdraw` | Stop further drafting, approval and final exports using this edition |

Creation body:

```json
{
  "key": "company_privacy_policy",
  "base_revision": 0,
  "kind": "privacy_policy",
  "title": "Privacy policy template",
  "sections": [{"heading": "Organisation", "text": "{{ organisation_name }}"}],
  "source_passage_ids": ["<exact indexed passage ID>"],
  "review_basis": "Named editor's explanation of the complete template and source review"
}
```

The abbreviated sections above must be expanded with every required field from the schema endpoint. The backend rejects omitted required fields, cross-kind placeholders and executable template syntax. Supported substitutions are literal `{{ field_name }}` tokens, `organisation_name` and optional `registered_address`. Values are substituted once and never executed as template code. Template titles/headings/body are plain text.

Template sources require intact archived bytes, native extracted text and retrieval provenance. New editions use the current `base_revision` for the same key and kind; earlier approved editions remain pinned until withdrawn. A newer draft does not silently replace an older approved template.

All approval, return and withdrawal bodies have the same shape:

```json
{"sha256":"<exact payload hash>","reason":"Named human review rationale","acknowledge_review":true}
```

Versions cannot be edited or re-approved after a return/withdrawal. Correct them through a new version. Review records preserve actor IDs, timestamps, reasons and hashes.

## Workspace inputs

Use existing Django sessions, CSRF protection and `X-Workspace-ID`. Contributors can author; owner/admin/reviewer roles can review. Authors and cited evidence uploaders cannot approve their own input version. Sensitive reviews and final downloads use existing recent-authentication controls.

| Method | Endpoint | Purpose |
|---|---|---|
| GET / POST | `/v1/document-inputs` | Visible input records / create record and version 1 |
| GET | `/v1/document-inputs/{id}` | Immutable version history, values, citations and review states |
| POST | `/v1/document-inputs/{id}/versions` | New input version with optimistic `base_revision` |
| POST | `.../versions/{revision}/approve` | Independent approval of cited statements |
| POST | `.../versions/{revision}/return` | Return for a new corrected version |
| POST | `.../versions/{revision}/withdraw` | Withdraw an approved input version |

Create:

```json
{
  "organisation_id":"<workspace organisation UUID>",
  "title":"Reviewed customer statements",
  "version":{
    "base_revision":0,
    "scope":{"application":"Settlement Desk","environment":"production","start":"2026-04-01","end":"2026-06-30"},
    "data":{"privacy_contact":"privacy@example.com","purposes":null},
    "citations":[{"field":"privacy_contact","assessment_id":"<source case>","version":"<evidence ID>","locator":"line:1"}],
    "reason":"Customer supplied statement for review"
  }
}
```

Later versions send the inner `version` object to `/versions`, with the latest revision. The record's organisation is immutable. Citations must match the verified legal entity, application, environment and cover the input period. They reference current processed originals and existing locators, preserving original hashes and exhibit hashes without copying exhibit text. Every populated field needs source support before input approval. A structurally valid citation does not automatically establish that the statement is true; the named reviewer must assess its support.

Input data can contain a subset of schema fields. Approved partial inputs deliberately preserve unknowns, allowing incomplete drafts to be inspected. Missing required document fields still block final approval. Approved organisation identity/address are derived from the verified profile and cannot be overridden as free-form input fields.

### Required document fields

Privacy policy: `privacy_contact`, `processing_overview`, `purposes`, `data_categories`, `lawful_basis`, `recipients`, `retention`, `transfers`, `rights_process`, `complaints_contact`, `security_summary`, `policy_review_date`.

Breach-response plan: `response_owner`, `response_contacts`, `detection_and_triage`, `containment`, `assessment_process`, `notification_rules`, `communications`, `recovery_steps`, `preservation_steps`, `exercise_schedule`, `plan_review_date`.

Processing register: `processing_activities`, an array of at most 100 uniquely identified records. Each contains `id`, `name`, `purposes`, `lawful_basis`, `data_categories`, `data_subjects`, `recipients`, `processors`, `transfers`, `retention_basis`, `retention_period`, `owner`, `review_due_on`. Use null for unknown cells. Unknown required cells prevent final document approval. This structured, versioned data is reusable by later C02 work; a register does not implement C02 assessment or prove disposal occurred.

Review dates use ISO dates. No lawful basis, exemption, recipient, notification deadline, retention period or operational fact is inferred. Explicit reviewed statements such as a scoped absence of transfers are different from missing values.

## Drafts and final approval

| Method | Endpoint | Purpose |
|---|---|---|
| GET / POST | `/v1/documents` | Visible documents / generate version 1 |
| GET | `/v1/documents/{id}` | Version payloads, missing fields, hashes and review history |
| POST | `/v1/documents/{id}/versions` | Generate a new version from approved inputs/template |
| POST | `.../versions/{revision}/approve` | Independent final approval |
| POST | `.../versions/{revision}/return` | Return for correction |
| POST | `.../versions/{revision}/withdraw` | Withdraw approved version |
| GET | `.../versions/{revision}/export` | Download the current approved version's final ZIP |

Generate:

```json
{"title":"Company privacy policy","template_id":"<approved template UUID>","input_version_id":"<latest approved input version UUID>","reason":"Generate from reviewed customer statements"}
```

Regenerate through `/versions` with `base_revision`, `template_id`, `input_version_id` and `reason`. Template kind and organisation must match the document. Corrections are made in reviewed inputs or a new reviewed template edition, then regenerated; there is no arbitrary draft-body update endpoint.

Drafts include `missing_fields` and visible missing markers. No export endpoint returns unapproved final bytes. Final review uses the exact-hash review body above. The final approver must be different from the document author, input author and cited evidence uploaders. One authorised independent reviewer may review inputs and the resulting document. Both reviews remain separate records.

Final ZIPs contain `document.txt`, `document.json`, `provenance.json` and `manifest.json`. Provenance records template/input versions, source references, human approval and hashes. Archive filenames are server-generated, and fixed ZIP metadata makes repeated downloads reproducible while support remains unchanged. These exports are text/JSON ZIPs, not DOCX/PDF formatting. Hashes prove byte integrity, not an external digital signature.

The final ZIP is generated on demand and is not stored as a new public or cached private file. Each download rechecks approval, latest version, source/input support, workspace/grant scope, hash integrity and recent authentication. Native views and final downloads are audited. The existing download quota applies.

## Changed inputs, isolation and limits

New input versions immediately make older draft support stale. New draft versions require fresh final approval. Changed company verification, citation transcription, original version, scan revision, quarantine/purge, template source or approval withdrawal blocks further final exports. Approval is never silently transferred to new content. Historical records remain available with their recorded decision and current stale/withdrawn state.

Delegated users need explicit `documents.read`, `evidence.read` and `assessments.read`; authoring adds `documents.create`, reviews add `documents.review`, and final exports add `documents.download`. Existing grants gain nothing automatically; support grants stay read-only. `documents.read` grants document/input values and identity metadata, not general organisation administration. Case-scoped access requires all current and historical citation dependencies. Records without any case citations require workspace-wide scope. Expiry and revocation are rechecked. Workspace closure fences mutations.

Snapshots are bounded to 4 MiB, templates to 40 sections/20 source passages, inputs to 500 citations and aggregate citation originals to 50 MiB per validation pass. Repeated citations reuse a source within that pass only; approvals and exports perform fresh validation. Originals still pass existing quarantine/storage controls.

## Retention, offboarding and recovery

Workspace exports include document input records/versions, document roots/versions, referenced templates and relevant review history. Retention previews disclose references from inputs and drafts and that customer statements, rendered copies and review records remain in the database after original-file purging. Final exports are blocked if cited originals are unavailable. This is not a complete personal-data-erasure workflow; downloaded external copies remain outside platform control.

Coordinated backups include these database records. Isolated restoration withdraws restored template, input and final-document approvals with a system record (`actor_id: null`) and advances input/document review epochs. Historical human approvals remain intact; fresh editions/versions and independent reviews are required. A restore rehearsal does not mutate live approvals.

## Backend verification

```powershell
python manage.py test tests.test_document_drafting tests.test_recovery --noinput
python manage.py test --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
```

Fictional tests cover all three kinds, template authority, independent human gates, missing fields, structured activities, safe substitutions, immutable versions, stale support, hash failures, scope/roles/CSRF/re-authentication, delegated expiry, final ZIP manifests, rollback, retention/offboarding and restore withdrawal. Manual testing and professional approval of actual release templates remain separate.
