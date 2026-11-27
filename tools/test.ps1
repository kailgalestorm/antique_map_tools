<#
.SYNOPSIS
  Run the headless tests with QGIS's Python (offscreen, no window).
#>
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$env:QT_QPA_PLATFORM = 'offscreen'
$failed = 0
foreach ($t in Get-ChildItem (Join-Path $Repo 'tests') -Filter 'test_*.py') {
    Write-Host "== $($t.Name)"
    & 'C:\OSGeo4W\bin\python-qgis.bat' $t.FullName
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
if ($failed) { throw "$failed test file(s) failed" }
Write-Host 'All tests passed.'
