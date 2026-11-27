<#
.SYNOPSIS
  Deploy the Antique Map Tools plugin from this repo into a QGIS profile, and optionally build the release zip.

.DESCRIPTION
  The repo is the source of truth. QGIS runs a copy in its profile's plugin folder.
  This script mirrors the plugin files (no .git, dist, docs, tools, tests, CLAUDE.md, caches) into
  <QGIS profile>\python\plugins\antique_map_tools. Files deleted from the repo are removed
  from the deployed copy too.

  After deploying, reload the plugin in QGIS with Plugin Reloader, or restart QGIS.

.PARAMETER QgisProfile
  QGIS profile name. Default: "default".

.PARAMETER Zip
  Also build dist\antique_map_tools.zip (the "Install from ZIP" package).

.PARAMETER ZipOnly
  Build the zip without deploying.

.PARAMETER DryRun
  Show what would be copied or removed, without changing anything.

.EXAMPLE
  .\tools\deploy.ps1
.EXAMPLE
  .\tools\deploy.ps1 -Zip
#>
[CmdletBinding()]
param(
    [string]$QgisProfile = 'default',
    [switch]$Zip,
    [switch]$ZipOnly,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$PluginName = 'antique_map_tools'
$Repo = Split-Path -Parent $PSScriptRoot

# Paths in the repo that are not part of the plugin package
$ExcludeDirs  = @('.git', 'dist', 'docs', 'tools', 'tests', '__pycache__', '.vscode', '.idea')
$ExcludeFiles = @('CLAUDE.md', '.gitignore', '*.pyc')

if (-not (Test-Path (Join-Path $Repo 'metadata.txt'))) {
    throw "metadata.txt not found in $Repo. Run this from the plugin repo's tools folder."
}
$version = (Select-String -Path (Join-Path $Repo 'metadata.txt') -Pattern '^version=(.*)$').Matches[0].Groups[1].Value.Trim()

function Invoke-Mirror([string]$Source, [string]$Dest, [switch]$ListOnly) {
    $rcArgs = @($Source, $Dest, '/MIR', '/NJH', '/NJS', '/NP', '/NDL', '/R:1', '/W:1', '/XD') + $ExcludeDirs + @('/XF') + $ExcludeFiles
    if ($ListOnly) { $rcArgs += '/L' }
    & robocopy @rcArgs | Where-Object { $_.Trim() } | ForEach-Object { '  ' + $_.Trim() }
    # robocopy exit codes 0-7 are success (8+ = failure)
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed with exit code $LASTEXITCODE" }
    $global:LASTEXITCODE = 0
}

if (-not $ZipOnly) {
    $pluginsDir = Join-Path $env:APPDATA "QGIS\QGIS3\profiles\$QgisProfile\python\plugins"
    if (-not (Test-Path $pluginsDir)) { throw "QGIS plugins folder not found: $pluginsDir (wrong -QgisProfile?)" }
    $target = Join-Path $pluginsDir $PluginName

    if ($DryRun) {
        Write-Host "DryRun: would mirror v$version $Repo -> $target"
        Invoke-Mirror $Repo $target -ListOnly
    } else {
        Write-Host "Deploying v$version -> $target"
        Invoke-Mirror $Repo $target
        Write-Host "Done. In QGIS: Plugins > Plugin Reloader > antique_map_tools (or restart QGIS)."
    }
}

if ($Zip -or $ZipOnly) {
    $dist = Join-Path $Repo 'dist'
    $stage = Join-Path ([IO.Path]::GetTempPath()) ("amt-zip-" + [guid]::NewGuid().ToString('N'))
    $zipPath = Join-Path $dist "$PluginName.zip"
    if ($DryRun) {
        Write-Host "DryRun: would build $zipPath (v$version)"
    } else {
        try {
            New-Item -ItemType Directory -Force (Join-Path $stage $PluginName) | Out-Null
            Invoke-Mirror $Repo (Join-Path $stage $PluginName) | Out-Null
            New-Item -ItemType Directory -Force $dist | Out-Null
            if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
            Add-Type -AssemblyName System.IO.Compression
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            # The zip must contain the top-level plugin folder for QGIS "Install from ZIP", with
            # forward-slash entry names. (ZipFile.CreateFromDirectory in Windows PowerShell 5.1
            # writes backslashes, which break on Linux/macOS and the QGIS plugin repository.)
            $archive = [IO.Compression.ZipFile]::Open($zipPath, [IO.Compression.ZipArchiveMode]::Create)
            try {
                $stageRoot = (Resolve-Path $stage).Path.TrimEnd('\') + '\'
                Get-ChildItem $stage -Recurse -File | Sort-Object FullName | ForEach-Object {
                    $entryName = $_.FullName.Substring($stageRoot.Length).Replace('\', '/')
                    [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $_.FullName, $entryName, [IO.Compression.CompressionLevel]::Optimal)
                }
            } finally { $archive.Dispose() }
            Write-Host "Built $zipPath (v$version)"
        } finally {
            if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
        }
    }
}
