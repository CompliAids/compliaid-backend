param([ValidateRange(1,65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$base = "http://127.0.0.1:$Port/v1"
$owner = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$guest = New-Object Microsoft.PowerShell.Commands.WebRequestSession

function Invoke-TestApi {
    param($Session, [string]$Path, [string]$Method = 'GET', $Body,
          [string]$Workspace, [int]$ExpectedStatus = 200)
    $headers = @{}
    if ($Workspace) { $headers['X-Workspace-ID'] = $Workspace }
    if ($Method -ne 'GET') {
        $csrf = Invoke-RestMethod "$base/auth/csrf" -WebSession $Session
        $headers['X-CSRFToken'] = $csrf.csrfToken
    }
    $request = @{
        Uri="$base$Path"; Method=$Method; WebSession=$Session
        Headers=$headers; ErrorAction='Stop'; UseBasicParsing=$true
    }
    if ($null -ne $Body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 8))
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

# Check connectivity before creating any accounts.
$null = Invoke-RestMethod "$base/auth/csrf" -WebSession $owner
$testRun = [Guid]::NewGuid().ToString('N').Substring(0,12)
$ownerEmail = "owner-$testRun@example.com"
$guestEmail = "guest-$testRun@example.com"
$password = "Test-Account-$([Guid]::NewGuid().ToString('N'))!"
Write-Host 'Use fictional accounts for this local API test.'
Write-Host "Owner email: $ownerEmail"
$null = Invoke-TestApi -Session $owner -Path '/auth/signup' -Method POST -Body @{
    name='Test Owner'; email=$ownerEmail; password=$password
}
$null = Invoke-TestApi -Session $owner -Path '/auth/login' -Method POST -Body @{
    email=$ownerEmail; password=$password
}
Invoke-TestApi -Session $owner -Path '/workspaces' -Method POST -Body @{name='Test workspace'} -ExpectedStatus 403
$code = Read-Host 'Paste the OWNER verification code from the Django terminal'
$null = Invoke-TestApi -Session $owner -Path '/auth/verify-email' -Method POST -Body @{code=$code}
$ownerAccount = Invoke-TestApi -Session $owner -Path '/auth/me'
$workspace = Invoke-TestApi -Session $owner -Path '/workspaces' -Method POST -Body @{name="Test workspace $testRun"}
$workspaceId = $workspace.id
Write-Host "Workspace created: $workspaceId"

Write-Host "Guest email: $guestEmail"
$null = Invoke-TestApi -Session $guest -Path '/auth/signup' -Method POST -Body @{
    name='Test Viewer'; email=$guestEmail; password=$password
}
$code = Read-Host 'Paste the GUEST verification code from the Django terminal'
$null = Invoke-TestApi -Session $guest -Path '/auth/verify-email' -Method POST -Body @{code=$code}
$guestAccount = Invoke-TestApi -Session $guest -Path '/auth/login' -Method POST -Body @{
    email=$guestEmail; password=$password
}
$null = Invoke-TestApi -Session $owner -Path "/workspaces/$workspaceId/invitations" -Method POST -Body @{
    email=$guestEmail; role='viewer'
}
$code = Read-Host 'Paste the INVITATION code from the Django terminal'
$null = Invoke-TestApi -Session $guest -Path '/workspace-invitations/accept' -Method POST -Body @{code=$code}
$null = Invoke-TestApi -Session $guest -Path '/workspaces'
$null = Invoke-TestApi -Session $guest -Path '/organisations' -Workspace $workspaceId
Invoke-TestApi -Session $guest -Path '/organisations' -Workspace $workspaceId -Method POST -Body @{} -ExpectedStatus 403
Invoke-TestApi -Session $guest -Path "/workspaces/$workspaceId/invitations" -Method POST -Body @{
    email='another@example.com'; role='viewer'
} -ExpectedStatus 403
Invoke-TestApi -Session $owner -Path "/workspaces/$workspaceId/members/$($ownerAccount.id)" -Method PATCH -Body @{
    active=$false
} -ExpectedStatus 409
$null = Invoke-TestApi -Session $owner -Path "/workspaces/$workspaceId/members/$($guestAccount.id)" -Method PATCH -Body @{
    active=$false
}
Invoke-TestApi -Session $guest -Path '/organisations' -Workspace $workspaceId -ExpectedStatus 404
$null = Invoke-TestApi -Session $owner -Path "/workspaces/$workspaceId/audit"
$null = Invoke-TestApi -Session $owner -Path '/auth/logout' -Method POST
Invoke-TestApi -Session $owner -Path '/auth/me' -ExpectedStatus 401
Write-Host 'All checks passed. The fictional accounts, workspace and audit history are saved in this test database.'
