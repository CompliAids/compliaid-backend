param([ValidateRange(1,65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$base = "http://127.0.0.1:$Port/v1"
$reviewerSession = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$fixSession = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$workspaceId = ''

function Invoke-RemediationApi {
    param($Session, [string]$Path, [string]$Method = 'GET', $Body,
          [byte[]]$RawBody, [int]$ExpectedStatus = 200)
    $headers = @{}
    if ($workspaceId) { $headers['X-Workspace-ID'] = $workspaceId }
    if ($Method -ne 'GET') {
        $csrf = Invoke-RestMethod "$base/auth/csrf" -WebSession $Session
        $headers['X-CSRFToken'] = $csrf.csrfToken
    }
    $request = @{
        Uri="$base$Path"; Method=$Method; WebSession=$Session
        Headers=$headers; ErrorAction='Stop'; UseBasicParsing=$true
    }
    if ($PSBoundParameters.ContainsKey('RawBody')) {
        $request.ContentType = 'application/octet-stream'
        $request.Body = $RawBody
    } elseif ($null -ne $Body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $Body -Depth 25))
    }
    try {
        $response = Invoke-WebRequest @request
    } catch {
        if ($null -eq $_.Exception.Response) { throw }
        $status = [int]$_.Exception.Response.StatusCode
        if ($status -ne $ExpectedStatus) { throw }
        Write-Host "PASS - $Method $Path returned expected HTTP $status"
        return
    }
    if ([int]$response.StatusCode -ne $ExpectedStatus) {
        throw "Expected HTTP $ExpectedStatus, received $($response.StatusCode)"
    }
    Write-Host "PASS - $Method $Path returned HTTP $($response.StatusCode)"
    # Windows PowerShell 5.1 keeps a JSON root array as one pipeline item.
    # Enumerate it explicitly so callers receive the same shape in 5.1 and 7.
    $parsed = $response.Content | ConvertFrom-Json
    foreach ($item in $parsed) { $item }
}

function Assert-RemediationCheck([bool]$Condition, [string]$Description) {
    if (!$Condition) { throw "FAILED - $Description" }
    Write-Host "PASS - $Description"
}

function New-EvidenceFact([string]$Kind, [string]$At, [hashtable]$Fields) {
    $fact = @{
        kind=$Kind; entity=$entity; application='Settlement Desk'; environment='production'; at=$At
    }
    foreach ($key in $Fields.Keys) { $fact[$key] = $Fields[$key] }
    return $fact
}

function Save-RemediationJson([string]$Name, $Value) {
    $path = Join-Path $outputDirectory $Name
    [IO.File]::WriteAllText($path, (ConvertTo-Json -InputObject $Value -Depth 30),
                          (New-Object Text.UTF8Encoding($false)))
}

# Both sessions, CSRF handling, sample documents and assertions are defined here.
# Run the entire file, rather than copying only a section from it.
$null = Invoke-RestMethod "$base/auth/csrf" -WebSession $reviewerSession
$suffix = [Guid]::NewGuid().ToString('N').Substring(0,12)
$reviewerEmail = "remediation-reviewer-$suffix@example.com"
$fixEmail = "remediation-owner-$suffix@example.com"
$password = "Remediation-Test-$([Guid]::NewGuid().ToString('N'))!"
$entity = "Fictional Remediation Bank $suffix Ltd"
$outputDirectory = Join-Path $PSScriptRoot "var/manual-tests/remediation-$suffix"
$null = New-Item -ItemType Directory -Path $outputDirectory -Force

Write-Host 'This script saves two fictional accounts, a workspace, evidence, an assessment and a task.'
Write-Host 'It automatically confirms the known fictional fixture facts for this development test.'
Write-Host 'It uses a reviewer account and a separate contributing fix owner. No API tokens are needed.'
Write-Host 'There are three code prompts: reviewer verification, fix-owner verification and workspace invitation.'
Write-Host 'With the default console email backend, each code appears in the terminal running Django.'
Write-Host 'Copy the standalone code from the matching email body; do not copy the whole email.'
Write-Host "Reviewer email: $reviewerEmail"
$reviewer = Invoke-RemediationApi -Session $reviewerSession -Path '/auth/signup' -Method POST -Body @{
    name='Fictional Remediation Reviewer'; email=$reviewerEmail; password=$password
}
$code = Read-Host 'Paste the REVIEWER email verification code from the Django terminal'
$null = Invoke-RemediationApi -Session $reviewerSession -Path '/auth/verify-email' -Method POST -Body @{code=$code.Trim()}
$null = Invoke-RemediationApi -Session $reviewerSession -Path '/auth/login' -Method POST -Body @{
    email=$reviewerEmail; password=$password
}
$workspace = Invoke-RemediationApi -Session $reviewerSession -Path '/workspaces' -Method POST -Body @{
    name="Remediation test $suffix"
}
$workspaceId = $workspace.id
$catalogue = @(Invoke-RemediationApi -Session $reviewerSession -Path '/library/controls')
Assert-RemediationCheck (@($catalogue | Where-Object id -eq 'C08').Count -eq 1) 'The C08 control is present in the regulatory library'

Write-Host "Fix-owner email: $fixEmail"
$fixOwner = Invoke-RemediationApi -Session $fixSession -Path '/auth/signup' -Method POST -Body @{
    name='Fictional Remediation Owner'; email=$fixEmail; password=$password
}
$code = Read-Host 'Paste the FIX OWNER email verification code from the Django terminal'
$null = Invoke-RemediationApi -Session $fixSession -Path '/auth/verify-email' -Method POST -Body @{code=$code.Trim()}
$null = Invoke-RemediationApi -Session $fixSession -Path '/auth/login' -Method POST -Body @{
    email=$fixEmail; password=$password
}
$null = Invoke-RemediationApi -Session $reviewerSession -Path "/workspaces/$workspaceId/invitations" -Method POST -Body @{
    email=$fixEmail; role='contributor'
}
$code = Read-Host 'Paste the WORKSPACE INVITATION code from the Django terminal'
$null = Invoke-RemediationApi -Session $fixSession -Path '/workspace-invitations/accept' -Method POST -Body @{code=$code.Trim()}

# The source evidence has a removal decision and closed ticket, but no effective-access check.
$case = Invoke-RemediationApi -Session $fixSession -Path '/assessments' -Method POST -Body @{
    entity=$entity; application='Settlement Desk'; environment='production'
    start='2026-04-01'; end='2026-06-30'; control='C08'
}
$casePath = "/assessments/$($case.id)"
$baselineRows = @(
    (New-EvidenceFact 'licence' '2026-06-20T09:00:00+01:00' @{'class'='payment service bank'})
    (New-EvidenceFact 'schedule' '2026-06-20T09:00:00+01:00' @{cadence='quarterly'})
    (New-EvidenceFact 'full_roster' '2026-06-20T09:00:00+01:00' @{pair_count=1})
    (New-EvidenceFact 'grant' '2026-06-20T09:00:00+01:00' @{account='U1'; permission='approve'})
    (New-EvidenceFact 'decision' '2026-06-20T10:00:00+01:00' @{
        account='U1'; permission='approve'; action='remove'; reviewer='R1'; reason='Approval is no longer required for this role'
    })
    (New-EvidenceFact 'ticket_closed' '2026-06-20T11:00:00+01:00' @{account='U1'; permission='approve'})
)
Save-RemediationJson 'source-evidence.json' $baselineRows
$upload = Invoke-RemediationApi -Session $fixSession -Path "$casePath/evidence?filename=access-review.json" -Method POST `
    -RawBody ([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $baselineRows -Depth 8)))
Assert-RemediationCheck ($upload.status -eq 'ready_for_review') 'Source evidence was extracted'
$preview = Invoke-RemediationApi -Session $reviewerSession -Path "$casePath/evaluate" -Method POST -Body @{}
Assert-RemediationCheck (@($preview.confirmation_input.facts).Count -eq 6 -and @($preview.import_issues).Count -eq 0) 'All six source fixture facts have citations and no import issues'
$source = Invoke-RemediationApi -Session $reviewerSession -Path "$casePath/evaluate" -Method POST -Body $preview.confirmation_input
Save-RemediationJson 'source-report.json' $source
Assert-RemediationCheck (@($source.missing_evidence).Count -eq 1 -and $source.missing_evidence[0].kind -eq 'removal') 'A closed ticket still leaves effective removal evidence missing'
Write-Host "Rule checked: $($source.rule_checked.control) / $($source.rule_checked.version)"
Write-Host "Missing evidence: $($source.missing_evidence[0].request)"

$generatePath = "$casePath/runs/$($source.run_id)/tasks"
$generation = @{
    owner_user_id=[int]$fixOwner.id
    due_date=(Get-Date).AddDays(7).ToString('yyyy-MM-dd')
    gap_indices=@(0)
}
$created = Invoke-RemediationApi -Session $reviewerSession -Path $generatePath -Method POST -Body $generation
Assert-RemediationCheck (@($created.tasks).Count -eq 1) 'Exactly one remediation task was created'
$task = $created.tasks[0]
$taskPath = "/tasks/$($task.id)"
Assert-RemediationCheck ($task.status -eq 'open' -and $task.owner_user_id -eq $fixOwner.id) 'Task has the contributing owner and starts open'
$duplicate = Invoke-RemediationApi -Session $reviewerSession -Path $generatePath -Method POST -Body $generation
Assert-RemediationCheck ($duplicate.tasks[0].id -eq $task.id) 'Repeating task generation returns the same task'
Invoke-RemediationApi -Session $fixSession -Path $generatePath -Method POST -Body $generation -ExpectedStatus 403
Invoke-RemediationApi -Session $fixSession -Path $taskPath -Method PATCH -Body @{
    base_revision=$task.revision; status='closed'
} -ExpectedStatus 400
$task = Invoke-RemediationApi -Session $fixSession -Path $taskPath -Method PATCH -Body @{
    base_revision=$task.revision; status='in_progress'
}

# Add effective absence to the same logical filename, creating evidence version 2.
$completeRows = @($baselineRows) + @(
    (New-EvidenceFact 'effective_state' '2026-06-20T12:00:00+01:00' @{account='U1'; permission='approve'; state='absent'})
)
Save-RemediationJson 'complete-evidence.json' $completeRows
$fixed = Invoke-RemediationApi -Session $fixSession -Path "$casePath/evidence?filename=access-review.json" -Method POST `
    -RawBody ([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $completeRows -Depth 8)))
Assert-RemediationCheck ($fixed.seq -eq 2 -and $fixed.id -ne $upload.id) 'Fixed document is a new immutable evidence version'
$evidence = @(Invoke-RemediationApi -Session $fixSession -Path "$casePath/evidence")
$task = Invoke-RemediationApi -Session $fixSession -Path "$taskPath/submissions" -Method POST -Body @{
    base_revision=$task.revision; evidence_versions=@($evidence | ForEach-Object { $_.id })
    note='Added a dated effective-access check showing approve absent for U1 after the removal decision'
}
$submission = $task.submissions[-1]
$submissionPath = "$taskPath/submissions/$($submission.id)"
Assert-RemediationCheck ($task.status -eq 'awaiting_review') 'Owner submitted the fix for review'
Invoke-RemediationApi -Session $reviewerSession -Path "$submissionPath/review" -Method POST -Body @{
    base_revision=$task.revision; outcome='accept'; reason='Try closing before running the retest'
} -ExpectedStatus 409

$preview = Invoke-RemediationApi -Session $reviewerSession -Path "$casePath/evaluate" -Method POST -Body @{}
Assert-RemediationCheck (@($preview.confirmation_input.facts).Count -eq 7 -and @($preview.import_issues).Count -eq 0) 'Fixed document yields seven reviewable fixture facts'
Write-Host 'Fictional facts being confirmed for the retest:'
$preview.confirmation_input.facts | Select-Object kind, account, permission, action, state, version, locator | Format-Table -AutoSize | Out-Host
Save-RemediationJson 'retest-confirmation.json' $preview.confirmation_input
$task = Invoke-RemediationApi -Session $reviewerSession -Path "$submissionPath/retest" -Method POST -Body @{
    base_revision=$task.revision; confirmation=$preview.confirmation_input
}
$retest = $task.submissions[-1].retest
Assert-RemediationCheck ($retest.resolved -and $task.status -eq 'awaiting_review') 'Retest supports the fix but does not close the task'
$retestReport = Invoke-RemediationApi -Session $reviewerSession -Path "$casePath/runs/$($retest.run_id)/report"
Save-RemediationJson 'retest-report.json' $retestReport
Assert-RemediationCheck (@($retestReport.missing_evidence).Count -eq 0) 'The retest has no missing-evidence requests'
Assert-RemediationCheck (@($retestReport.findings | Where-Object { $_.check -eq 'removal' -and $_.status -eq 'confirmed' }).Count -eq 1) 'The deterministic rule confirms effective removal'

$task = Invoke-RemediationApi -Session $reviewerSession -Path "$submissionPath/review" -Method POST -Body @{
    base_revision=$task.revision; outcome='accept'
    reason='Checked the dated effective absence against the removal decision and successful linked retest'
}
Assert-RemediationCheck ($task.status -eq 'closed' -and $task.submissions[-1].review.outcome -eq 'accept') 'Independent reviewer accepted the fix and closed the task'
$history = Invoke-RemediationApi -Session $reviewerSession -Path $taskPath
Assert-RemediationCheck ((@($history.history | ForEach-Object { $_.action }) -join ',') -eq 'created,updated,fix_submitted,retested,fix_accepted') 'Task history retains every workflow transition'
$original = Invoke-RemediationApi -Session $reviewerSession -Path "$casePath/runs/$($source.run_id)/report"
Assert-RemediationCheck (@($original.missing_evidence).Count -eq 1 -and $original.missing_evidence[0].kind -eq 'removal') 'Original assessment still records its missing removal evidence'
Assert-RemediationCheck ($retestReport.legal_review -eq 'pending' -and $retestReport.applicability -eq 'confirm by licence') 'Closing the task leaves legal applicability pending'
Save-RemediationJson 'closed-task.json' $history
Save-RemediationJson 'test-result.json' @{
    workspace_id=$workspaceId; assessment_id=$case.id; task_id=$task.id; source_run_id=$source.run_id
    retest_run_id=$retest.run_id; status=$task.status; reviewer_email=$reviewerEmail; owner_email=$fixEmail
}

Write-Host ''
Write-Host 'All remediation and retesting checks passed.'
Write-Host "Workspace: $workspaceId"
Write-Host "Assessment: $($case.id)"
Write-Host "Task: $($task.id) - $($task.status)"
Write-Host "Source run: $($source.run_id)"
Write-Host "Retest run: $($retest.run_id)"
Write-Host "Sample documents and JSON results: $outputDirectory"
Write-Host 'The fictional records are retained so you can inspect the API results.'
