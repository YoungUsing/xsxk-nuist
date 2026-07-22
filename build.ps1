# Build standalone xsxk-nuist for the current platform.
# Usage:
#   .\build.ps1
#   .\build.ps1 -Os windows -Arch x64
param(
  [string]$Os = "windows",
  [string]$Arch = "x64",
  [switch]$SkipSync
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

Write-Host "==> repo: $Root"
if (-not $SkipSync) {
  Write-Host "==> uv sync --frozen"
  uv sync --frozen
}
Write-Host "==> install pyinstaller"
uv pip install pyinstaller
$Version = (uv version --short).Trim()
if ($Version -notmatch '^\d+\.\d+\.\d+([._-][0-9A-Za-z.-]+)?$') {
  throw "Invalid project version: $Version"
}
Write-Host "==> pyinstaller xsxk-nuist.spec"
uv run pyinstaller --noconfirm --clean xsxk-nuist.spec

New-Item -ItemType Directory -Force -Path (Join-Path $Root "dist/release") | Out-Null
$src = Join-Path $Root "dist/xsxk-nuist.exe"
if (-not (Test-Path $src)) {
  $src = Join-Path $Root "dist/xsxk-nuist"
}
if (-not (Test-Path $src)) {
  throw "Build output not found under dist/"
}

$ext = if ($Os -eq "windows") { ".exe" } else { "" }
$named = Join-Path $Root "dist/release/xsxk-nuist-v$Version-$Os-$Arch$ext"
Copy-Item $src $named -Force

Write-Host ""
Write-Host "Built:"
Get-ChildItem (Join-Path $Root "dist/release") | Format-Table Name, Length, LastWriteTime
Write-Host "Primary: $named"
Write-Host "Run: $named"
