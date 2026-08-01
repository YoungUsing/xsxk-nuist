# Build standalone xsxk-nuist for the current platform.
# Usage:
#   .\scripts\build-python.ps1
#   .\scripts\build-python.ps1 -Os windows -Arch x64
param(
  [string]$Os = "windows",
  [string]$Arch = "x64",
  [switch]$SkipSync
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "==> repo: $Root"
if (-not $SkipSync) {
  Write-Host "==> uv sync --frozen --extra desktop"
  uv sync --frozen --extra desktop
}
Write-Host "==> install pyinstaller"
uv pip install pyinstaller
$Version = (uv version --short).Trim()
if ($Version -notmatch '^\d+\.\d+\.\d+([._-][0-9A-Za-z.-]+)?$') {
  throw "Invalid project version: $Version"
}
Write-Host "==> build Windows desktop application"
uv run pyinstaller --noconfirm --clean packaging/pyinstaller/xsxk-nuist-desktop.spec

New-Item -ItemType Directory -Force -Path (Join-Path $Root "dist/release") | Out-Null
$desktopSrc = Join-Path $Root "dist/xsxk-nuist.exe"
if (-not (Test-Path $desktopSrc)) {
  throw "Build output not found under dist/"
}

$ext = if ($Os -eq "windows") { ".exe" } else { "" }
$desktopOut = Join-Path $Root "dist/release/xsxk-nuist-v$Version-$Os-$Arch$ext"
$webuiOut = Join-Path $Root "dist/release/xsxk-nuist-v$Version-$Os-$Arch-webui$ext"
Copy-Item $desktopSrc $desktopOut -Force

Write-Host "==> build browser WebUI application"
uv run pyinstaller --noconfirm --clean packaging/pyinstaller/xsxk-nuist.spec
$webuiSrc = Join-Path $Root "dist/xsxk-nuist.exe"
if (-not (Test-Path $webuiSrc)) {
  throw "WebUI build output not found under dist/"
}
Copy-Item $webuiSrc $webuiOut -Force
Copy-Item $desktopOut $desktopSrc -Force

Write-Host ""
Write-Host "Built:"
Get-ChildItem (Join-Path $Root "dist/release") | Format-Table Name, Length, LastWriteTime
Write-Host "Desktop: $desktopOut"
Write-Host "WebUI:   $webuiOut"
Write-Host "Run: $desktopOut"
