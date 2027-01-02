> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# Manual local workflow test

Prepared 16 December 2026. This is an interactive UI walkthrough using fictional data. The C08 evidence/remediation path has passed real local API/worker checks. The full report/DPCO chain below remains manual acceptance work: record failures rather than bypassing a gate.

## Updated workflow controls

The interface now uses named assessment/result/member selections for task creation and named saved results/plans for report creation. Do not copy backend IDs into these forms. Fix submission attaches the current assessment evidence after your review acknowledgement. Results show findings, missing evidence and review scope instead of API records.

A workspace owner may upload, submit, retest and review their own remediation fix. Assign the task to your own account to use this flow. Successful retest, current evidence, current confirmed facts and a recorded rationale remain mandatory. Other reviewer roles retain the independent-fix-review checks. Independent report release and standalone DPCO requirements remain separate.

## 1. Start the local services

Open PowerShell terminal A:

```powershell
cd D:\cyber
.venv/Scripts/python.exe scripts/run_live_backend.py --directory var/platform-live-20261215-final --port 8766 --resume
```

If Status fails immediately after Start, allow signature loading and retry Status. Leave terminal A running. The harness starts both API and worker, resumes the isolated database, and captures email locally. It does not send real emails or change the default development database.

Open PowerShell terminal B:

```powershell
cd D:\cyber\frontend
$env:COMPLIANCE_API_ORIGIN='http://127.0.0.1:8766'
npm.cmd run dev -- --hostname 127.0.0.1 --port 3100
```

Use http://127.0.0.1:3100 consistently, including invitation links. Do not mix localhost and 127.0.0.1. Use only one Next.js server from this checkout at a time. This dev command is for manual editing/testing; it may replace the previous build output.

Check http://127.0.0.1:8766/health/ready — expect `{"status":"ready"}`. For a wrong API target, inspect http://127.0.0.1:3100/v1/auth/csrf and confirm its `X-CompliAid-Acceptance-Run` response header matches `var/platform-live-20261215-final/run.json`.

## 2. Accounts and captured email

Use four separate browser profiles (or separate browser applications), each signed into one account. Incognito tabs within one incognito session share cookies; they do not separate accounts.

| Profile | Example email | Account / workspace role | Responsibility |
| --- | --- | --- | --- |
| A | manual-owner-01@example.test | Company / owner | Creates workspace, confirms facts, creates runs/tasks/report, reviews fix |
| B | manual-contributor-01@example.test | Company / contributor | Uploads initial and corrected evidence; submits fix |
| C | manual-approver-01@example.test | Company / reviewer | Independent report release approval and internal signature; do not author evidence, facts, runs or fixes |
| D | manual-dpco-01@example.test | Standalone external DPCO | Accepts report-only engagement, inspects artifacts, countersigns, returns documents |

Choose your own passwords and retain them privately. If these emails already exist, use a fresh suffix. Register A/B/C through the company interface; register D through `/dpco`. Do not add D as a company member.

Verification/invitation messages are files in `D:\cyber\var\platform-live-20261215-final\mail`. To read the latest captured message in terminal C:

```powershell
cd D:\cyber
Get-ChildItem var/platform-live-20261215-final/mail -File |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1 |
  Get-Content
```

Check recipient and subject before copying a code/link. If several accounts are registering, inspect the matching message rather than assuming the newest is yours. Verification uses the standalone code; invitations use the matching invitation code/link. Use **Have an email verification code?** when needed.

A creates a workspace named `Manual C08 test`. In Settings invite B as contributor and C as reviewer. B/C accept their invitations, then choose that workspace. Record their numeric user IDs from member details for task assignment. A remains independent of B's uploads/fix submission.

## 3. Documents and assessment scope

Files are already prepared in `D:\cyber\manual-test-pack`:

| File | Use |
| --- | --- |
| `source/access-review.json` | Initial evidence: six facts, including removal decision and closed ticket, without proof of effective removal |
| `fix/access-review.json` | Corrected evidence: the same six facts plus a dated effective-access check showing permission absent |
| `dpco/final-audit-report.txt` | Fictional returned final audit report for the document-return test |
| `dpco/remediation-plan.txt` | Fictional returned remediation plan |

The two JSON files deliberately have the SAME basename. Select them from their different folders so the correction becomes a new version of the same logical document. Do not upload the correction until the source run and task exist.

Create an assessment under **Controls → C08 (access review)** with EXACTLY:

| Field | Value |
| --- | --- |
| Entity | Fictional Remediation Bank e7caca031373 Ltd |
| Application | Settlement Desk |
| Environment | production |
| Period start | 2026-04-01 |
| Period end | 2026-06-30 |

The environment value is a fictional evidence scope label; all services remain local. Matching these fields matters because facts are scoped to them. C04 is a different control.

## 4. Initial evidence and finding

1. B creates the scoped C08 assessment and uploads `source/access-review.json` through **Upload and process evidence**. Select the correct assessment.
2. Wait for processing to succeed; refresh if necessary. Record the assessment ID and evidence version ID. If it fails, inspect `var/platform-live-20261215-final/worker.log`; do not confirm quarantined evidence.
3. A opens the assessment's **Facts** tab and selects **Extract facts and citations**. Inspect all six facts and their cited records, then confirm them. These are known fictional test records, not automatically approved facts.
4. In **Results**, select **Run assessment from confirmed facts**. Record the saved run ID.
5. Expect a missing-evidence request for effective removal of `U1 / approve`. A closed ticket alone must not establish effective revocation.

## 5. Remediation, retest and independent closure

1. A opens **Remediation → Create tasks from findings**, enters the assessment ID, initial saved run ID, B's numeric user ID and a future deadline. Expect one missing-removal task.
2. B opens the task, sets work status to **In progress**, then uploads `fix/access-review.json` to the SAME assessment. Expect a second immutable version with the same filename.
3. Record the current evidence version ID(s) from assessment evidence details. In the task's **Submit fix** tab, B enters the current IDs and explains the added effective-access check. Select **Submit fix for independent review**. Expect **Awaiting review**.
4. A opens the assessment's **Facts** tab, extracts again, inspects seven facts including `effective_state: absent`, and confirms the CURRENT evidence facts. Do this before the UI retest, which uses confirmed facts.
5. A opens the task's **Retest & review** tab and selects **Retest using confirmed facts**. Expect a successful linked retest; the task should still await review.
6. A selects **Accept successfully retested fix**, enters a rationale, and records the fix review. Expect **Closed**.
7. Inspect task history and both saved reports. The source report must retain its original gap; the retest should confirm effective removal. Closure must not silently change legal applicability into approved compliance.

Negative checks: B must not independently accept their own fix; acceptance before successful retest should be refused. If a revision is stale, refresh and inspect the latest record before resubmitting.

## 6. Report approval and signing

1. A opens **Audit pack & DPCO → Create audit snapshot**. Give it a fictional title and select the corrected saved run ID. Include the source run too if you want the historical gap disclosed. Record the report ID.
2. C opens the report's **Release approval** tab, inspects its scope/limitations and records an independent release approval. C must not have authored its source facts/runs/evidence/fixes.
3. Generate the approved audit ZIP from **Dossier**. Download and inspect it.
4. In Settings, C and D each enrol authenticator MFA and retain their recovery codes privately. Sensitive actions may require **Confirm recent authentication** with password and authenticator code.
5. Each signer generates their OWN encrypted test key locally. In a separate terminal, from D:\cyber:

```powershell
New-Item -ItemType Directory -Force var/manual-signing | Out-Null
.venv/Scripts/python.exe scripts/audit_signing_client.py generate-key --key var/manual-signing/approver.pem
# Repeat separately for D, using a different key and passphrase:
.venv/Scripts/python.exe scripts/audit_signing_client.py generate-key --key var/manual-signing/dpco.pem
```

The utility prompts for a passphrase of at least 12 characters and prints a public key/fingerprint. Do not rerun onto an existing key path. Never upload the PEM or share private keys/passphrases. These are fictional test identities only.

6. For each signer, paste only their printed `public_key` into Settings → signing keys, give it a label, prepare the proof-of-possession challenge and download it. Sign the downloaded challenge using that signer's key:

```powershell
# Replace the challenge path with the actual downloaded file.
.venv/Scripts/python.exe scripts/audit_signing_client.py sign --key var/manual-signing/approver.pem --challenge C:/Users/tbigk/Downloads/key-challenge.json --output var/manual-signing/approver-enrolment-response.json
```

Read the displayed statement, type SIGN when appropriate, and enter the key passphrase. Upload only the response JSON to **Enrol verified public key**. For D use dpco.pem and distinct response filenames. Challenges expire after five minutes; prepare a fresh one if expired. Output files cannot be overwritten: use a new filename on each attempt.

7. C opens report → **Signatures**, chooses their enrolled key, provides a rationale/acknowledgement and selects **Prepare signing challenge**. Download it, run the same `sign` command with that file and a NEW output filename, then upload the signed response to **Submit archive signature**. This is a separate challenge from key enrolment.

## 7. External DPCO review and return

1. A opens **DPCO handoff** and invites D's verified external email. Enter fictional identity references such as `LOCAL-TEST-UNVERIFIED`, explicitly for this local test, with a future expiry. Enable artifact review and returned deliverables. No real accreditation is asserted.
2. D reads the captured invitation, opens it in profile D, reviews scope and accepts with MFA. The engagement should appear in **Client Portfolio**. D must not gain company workspace administration.
3. D opens the report and downloads/inspects the exact original ZIP. Open **Auditor review**; download and inspect each required artifact, record a reasoned decision and acknowledge inspection of the exact current artifact. Do not mark unseen artifacts verified.
4. Once every required review is satisfied, select **Complete all artifact reviews** and record the engagement review. Unresolved flags/clarifications may require customer correction before completion.
5. D uses **Signatures** to prepare, locally sign and submit a countersignature challenge using dpco.pem, as in section 6. Download-before-sign and completed-review gates must remain enforced.
6. In the returned-documents area, upload `dpco/final-audit-report.txt` as **Final audit report**, then `dpco/remediation-plan.txt` as **Remediation plan**. Use period 2026-04-01 through 2026-06-30 and clearly fictional issuer references. Wait for real scanning before download/review.
7. For registration certificate or filing receipt, if required by the selected workflow, explicitly declare **not applicable / unavailable** with a truthful local-test explanation. Do not invent certificates, submit a fake regulator receipt, or claim a real filing. If the gate requires an actual qualifying document, record that limitation.
8. A reviews the returned originals and any content-risk acknowledgements required by the UI, accepts appropriate versions, and seals the reviewed return manifest. Verify the returned-document register and history.
9. Test revocation last: revoke the external grant, then confirm D can no longer open/download that report. Optionally create a second workspace to verify D cannot see unrelated client objects.

## 8. Record results and stop

Record: test date, four account emails (no passwords/codes), workspace/assessment/source-run/retest-run/task/report/handoff IDs, final statuses, and any failing action with its error text. For failures, keep API/worker logs and a screenshot with secrets hidden. Full-chain success requires every applicable step above, not just a clean scan or approved snapshot.

Stop frontend terminal B and API/worker terminal A with Ctrl+C. Stop the scanner only when finished with uploads:

```powershell
cd D:\cyber
```

Preserve the isolated database and originals so results remain inspectable. Do not run the automated walkthrough during this manual session: it creates additional fictional records and mail that can confuse the test.
