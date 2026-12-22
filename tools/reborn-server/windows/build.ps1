$ErrorActionPreference = 'Stop'
$kit = Join-Path $env:RUNNER_TEMP 'W1-Publish'
$python = Join-Path $env:RUNNER_TEMP 'embedded.zip'
$entry = (Get-Content dependencies/registry.json -Raw | ConvertFrom-Json).components |
    Where-Object id -eq 'cpython-embed-win'
curl.exe -fsSL --retry 2 --proto '=https' --proto-redir '=https' $entry.target_url -o $python
if ($LASTEXITCODE -or (Get-FileHash $python).Hash -ne $entry.sha256 -or
    (Get-Item $python).Length -ne $entry.size_bytes) { throw 'Embedded Python mismatch' }
dotnet publish "$PSScriptRoot/RebornServer.csproj" -c Release -r win-x64 --self-contained true -o $kit
if ($LASTEXITCODE) { throw 'Windows host build failed' }
Expand-Archive -LiteralPath $python -DestinationPath "$kit/python"
$server = "$kit/tools/reborn-server"
New-Item -ItemType Directory -Path "$server/windows" -Force | Out-Null
Copy-Item tools/profile_contract.py,tools/storage_maintenance.py,tools/dependency_archive.py "$kit/tools/"
# Only short public titles and template IDs are used offline by the panel.
$cards = Join-Path $env:RUNNER_TEMP 'reborn-archive-0924.json'
curl.exe -fsSL --retry 2 --proto '=https' --proto-redir '=https' 'https://raw.githubusercontent.com/GwentCommunityDevelopers/gwent-data-release/d8c6bd32eef53476a226a91772e47c9c34136b70/cards.json' -o $cards
if ($LASTEXITCODE) { throw 'Archive unavailable' }
python -B "$PSScriptRoot/card_names.py" $cards "$server/card-names.json"
if ($LASTEXITCODE) { throw 'Card index error' }
Copy-Item tools/reborn-server/profile_recovery.py,tools/reborn-server/profile_data.py,tools/reborn-server/store.py,tools/reborn-server/server.py,tools/reborn-server/backups.py $server
Copy-Item "$PSScriptRoot/core.py","$PSScriptRoot/match_history.py","$PSScriptRoot/vault.py","$PSScriptRoot/recovery.py" "$server/windows/"
Copy-Item -Recurse "$PSScriptRoot/w4" "$server/windows/w4"
Copy-Item "$PSScriptRoot/README.md" $kit
$env:GITHUB_SHA | Set-Content "$kit/commit.txt" -Encoding ascii
New-Item -ItemType Directory -Path artifacts | Out-Null
$name = 'Reborn-Server-W1-win-x64.zip'
[System.IO.Compression.ZipFile]::CreateFromDirectory($kit, (Join-Path $pwd "artifacts/$name"))
$digest = (Get-FileHash "artifacts/$name").Hash.ToLowerInvariant()
"$digest  $name" | Tee-Object -FilePath artifacts/SHA256SUMS
(Get-Item "artifacts/$name").Length
Expand-Archive -LiteralPath "artifacts/$name" -DestinationPath "$env:RUNNER_TEMP/Сервер W1"
