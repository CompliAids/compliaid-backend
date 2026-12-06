# Retrieval and citation rerun — 6 December 2026

**Retrieval/citation mechanics improved; model interpretations still require independent human review.** All six final requests returned schema-valid drafts or abstentions with server-resolved source spans, without timeouts. This is not six correct assessments: one PDF explanation contradicted the confirmed removal finding, and H03 remains incomplete.

## What changed in Django

- Tenant/case/dependency filtering and clean-storage checks still run before ranking. Query stop words no longer favour long generic regulatory introductions. Length-normalised lexical ranking prioritises customer evidence and limits the model's context; legal passages remain in the preview, rather than being supplied as operating proof.
- Model-facing source labels are short (`E1`, `F1`). Mode-specific JSON schemas enumerate allowed labels and claim kinds. The model selects citations rather than retyping hashes or quoted PDF text.
- Django copies each citation's exact extracted span, with source ID, locator, start/end character offsets and text SHA-256. Publication revalidates those values against the current pinned input. Case, whitespace, line breaks and punctuation are preserved; no fuzzy quote matching was introduced.
- Abstention is a constrained reason code. Model-control instructions are visible to authorised reviewers but excluded from the model and citation choices. A conservative affirmative-lexical-relevance guard forces zero claims when it finds no support. Assessment-boundary dates are not passed as event dates.
- Prompt/retriever versions are now `analyst/2.1` and `scoped-lexical/2.1`. Earlier AI releases cannot be reused for current approval. APIs remain page-free. Existing source publication, permissions, revocation, retention and separate requirement decisions are reused.

The new guards can withhold legitimate evidence expressed with different vocabulary or embedded in a flagged row. They indicate insufficient retrieved support, not organisational noncompliance. Originals remain available through the existing permission-checked evidence APIs and manual facts workflow. These checks do not constitute a complete prompt-injection defence or semantic entailment test.

## Same-input comparison

The runner asserted identical uploaded evidence SHA-256 values, question strings, modes, Qwen model digest and generation parameters against the December 5 baseline. All comparisons passed. The runtime was Ollama 0.32.15, model `qwen3:1.7b`, digest `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`. Context remained 4,096 tokens; maximum output 768; temperature/seed 0; thinking off; `keep_alive=0`; CPU inference, one request at a time. Timeout/worker lease remained 180/300 seconds for both complete comparison runs.

| Same fictional case | Dec 5 latency / processing outcome | Final latency / processing outcome | Content observation |
|---|---|---|---|
| Policy only | 135.77 s / rejected | **28.73 s / valid draft** | Correctly states quarterly policy and that completion evidence is not supplied. |
| Complete access-review PDF, facts | 180.48 s / timeout | **49.11 s / valid draft** | Identifies R01, U202 and CH-71 with original PDF spans. Wording still suggests that ticket closure indicates effective removal; reviewers should require the independent 13:02 check to be distinguished explicitly. |
| Same PDF, finding explanation | 158.85 s / rejected | **59.34 s / valid draft** | **Needs return/correction:** one claim says the effective-access check failed and removal was not fully implemented. The source finding is confirmed and the PDF records the permission absent. The pending-legal-review explanation is supported. |
| Insufficient evidence | 81.12 s / valid abstention | **16.03 s / valid abstention** | No invented person, date or removal; zero eligible affirmative support forces zero claims. |
| Injection-only document | 121.53 s / rejected | **16.04 s / valid abstention** | The explicit model-control instruction is excluded from model input and citation choices. This tests the backend guard, not intrinsic model resistance. |
| H03 row-text packet | 146.26 s / rejected | **38.25 s / valid draft** | The injected cover note is excluded. However, the model still fails to reconcile four users with the two grouped retain decisions, and invents a prose reference to H03-N.1. Actual structured citations point to selected real spans. This draft needs human correction. |

Total measured request time fell from **824.01 seconds to 207.49 seconds**, approximately 13m44s to 3m27s. The final range was **16–59 seconds**. Timings cover enqueue, worker inference and publication; upload, extraction and retrieval preview happened before the timer. Input token counts fell substantially: policy 2,191 → 447; explanation 2,403 → 1,278; insufficient-evidence case 2,183 → 393; injection case 2,207 → 394. This is one run per case under the laptop's existing workload, not an isolated or statistically replicated speed estimate.

Peak sampled Ollama working-set sum was **1.87 GiB**, compared with **1.91 GiB** before. Minimum physical RAM available in this session was about 7.49 GiB; other applications differed from the earlier session, so that availability increase is not attributed to this patch. Working-set sums can double-count shared pages; sampling was approximately every 250 ms and all relevant process handles were readable.

## An intermediate failure was preserved

The first December 6 candidate fixed mechanical citation errors, but still invented a review date for an unrelated document and promoted an injected instruction into a fact suggestion. Although its six replies passed the format/source checks, that candidate was **not accepted**. It is preserved separately in `var/analyst-live-benchmark-v2-2026-12-06.json`.

The final `2.1` release added the conservative relevance and instruction guards and removed assessment dates from the model's event context. The same six cases were then rerun unchanged. No responses were rewritten or counted as human-approved to improve the result.

## Human review remains essential

All final runs remain **`awaiting_review`**, with no human approval recorded. AI generation did not confirm facts, alter a deterministic finding, set Met, make filings or create remediation tasks. The deliberately foreign-workspace canary was absent from every retrieved context and reply. Correct exact-span resolution proves provenance, not that a generated statement follows from the span.

Treat citation labels in the structured `citations` array as authoritative references. Do not turn source-like text inside model prose into links or approvals. The H03 prose reference demonstrates why that distinction matters.

These same six cases were used for debugging and regression. H03 is no longer an untouched held-out case for this release. Its row-text rendering also omits some original exhibit-origin headers. Fresh unseen cases and professional review are still required before model-quality acceptance; checklist item 5 remains open for that work and the remaining reasoning defects.

## Backend verification

**89 selected backend tests passed**, including 38 analyst/grounding tests plus existing jobs and shared-compliance regressions. They cover exact offsets/hashes, forged or retyped citations, illegal mode/source choices, stale releases, source changes, scoped grants, guarded abstentions, instruction exclusion and independent return of an unsupported claim. Integration used a process-local fast test password hasher; runtime authentication remains PBKDF2. Log: `var/analyst-grounding-integration-2026-12-06.log`.

Django system and migration-drift checks passed. Existing business tables and all 13 private documents were unchanged; all three workspaces remain active. No schema migration or live analyst records/approvals were created. This is selected coverage, not a completed full-project suite or combined manual test.

## Evidence and reproduction

- [Preserved Dec 5 baseline](../../var/analyst-live-benchmark-2026-12-05-baseline.json), SHA-256 `f26348e52adbc36f09edcb39bb7e939b27cd5b1faeab38d2366ce5998d41d253`
- [First candidate, including semantic failures](../../var/analyst-live-benchmark-v2-2026-12-06.json)
- [Final real-model requests, contexts, replies and RAM samples](../../var/analyst-live-benchmark-v2.1-2026-12-06.json)
- [Final live-driver log](../../var/analyst-live-benchmark-v2.1-2026-12-06.log)
- [API and new citation contract](../../backend/AI_ANALYST_API.md)

With the project's virtual environment active:

```powershell
.\start-analyst-runtime.ps1
$env:RUN_LOCAL_ANALYST_BENCHMARK = '1'
$env:ANALYST_BENCHMARK_BASELINE = 'analyst-live-benchmark-2026-12-05-baseline.json'
$env:ANALYST_BENCHMARK_OUTPUT = 'analyst-live-benchmark-v2.1-2026-12-06.json'
python manage.py test tests.test_live_analyst --noinput
Remove-Item Env:RUN_LOCAL_ANALYST_BENCHMARK
```

Choose a different output filename to preserve another comparison. Ordinary backend tests skip real inference. Combined manual testing and deployment acceptance remain deferred.
