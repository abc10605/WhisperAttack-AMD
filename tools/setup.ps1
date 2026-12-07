# Sets up WhisperAttack-AMD: Python venv, dependencies and the Vulkan build of whisper.cpp.
# Run from the repository folder:  powershell -ExecutionPolicy Bypass -File tools\setup.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Prebuilt whisper.cpp (Vulkan) from https://github.com/fahrim/whisper-vulkan-win, an unmodified CI build.
# To build it yourself instead, see README-AMD.md and put whisper-server.exe in the vulkan folder.
$release = 'https://github.com/fahrim/whisper-vulkan-win/releases/download/engine-vulkan-b5454-static/'
$zipName = 'whisper-vulkan-win-x64-v1.9.5.zip'

if (-not (Test-Path '.venv\Scripts\python.exe')) {
    Write-Host 'Creating Python virtual environment ...'
    py -3.12 -m venv .venv
}
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

if (-not (Test-Path 'vulkan\whisper-server.exe')) {
    $tmp = Join-Path $env:TEMP 'whisper-vulkan'
    New-Item -ItemType Directory -Force $tmp | Out-Null
    Write-Host 'Downloading whisper.cpp (Vulkan) ...'
    Invoke-WebRequest "$release$zipName" -OutFile "$tmp\$zipName"
    Invoke-WebRequest "$($release)SHA256SUMS.txt" -OutFile "$tmp\SHA256SUMS.txt"
    $expected = ((Get-Content "$tmp\SHA256SUMS.txt" | Where-Object { $_ -match [regex]::Escape($zipName) }) -split '\s+')[0]
    $actual = (Get-FileHash "$tmp\$zipName" -Algorithm SHA256).Hash
    if ($expected.ToLower() -ne $actual.ToLower()) { throw "SHA256 mismatch: expected $expected, got $actual" }
    New-Item -ItemType Directory -Force vulkan | Out-Null
    Expand-Archive "$tmp\$zipName" vulkan -Force
}

Write-Host ''
Write-Host 'Done. Start with:  .\.venv\Scripts\python.exe whisper_attack.py'
Write-Host 'The model is downloaded the first time it is used.'
