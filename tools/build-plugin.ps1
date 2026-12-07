# Builds the VoiceAttack plugin (WhisperAttackServerCommand.dll) without Visual Studio.
# Uses the Roslyn compiler from NuGet and the .NET Framework 4.x that ships with Windows.
#
#   powershell -ExecutionPolicy Bypass -File tools\build-plugin.ps1            build only
#   powershell -ExecutionPolicy Bypass -File tools\build-plugin.ps1 -Install   build and install into VoiceAttack
param(
    [switch]$Install,
    [string]$AppsDir = 'C:\Program Files (x86)\Steam\steamapps\common\VoiceAttack 2\Apps'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$src = Join-Path $root 'VoiceAttackPlugin\WhisperAttack'
$out = Join-Path $root 'VoiceAttackPlugin\build'
$dllName = 'WhisperAttackServerCommand.dll'

$cache = Join-Path $env:TEMP 'whisperattack-roslyn'
$csc = Join-Path $cache 'tasks\net472\csc.exe'
if (-not (Test-Path $csc)) {
    New-Item -ItemType Directory -Force $cache | Out-Null
    Write-Host 'Downloading the Roslyn C# compiler (Microsoft.Net.Compilers.Toolset) ...'
    Invoke-WebRequest 'https://www.nuget.org/api/v2/package/Microsoft.Net.Compilers.Toolset' -OutFile "$cache\roslyn.zip"
    Expand-Archive "$cache\roslyn.zip" $cache -Force
}

$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
New-Item -ItemType Directory -Force $out | Out-Null
$dll = Join-Path $out $dllName
& $csc /nologo /target:library /optimize+ /deterministic /nostdlib+ /noconfig /langversion:latest `
    "/out:$dll" `
    "/r:$fw\mscorlib.dll" "/r:$fw\System.dll" "/r:$fw\System.Core.dll" "/r:$fw\Microsoft.CSharp.dll" `
    "$src\WhisperAttack.cs" "$src\Properties\AssemblyInfo.cs"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Write-Host "Built $dll"

if ($Install) {
    if (Get-Process VoiceAttack -ErrorAction SilentlyContinue) { throw 'Close VoiceAttack first.' }
    $target = Join-Path $AppsDir 'WhisperAttackServerCommand'
    New-Item -ItemType Directory -Force $target | Out-Null
    $installed = Join-Path $target $dllName
    if (Test-Path $installed) {
        $backup = Join-Path $target ($dllName + '.bak')
        if (-not (Test-Path $backup)) { Copy-Item $installed $backup; Write-Host "Backup: $backup" }
    }
    Copy-Item $dll $installed -Force
    $cfg = Join-Path $target 'settings.cfg'
    if (-not (Test-Path $cfg)) { Copy-Item (Join-Path $src 'settings.cfg') $cfg }
    Write-Host "Installed into $target"
}
