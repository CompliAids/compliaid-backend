param()
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$configPath = Join-Path $root 'var\ai-stack.local.json'
if (!(Test-Path -LiteralPath $configPath)) { throw 'Local AI configuration is missing. See AI_STACK_INTEGRATION.md.' }
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
foreach ($item in $config.PSObject.Properties) { [Environment]::SetEnvironmentVariable($item.Name, [string]$item.Value, 'Process') }
if ($env:LFM3_SECRET.Length -lt 32) { throw 'A local service credential of at least 32 characters is required.' }
function Listening([int]$port) {
    $client = [Net.Sockets.TcpClient]::new()
    try { $task = $client.ConnectAsync('127.0.0.1', $port); return $task.Wait(1000) -and $client.Connected } catch { return $false } finally { $client.Dispose() }
}
if ((Listening 3000) -or (Listening 8765)) { throw 'The frontend or backend is already running. Stop the existing local stack before launching this configured stack.' }
if (!(Listening ([int]$env:LFM3_PORT))) {
    $model = Start-Process -FilePath (Join-Path $root '.venv-lfm3\Scripts\python.exe') -ArgumentList @('-B','-I',(Join-Path $root 'scripts\lfm3_service.py')) -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\ai-runtime-stdout.log') -RedirectStandardError (Join-Path $root 'var\ai-runtime-stderr.log')
    $model.Id | Set-Content (Join-Path $root 'var\ai-runtime.pid')
}
$ready = $null
$probe = if ($env:LFM3_ENABLE_INFERENCE -eq '1') { 'ready' } else { 'health' }
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    try { $ready = Invoke-RestMethod "http://127.0.0.1:$($env:LFM3_PORT)/$probe" -Headers @{Authorization="Bearer $($env:LFM3_SECRET)"} -TimeoutSec 3; break } catch { Start-Sleep -Seconds 2 }
}
if (!$ready -or ($probe -eq 'ready' -and $ready.digest -ne 'fa92e917f86411a4b93b747b6e6534722f3f5976aa8ea60bb151ab3209bea5de')) { throw 'The expected local AI service is not ready. Inspect var/ai-runtime-stderr.log.' }
$origins = @($env:DJANGO_CSRF_TRUSTED_ORIGINS -split ',' | Where-Object { $_ }) + @('http://127.0.0.1:3000','http://localhost:3000')
$env:DJANGO_CSRF_TRUSTED_ORIGINS = ($origins | Select-Object -Unique) -join ','
$python = Join-Path $root '.venv\Scripts\python.exe'
$api = Start-Process -FilePath $python -ArgumentList @('scripts/run_connected_api.py') -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-api-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-api-stderr.log')
$worker = Start-Process -FilePath $python -ArgumentList @('manage.py','process_jobs','--watch','--poll-seconds','1','--lease-seconds','600') -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-worker-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-worker-stderr.log')
$web = Start-Process -FilePath (Get-Command node).Source -ArgumentList @('node_modules/next/dist/bin/next','start','--hostname','127.0.0.1','--port','3000') -WorkingDirectory (Join-Path $root 'frontend') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root 'var\connected-frontend-stdout.log') -RedirectStandardError (Join-Path $root 'var\connected-frontend-stderr.log')
@{api=$api.Id;worker=$worker.Id;frontend=$web.Id} | ConvertTo-Json | Set-Content (Join-Path $root 'var\connected-processes.json')
Write-Output 'AI-connected local stack started at http://127.0.0.1:3000/controls?experience=connected'
Write-Output 'Open a C08 test assessment, then the AI analyst tab. Experimental suggestions require independent review.'
if ($probe -eq 'health') { Write-Output 'Model inference is OFF after failed CPU acceptance; retrieval and the explicit unavailable state remain connected.' }
