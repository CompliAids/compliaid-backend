param([ValidateRange(1,65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$base = "http://127.0.0.1:$Port/v1"
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$workspaceId = ''

function Invoke-PlanningApi {
    param([string]$Path, [string]$Method = 'GET', $Body, [int]$ExpectedStatus = 200)
    $headers = @{}
    if ($workspaceId) { $headers['X-Workspace-ID'] = $workspaceId }
    if ($Method -ne 'GET') {
        $csrf = Invoke-RestMethod "$base/auth/csrf" -WebSession $session
        $headers['X-CSRFToken'] = $csrf.csrfToken
    }
    $request = @{
        Uri="$base$Path"; Method=$Method; WebSession=$session
        Headers=$headers; ErrorAction='Stop'; UseBasicParsing=$true
    }
    if ($null -ne $Body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 12))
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
    $response.Content | ConvertFrom-Json
}

function Assert-Check([bool]$Condition, [string]$Description) {
    if (!$Condition) { throw "FAILED - $Description" }
    Write-Host "PASS - $Description"
}

$null = Invoke-RestMethod "$base/auth/csrf" -WebSession $session
$suffix = [Guid]::NewGuid().ToString('N').Substring(0,12)
$email = "planner-$suffix@example.com"
$password = "Planning-Test-$([Guid]::NewGuid().ToString('N'))!"
Write-Host 'This script saves fictional accounts, company records, verification decisions and plans.'
Write-Host 'Verification and applicability assertions are development test fixtures.'
Write-Host "Test account: $email"
$account = Invoke-PlanningApi -Path '/auth/signup' -Method POST -Body @{
    name='Fictional Test Planner'; email=$email; password=$password
}
$code = Read-Host 'Paste this account verification code from the Django terminal'
$null = Invoke-PlanningApi -Path '/auth/verify-email' -Method POST -Body @{code=$code}
$null = Invoke-PlanningApi -Path '/auth/login' -Method POST -Body @{email=$email; password=$password}
$workspace = Invoke-PlanningApi -Path '/workspaces' -Method POST -Body @{name="Planning test $suffix"}
$workspaceId = $workspace.id

$company = Invoke-PlanningApi -Path '/organisations' -Method POST -Body @{
    legal_name="Fictional Planning Bank $suffix Ltd"; registration_number="TEST-$suffix"; country='Nigeria'
    registered_address='1 Fictional Test Street, Lagos'; business_activities='Payment service banking'
    contact_name='Fictional Test Planner'; contact_email=$email
    representative_authority='Fictional board resolution for this API test'
}
$companyPath = "/organisations/$($company.id)"
$sources = @(@{
    url='https://example.com/fictional-planning-test'
    description='Fictional manual API test fixture'
    checked_on='2026-01-01'
})
$null = Invoke-PlanningApi -Path "$companyPath/submit" -Method POST -Body @{revision=1}
$null = Invoke-PlanningApi -Path "$companyPath/review" -Method POST -Body @{
    revision=1; outcome='verified'; reason='Fictional company verification for the development test'; sources=$sources
}
$licence = Invoke-PlanningApi -Path "$companyPath/licences" -Method POST -Body @{
    issuer='CBN'; licence_class='payment service bank'; identifier="TEST-PSB-$suffix"
    activities='Payment service banking'; valid_from='2025-01-01'; valid_until='2027-12-31'
}
$licencePath = "$companyPath/licences/$($licence.id)"
$null = Invoke-PlanningApi -Path "$licencePath/submit" -Method POST -Body @{revision=1}
$null = Invoke-PlanningApi -Path "$licencePath/review" -Method POST -Body @{
    revision=1; outcome='verified'; reason='Fictional historical licence verification for the API test'; sources=$sources
}

# Start without a selected licence or a configured review schedule.
$scope = @{
    organisation_id=$company.id; name="Fictional Q2 plan $suffix"; activity='Payment service banking'
    application='Settlement Desk'; environment='production'; start='2026-04-01'; end='2026-06-30'
    licence_version_ids=@()
}
$plan = Invoke-PlanningApi -Path '/plans' -Method POST -Body $scope
$planPath = "/plans/$($plan.id)"
$catalogue = Invoke-PlanningApi -Path "$planPath/candidates"
Assert-Check (@($catalogue.controls | Where-Object id -eq 'C08').Count -eq 1) 'C08 appears in the catalogue'
$item = Invoke-PlanningApi -Path "$planPath/items" -Method POST -Body @{control_id='C08'}
$itemPath = "$planPath/items/$($item.id)"
Assert-Check ($item.applicability -eq 'unresolved' -and !$item.ready_for_evidence) 'New control awaits applicability review'
$review = @{
    plan_revision=1; item_revision=1; outcome='applies'
    rationale='Fictional legal review of the named banking activity, licence and B02 source provisions'
    reviewer_qualification='Fictional applicability reviewer used for this development test'
}
Invoke-PlanningApi -Path "$itemPath/applicability" -Method POST -Body $review -ExpectedStatus 403
$null = Invoke-PlanningApi -Path "/workspaces/$workspaceId/members/$($account.id)" -Method PATCH -Body @{
    can_review_applicability=$true
}
Invoke-PlanningApi -Path "$itemPath/applicability" -Method POST -Body $review -ExpectedStatus 400

# Refresh the scope with the verified licence, then configure ownership and the schedule.
$scope.licence_version_ids = @($licence.version.version_id)
$scope.base_revision = 1
$plan = Invoke-PlanningApi -Path $planPath -Method PUT -Body $scope
$configuration = @{
    base_revision=1; owner_user_id=$account.id; cadence='quarterly'
    cadence_basis='Fictional customer policy AP-4 effective 1 April 2026'
    due_date='2026-06-30'
    evidence_requests=@('Full account and permission roster','Dated reviewer decisions','Effective removal records')
}
$item = Invoke-PlanningApi -Path $itemPath -Method PUT -Body $configuration
$review.plan_revision = $plan.revision
$review.item_revision = $item.revision
$item = Invoke-PlanningApi -Path "$itemPath/applicability" -Method POST -Body $review
Assert-Check ($item.applicability -eq 'applies' -and $item.ready_for_evidence) 'Reviewed control is ready for evidence collection'
Invoke-PlanningApi -Path "$itemPath/applicability" -Method POST -Body $review -ExpectedStatus 409
Invoke-PlanningApi -Path "$planPath/items" -Method POST -Body @{control_id='C08'} -ExpectedStatus 409

# A control revision resets its current applicability while retaining the earlier decision.
$configuration.base_revision = $item.revision
$item = Invoke-PlanningApi -Path $itemPath -Method PUT -Body $configuration
Assert-Check ($item.applicability -eq 'unresolved' -and !$item.ready_for_evidence) 'A new control revision requires another applicability decision'
$history = Invoke-PlanningApi -Path "$itemPath/history"
Assert-Check (@($history.decisions).Count -eq 1) 'The earlier applicability decision is preserved'
$review.item_revision = $item.revision
$null = Invoke-PlanningApi -Path "$itemPath/applicability" -Method POST -Body $review
$summary = Invoke-PlanningApi -Path "$planPath/summary"
Assert-Check ($summary.counts.applies -eq 1 -and $summary.ready_for_evidence -eq 1) 'Summary counts match the reviewed plan'
$history = Invoke-PlanningApi -Path "$itemPath/history"
Assert-Check (@($history.revisions).Count -eq 3 -and @($history.decisions).Count -eq 2) 'Configuration revisions and review history are complete'

Write-Host ''
Write-Host 'All planning checks passed.'
Write-Host "Workspace: $workspaceId"
Write-Host "Company: $($company.id)"
Write-Host "Plan: $($plan.id)"
Write-Host 'Applicability: applies (fictional review). Ready for evidence collection: true.'
Write-Host 'The calendar may mark this historical Q2 plan overdue.'
$null = Invoke-PlanningApi -Path '/auth/logout' -Method POST
