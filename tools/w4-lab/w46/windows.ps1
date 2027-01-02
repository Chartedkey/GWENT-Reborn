$ErrorActionPreference = 'Stop'
$version = '0.3.3-test.63'
$outer = Join-Path $env:RUNNER_TEMP 'pilot'
$portable = Join-Path $outer 'Reborn-W46'
$core = Join-Path $portable "Core/Windows/$version"
$cache = $env:RUNNER_TEMP
$archive = Join-Path $cache 'w36.zip'
curl.exe --retry 3 -fsSL --proto '=https' --proto-redir '=https' "https://github.com/Chartedkey/GWENT-Reborn/releases/download/v0.3.3-test.62/GWENT-Reborn-Storage-Windows-x64.zip" -o $archive
if ($LASTEXITCODE -or (Get-FileHash $archive).Hash -ne '54103c01f98d0d62ca00c454869460866903f77349e15053c2051da4588ce1f7') { throw 'Baseline mismatch' }
Expand-Archive -LiteralPath $archive -DestinationPath $core
if ((Get-FileHash "$core/runtime/ai/dist/GwentAI.dll").Hash -ne '06f537d507333787d09872bdcd894d435f7af5d3643020feb59e00d45c184988') { throw 'Unexpected AI' }
dotnet run --project tools/w5-lab/opponents/tests/Tests.csproj -c Release --no-build -- "$core/runtime/ai/dist/GwentAI.dll"
if ($LASTEXITCODE) { throw 'Unexpected Casual plugin contract' }
dotnet run --project tools/w5-lab/auto/check.csproj -c Release "-p:Candidate=$PWD/candidate"
if ($LASTEXITCODE) { throw 'W5.2 checks failed' }
$priorVersion = '0.3.3-test.62'
$pair = '"' + $priorVersion + '", "' + $version + '"'
if (!(Get-Content -Raw 'candidate/windows/Tests/Program.cs').Contains($pair) -or
    !(Get-Content -Raw 'candidate/windows/tools/BuildUnifiedCandidate.py').Contains($version)) {
    throw 'Staged update test or manifest version is out of sync with release pair'
}
Push-Location candidate/windows
dotnet build Launcher/Launcher.csproj -c Release -p:Version=$version -p:DebugType=None
if ($LASTEXITCODE) { throw 'Launcher build failed' }
python -X utf8 -B tools/BuildUnifiedCandidate.py "$core" Launcher/bin/Release/net10.0-windows assets --presence
if ($LASTEXITCODE) { throw 'Packaging failed' }
if ((Get-FileHash "$core/tools/RebornOpponents.dll").Hash -ne (Get-FileHash "../tools/RebornOpponents.dll").Hash) { throw 'Casual module not packaged' }
if ((Get-FileHash "$core/tools/RebornKegGold.dll").Hash -ne (Get-FileHash "../tools/RebornKegGold.dll").Hash) { throw 'KegTestGold module not packaged' }
if ((Get-FileHash "$core/tools/RebornOffline.dll").Hash -ne "f987911542ffc7bbe256285185a58279988121cc4063d8099c340d11b876d0fa") { throw "Offline panel mismatch" }
$verification = Start-Process -Wait -PassThru -FilePath "$core/GWENT-Reborn.exe" -ArgumentList '--verify-storage-candidate',$version
if ($verification.ExitCode) { throw 'Package integrity failed' }
$bundle = $core
$StorageB2 = $true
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
$old = Join-Path $cache 'W46 prior'
$prior = Join-Path $old "Core/Windows/$priorVersion"
Expand-Archive -LiteralPath $archive -DestinationPath $prior
Copy-Item -LiteralPath $entry -Destination "$old/GWENT Reborn.exe"
$prevDigest = (Get-FileHash "$prior/SHA256SUMS").Hash.ToLowerInvariant()
[IO.File]::WriteAllText("$old/Core/active-version", "$priorVersion`n$prevDigest`n")
dotnet run --project Tests/Tests.csproj -c Release -- --m42-casual-update "$old" assets
if ($LASTEXITCODE) { throw 'Upgrade or rollback failed' }
Pop-Location
Move-Item -LiteralPath candidate/windows/assets -Destination channel
& "$core/runtime/python/python.exe" -B -X utf8 tools/w4-lab/w46/inspect_kit.py "$core/tools"
if ($LASTEXITCODE) { throw "Packaged Python check failed" }
$dest = New-Item -ItemType Directory -Path 'artifacts' -Force
[IO.Compression.ZipFile]::CreateFromDirectory($outer,(Join-Path $dest 'W46-launcher-win-x64.zip'))

# Initializing portable storage requires the native entry and active-version.
# Run on the disposable tree only after sealing the untouched archive.
& "$core/GWENT-Reborn.exe" --tavern-smoke 2>&1 | Out-Host
if ($LASTEXITCODE) { throw 'Starter gallery regression' }
