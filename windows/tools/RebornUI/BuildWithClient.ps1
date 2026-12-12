param(
    [Parameter(Mandatory)][string]$Managed,
    [Parameter(Mandatory)][string]$Loader,
    [Parameter(Mandatory)][string]$RoslynCsc
)
$ErrorActionPreference = 'Stop'
$managedPath = (Resolve-Path -LiteralPath $Managed).Path
$loaderPath = (Resolve-Path -LiteralPath $Loader).Path
$csc = (Resolve-Path -LiteralPath $RoslynCsc).Path
if ((Get-FileHash (Join-Path $managedPath 'Assembly-CSharp.dll')).Hash -ne '0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f' -or
    (Get-FileHash (Join-Path $managedPath 'mscorlib.dll')).Hash -ne '113a1b22308b3ccf51e036dcde43a6bc652f2163fcf23d67cfadf6bcce9e238b') {
    throw 'Expected the original GWENT 0.9.24.3.432 managed references.'
}
$references = @(Get-ChildItem -LiteralPath $managedPath -Filter '*.dll' | Sort-Object Name -CaseSensitive |
    ForEach-Object { '-r:' + $_.FullName })
$references += @('-r:' + (Join-Path $loaderPath 'MelonLoader.dll'), '-r:' + (Join-Path $loaderPath '0Harmony.dll'))
Push-Location (Join-Path $PSScriptRoot '../../..')
try {
    dotnet $csc -nologo -noconfig -nostdlib+ -langversion:7.3 -target:library -optimize+ -deterministic+ '-out:windows/tools/RebornUI/RebornUI.dll' @references windows/tools/RebornUI/RebornUI.cs windows/tools/RebornUI/ShopPlacement.cs windows/tools/RebornUI/StarterDeckArtwork.cs
    if ($LASTEXITCODE -ne 0) { throw 'RebornUI compilation failed.' }
}
finally { Pop-Location }
