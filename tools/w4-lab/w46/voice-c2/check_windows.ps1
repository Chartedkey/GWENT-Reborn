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
    $session = [IO.Directory]::CreateDirectory((Join-Path $root 'Game/Client/Plugins/RebornVoice.C4')).FullName
    [IO.File]::WriteAllText((Join-Path $session 'MODE'), "starters-ru`n")
    if ($read.Invoke($null, @($session)) -ne 'starters-ru') { throw 'C.4 marker missing' }
    $null = [IO.Directory]::CreateDirectory((Join-Path $root 'Dependencies/RebornVoice.C4'))
    $cache = $assembly.GetType('RebornVoice.ClipCache', $true)
    $open = $cache.GetMethod('Open', [Reflection.BindingFlags]'Static,NonPublic')
    if (!$open.Invoke($null, @($session))) { throw 'C.4 cache could not locate local pack' }
    $policy = $assembly.GetType('RebornVoice.PilotPolicy', $true)
    $select = $policy.GetMethod('Select', [Reflection.BindingFlags]'Static,NonPublic')
    if ($select.Invoke($null, @('starters-ru')).Length -ne 324) { throw 'C.4 catalog mismatch' }
    Write-Output 'Voice C.4 shipped module accepted a local MODE marker and refused UNC, relative, missing and linked folders'
}
finally { [IO.Directory]::Delete($root, $true) }
