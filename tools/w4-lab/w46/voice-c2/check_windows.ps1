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
    $session5 = [IO.Directory]::CreateDirectory((Join-Path $root 'Game/Client/Plugins/RebornVoice.C5')).FullName
    [IO.File]::WriteAllText((Join-Path $session5 'MODE'), "collection-ru`n")
    $null = [IO.Directory]::CreateDirectory((Join-Path $root 'Dependencies/RebornVoice.C5'))
    if ($read.Invoke($null, @($session5)) -ne 'collection-ru' -or !$open.Invoke($null, @($session5))) { throw 'Collection marker or folder missing' }
    if ($select.Invoke($null, @('collection-ru')).Length -ne 1013) { throw 'Collection catalog mismatch' }
    $null = [IO.Directory]::CreateDirectory((Join-Path $root 'Dependencies/RebornVoice.C6'))
    $instance = $open.Invoke($null, @($session5))
    $budget = $instance.GetType().GetField('Budget', [Reflection.BindingFlags]'Instance,NonPublic').GetValue($instance)
    if ($budget -notin @(16MB,32MB,64MB,128MB)) { throw 'Unexpected cache budget' }
    foreach ($pair in @(@('IsAmbush',142307),@('IsLeader',200168))) {
        $method = $policy.GetMethod($pair[0], [Reflection.BindingFlags]'Static,NonPublic')
        if (!$method.Invoke($null,@($pair[1])) -or $method.Invoke($null,@(0))) { throw 'Unexpected request scope' }
    }
    Write-Output 'Voice C.6 shipped module accepted a local MODE marker and refused UNC, relative, missing and linked folders'
}
finally { [IO.Directory]::Delete($root, $true) }
