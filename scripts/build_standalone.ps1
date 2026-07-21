param(
  [string]$Os = "windows",
  [string]$Arch = "x64"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
uv sync --frozen
uv pip install pyinstaller
uv run pyinstaller --noconfirm --clean xsxk-nuist.spec
New-Item -ItemType Directory -Force -Path dist/release | Out-Null
$src = Join-Path $Root "dist/xsxk-nuist.exe"
if (-not (Test-Path $src)) { $src = Join-Path $Root "dist/xsxk-nuist" }
$out = Join-Path $Root "dist/release/xsxk-nuist-$Os-$Arch.exe"
Copy-Item $src $out -Force
Copy-Item $src (Join-Path $Root "dist/release/xsxk-nuist.exe") -Force
Get-ChildItem dist/release | Format-Table Name, Length
Write-Host "Built $out"
