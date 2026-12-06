param()
$ErrorActionPreference = 'Stop'
$runtimePath = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
if (-not (Test-Path -LiteralPath $runtimePath)) {
    $runtimeCommand = Get-Command ollama -ErrorAction SilentlyContinue
    if (-not $runtimeCommand) { throw 'Ollama is not installed. See backend/AI_ANALYST_API.md.' }
    $runtimePath = $runtimeCommand.Source
}
$runtimeDirectory = Split-Path -Parent $runtimePath
if (($env:Path -split ';') -notcontains $runtimeDirectory) { $env:Path = $runtimeDirectory + ';' + $env:Path }
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_MODELS = Join-Path $PSScriptRoot 'var\ollama-models'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_CONTEXT_LENGTH = '4096'
$env:ANALYST_ENABLED = '1'
$env:ANALYST_MODEL = 'qwen3:1.7b'
$env:ANALYST_OLLAMA_URL = 'http://127.0.0.1:11434'
$env:ANALYST_TIMEOUT_SECONDS = '180'
try { $runtimeInfo = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 3 } catch { $runtimeInfo = $null }
if (-not $runtimeInfo) {
    $runtimeProcess = Start-Process -FilePath $runtimePath -ArgumentList 'serve' -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $PSScriptRoot 'var\ollama-server.out.log') `
        -RedirectStandardError (Join-Path $PSScriptRoot 'var\ollama-server.err.log')
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        try { $runtimeInfo = Invoke-RestMethod 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; break } catch {}
        if ($runtimeProcess.HasExited) { throw 'Ollama exited. Check var/ollama-server.err.log.' }
    }
    if (-not $runtimeInfo) { throw 'Ollama did not become ready on localhost.' }
}
$models = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5
if (-not ($models.models | Where-Object name -EQ 'qwen3:1.7b')) {
    throw 'The running Ollama service does not have qwen3:1.7b. Use the D-drive cache documented in backend/AI_ANALYST_API.md; do not remove existing models.'
}
Write-Output "Ollama $($runtimeInfo.version) is ready on localhost with qwen3:1.7b."
Write-Output 'This PowerShell now has the local analyst environment configured.'
Write-Output 'API: python manage.py runserver 127.0.0.1:8765'
Write-Output 'Worker (run this script in that terminal first): python manage.py process_jobs --watch --lease-seconds 300'
