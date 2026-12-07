#Requires -RunAsAdministrator
param(
  [Parameter(Mandatory)][ValidateSet('Create','Install','Remove')][string]$Action,
  [ValidatePattern('^RebornGame(-[A-Za-z0-9]{1,8})?$')][string]$Account = 'RebornGame'
)
$ErrorActionPreference = 'Stop'
$helper = Join-Path $PSScriptRoot 'RebornNetwork.exe'
if ($Action -eq 'Create') {
  if (Get-LocalUser -Name $Account -ErrorAction SilentlyContinue) { throw 'Account already exists.' }
  $password = Read-Host "Password for $Account" -AsSecureString
  $user = New-LocalUser -Name $Account -Password $password -Description 'Dedicated standard account for GWENT Reborn'
  Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $user
  Write-Host "Sign in as $Account and prepare the game before installing the network policy."
  exit
}
if ($Action -eq 'Install') {
  $user = Get-LocalUser -Name $Account
  if (Get-LocalGroupMember -SID 'S-1-5-32-544' | Where-Object SID -eq $user.SID) {
    throw 'The target account must not be an administrator.'
  }
  & $helper install $user.SID.Value
}
else {
  $answer = Read-Host 'Sign out of the game account first. Type REMOVE to remove its WFP policy'
  if ($answer -cne 'REMOVE') { throw 'Removal cancelled.' }
  & $helper remove
}
if ($LASTEXITCODE -ne 0) { throw 'The WFP transaction did not complete.' }
