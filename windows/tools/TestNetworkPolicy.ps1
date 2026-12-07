param([Parameter(Mandatory)][string]$Package)
$ErrorActionPreference = 'Stop'
$user = 'RebornWfp' + [guid]::NewGuid().ToString('N').Substring(0,8)
$password = ConvertTo-SecureString ('R!8' + [guid]::NewGuid().ToString('N')) -AsPlainText -Force
$python = (Resolve-Path "$Package/runtime/python/python.exe").Path
$helper = (Resolve-Path "$Package/RebornNetwork.exe").Path
$probe = (Resolve-Path "$PSScriptRoot/TestNetworkPolicy.py").Path
$address = Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred |
  Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.IPAddress -notmatch '^169\.254\.' } |
  Select-Object -First 1 -ExpandProperty IPAddress
if (!$address) { throw 'Non-loopback fixture address unavailable.' }
$logDir = Join-Path $env:PUBLIC $user
New-Item -ItemType Directory -Path $logDir | Out-Null
function Invoke-Probe($Mode) {
  $stdout = Join-Path $logDir "$Mode.out"
  $stderr = Join-Path $logDir "$Mode.err"
  $options = @{
    FilePath = $python
    ArgumentList = ('-B "{0}" "{1}" {2} {3}' -f $probe, $helper, $Mode, $address)
    Credential = $credential
    LoadUserProfile = $true
    PassThru = $true
    RedirectStandardOutput = $stdout
    RedirectStandardError = $stderr
  }
  $process = Start-Process @options
  if (!$process.WaitForExit(30000)) { $process.Kill(); throw "Probe $Mode timed out." }
  Get-Content $stdout, $stderr
  if ($process.ExitCode -ne 0) { throw "Probe $Mode failed: $($process.ExitCode)." }
}
$installed = $false
try {
  $account = New-LocalUser -Name $user -Password $password
  Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $account
  $credential = [PSCredential]::new("$env:COMPUTERNAME\$user", $password)
  Invoke-Probe unrestricted
  & $helper install $account.SID.Value
  if ($LASTEXITCODE) { throw 'WFP setup failed.' }
  $installed = $true
  Invoke-Probe restricted
  & $python -B $probe $helper unrestricted $address
  if ($LASTEXITCODE) { throw 'Control account lost connectivity.' }
  & $helper remove
  if ($LASTEXITCODE) { throw 'WFP removal failed.' }
  $installed = $false
  Invoke-Probe restored
}
finally {
  if ($installed) { & $helper remove }
  if (Get-LocalUser -Name $user -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $user }
  Remove-Item -LiteralPath $logDir -Recurse -Force
}
