param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$install = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$install) { throw 'MSVC x64 compiler not found.' }
Import-Module (Join-Path $install 'Common7/Tools/Microsoft.VisualStudio.DevShell.dll')
Enter-VsDevShell -VsInstallPath $install -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64'
$dir = Join-Path ([System.IO.Path]::GetTempPath()) ('reborn-wfp-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dir | Out-Null
try {
  $source = Join-Path $PSScriptRoot '../NetworkPolicy/main.cpp'
  $exe = Join-Path $Destination 'RebornNetwork.exe'
  $object = Join-Path $dir 'policy.obj'
  & cl.exe /nologo /std:c++17 /EHsc /O2 /MT /W4 "/Fo:$object" "/Fe:$exe" $source fwpuclnt.lib advapi32.lib rpcrt4.lib
  if ($LASTEXITCODE -ne 0) { throw 'Network policy compilation failed.' }
}
finally { Remove-Item -LiteralPath $dir -Recurse -Force }
