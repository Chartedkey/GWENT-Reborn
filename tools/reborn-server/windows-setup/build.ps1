$ErrorActionPreference = 'Stop'
$panel = "$PSScriptRoot/../windows-panel"
$kit = Join-Path $env:RUNNER_TEMP 'W1-Publish'
$zip = Join-Path $env:RUNNER_TEMP 'reborn-payload.zip'
$exe = Join-Path $pwd 'candidate/RebornServerSetup.exe'
& "$PSScriptRoot/../windows/build.ps1"
dotnet publish "$panel/ControlCenter.csproj" -c Release -r win-x64 --self-contained true -o "$kit/ControlCenter"
if ($LASTEXITCODE) { throw 'Panel build failed' }
$version = ([xml](Get-Content "$panel/ControlCenter.csproj" -Raw)).Project.PropertyGroup.Version
"$version.0" | Set-Content "$kit/server-version.txt" -Encoding ascii
Copy-Item "$PSScriptRoot/README.md" "$kit/README.md" -Force
[System.IO.Compression.ZipFile]::CreateFromDirectory($kit,$zip)
New-Item -Type Directory -Path candidate | Out-Null
& "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe" /nologo /target:winexe /codepage:65001 /platform:x64 /optimize+ "/win32manifest:$panel/admin.manifest" "/win32icon:$panel/Art/server.ico" "/out:$exe" "/resource:$zip,package.zip" /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /r:System.ServiceProcess.dll /r:Microsoft.CSharp.dll "$PSScriptRoot/Setup.cs"
if ($LASTEXITCODE -or (Get-Item $exe).VersionInfo.FileVersion -ne "$version.0") { throw 'Installer build or version mismatch' }
"$((Get-FileHash $exe).Hash.ToLowerInvariant())  RebornServerSetup.exe" | Tee-Object -FilePath candidate/SHA256SUMS
