param([Parameter(Mandatory)][string]$Core)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $Core).Parent.Parent.Parent.FullName
$update = Join-Path (Get-Location) 'artifacts/candidate/update'
$hashes = @{}
Get-Content -LiteralPath (Join-Path $update 'UPDATE-SHA256SUMS') | ForEach-Object {
  $sha, $name = $_ -split '  ', 2
  if ((Get-FileHash -LiteralPath (Join-Path $update $name)).Hash -ne $sha) {
    throw "Candidate package hash mismatch: $name"
  }
  $hashes[$name] = $sha
  Write-Host "Candidate SHA-256 $sha  $name"
}
$baseZip = Join-Path (Get-Location) 'artifacts/base/GWENT-Reborn-Storage-B2-Windows-x64.zip'
Write-Host "Base SHA-256 $((Get-FileHash -LiteralPath $baseZip).Hash.ToLowerInvariant())"
$arguments = @('--storage-b2', $root, $update, $hashes['REBORN-STORAGE-UPDATE.json'],
  $hashes['GWENT-Reborn-Storage-Windows-x64.zip'])
$vhd = Join-Path $env:RUNNER_TEMP 'reborn-storage-b2.vhdx'
$diskpart = Join-Path $env:RUNNER_TEMP 'reborn-storage-b2-diskpart.txt'
$letter = $null
try {
  $letter = 'R','S','T','U','V','W','X','Y','Z' | Where-Object { !(Get-PSDrive $_ -ErrorAction SilentlyContinue) } | Select-Object -First 1
  if ($letter) {
    @(
      "create vdisk file=`"$vhd`" maximum=4096 type=expandable",
      "select vdisk file=`"$vhd`"",
      'attach vdisk',
      'create partition primary',
      'format fs=ntfs quick label=RebornTest',
      "assign letter=$letter"
    ) | Set-Content -LiteralPath $diskpart -Encoding ascii
    & diskpart.exe /s $diskpart | Out-Host
    $volume = Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue
    if ($volume -and $volume.FileSystem -eq 'NTFS' -and $volume.FileSystemLabel -eq 'RebornTest') {
      $arguments += "${letter}:\GWENT Reborn перенос"
    } else {
      Write-Warning 'The hosted VM did not expose a second NTFS volume. Cross-volume relocation was skipped.'
    }
  }
  dotnet run --project Tests/Tests.csproj -c Release -- @arguments
  if ($LASTEXITCODE -ne 0) { throw 'Storage B.2 integration tests failed.' }
}
finally {
  if (Test-Path -LiteralPath $vhd) {
    @("select vdisk file=`"$vhd`"", 'detach vdisk') | Set-Content -LiteralPath $diskpart -Encoding ascii
    & diskpart.exe /s $diskpart | Out-Host
  }
}
