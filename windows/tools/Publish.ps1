param([string]$Destination = (Join-Path $PSScriptRoot '../artifacts'))
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
$cache = Join-Path ([System.IO.Path]::GetTempPath()) ('reborn-' + [guid]::NewGuid())
$oldCache = $env:NUGET_PACKAGES
try {
  $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
  $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
  $env:NUGET_PACKAGES = $cache
  $bundle = Join-Path $Destination 'GWENT-Reborn-Windows-x64'
  if (Test-Path $bundle) { throw 'Choose an empty output directory.' }
  New-Item -ItemType Directory -Force $bundle | Out-Null
  dotnet publish Launcher/Launcher.csproj -c Release -r win-x64 --self-contained -p:PublishSingleFile=false -p:DebugType=None -o $bundle
  if ($LASTEXITCODE -ne 0) { throw 'Publish failed.' }
  python tools/BuildRuntime.py (Join-Path $bundle 'runtime')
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
  Copy-Item README.md, Release-0.3.1.md, LocalizationAudit.md, security/dependencies.json, security/runtime-lock.json, security/NOTICE.md $bundle
  $tools = New-Item -ItemType Directory -Path (Join-Path $bundle 'tools')
  Copy-Item tools/AuditLocalization.py, ../tools/local_profiles.py $tools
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
  $version = ([xml](Get-Content Launcher/Launcher.csproj -Raw)).Project.PropertyGroup.Version
  Set-Content -LiteralPath (Join-Path $bundle 'REBORN-VERSION') -Encoding ascii -Value $version
  Get-ChildItem -LiteralPath $bundle -Recurse -File | Sort-Object FullName |
    ForEach-Object {
      $relative = [IO.Path]::GetRelativePath($bundle, $_.FullName).Replace('\', '/')
      "$((Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant())  $relative"
    } |
    Set-Content -Encoding ascii (Join-Path $bundle 'SHA256SUMS')
  $zip = Join-Path $Destination 'GWENT-Reborn-Windows-x64.zip'
  [IO.Compression.ZipFile]::CreateFromDirectory($bundle, $zip)
  "$((Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant())  GWENT-Reborn-Windows-x64.zip" |
    Set-Content -Encoding ascii "$zip.sha256"
}
finally {
  $env:NUGET_PACKAGES = $oldCache
  if (Test-Path $cache) { Remove-Item -LiteralPath $cache -Recurse -Force }
  Pop-Location
}
