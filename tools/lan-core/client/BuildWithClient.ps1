param(
    [Parameter(Mandatory)][string]$Managed,
    [Parameter(Mandatory)][string]$Loader,
    [Parameter(Mandatory)][string]$RoslynCsc,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
$managedPath = (Resolve-Path -LiteralPath $Managed).Path
if ((Get-FileHash (Join-Path $managedPath 'Assembly-CSharp.dll')).Hash -ne '0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f') {
    throw 'Expected original 0.9.24.3.432 managed assemblies.'
}
$references = @(Get-ChildItem -LiteralPath $managedPath -Filter '*.dll' | Sort-Object Name -CaseSensitive |
    ForEach-Object { '-r:' + $_.FullName })
$references += @('-r:' + (Join-Path $Loader 'MelonLoader.dll'), '-r:' + (Join-Path $Loader '0Harmony.dll'))
dotnet $RoslynCsc -nologo -noconfig -nostdlib+ -langversion:7.3 -target:library -optimize+ -deterministic+ "-out:$Output" @references (Join-Path $PSScriptRoot 'InviteGate.cs') (Join-Path $PSScriptRoot 'RebornLan.cs')
if ($LASTEXITCODE -ne 0) { throw 'LAN client adapter compilation failed.' }
