# Invoke the actual plugin's startup check without starting Unity or loading game assets.
param([Parameter(Mandatory)][string]$ModulePath)
$ErrorActionPreference = 'Stop'
$bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $ModulePath).Path)
$assembly = [Reflection.Assembly]::Load($bytes)
$guard = $assembly.GetType('RebornVoice.LocalPack', $true)
$read = $guard.GetMethod('ReadMode', [Reflection.BindingFlags]'Static,NonPublic')
$root = [IO.Directory]::CreateTempSubdirectory("Voice-C2-").FullName
function Assert-RejectedPack([string]$Folder) {
    try { $null = $read.Invoke($null, @($Folder)) }
    catch {
        if ($_.Exception.GetBaseException() -is [IO.IOException]) { return }
        throw
    }
    throw "Invalid voice directory was accepted"
}
try {
    $pack = [IO.Directory]::CreateDirectory((Join-Path $root 'Пример с пробелами')).FullName
    [IO.File]::WriteAllText((Join-Path $pack 'MODE'), "foltest-ru`n")
    foreach ($path in @($pack, $pack.Replace('\','/'))) {
        if ($read.Invoke($null, @($path)) -ne 'foltest-ru') { throw 'Local voice pack was rejected' }
    }
    Assert-RejectedPack 'E:relative'
    Assert-RejectedPack '\\invalid.example\share\pack'
    Assert-RejectedPack '\\?\C:\pack'
    Assert-RejectedPack (Join-Path $root 'missing')
    $link = Join-Path $root 'junction'
    New-Item -ItemType Junction -Path $link -Target $pack | Out-Null
    try { Assert-RejectedPack $link }
    finally { [IO.Directory]::Delete($link) }
    Write-Output 'Voice C.2 shipped module accepted a local MODE marker and refused UNC, relative, missing and linked folders'
}
finally { [IO.Directory]::Delete($root, $true) }
