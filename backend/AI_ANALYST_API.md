# Local AI analyst API — first milestone

## Connected local stack — 31 December 2026

The connected frontend now exposes **Controls → Assessments → Open assessment →
AI analyst**. It previews scoped retrieval, queues generation with the current
support hash, polls jobs, shows citations/abstentions or explicit failures, and
offers independent per-claim review with exact output/support hashes. Changing
the question or mode invalidates the generation preview. There is no automatic
fact confirmation or compliance decision.

`GET /v1/assessments/{id}/analyst/status` reports disabled, unsupported scope,
unavailable, or ready without exposing runtime credentials. Experimental LFM3
generation remains limited to C08 assessments in the `test` environment.

The pinned local LFM3 package loaded, but the real CPU inference acceptance
attempts did not complete within 120/300-second budgets. Inference is currently
off in the ignored local configuration; the authenticated bridge, retrieval,
backend/frontend connection and explicit unavailable state remain operational.
The model has not passed quality or successful-answer acceptance. Existing
Ollama support is preserved and was not substituted for LFM3.

See `D:\cyber\AI_STACK_INTEGRATION.md` for current results and relaunch details.
The older Ollama milestones below remain historical records.

This milestone adds a local Ollama adapter, bounded retrieval, queued generation and independent claim review. It reuses Django authentication, MFA, workspace permissions, source publications, evidence storage and the existing database queue. It adds no pages. Combined manual testing remains deferred.

The configured default is **`qwen3:1.7b`**, using the Ollama Q4_K_M build (listed at about 1.4 GB download). That is a model-file size, not total RAM usage. The [first real laptop benchmark](../research/evaluation/LOCAL_ANALYST_BENCHMARK_2026-12-05.md) is now complete: the existing Ollama installation was reused, the missing model was downloaded to D:, and sampled peak Ollama working set was about 1.91 GiB. The full six-case workflow produced one valid abstention, four rejected replies and one timeout; citation/retrieval work remains before quality acceptance. Ordinary provider unit tests still use controlled responses and are distinct from that real benchmark.

Official references: [model tag](https://ollama.com/library/qwen3:1.7b), [Qwen model and licence](https://huggingface.co/Qwen/Qwen3-1.7B), [structured output](https://ollama.com/blog/structured-outputs).

## Boundaries

**Retrieval/citation release, 6 December 2026:** prompt `analyst/2.1`, retriever `scoped-lexical/2.1`. Model-facing output now uses short citation selections; Django attaches the original source spans. Earlier analyst releases are stale for new approval and must be regenerated. Existing API URLs, role checks, private storage, independent human review and separate deterministic decisions remain in force.

[Same-input live rerun](../research/evaluation/LOCAL_ANALYST_RETRIEVAL_CITATIONS_2026-12-06.md): all six requests completed with valid citation spans and no timeouts, taking 16–59 seconds and about 1.87 GiB peak Ollama working set. Both negative-only inputs abstained. This is not a factual-accuracy pass: one generated explanation contradicted a confirmed removal finding, and H03 still needs correction. All outputs remain awaiting independent human review. **89 selected backend tests passed**, covering analyst, jobs and shared-compliance integration, including 38 analyst/grounding tests. The integration run used process-local test-only fast password hashing; runtime authentication was not changed. Logs: `var/analyst-grounding-integration-2026-12-06.log`.


- The model suggests documentary facts and explains deterministic findings or gaps. It cannot confirm facts, alter a finding, approve Met, create tasks, change customer systems or make filings. Claim kinds are selected by mode; general free-form recommendations are deferred from this constrained release.
- Fact suggestions in this milestone are **cited prose**, not automatically validated native fact records. Review and enter confirmed structured facts through the existing facts API, then run the existing assessment API.
- Facts mode uses current extracted evidence. Explain/gaps modes require a current deterministic assessment run. Separate requirement cases and decisions stay separate.
- NDPA/GAID retrieval inherits the selected reviewed publication and approved input-version checks. CBN retrieval inherits the existing dated source mapping; licence applicability remains pending human legal review.
- Evidence is filtered by exact workspace, assessment and shared-evidence dependencies **before ranking**. There is no global customer vector index, cross-workspace chat history, embedding service or cloud fallback. The retriever removes query stop words and uses length-normalised lexical scoring, with customer evidence prioritised over general regulatory text. Regulatory context remains visible in the preview; it is not supplied to the model as proof of customer operations.
- Input question, retrieved text and generated output live in private, hashed JSON artifacts. Job payloads contain IDs and hashes, not prompts or answers. Model tag/digest, parameters, prompt/schema hashes, retriever version, source locators, offsets, text hashes and support revisions are recorded.
- Only literal loopback HTTP runtime URLs are allowed; redirects and environment proxies are disabled. Ollama must remain bound to localhost. External network serving and provider configuration are outside this milestone.

## Local runtime configuration

Generation is disabled by default. Retrieval preview remains available without Ollama. A generation request returns **503** with no fabricated output if the runtime/model is unavailable.

On this laptop, Ollama **0.32.15 was already installed**. Qwen3-1.7B was missing and has now been downloaded and SHA-256 verified in `D:\cyber\var\ollama-models`. Existing models in the original C-drive cache were preserved. C: had only about 2.2 GiB free, so no duplicate Ollama installation was made.

For this checkout, run the helper in each API/worker PowerShell terminal (with the existing virtual environment active):

```powershell
.\start-analyst-runtime.ps1
```

It starts Ollama only if necessary, checks the model, and configures a process-local CPU profile with a 180-second model timeout. Start the API with `python manage.py runserver 127.0.0.1:8765`. Start its worker in another configured terminal with `python manage.py process_jobs --watch --lease-seconds 300`. It does not change permanent user environment variables or move the original model cache. A running Ollama instance that lacks this model is reported explicitly instead of being stopped.

For a fresh machine, after installing [Ollama for Windows](https://ollama.com/download/windows), choose the intended cache before starting its service, then download the model:

```powershell
ollama pull qwen3:1.7b
```

For a dedicated local model service, quit any existing Ollama tray/service instance before starting another one on the same port. In its PowerShell terminal:

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
ollama serve
```

In both Django server and worker terminals, with the existing virtual environment active:

```powershell
$env:ANALYST_ENABLED = '1'
$env:ANALYST_MODEL = 'qwen3:1.7b'
$env:ANALYST_OLLAMA_URL = 'http://127.0.0.1:11434'
```

Then start the API in one terminal and the worker in the other:

```powershell
python manage.py runserver 127.0.0.1:8765
```

```powershell
python manage.py process_jobs --watch --lease-seconds 300
```

The adapter sends structured JSON output requests with thinking disabled, temperature 0, seed 0, a 4,096-token context, a 768-token output limit and `keep_alive=0`. One application generation lease is allowed at a time; its duration follows the configured request timeout plus 30 seconds. The dedicated Ollama service must also use one parallel request: a timed-out HTTP request may still be finishing inside the runtime. Defaults are configurable through `ANALYST_CONTEXT_TOKENS` (2,048–8,192), `ANALYST_OUTPUT_TOKENS` (256–1,200) and `ANALYST_TIMEOUT_SECONDS` (5–300, default 60). This PC's initial 60-second live requests timed out, so its launch helper selects 180 seconds and instructs a 300-second worker lease. CPU-only requests can time out; that is reported as retryable model unavailability, not a successful answer.

## API flow

Use the existing authenticated session, CSRF header for writes and `X-Workspace-ID`. Named owner/admin/reviewer membership is required. Delegated access additionally needs the exact assessment dependency scope and permissions below.

1. `POST /v1/assessments/{case_id}/analyst/retrieval`

   ```json
   {"mode":"facts","question":"What access-review schedule does this document state?"}
   ```

   For `explain` or `gaps`, also provide `source_run_id` for the current deterministic run in that same case. Response includes `sources`, `manifest`, `support_sha256` and the normalised request. Each source has an opaque `source_id`, type, exact text, locator/version or finding reference, offset and text hash.

   Retrieval is explicitly partial: up to 500 extracted rows, the first 2,400 characters of each row/passage/finding, overlapping exact spans up to 420 characters and at most 11 preview sources. Fact mode gives the model up to 2,000 evidence characters; explanation/gap modes use up to 2,400 characters of findings and supplementary evidence. Preview sources have short `citation_id` labels such as `E1` or `F1` alongside their full `source_id` hashes and references. `coverage` discloses limits; it does not certify that the full upload was read.

   Each source also has `eligible_for_citation` and `exclusion_reason`. Explicit model-control instructions are retained for authorised preview but omitted from model input and citation choices. A conservative lexical gate discounts absence declarations as positive evidence; if there is no affirmative relevance match, the model is restricted to abstention. This is a retrieval limitation, not a finding that an organisation failed. It can withhold legitimate information phrased differently or embedded in a flagged row; reviewers can inspect the original and use the existing facts workflow. The instruction detector is not a complete prompt-injection defence. Assessment-boundary dates are not sent as event evidence.

2. `POST /v1/assessments/{case_id}/analyst/runs/jobs`

   Send the same `mode`, `question`, optional `source_run_id` and the preview's `support_sha256`. The server rechecks support and pins the installed model digest and parameters. The response is the existing job-status representation (202 while active). Duplicate requester/authority/support/question/model requests reuse the existing run/job. Existing `Idempotency-Key`, job retry and cancellation contracts apply.

   Job kind is `ai_analyst`. Existing assessment/job incident pauses, current membership/MFA, grant expiry/revocation and workspace shutdown apply. Inputs are checked again before generation and publication. Changed support, lost authority or an expired job lease prevents publication. Lists accept `limit` (1–100, default 50) and `offset` (0–1,000,000); a recorded approval in metadata is labelled `support_not_checked` until the detail endpoint revalidates support.

3. Poll `GET /v1/jobs/{job_id}`. On success, `result.status_url` points to `GET /v1/assessments/{case_id}/analyst/runs/{analyst_id}`. This returns the private retrieval and output for authorised reviewers; `GET .../analyst/runs` lists metadata/history. A stale/purged input leaves metadata/history readable, with `support_current:false` and the payload hidden. An earlier approval is displayed as stale when its support no longer matches.

   Published output has `claims` (at most two) and an `abstention` string. Each claim contains `kind`, `text`, `uncertainty` and server-resolved citations shaped as `{"citation_id":"E1","source_id":"...","quote":"original extracted span","reference":{"version":"...","locator":"page:2","offset":958,"end_offset":1339,"text_sha256":"..."}}`. These offsets are Unicode character positions within the extracted locator, not PDF byte positions. Finding citations instead reference the frozen run and finding index. Case-specific source hashes and original text never need to be retyped by the model.

   The local model's wire format uses `citation_ids:["E1"]`, with mode-specific kind and citation enums. `facts` allows only `fact_suggestion`/evidence; `explain` allows `explanation`/findings; `gaps` allows `gap_summary`/findings. Free-typed quotes, IDs outside the selected list, duplicate citations, altered references, malformed output and action/tool fields are rejected. Django rechecks each resolved citation against the pinned source again before publication.

   Wire abstention is `none`, `insufficient_evidence` or `no_relevant_evidence`; the API publishes an empty string for a non-abstaining draft, otherwise the reason code. It accepts no uncited narrative in that field. With no eligible support, the generated schema requires zero claims. Valid source references establish provenance, not that the claim logically follows: the independent reviewer must still judge semantic support.

4. `POST /v1/assessments/{case_id}/analyst/runs/{analyst_id}/review`

   ```json
   {
     "outcome":"approved",
     "output_sha256":"<detail response output hash>",
     "support_sha256":"<support hash>",
     "reason":"Reviewed the limited documentary statement against the source",
     "acknowledge_citation_support":true,
     "acknowledge_suggestion_only":true,
     "claim_decisions":[
       {"claim_index":0,"supported":true,"reason":"Exact quote supports this limited claim"}
     ]
   }
   ```

   A different named reviewer must decide every claim, in order. `approved` requires all support decisions true; `returned` records corrections/reasons. Approval applies only to the exact output and current support. `withdrawn` revokes an approved suggestion, including after support changes; use the pinned hashes, reason, acknowledgements and an empty `claim_decisions` list for withdrawal. Review history is append-only. Approval never changes confirmed facts, assessment decisions, compliance status or remediation tasks.

Delegated permissions are `analyst.read`, `analyst.generate`, `analyst.review`, plus `assessments.read` and `evidence.read`. Generation additionally requires `analyst.read` because the caller is reviewing retrieved evidence. Revocation/expiry is checked again in the worker. These new permissions must be explicitly included in a customer-approved grant; existing grants gain nothing automatically.

## Retention, closure and recovery

Private input/output artifacts appear as `analyst_artifact` generated-content targets in the existing deletion preview. Source-evidence purge includes both copies; explicit artifact purge is also supported through `export_ids`. Workspace/assessment/evidence/report holds propagate through their source dependencies. Policy age and owner/admin approval still apply. In-flight related jobs are cancelled and publication rechecks support.

Workspace exports include scoped analyst metadata/review history and available private artifacts; omissions require the existing acknowledgement. Cached workspace ZIPs become purge dependencies of included AI artifacts. Downloads recheck artifact availability. Coordinated backups include private objects. Prepared restores apply artifact/source tombstones, preserve workspace closure and invalidate restored AI review authority through a review epoch. No live database is replaced by these checks.

Metadata, IDs, hashes and human review history are retained under the existing audit-history policy. They are not erased by artifact purge. Audit packs and deterministic reports are not automatically rewritten to include AI prose; reviewed analyst records remain separately accessible and included in workspace exports.

## Verification and remaining acceptance

Run `python manage.py test tests.test_analyst --noinput` for fictional backend and controlled provider-protocol tests. Run the full backend suite with `python manage.py test tests --noinput`.

Milestone verification, 5 December 2026: **181 selected backend tests passed**, including **27 analyst tests** and existing job, retention, offboarding, recovery, monitoring and delegated-access regressions. The final integration run used a process-local test-only fast password hasher, following existing test-module practice; runtime authentication configuration was not edited. Results: `var/analyst-integration-tests.log`. Django system checks and migration-drift checks passed. Migration 0024 preserved existing business rows, all 13 private files and three active workspaces; no real analyst runs or human approvals were seeded. This is selected regression coverage, not a completed full-project suite, combined manual test or live-model quality evaluation.

Exact quote validation establishes provenance, **not semantic entailment or legal correctness**. An invented interpretation can still quote a real passage. Human support decisions remain mandatory. Prompt isolation and output validation tests do not establish that a real model resists prompt injection.

Before marking remaining-work checklist item 5 fully accepted, improve retrieval and citation/schema handling indicated by the first real benchmark, then repeat development and held-out evaluation. Include latency, peak memory, timeouts, citation validity, unsupported claims, false findings, abstentions, prompt injection and tenant isolation. Record actual outputs and reviewer judgments; do not report stub tests as model-quality evidence. The six-case run and separate compact diagnostic are exploratory, not acceptance. Combined manual testing, professional legal review and production acceptance remain open.

The opt-in live benchmark uses the real HTTP adapter, real extraction/retrieval, queued jobs and output validation in an isolated fictional test database. It records raw replies (including rejected ones), timings and sampled Windows memory. The original timeout run remains in `var/analyst-live-baseline-60s.json`; the completed December 5 comparison baseline is preserved as `var/analyst-live-benchmark-2026-12-05-baseline.json`. The runner can assert identical original evidence bytes, questions, model digest and generation parameters while recording a separate result filename.

```powershell
.\start-analyst-runtime.ps1
$env:RUN_LOCAL_ANALYST_BENCHMARK = '1'
$env:ANALYST_BENCHMARK_BASELINE = 'analyst-live-benchmark-2026-12-05-baseline.json'
$env:ANALYST_BENCHMARK_OUTPUT = 'analyst-live-benchmark-v2.1-2026-12-06.json'
python manage.py test tests.test_live_analyst --noinput
Remove-Item Env:RUN_LOCAL_ANALYST_BENCHMARK
```

The ordinary test suite skips that benchmark. Its driver completing does not establish answer quality or human approval. Working-set sums can double-count shared pages; private commit includes pageable memory; system available RAM also changes with other applications.

## Experimental LFM3 CPU provider

Select `ANALYST_PROVIDER=ollama|lfm3|disabled`. The default remains Ollama with the existing enable switch. LFM3 accepts only C08 test-environment analyst bundles. Django builds the evidence bundle, resolves source references, fences changes to permissions and support, and publishes a draft for independent review. No retrieval corpus is mounted. The bridge holds one CPU model, verifies the pinned profile and source before import and uses the native artifact verification at load. Start it with Ctrl+C available for shutdown.

### Windows preparation and model-free startup

Run in one PowerShell window so the child processes inherit the same random credential. Health-only mode requires just Python. These commands create a separate environment and launch the bridge, API and queue worker for local testing.

```powershell
Set-Location D:\cyber
.\.venv\Scripts\python.exe -m venv .venv-lfm3
$env:LFM3_RUNTIME = 'D:\CompliAid_AI_Runtime'
$env:LFM3_SECRET = & .\.venv-lfm3\Scripts\python.exe -c 'import secrets; print(secrets.token_urlsafe(48))'
$env:ANALYST_PROVIDER = 'lfm3'
$env:ANALYST_ENABLED = '1'
$env:ANALYST_TIMEOUT_SECONDS = '150'
$env:LFM3_ENABLE_INFERENCE = '0'
$bridge = Start-Process .\.venv-lfm3\Scripts\python.exe -ArgumentList '-B','-I','scripts/lfm3_service.py' -PassThru -WindowStyle Hidden
Invoke-RestMethod http://127.0.0.1:18765/health -Headers @{Authorization="Bearer $env:LFM3_SECRET"}
$api = Start-Process .\.venv\Scripts\python.exe -ArgumentList 'manage.py','runserver','127.0.0.1:8765','--noreload' -PassThru -WindowStyle Hidden
.\.venv\Scripts\python.exe manage.py process_jobs --watch --lease-seconds 300
```

For foreground bridge operation use `.\start-lfm3-runtime.ps1`. Health returns 200 with a valid credential. Readiness returns 503 until a model is loaded. Only during subsequent Windows model validation, after installing verified CPU wheels into the isolated environment, set `LFM3_ENABLE_INFERENCE=1` and restart the bridge. Optional settings are `LFM3_MODEL`, `LFM3_ADAPTER`, `LFM3_PORT`, `LFM3_THREADS` (1–4), `LFM3_DEADLINE` (1–300 seconds), `LFM3_CONTEXT` (up to 1024) and `LFM3_OUTPUT` (up to 320). Lower token budgets reject requests whose native maximum exceeds the configured budget. Native memory guards require 6 GiB available at load and 1.25 GiB during generation. The deadline is checked between tokens.

The export's windows_requirements_candidate.txt lists torch 2.14.1, transformers 5.24.1, peft 0.22.0, accelerate 1.16.0, safetensors 0.8.0 and psutil 5.9.5. This is a candidate list. To check resolution without installing packages or using a network package index, place trusted Windows CPython 3.12 CPU wheels and all transitive wheels in a local wheelhouse and run:

```powershell
.\.venv-lfm3\Scripts\python.exe -m pip install --dry-run --no-index --only-binary=:all: --find-links D:\CompliAid_CPU_Wheels -r "$env:LFM3_RUNTIME\compliaid_ai\windows_requirements_candidate.txt"
```

For future Linux development, compose.lfm3.yaml is an optional overlay. Supply a local validated CPU image and a base Compose service named backend. The worker must share that service's network namespace to use the same loopback socket. Pass the credential and provider settings to the backend and worker. The overlay mounts the external package read-only, publishes no ports, and disables image pulls. Container execution and model quality are unverified.
