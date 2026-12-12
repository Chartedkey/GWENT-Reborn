param([string]$Destination = (Join-Path $PSScriptRoot '../artifacts'), [switch]$StorageB1, [switch]$StorageB2, [string]$Version, [string]$ReuseRuntimeFrom)
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
$cache = Join-Path ([System.IO.Path]::GetTempPath()) ('reborn-' + [guid]::NewGuid())
$oldCache = $env:NUGET_PACKAGES
try {
  $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
  $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
  $env:NUGET_PACKAGES = $cache
  if (!$Version) { $Version = ([xml](Get-Content Launcher/Launcher.csproj -Raw)).Project.PropertyGroup.Version }
  $portableBuild = $StorageB1 -or $StorageB2
  if ($portableBuild) {
    $folder = if ($StorageB2) { 'storage' } else { 'storage-b1' }
    $outer = Join-Path $Destination $folder
    if (Test-Path $outer) { throw 'Choose an empty output directory.' }
    $portable = Join-Path $outer 'GWENT Reborn'
    $bundle = Join-Path $portable "Core/Windows/$version"
  } else {
    $bundle = Join-Path $Destination 'GWENT-Reborn-Windows-x64'
  }
  if (Test-Path $bundle) { throw 'Choose an empty output directory.' }
  New-Item -ItemType Directory -Force $bundle | Out-Null
  dotnet publish Launcher/Launcher.csproj -c Release -r win-x64 --self-contained -p:PublishSingleFile=false -p:DebugType=None "-p:Version=$Version" -o $bundle
  if ($LASTEXITCODE -ne 0) { throw 'Publish failed.' }
  if ($ReuseRuntimeFrom) {
    $reuse = (Resolve-Path $ReuseRuntimeFrom).Path
    Get-Content -LiteralPath (Join-Path $reuse SHA256SUMS) | ForEach-Object {
      if ($_.Substring(66).StartsWith('runtime/')) {
        $path = Join-Path $reuse $_.Substring(66)
        if ((Get-FileHash -LiteralPath $path).Hash -ne $_.Substring(0,64)) { throw "Runtime source changed: $path" }
      }
    }
    Copy-Item -LiteralPath (Join-Path $reuse runtime) -Destination (Join-Path $bundle runtime) -Recurse
    # Rebuild the Casual entrypoint from its pinned upstream inputs. Keep
    # every unrelated runtime file byte-identical to the accepted package.
    $sourceZip = Join-Path $cache 'lan-upstream.zip'
    New-Item -ItemType Directory -Force $cache | Out-Null
    curl.exe -fsSL --proto '=https' --proto-redir '=https' 'https://github.com/Chartedkey/GWENT-Reborn/releases/download/deps-common-v1/gwent-ai-v0.5.0.zip' -o $sourceZip
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash $sourceZip).Hash -ne 'd4b061f6bd949a314d3d9e87ed7e6854eb4bba6f11d14761f7cb48a43629eb11') {
      throw 'Pinned upstream Gwent AI archive verification failed.'
    }
    $dist = Join-Path $bundle 'runtime/ai/dist'
    $cecilZip = Join-Path $bundle 'runtime/ai/.local/downloads/nuget/mono.cecil.0.11.6.nupkg'
    if ((Get-FileHash $cecilZip).Hash -ne 'd2a23832aaa948ba9a01acc42b5726e34c5f995958f1b30d45c0e7c70b3a72d5') {
      throw 'Mono.Cecil SHA-256 mismatch.'
    }
    $cecilDir = Join-Path $cache 'lan-cecil'
    [IO.Compression.ZipFile]::ExtractToDirectory($cecilZip, $cecilDir)
    $upstream = Join-Path $cache 'lan-upstream'
    [IO.Compression.ZipFile]::ExtractToDirectory($sourceZip, $upstream)
    foreach ($variant in @('GwentAI.dll', 'host/GwentAI.dll', 'host-core/GwentAI.dll')) {
      Copy-Item (Join-Path $upstream "gwent-ai/dist/$variant") (Join-Path $dist $variant) -Force
    }
    dotnet run --project tools/PatchAI/PatchAI.csproj -c Release "-p:CecilPath=$cecilDir/lib/netstandard2.0/Mono.Cecil.dll" -- $dist 054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26
    if ($LASTEXITCODE -ne 0) { throw 'LAN Casual adapter build failed.' }
  } else {
    $runtimeFlags = if ($StorageB2) { @('--storage-b2') } else { @() }
    python tools/BuildRuntime.py (Join-Path $bundle 'runtime') @runtimeFlags
    if ($LASTEXITCODE -ne 0) { throw 'Offline runtime assembly failed.' }
    $dist = Join-Path $bundle 'runtime/ai/dist'
    $cecilZip = (Resolve-Path (Join-Path $bundle 'runtime/ai/.local/downloads/nuget/mono.cecil.0.11.6.nupkg')).Path
    $cecilHash = 'd2a23832aaa948ba9a01acc42b5726e34c5f995958f1b30d45c0e7c70b3a72d5'
    if ((Get-FileHash $cecilZip).Hash -ne $cecilHash) { throw 'Mono.Cecil SHA-256 mismatch.' }
    $cecilDir = Join-Path $cache 'ai-cecil'
    [IO.Compression.ZipFile]::ExtractToDirectory($cecilZip, $cecilDir)
    dotnet run --project tools/PatchAI/PatchAI.csproj -c Release "-p:CecilPath=$cecilDir/lib/netstandard2.0/Mono.Cecil.dll" -- $dist 054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26
    if ($LASTEXITCODE -ne 0) { throw 'Gwent AI definition and search-budget patch failed.' }
    ./tools/BuildSessionNet.ps1 $bundle
  }
  $sessionScript = Join-Path $bundle 'runtime/ai/scripts/windows_session.py'
  if (!(Select-String -Quiet -SimpleMatch 'with_name("profile_registration.py")' -LiteralPath $sessionScript)) {
    python -B tools/ConfigureProfileLaunch.py $sessionScript
    if ($LASTEXITCODE -ne 0) { throw 'Windows profile launch configuration failed.' }
  } else {
    python -B tools/ConfigureProfileLaunch.py $sessionScript --lan-only
    if ($LASTEXITCODE -ne 0) { throw 'Windows LAN launch configuration failed.' }
  }
  Copy-Item README.md, Release-0.3.1.md, LocalizationAudit.md, security/dependencies.json, security/runtime-lock.json, security/NOTICE.md $bundle
  $tools = New-Item -ItemType Directory -Path (Join-Path $bundle 'tools')
  Copy-Item tools/AuditLocalization.py, tools/VerifyMigration.py, tools/profile_registration.py, tools/starter_deck_artwork.py, ../tools/local_profiles.py $tools
  Copy-Item tools/RebornUI/RebornUI.dll $tools
  $lan = New-Item -ItemType Directory -Path (Join-Path $tools 'lan')
  foreach ($file in @('backend.py','bridge.py','core.py','gateway.py','launcher_service.py','legacy.py','pairing.py','wire.py','client/RebornLan.dll')) {
    Copy-Item (Join-Path '../tools/lan-core' $file) $lan
  }
  $lanHash = (Get-Content ../tools/lan-core/client/RebornLan.sha256 -Raw).Trim()
  if ((Get-FileHash (Join-Path $lan 'RebornLan.dll')).Hash -ne $lanHash) {
    throw 'The verified LAN client adapter has changed.'
  }

  if ($portableBuild) {
    if (Test-Path ../dependencies/registry.json) {
      Copy-Item ../dependencies/registry.json (Join-Path $bundle 'dependency-registry.json')
      Copy-Item ../tools/dependency_archive.py, ../tools/storage_maintenance.py $tools
    } else {
      Copy-Item security/dependency-registry.json $bundle
    }
    $module = Join-Path $tools 'local_profiles.py'
    $text = Get-Content -LiteralPath $module -Raw
    foreach ($pair in @(@('"server-data"', '"ServerData"'), @('"profiles"', '"ByProfile"'))) {
      if (!$text.Contains($pair[0])) { throw "Profile path anchor changed: $($pair[0])" }
    }
    # Keep the JSON catalog key profiles. Only its history directory is renamed.
    $text = $text.Replace('runtime / "server-data"', 'runtime / "ServerData"').Replace(' / "profiles" / str(uid)', ' / "ByProfile" / str(uid)')
    Set-Content -LiteralPath $module -Value $text -Encoding utf8 -NoNewline
  }
  Copy-Item tools/ProbeRuntime.py, tools/RunRuntime.py (Join-Path $bundle 'runtime')
  $licenses = New-Item -ItemType Directory -Path (Join-Path $bundle 'licenses')
  Get-ChildItem -LiteralPath $cache -Recurse -File |
    Where-Object { $_.Name -match '^(LICENSE(\.TXT)?|THIRD-PARTY-NOTICES\.TXT)$' } |
    ForEach-Object {
      $licenseName = "$($_.Directory.Parent.Name)-$($_.Name)"
      Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $licenses.FullName $licenseName)
    }
  Get-ChildItem -LiteralPath $cache -Recurse -Filter *.nupkg | Sort-Object Name |
    ForEach-Object { "$((Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant())  $($_.Name)" } |
    Set-Content -Encoding ascii (Join-Path $bundle 'BUILD-PACKAGES.sha256')
  if ($StorageB2) { Set-Content -LiteralPath (Join-Path $bundle 'REBORN-STORAGE-LAYOUT') -Encoding ascii -Value '2' }
  Set-Content -LiteralPath (Join-Path $bundle 'REBORN-VERSION') -Encoding ascii -Value $version
  Get-ChildItem -LiteralPath $bundle -Recurse -File | Sort-Object FullName |
    ForEach-Object {
      $relative = [IO.Path]::GetRelativePath($bundle, $_.FullName).Replace('\', '/')
      "$((Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant())  $relative"
    } |
    Set-Content -Encoding ascii (Join-Path $bundle 'SHA256SUMS')
  if ($portableBuild) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) { throw 'MSVC x64 tools not found.' }
    $vcvars = Join-Path $vs 'VC/Auxiliary/Build/vcvars64.bat'
    $entry = Join-Path $portable 'GWENT Reborn.exe'
    $header = Join-Path $cache 'portable-version.h'
    Set-Content -Encoding ascii -LiteralPath $header -Value ('#define REBORN_VERSION "' + $version + '"')
    if ($StorageB2) {
      Add-Content -Encoding ascii -LiteralPath $header -Value '#define REBORN_STORAGE_B2'
      $digest = (Get-FileHash -LiteralPath (Join-Path $bundle SHA256SUMS)).Hash.ToLowerInvariant()
      [IO.File]::WriteAllText((Join-Path $portable 'Core/active-version'), "$Version`n$digest`n")
    }
    $source = (Resolve-Path tools/PortableEntry.c).Path
    $compile = Join-Path $cache 'portable-entry.cmd'
    @"
@echo off
call "$vcvars"
if errorlevel 1 exit /b 1
cl /nologo /std:c17 /W4 /O2 /MT /utf-8 /FI"$header" /Fo"$cache\PortableEntry.obj" "$source" /Fe"$entry" /link /SUBSYSTEM:WINDOWS user32.lib bcrypt.lib
exit /b %errorlevel%
"@ | Set-Content -LiteralPath $compile -Encoding ascii
    & cmd.exe /d /c $compile
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $entry)) { throw 'Portable entry point failed to build.' }
    $zip = Join-Path $Destination 'GWENT-Reborn-Storage-B1-Windows-x64.zip'
    if ($StorageB2) { $zip = Join-Path $Destination 'GWENT-Reborn-Storage-B2-Windows-x64.zip' }
    [IO.Compression.ZipFile]::CreateFromDirectory($outer, $zip)
    if ($StorageB2) {
      $update = Join-Path $Destination 'update'
      python tools/BuildUpdate.py $bundle $update --version $Version
      if ($LASTEXITCODE -ne 0) { throw 'Component packages failed.' }
      Move-Item (Join-Path $update 'REBORN-UPDATE.json') (Join-Path $update 'REBORN-STORAGE-UPDATE.json')
      [IO.Compression.ZipFile]::CreateFromDirectory($bundle, (Join-Path $update 'GWENT-Reborn-Storage-Windows-x64.zip'))
      Get-ChildItem -LiteralPath $update -File | Sort-Object Name |
        ForEach-Object { "$((Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant())  $($_.Name)" } |
        Set-Content -Encoding ascii (Join-Path $update 'UPDATE-SHA256SUMS')
    }
  } else {
    $zip = Join-Path $Destination 'GWENT-Reborn-Windows-x64.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($bundle, $zip)
  }
  "$((Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant())  $([IO.Path]::GetFileName($zip))" |
    Set-Content -Encoding ascii "$zip.sha256"
}
finally {
  $env:NUGET_PACKAGES = $oldCache
  if (Test-Path $cache) { Remove-Item -LiteralPath $cache -Recurse -Force }
  Pop-Location
}
