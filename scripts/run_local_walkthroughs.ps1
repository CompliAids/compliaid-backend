param([Parameter(Mandatory=$true)][string]$Directory, [switch]$RemediationOnly)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$runDirectory = [IO.Path]::GetFullPath($Directory)
$varRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot 'var')) + [IO.Path]::DirectorySeparatorChar
if (!$runDirectory.StartsWith($varRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'Use the disposable harness directory inside var.' }
$manifest = Get-Content -LiteralPath (Join-Path $runDirectory 'run.json') -Raw | ConvertFrom-Json
$backendUri = [Uri]$manifest.backend
if ($backendUri.Scheme -ne 'http' -or $backendUri.Host -ne '127.0.0.1') { throw 'Use the real local acceptance harness.' }
$probe = Invoke-WebRequest -Uri ($manifest.backend + '/v1/auth/csrf') -UseBasicParsing
if (!$manifest.run_id -or (($probe.Headers['X-CompliAid-Acceptance-Run'] -join ',') -cne $manifest.run_id)) { throw 'The actual API is not this isolated acceptance run. No walkthrough will be executed.' }
$global:platformWalkthroughContext = @{
    mailDirectory = Join-Path $runDirectory 'mail'
    startedAt = [DateTime]::UtcNow
    usedMail = New-Object 'System.Collections.Generic.HashSet[string]'
}

# The original walkthroughs remain unchanged. Supply only their fictional locally captured codes.
function Read-Host {
    param([string]$Prompt)
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while ([DateTime]::UtcNow -lt $deadline) {
        $candidates = Get-ChildItem -LiteralPath $global:platformWalkthroughContext.mailDirectory -File | Where-Object { $_.LastWriteTimeUtc -ge $global:platformWalkthroughContext.startedAt -and !$global:platformWalkthroughContext.usedMail.Contains($_.FullName) } | Sort-Object LastWriteTimeUtc -Descending
        foreach ($file in $candidates) {
            $raw = Get-Content -LiteralPath $file.FullName -Raw
            $match = [regex]::Match($raw, '(?m)^([A-Za-z0-9_-]{48})\r?$')
            if ($match.Success) {
                $null = $global:platformWalkthroughContext.usedMail.Add($file.FullName)
                Write-Host 'Supplying a fictional code from the captured local outbox.'
                return $match.Groups[1].Value
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw 'No new captured local mail code was available.'
}

Push-Location $projectRoot
try {
    if ($RemediationOnly) {
        & (Join-Path $projectRoot 'test-remediation.ps1') -Port $backendUri.Port
    } else {
        & (Join-Path $projectRoot 'test-accounts.ps1') -Port $backendUri.Port
        & (Join-Path $projectRoot 'test-planning.ps1') -Port $backendUri.Port
    }
} finally { Pop-Location; Remove-Variable -Name platformWalkthroughContext -Scope Global }
