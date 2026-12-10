param([Parameter(Mandatory)][string]$Candidate)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:RUNNER_TEMP 'reborn-casual-update'
New-Item -ItemType Directory -Path $root | Out-Null
$zip = Join-Path $root 'test.1.zip'
Invoke-WebRequest -Uri 'https://github.com/Chartedkey/GWENT-Reborn/releases/download/v0.3.3-test.1/GWENT-Reborn-Windows-x64.zip' -OutFile $zip
if ((Get-FileHash $zip).Hash -ne '847ff27757b4a9ca9aa585431d4d33962acfe4e76f1a6f4b77320532543de4b3') { throw 'Wrong test.1 ZIP digest.' }
Expand-Archive $zip -DestinationPath (Join-Path $root '0.3.3-test.1')
$probe = Join-Path $root 'probe'
New-Item -ItemType Directory -Path $probe | Out-Null
$core = (Resolve-Path Core/Core.csproj).Path
Set-Content -Encoding utf8 -Path (Join-Path $probe 'Probe.csproj') -Value @"
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0-windows</TargetFramework>
    <OutputType>Exe</OutputType>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <UseWindowsForms>true</UseWindowsForms>
    <AssemblyName>Tests</AssemblyName>
  </PropertyGroup>
  <ItemGroup><ProjectReference Include="$core" /></ItemGroup>
</Project>
"@
Copy-Item tools/TestCasual/UpdateFixture.txt (Join-Path $probe 'Program.cs')
dotnet run --project (Join-Path $probe 'Probe.csproj') -c Release -- $root (Resolve-Path $Candidate).Path
if ($LASTEXITCODE -ne 0) { throw 'Packaged Casual update and rollback failed.' }
