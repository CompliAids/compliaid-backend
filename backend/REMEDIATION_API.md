# Remediation and retesting API

These JSON endpoints use the existing Django login session, verified email, active workspace membership and `X-Workspace-ID` header. Writes also require `X-CSRFToken` from `GET /v1/auth/csrf`. See [authentication](AUTH_API.md) for login and session setup. Use an existing workspace and member accounts; an API token is not required. There are no new Django pages.

With the virtual environment already active, run from `D:\cyber`:

```powershell
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

Run the feature tests or the full backend suite:

```powershell
python manage.py test tests.test_remediation
python manage.py test
```

For a complete manual PowerShell test, keep the server running and open another PowerShell terminal in `D:\cyber`:

```powershell
.\test-remediation.ps1
# For a server running on another port:
.\test-remediation.ps1 -Port 8766
```

Run the entire file; it defines its own HTTP helper and manages cookies and CSRF. It creates a fictional reviewer, a separate contributing fix owner and a new workspace. There are three prompts: the reviewer's email verification code, the fix owner's email verification code, and the workspace invitation code. With Django's default console email backend, copy each standalone code from the matching email printed in the server terminal. If a different email backend is configured, use that backend's delivery destination.

The script uploads known fictional JSON evidence, confirms its fixture facts, creates a removal-evidence task, uploads a corrected document, submits the fix, retests and closes the task. It also checks denied actions and preservation of the original finding and task history. Samples, confirmation input and reports are written to `var/manual-tests/remediation-{run}/`; the script prints the absolute directory and IDs. Fictional records remain in the selected server's database for inspection. The test uses no API tokens and does not change existing accounts or assessments.

## Workflow

1. Upload and confirm evidence, then save an assessment using the existing assessment APIs. Read its report's `missing_evidence` array. Tasks require a saved, reviewer-confirmed run, rather than an unconfirmed preview.
2. A workspace owner, admin or reviewer generates tasks for those gaps, assigning an active contributing member and an ISO deadline. Repeating generation for the same run and gap returns the existing task without overwriting its owner, deadline or progress. Each task preserves the gap wording, citations and source run.
3. The assigned owner uploads new or revised evidence using the existing evidence endpoint. They submit a fix note and the exact current evidence version IDs. An owner can mark a task `in_progress`. A reviewer can change its owner or deadline while it is open or in progress.

   Uploads may also use the [background evidence-processing endpoint](JOBS_API.md). Wait for processing to finish before submitting the fix; queued, cancelled, failed and rejected processing states cannot satisfy a fix submission.
4. A reviewer reads `POST /v1/assessments/{id}/evaluate` with `{}` to inspect extracted candidates and citations, edits the proposed facts as needed, then runs the submission's retest with the reviewed `confirmation_input`. Already-current confirmed facts can be reused by omitting `confirmation`.
5. Retesting creates a normal saved assessment run and stores whether the specific gap was resolved, plus the explanation. It does not close the task. A reviewer accepts the fix or returns it with a reason. A workspace owner may review their own submitted fix and uploaded evidence. Other reviewer roles must remain independent of the fix submitter and new evidence uploaders. The same reviewer may confirm facts, retest and approve if they did not submit the fix or upload its new evidence.
6. Acceptance closes the task only when the retest resolved its gap and the evidence versions and confirmed fact revision are still current. Returning a fix opens the task for another submission. A reviewer can reopen a closed task with a reason. All earlier submissions, retests, reviews and task events remain in history.

All mutations to an existing task require its current integer `base_revision`. Refresh with `GET /v1/tasks/{id}` after a successful write or HTTP 409. Only one immutable retest and one review belong to each submission. A repeated retest with the current task revision returns that result. To test changed facts or evidence, return the submission and submit again. A return is allowed even if its evidence became stale.

## Endpoints

| Method and path | Purpose |
|---|---|
| POST /v1/assessments/{id}/runs/{run}/tasks | Generate tasks from saved `missing_evidence`. Reviewer required. |
| GET /v1/tasks | List tasks for the selected workspace. |
| GET /v1/tasks/{task} | Read a task, submission results and complete event history. |
| PATCH /v1/tasks/{task} | Change owner, deadline or open/in_progress status. |
| POST /v1/tasks/{task}/comments | Add a progress note to the task history. |
| POST /v1/tasks/{task}/submissions | Assigned owner submits a fix and pins current evidence versions. |
| POST /v1/tasks/{task}/submissions/{submission}/retest | Reviewer confirms facts if necessary and reruns the deterministic rule. |
| POST /v1/tasks/{task}/submissions/{submission}/review | Reviewer accepts a successfully retested fix or returns it. |
| POST /v1/tasks/{task}/reopen | Reviewer reopens a closed task. |

Task listing supports `assessment_id`, `owner_user_id`, `status` and `overdue=true`. The assessment filter selects the original assessment that generated the task. `overdue` is calculated against the current Africa/Lagos date; closed tasks are not overdue. Deadlines are tracking dates, not automatic regulatory requirements, and can fall after the original assessment period. The [notification backend](NOTIFICATIONS_API.md) creates lifecycle inbox notices and provides a deadline generator plus a separate opt-in email delivery command.

## Request bodies

Generate tasks. `gap_indices` is an optional list of unique **zero-based** indices in the saved report's `missing_evidence`. Omit it to generate every missing-evidence task. One owner/deadline pair applies to the selected gaps; patch individual tasks afterward for different assignments.

```json
{"owner_user_id": 2, "due_date": "2026-12-15", "gap_indices": [0, 2]}
```

Change assignment, deadline or status; only changed fields are necessary:

```json
{"base_revision": 1, "owner_user_id": 3, "due_date": "2026-12-20", "status": "in_progress"}
```

Add a comment:

```json
{"base_revision": 2, "note": "Requested the full export from the application owner."}
```

Submit a fix. Get current evidence IDs, **in the returned order**, from `GET /v1/assessments/{id}/evidence`. All current filenames are included, even if only one document changed. At least one version must differ from the source run. Rejected uploads must be replaced first.

```json
{
  "base_revision": 3,
  "note": "Attached signed review decisions and a dated effective-access check.",
  "evidence_versions": ["REPLACE_WITH_CURRENT_EVIDENCE_VERSION_ID"]
}
```

`assessment_id` is optional on submission and defaults to the original assessment. For a fix performed after the original period, first create a separate assessment with **exactly the same entity, application, environment and control**, and an equal or later start date. Upload the actual new-period evidence there and supply its assessment ID and evidence versions on the fix submission. Dates must be truthful and within that assessment's period. Original findings and confirmed facts remain unchanged. This links later observations to the corrective action without claiming they establish historical compliance.

Retest with already-confirmed current facts:

```json
{"base_revision": 4}
```

Or include the complete reviewed `confirmation_input` returned by the selected assessment's evaluate preview:

```json
{
  "base_revision": 4,
  "confirmation": {
    "base_revision": 1,
    "versions": ["REPLACE_WITH_CURRENT_EVIDENCE_VERSION_ID"],
    "facts": [
      {
        "kind": "decision",
        "version": "REPLACE_WITH_CURRENT_EVIDENCE_VERSION_ID",
        "locator": "record:5",
        "at": "2026-12-10T12:00:00+01:00",
        "account": "U1",
        "permission": "approve",
        "action": "retain",
        "reviewer": "R1",
        "reason": "Approval is an authorised business responsibility."
      }
    ]
  }
}
```

The outer revision belongs to the **task**, and the inner revision belongs to the **facts**. The example above is illustrative; preserve all supported facts required for the actual rule and use real locators from the uploaded evidence. Unconfirmed extraction alone cannot complete a retest. Confirmation, assessment creation and retest storage are committed atomically.

Review the latest awaiting-review submission:

```json
{"base_revision": 5, "outcome": "accept", "reason": "Confirmed the target decisions against the signed review and retest."}
```

Use `outcome: "return"` to request another fix, including after an unresolved retest. No passing retest is required to return a submission. A direct PATCH to `closed` is forbidden.

Reopen:

```json
{"base_revision": 6, "reason": "Follow-up evidence calls the fix into question."}
```

## Retest meaning and limits

Retests reuse the existing `C08/1` deterministic assessment rule and pinned regulatory citations. Licence evidence can resolve a request for the record, but **applicability remains `confirm by licence` and legal review remains pending**. Closing a task is a remediation decision, not a legal compliance certificate or acceptance of the entire assessment.

- Schedule gaps require one unambiguous confirmed cadence.
- Population gaps require a nonempty roster reconciled to the account-permission rows. Baseline account-permission pairs cannot disappear to make the gap pass. Population reconciliation and generic decision tasks also require supported review decisions.
- A specific decision gap requires a supported, consistent decision for its original account-permission pair. Resolving that task does not claim that unrelated gaps have been fixed.
- Removal gaps require an effective-access observation showing absence after the original removal decision. Ticket closure alone cannot pass. Original known observations are preserved in the comparison, so an older absence cannot erase a later known presence.
- Role-change remediation can establish later effective absence, but does not establish immediate historical revocation. The original timing exceptions remain in the original assessment.
- A changed rule version blocks retesting until an explicit migration is designed; the backend never silently assesses a different rule release.

Evidence extraction retains the current document-format and parser limits. Human reviewers confirm source meaning, population completeness, document authenticity and business justification. Accounts must remain active workspace members; viewers have read-only access. Task data, evidence and linked assessments remain scoped to their workspace. HTTP 400 indicates invalid input, 403 a permission or independence failure, 404 an unavailable resource and 409 stale state or an unmet workflow prerequisite.
