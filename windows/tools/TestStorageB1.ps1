param([string]$Artifacts = 'artifacts', [string]$Stage = 'B1')
$ErrorActionPreference = 'Stop'
$zip = Resolve-Path (Join-Path $Artifacts "GWENT-Reborn-Storage-$Stage-Windows-x64.zip")
$hash = ((Get-Content "$zip.sha256").Trim() -split ' ')[0]
if ((Get-FileHash $zip).Hash -ne $hash) { throw 'Portable ZIP checksum mismatch.' }
$directory = Join-Path $env:RUNNER_TEMP "Storage $Stage"
$destination = Join-Path $directory ([string][char]0x0413 + [char]0x0432 + [char]0x0438 + [char]0x043D + [char]0x0442 + ' test')
Expand-Archive -LiteralPath $zip -DestinationPath $destination
$entries = @(Get-ChildItem -LiteralPath $destination -Force)
if ($entries.Count -ne 1 -or $entries[0].Name -ne 'GWENT Reborn') { throw 'Expected one portable root.' }
$root = $entries[0].FullName
$exe = Join-Path $root 'GWENT Reborn.exe'
$core = (Get-ChildItem -LiteralPath (Join-Path $root 'Core/Windows') -Directory).FullName
$user = 'Reborn' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$password = ConvertTo-SecureString ('C!9' + [guid]::NewGuid().ToString('N')) -AsPlainText -Force
function Invoke-Probe($arguments, $credential) {
    $options = @{ FilePath = $exe; WorkingDirectory = $env:WINDIR; ArgumentList = $arguments; PassThru = $true }
    if ($credential) { $options.Credential = $credential; $options.LoadUserProfile = $true }
    $process = Start-Process @options
    if (!$process.WaitForExit(90000)) {
        & taskkill /PID $process.Id /T /F | Out-Null
        throw "Portable probe timed out: $arguments"
    }
    if ($process.ExitCode -ne 0) { throw "Portable probe failed: $arguments with $($process.ExitCode)." }
}
$legacy = Join-Path $env:LOCALAPPDATA 'GWENT-Reborn'
$createdLegacy = !(Test-Path -LiteralPath $legacy)
if (!$createdLegacy) { throw 'The hosted test account unexpectedly has a legacy installation.' }
try {
    New-Item -ItemType Directory -Path $legacy | Out-Null
    $sentinel = Join-Path $legacy 'sentinel.txt'
    Set-Content -LiteralPath $sentinel 'untouched legacy test tree'
    $legacyHash = (Get-FileHash -LiteralPath $sentinel).Hash

    Invoke-Probe '--verify-package'
    Invoke-Probe '--gui-self-test'
    Invoke-Probe '--profile-cancel-self-test'
    Invoke-Probe ('--settings-self-test "' + (Join-Path (Resolve-Path $Artifacts) "Storage-$Stage-settings.png") + '"')
    if ((Get-FileHash -LiteralPath $sentinel).Hash -ne $legacyHash -or
        @(Get-ChildItem -LiteralPath $legacy -Force).Count -ne 1) { throw 'Legacy storage changed.' }

    New-LocalUser -Name $user -Password $password | Out-Null
    $credential = [PSCredential]::new("$env:COMPUTERNAME\$user", $password)
    # The disposable user needs read/execute along the hosted temp path and
    # write access only to this fixture. Actual users own their extracted root.
    $sid = (Get-LocalUser -Name $user).SID.Value
    & icacls $env:RUNNER_TEMP /grant "*${sid}:(RX)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant traverse access to the test account.' }
    & icacls $directory /grant "*${sid}:(OI)(CI)(RX)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant portable fixture read access.' }
    $standardRoot = Join-Path $directory 'Standard user'
    Expand-Archive -LiteralPath $zip -DestinationPath $standardRoot
    $standardRoot = Join-Path $standardRoot 'GWENT Reborn'
    & icacls $standardRoot /grant "*${sid}:(OI)(CI)(M)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant portable fixture write access.' }
    $exe = Join-Path $standardRoot 'GWENT Reborn.exe'
    Invoke-Probe '--standard-user-self-test' $credential
    $expected = @('Backups','Cache','Core','Dependencies','Game','Integrity','Logs','Original','Profiles','Runtime','Settings','Updates')
    $actual = @(Get-ChildItem -LiteralPath $standardRoot -Directory | Select-Object -ExpandProperty Name)
    if (Compare-Object $actual $expected) { throw 'Incorrect portable directory layout.' }
    $identity = Join-Path $standardRoot 'Integrity/Installation.json'
    $identityBefore = (Get-FileHash -LiteralPath $identity).Hash
    Invoke-Probe '--standard-user-self-test' $credential
    if ((Get-FileHash -LiteralPath $identity).Hash -ne $identityBefore) { throw 'Portable identity changed on restart.' }
    Get-ChildItem -LiteralPath $standardRoot -Directory -Recurse -Depth 2 |
        ForEach-Object { [IO.Path]::GetRelativePath($standardRoot, $_.FullName) } |
        Sort-Object | Set-Content -LiteralPath (Join-Path $Artifacts "Storage-$Stage-directory-tree.txt")
}
finally {
    if (Get-LocalUser -Name $user -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $user }
    if ($createdLegacy -and (Test-Path -LiteralPath $legacy)) { Remove-Item -LiteralPath $legacy -Recurse }
}
$core
