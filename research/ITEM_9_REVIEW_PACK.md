# Item 9: source and control review handoff

Prepared 7 December 2026. **The handoff is prepared; legal/professional approval remains pending.** This is a read-only export of existing catalogue contracts, source/provenance records, held transcription candidates and blank professional review forms. It creates no customer workspace, saved assessment, publication, applicability approval, task closure, Met decision or release approval.

## Deliverables

The dated pack is generated under `var/review-packs/` and is intentionally excluded from Git because returned review files may later contain professional or customer information. Both issued versions contain no customer records. The original overview pack is preserved; the substantive v2 pack is `var/review-packs/CompliAid-Lawyer-Review-2026-12-07-v2.zip`.

- `LAWYER_REVIEW.pdf`: the actual 34-page review document, with one page for every control C01-C29, exact archived clause excerpts and locators, proposed applicability/reading, what the backend checks, specific legal questions, a professional response form and three original-page annexes. Every page was visually inspected. Editable Markdown and structured JSON are included. The earlier seven-page overview remains in the preserved first issue.
- All 29 controls and their 55 current requirement records. The first issue incorrectly counted 53 because C02 was flattened into a whole-control row; v2 preserves its processing_records, retention_schedule and retention_disposal decisions separately. Legacy whole-control cases retain a null requirement key; the worksheet does not invent new API keys.
- Editable `source-review.csv`, `control-review.csv`, `requirement-review.csv` and `review-decisions.json`. Reviewer identities, customer scope, legal decisions, effective dates, deadlines, conditions and independent checks are blank/pending.
- Source inventory with original filenames, SHA-256, retrieval dates/URLs, edition quality, inclusion status and authority/currentness questions. Original verified PDF bytes and indexed passage text retain their own distinct hashes.
- Actual B06/S02/L02 held transcription candidates, including unreviewed OCR and page-number-only text, clearly distinguished from active-source candidates. Raw HTML/scripts and the unverified localisation FAQ body are excluded.
- Ten grouped source, applicability, deadline and professional-acceptance issues. The source sheet records amending edition, affected clauses, operative period and supersession rather than assuming that an update replaces an entire instrument.
- A fictional C05 deterministic diagnostic and audit-format feedback checklist. The diagnostic uses the existing extractor, validator and evaluator; it is not a human-confirmed saved run or an approved audit pack.
- Existing API contracts and dated historical research notes. Historical research statements are not a fresh currentness search or actual professional opinion.
- A manifest hashing every payload file except itself, plus a separately recorded ZIP digest. Hashes verify byte integrity, not signatures or legal validity.

## Rebuild the handoff

From the project root in the existing activated Python environment:

```powershell
python manage.py prepare_source_review --as-of 2026-12-07 --output var/review-packs/item9-new-version
python manage.py test tests.test_review_pack --noinput
```

Use a new empty output directory and ZIP name for each issue. Existing review directories or ZIPs are never overwritten. Import the regulatory library first on a fresh database; missing/unreviewed passages are exported as issues, never silently approved. A corrupted available source edition stops generation.

The server command has no new production dependencies. To include an optional rendered PDF, first write an intermediate snapshot with `--snapshot-only`, use `scripts/render_source_review.py` with the document-tooling runtime and ReportLab, render/inspect its pages, then pass that PDF via `--brief`. The matching `.binding.json` must contain the exact current snapshot and PDF hashes; stale/different briefs are rejected. Keep the database/library state fixed between those steps or render a new version.

```powershell
python manage.py prepare_source_review --as-of 2026-12-07 --snapshot-only var/review-work/new-snapshot.json
# Run the optional document renderer with a Python runtime that provides ReportLab:
python scripts/render_source_review.py var/review-work/new-snapshot.json --output var/review-work/new-brief.pdf
python manage.py prepare_source_review --as-of 2026-12-07 --output var/review-packs/item9-with-brief --brief var/review-work/new-brief.pdf
```

## Reproduce the substantive document

Use `--lawyer-content` when creating the snapshot. Render it with `scripts/render_lawyer_review.py` using a runtime with ReportLab, the archived PDF source directory and Poppler. Render and inspect every output page. Then use a new output directory with `--lawyer-content --lawyer-document <PDF path>`; the command checks the exact snapshot, PDF and original-page exhibit hashes before packaging. No renderer dependency is added to the Django server.

```powershell
python manage.py prepare_source_review --as-of 2026-12-07 --lawyer-content --snapshot-only var/review-work/new-lawyer-snapshot.json
# Render and visually inspect with the optional document-tooling runtime:
python scripts/render_lawyer_review.py var/review-work/new-lawyer-snapshot.json --output var/review-work/new-lawyer/LAWYER_REVIEW.pdf --source-root var/review-packs/CompliAid-source-control-review-2026-12-07/sources --poppler <path-to-pdftoppm.exe>
python manage.py prepare_source_review --as-of 2026-12-07 --lawyer-content --output var/review-packs/new-lawyer-issue --lawyer-document var/review-work/new-lawyer/LAWYER_REVIEW.pdf
python manage.py test tests.test_review_pack tests.test_lawyer_review --noinput
```

## Actual review and adoption

1. Identify the qualified reviewer/engagement and actual entity, licence/processing role, activity, territory and period. No actual client scope is inferred by the exporter.
2. Verify operative primary sources, amendments, full clauses, commencement/transition, supersession, source authority and held text against originals. Record any authorised licensed criteria needed for standards or professional assurance.
3. Complete each source and requirement decision separately with rationale, exceptions, triggers/clocks, conditions and attribution. Record professional feedback on audit-pack wording, sufficiency, redaction and working papers.
4. Return separately versioned review files and adopted advice through an agreed secure channel. Preserve the original issued pack and manifest; hash the returned artifacts separately.
5. The project owner verifies actual reviewer authority, scope and advice, then uses existing editorial publication, plan applicability, assessment/review and reporting workflows as supported. No new professional-approval model or review-file import endpoint is introduced. Existing API outcome restrictions remain in force.

Item 9 remains open until actual source review, applicability/interpretation, deadlines, professional format feedback and release approval are recorded. Preparation alone is not acceptance. Provider selection/actual collectors, AI analyst work, combined manual testing and deployed acceptance remain deferred.

## Initial overview validation on 7 December 2026

The review-pack/catalogue regression passed **24 tests**, including read-only global queries, all 29 control IDs, separate requirement records, pending/blank professional decisions, source-byte corruption rejection, manifest verification, formula-safe CSV, overwrite/path protection, stale brief rejection and the explicitly unapproved fictional diagnostic. Django checks passed with no model/migration changes. The issued seven-page brief was rendered and every page inspected. ZIP hashes and file membership were checked separately; these checks do not constitute professional approval or combined manual testing.

## Substantive v2 validation on 7 December 2026

The document/review-pack regression passed **48 tests**, including inherited catalogue API regressions, exact normalized source-span checks, pending decisions, all 29 controls/55 requirements, held transcriptions without source-index promotion, bad-anchor rejection and stale document rejection. All 34 PDF pages were rendered and visually inspected. All 63 payload hashes, all 64 ZIP members, extracted/ZIP byte equality, 31 original PDFs, worksheet counts and PDF headings were independently verified. The ZIP SHA-256 is `7c0b4718ff990bab46390a5177bed9ef3730a9649c7bcfc77e649f0287810156`; the sibling `.zip.sha256` records it. Validation receipt: `var/review-work/lawyer-v2/issued-pack-validation.json`.

The original-page transcriptions remain unreviewed candidates; source currentness and all professional decisions remain pending. No legal/source publication was activated. This was archival analysis, not a fresh regulator-currentness search. Private-storage preservation was not reverified because the current Windows user cannot enumerate that directory; the export does not query customer evidence or read private documents. Combined manual testing remains deferred.
