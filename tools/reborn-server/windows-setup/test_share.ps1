# Disposable Windows Actions runner only. No external hosts, shares or firewall changes.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') { throw 'CI only' }
$id = 'reborn' + [Guid]::NewGuid().ToString('N').Substring(0,10)
$share = Join-Path $env:RUNNER_TEMP $id
$account = "$env:COMPUTERNAME\$id"
$cli = Join-Path ([IO.Path]::GetPathRoot($env:RUNNER_TEMP)) 'Reborn Server\App\RebornServer.exe'
$secret = [Guid]::NewGuid().ToString('N') + '!Az9'
$unc = "\\127.0.0.1\$id"
function Set-TestDestination([string]$Destination) {
    $request = @{path=$Destination; time='00:00'; daily=7; manual=5}
    if ($Destination) {
        $request.user = $account
        $request.password = $secret
    }
    $request | ConvertTo-Json -Compress | & $cli backup-config | Out-Null
    if ($LASTEXITCODE) {throw 'Service configuration failed'}
}
function Confirm-Delivery {
    for ($i=0; $i -lt 30; $i++) {
        $status = (& $cli backup-status | ConvertFrom-Json).result
        if ($status.state -eq 'ready' -and $status.credentials) {return}
        Start-Sleep -Seconds 1
    }
    throw "SMB delivery status $($status.state)"
}
New-LocalUser -Name $id -Password (ConvertTo-SecureString $secret -AsPlainText -Force) -AccountExpires (Get-Date).AddHours(1) | Out-Null
try {
    New-Item -ItemType Directory -Path $share | Out-Null
    & icacls.exe $share /grant "$($account):(OI)(CI)M" | Out-Null
    if ($LASTEXITCODE) {throw 'Fixture ACL'}
    New-SmbShare -Name $id -Path $share -ChangeAccess $account -Temporary | Out-Null
    try {
        $drive = 'Z'
        if (Get-PSDrive -Name $drive -ErrorAction SilentlyContinue) {throw 'Expected spare drive letter'}
        $login = [pscredential]::new($account,(ConvertTo-SecureString $secret -AsPlainText -Force))
        New-PSDrive -Name $drive -PSProvider FileSystem -Root $unc -Persist -Credential $login | Out-Null
        try {
            $env:REBORN_TEST_UNC = $unc
            $panel = Join-Path (Split-Path $cli) 'ControlCenter\ControlCenter.exe'
            if ((Start-Process $panel -ArgumentList '--smoke' -PassThru -Wait).ExitCode) {throw 'Panel smoke test'}
        } finally {
            Remove-PSDrive -Name $drive -Force
        }
        Set-TestDestination $unc
        Confirm-Delivery
        & $cli restart
        if ($LASTEXITCODE) {throw 'Service restart'}
        $snapshot = (& $cli backup | ConvertFrom-Json).result
        Confirm-Delivery
        $file = Join-Path $share "$($snapshot.name)\reborn-server.sqlite3"
        for ($i=0; $i -lt 30 -and !(Test-Path $file); $i++) { Start-Sleep 1 }
        if (!(Test-Path $file) -or (Get-FileHash $file).Hash -ne $snapshot.sha256) {throw 'SMB hash'}
        $root = Split-Path (Split-Path $cli)
        foreach ($path in @('Data\backup-policy.json','Logs\core.log','Logs\host.log')) {
            if ((Get-Content (Join-Path $root $path) -Raw).Contains($secret)) {throw 'Plaintext detected'}
        }
        Write-Output 'PASS Windows loopback SMB, persisted service credential and matching SHA-256'
    } finally {
        Set-TestDestination ''
        Remove-SmbShare -Name $id -Force
    }
} finally {
    Remove-LocalUser -Name $id
}
