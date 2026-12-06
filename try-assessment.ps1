param(
    [string]$Document,
    [switch]$Sample,
    [ValidateRange(1,65535)][int]$Port = 8765
)
$ErrorActionPreference = 'Stop'
$base = "http://127.0.0.1:$Port/v1/assessments"
if ($Sample -and $Document) { throw 'Choose either -Sample or -Document.' }
if (!$Sample -and !$Document) {
    $Document = Read-Host 'Enter a PDF, TXT, CSV or JSON file path, or press Enter for the fictional policy PDF'
}
$isSample = !$Document
if ($isSample) {
    $Document = Join-Path $PSScriptRoot 'research/evaluation/C08/manual-test/Access-review-policy.pdf'
}
$file = Get-Item -LiteralPath ($Document.Trim().Trim('"'))
if ($file.PSIsContainer -or $file.Extension -notin '.pdf','.txt','.csv','.json' -or
    $file.Length -eq 0 -or $file.Length -gt 5MB) {
    throw 'Choose a non-empty PDF, TXT, CSV or JSON file up to 5 MiB.'
}
if ($isSample) {
    $scope = @{entity='Orinleaf Payment Service Bank Ltd'; application='Settlement Desk';
        start='2026-04-01'; end='2026-06-30'; environment='production'}
} else {
    $scope = @{}
    foreach ($field in 'entity','application','environment','start','end') {
        $label = if ($field -in 'start','end') { "$field date (YYYY-MM-DD)" } else { $field }
        $scope[$field] = Read-Host $label
    }
}
function Send-Json($Uri, $Object) {
    $bytes = [Text.Encoding]::UTF8.GetBytes(($Object | ConvertTo-Json -Depth 12))
    Invoke-RestMethod -Uri $Uri -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes
}
$case = Send-Json $base $scope
$url = "$base/$($case.id)"
Write-Host "Assessment: $url"
$upload = Invoke-RestMethod "$url/evidence?filename=$([Uri]::EscapeDataString($file.Name))" -Method Post -InFile $file.FullName -ContentType application/octet-stream
if ($upload.status -eq 'rejected') { throw $upload.issue }
$draft = Invoke-RestMethod "$url/evaluate" -Method Post
$inputDoc = $draft.documents[0]
Write-Host "`nUploaded $($inputDoc.filename) ($($inputDoc.status))"
foreach ($row in $inputDoc.preview) { Write-Host "  $($row.locator)  $($row.excerpt)" }
Write-Host "All extracted rows: http://127.0.0.1:$Port$($inputDoc.rows_url)"
foreach ($issue in $draft.import_issues) { Write-Host "  $($issue.locator): $($issue.issue)" }
$confirmation = $draft.confirmation_input
foreach ($proposal in $draft.fact_proposals) {
    Write-Host "`nSource $($proposal.citation.locator): $($proposal.citation.excerpt)"
    foreach ($note in $proposal.uncertainty) { Write-Host "  Review: $note" }
}
Write-Host "`nFacts proposed for your review:"
if ($confirmation.facts.Count) { $confirmation.facts | ConvertTo-Json -Depth 8 | Out-Host }
else { Write-Host 'No supported facts proposed. Inspect the extracted text and enter any facts it supports.' }
Write-Host 'Press Enter to see the draft, type yes to confirm the displayed facts, or edit to supply your own.'
$choice = Read-Host 'Review'
if ($choice -eq 'edit') {
    Write-Host 'Enter one fact per line as JSON with a kind, locator, at timestamp and its fields.'
    Write-Host 'Example: {"kind":"schedule","locator":"page:1","at":"2026-09-30T00:00:00+01:00","cadence":"quarterly"}'
    Write-Host 'Use your document dates and locators. Press Enter on a blank line to finish.'
    $facts = @()
    while ($line = Read-Host 'Fact') {
        $fact = $line | ConvertFrom-Json
        $fact | Add-Member -Force -NotePropertyName version -NotePropertyValue $upload.id
        $facts += $fact
    }
    $confirmation.facts = $facts
    $confirmation.facts | ConvertTo-Json -Depth 8 | Out-Host
    $choice = Read-Host 'Type yes to confirm these facts, or press Enter for the draft'
}
if ($choice -eq 'yes') {
    $result = Send-Json "$url/evaluate" $confirmation
    Write-Host "Saved report: $url/runs/$($result.run_id)/report"
} else {
    $result = $draft
    Write-Host 'Draft results (facts unconfirmed)'
}
$passage = $result.rule_checked.passages.periodic_review
Write-Host "`nRule: $($result.rule_checked.version) | $($passage.source) $($passage.locator) | PDF page $($passage.page)"
Write-Host $passage.text
Write-Host "`nFindings"
foreach ($finding in $result.findings) { Write-Host "  $($finding.check) [$($finding.status)] $($finding.message)" }
Write-Host "`nMissing evidence"
if (!$result.missing_evidence.Count) { Write-Host '  No outstanding evidence requests for this check.' }
foreach ($gap in $result.missing_evidence) { Write-Host "  - $($gap.request)" }
