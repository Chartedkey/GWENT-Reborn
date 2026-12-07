param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$install = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$install) { throw 'MSVC x64 compiler not found.' }
Import-Module (Join-Path $install 'Common7/Tools/Microsoft.VisualStudio.DevShell.dll')
Enter-VsDevShell -VsInstallPath $install -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
$dir = Join-Path ([System.IO.Path]::GetTempPath()) ('reborn-session-net-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dir | Out-Null
try {
  $source = Join-Path $Destination 'runtime/ai/platform/windows/session_net.c'
  $dll = Join-Path $Destination 'runtime/ai/dist/session_net.dll'
  $object = Join-Path $dir 'session_net.obj'
  $library = Join-Path $dir 'session_net.lib'
  & cl.exe /nologo /TC /std:c11 /O2 /MT /LD "/Fo:$object" $source /link "/OUT:$dll" "/IMPLIB:$library" ws2_32.lib psapi.lib crypt32.lib
  if ($LASTEXITCODE -ne 0) { throw 'Local session networking compilation failed.' }

  $probe = Join-Path $PSScriptRoot '../Network/probe.c'
  $probeExe = Join-Path $dir 'probe.exe'
  & cl.exe /nologo /TC /std:c11 /O2 /MT "/Fo:$dir/probe.obj" "/Fe:$probeExe" $probe /link ws2_32.lib
  if ($LASTEXITCODE -ne 0) { throw 'Network probe compilation failed.' }
  $hostsFile = Join-Path $dir 'hosts'
  '127.0.0.1 localhost auth.gog.com *.gog.com' | Set-Content -Encoding ascii $hostsFile
  & $probeExe (Resolve-Path $dll).Path $hostsFile
  if ($LASTEXITCODE -ne 0) { throw 'Local session networking probe failed.' }
}
finally { Remove-Item -LiteralPath $dir -Recurse -Force }
