param([switch]$Restart, [switch]$Dev, [switch]$VerifyAwsIdentity, [ValidateRange(1024,65535)][int]$ApiPort=8765)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$configPath = Join-Path $root 'var\aws-connection.local.json'
if (Test-Path -LiteralPath $configPath) {
    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $allowed = @('COMPLIAID_AWS_PRINCIPAL_ARN','AWS_PROFILE','AWS_DEFAULT_REGION')
    foreach ($item in $config.PSObject.Properties) {
        if ($item.Name -notin $allowed) { throw 'Unexpected field in local AWS configuration. No credentials belong in this file.' }
        [Environment]::SetEnvironmentVariable($item.Name,[string]$item.Value,'Process')
    }
    if ($env:COMPLIAID_AWS_PRINCIPAL_ARN -notmatch '^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,128}$') { throw 'Invalid collector role ARN in local configuration.' }
    if (!$env:AWS_PROFILE) { throw 'The local assumed-role AWS profile is missing.' }
}
# AI is intentionally paused for this connected-stack launcher.
$env:ANALYST_ENABLED = '0'
$env:LFM3_ENABLE_INFERENCE = '0'
$env:COMPLIANCE_API_ORIGIN = "http://127.0.0.1:$ApiPort"
$env:COMPLIAID_DEV_API_PORT = [string]$ApiPort
$origins = @($env:DJANGO_CSRF_TRUSTED_ORIGINS -split ',' | Where-Object { $_ }) + @('http://127.0.0.1:3000','http://localhost:3000')
$env:DJANGO_CSRF_TRUSTED_ORIGINS = ($origins | Select-Object -Unique) -join ','
$python = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Project Python environment is missing.' }
if (!$Dev -and !(Test-Path -LiteralPath (Join-Path $root 'frontend\.next\BUILD_ID'))) { throw 'Build the frontend before starting this launcher, or use -Dev.' }
$nodeExecutable = (Get-Command node -ErrorAction Stop).Source
$toStop = @()
$pidPath = Join-Path $root 'var\connected-processes.json'
$tracked = if (Test-Path -LiteralPath $pidPath) { Get-Content -LiteralPath $pidPath -Raw | ConvertFrom-Json } else { $null }
function Get-OwnedProcessIds([int]$RootProcessId, [string]$Pattern) {
    $rootProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $RootProcessId"
    if (!$rootProcess) { return }
    if ($rootProcess.CommandLine -notmatch $Pattern) { throw 'Tracked PID is not the expected CompliAid process; refusing to stop it.' }
    # Next dev and Windows Python launchers can own the listener in a child.
    # Follow the verified live process tree rather than trusting a port/name alone.
    $queue = [System.Collections.Generic.Queue[object]]::new()
    $queue.Enqueue($rootProcess)
    $count = 0
    while ($queue.Count -gt 0) {
        $parent = $queue.Dequeue()
        $count++
        if ($count -gt 100) { throw 'Unexpectedly large application process tree; refusing restart.' }
        Write-Output ([int]$parent.ProcessId)
        foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($parent.ProcessId)")) {
            if ($child.CreationDate -lt $parent.CreationDate) { throw 'Process ancestry changed; refusing restart.' }
            $queue.Enqueue($child)
        }
    }
}
$oldApiPort = if ($tracked.api_port) { [int]$tracked.api_port } else { 8765 }
foreach ($spec in @(@{Port=3000;Key='frontend';Pattern='next.*(start|dev).*3000'},@{Port=$oldApiPort;Key='api';Pattern='run_connected_api.py|run_with_aws_identity.py api'})) {
    $listener = Get-NetTCPConnection -LocalPort $spec.Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) {
        if (!$Restart) { throw 'The local stack is already running. Use -Restart after changing AWS configuration.' }
        if (!$tracked -or !$tracked.($spec.Key)) { throw 'An unrecognised process owns an application port; refusing to stop it.' }
        $owned = @(Get-OwnedProcessIds -RootProcessId $tracked.($spec.Key) -Pattern $spec.Pattern)
        if ($listener.OwningProcess -notin $owned) { throw 'An unrecognised process owns an application port; refusing to stop it.' }
        $toStop += $owned
    }
}
if ($tracked.worker) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($tracked.worker)"
    if ($process) {
        if (!$Restart) { throw 'The tracked worker is already running; use -Restart.' }
        $toStop += @(Get-OwnedProcessIds -RootProcessId $tracked.worker -Pattern 'manage.py.*process_jobs|run_with_aws_identity.py worker')
    }
}
foreach ($processId in ($toStop | Select-Object -Unique)) {
    try { Stop-Process -Id $processId -Force -ErrorAction Stop }
    catch { if (Get-Process -Id $processId -ErrorAction SilentlyContinue) { throw } }
}
$apiArgs = if ($VerifyAwsIdentity) { 'scripts/run_with_aws_identity.py api' } else { 'scripts/run_connected_api.py' }
$workerArgs = if ($VerifyAwsIdentity) { 'scripts/run_with_aws_identity.py worker' } else { 'manage.py process_jobs --watch --poll-seconds 1' }
$webMode = if ($Dev) { 'dev' } else { 'start' }
$api = Start-Process -FilePath $python -ArgumentList $apiArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-api-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-api-stderr.log')
$worker = Start-Process -FilePath $python -ArgumentList $workerArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-worker-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-worker-stderr.log')
$web = Start-Process -FilePath $nodeExecutable -ArgumentList "node_modules/next/dist/bin/next $webMode --hostname 127.0.0.1 --port 3000" -WorkingDirectory (Join-Path $root 'frontend') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-frontend-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-frontend-stderr.log')
@{api=$api.Id;worker=$worker.Id;frontend=$web.Id;api_port=$ApiPort;frontend_mode=$webMode} | ConvertTo-Json | Set-Content -LiteralPath $pidPath
$ready = $false
foreach ($attempt in 1..30) {
    try {
        $apiResponse = Invoke-WebRequest -Uri "$env:COMPLIANCE_API_ORIGIN/health/live" -UseBasicParsing -TimeoutSec 2
        $proxyResponse = Invoke-WebRequest -Uri 'http://127.0.0.1:3000/v1/auth/csrf' -UseBasicParsing -TimeoutSec 2
        if ($apiResponse.StatusCode -eq 200 -and $proxyResponse.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    if ($api.HasExited -or $web.HasExited -or $worker.HasExited) { break }
    Start-Sleep -Milliseconds 500
}
if (!$ready) { throw 'CompliAid did not become ready. Check var/connected-*-stderr.log; no successful startup is assumed.' }
Write-Output 'CompliAid started at http://127.0.0.1:3000/security. AI is paused.'
if (!$env:COMPLIAID_AWS_PRINCIPAL_ARN) { Write-Output 'AWS still needs a real collector role and authenticated profile; no placeholder identity has been configured.' }
