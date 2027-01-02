param([string]$Runtime = $env:LFM3_RUNTIME)
if (!$Runtime) { $Runtime = 'D:\CompliAid_AI_Runtime' }
$env:LFM3_RUNTIME = $Runtime
& "$PSScriptRoot\.venv-lfm3\Scripts\python.exe" -B -I "$PSScriptRoot\scripts\lfm3_service.py"
exit $LASTEXITCODE
