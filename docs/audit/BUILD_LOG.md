# Журнал сборки и практических проверок

Среда Codex Cloud, Debian GNU/Linux 13 x86-64, .NET SDK 3.1.426, runtime 3.1.32, локальные OpenSSL 1.1 и ICU 67. SDK для Linux получен с builds.dotnet.microsoft.com и проверен SHA-512 из метаданных Microsoft. Пакеты совместимости извлекались локально из подписанного репозитория Debian Bullseye. Использована конфигурация OpenSSL 1.1 из пакета `openssl/bullseye`; системная конфигурация OpenSSL 3 приводила к `module_run:unknown module name` при NuGet restore. Код LegacyGwent оставался без изменений. Ни Unity, ни HTTP-сервер, ни MongoDB не запускались. Не использовались релизные EXE, игровые серверы или файлы игрового клиента.

## Повторение в настроенной среде

Команды выполняются в Bash. Для Ubuntu/Debian с рабочим SDK 3.1 и штатными библиотеками совместимости подключение облачного `activate.sh` заменяется активацией этого SDK. На современной Debian настройки совместимости описаны в конфигурации облачной среды. Старый runtime используется для изолированных проб.

```bash
set -euo pipefail
source /workspace/gwent-audit-tools/activate.sh
dotnet --version
audit_docs=/workspace/GWENT-Reborn/docs/audit
audit_dir=$(mktemp -d)
url=https://github.com/LegacyGwent/LegacyGwent.git
master_sha=3740a7750f8f083286eaa76e1cf0fbfb0215f916
diy_sha=bb5946f5679023ba1a4e0b52adcf9bc6db81243e
tag_sha=3fbbc738cce8d609ef12c5b66c98c36ba6c196e3
git ls-remote "$url" refs/heads/master refs/heads/diy refs/tags/v2.1.10

fetch_source() {
  local checkout=$1 sha=$2
  git init -q "$checkout"
  git -C "$checkout" remote add origin "$url"
  git -C "$checkout" config remote.origin.promisor true
  git -C "$checkout" config remote.origin.partialclonefilter blob:none
  git -C "$checkout" fetch --no-tags --depth=1 --filter=blob:none origin "$sha"
  git -C "$checkout" sparse-checkout set --no-cone '/src/Cynthia.Card/' '/src/LegacyGwent/'
  git -C "$checkout" checkout --detach FETCH_HEAD
  test "$(git -C "$checkout" rev-parse HEAD)" = "$sha"
}
fetch_source "$audit_dir/master" "$master_sha"
fetch_source "$audit_dir/diy" "$diy_sha"
git -C "$audit_dir/diy" fetch --no-tags --depth=1 --filter=blob:none origin "$tag_sha"
for ref in HEAD FETCH_HEAD; do
  git -C "$audit_dir/diy" ls-tree "$ref" src/Cynthia.Card/src/Cynthia.Card.AI \
    src/Cynthia.Card/src/Cynthia.Card.Common/GwentGame/GwentMap.cs
done

(
  cd "$audit_dir/master"
  dotnet build src/LegacyGwent/LegacyGwent.sln --no-incremental --nologo -m:2 2>&1 | tee "$audit_dir/core.log"
  dotnet build src/Cynthia.Card/Cynthia.Card.sln --no-incremental --nologo -m:2 2>&1 | tee "$audit_dir/server.log"
  { sleep 2; printf '\n'; } |
    dotnet src/LegacyGwent/test/LegacyGwent.ConsoleTester/bin/Debug/netcoreapp3.0/LegacyGwent.ConsoleTester.dll |
    tee "$audit_dir/pipeline.log"
  test "$(cat "$audit_dir/pipeline.log")" = $'这是任务A\n这是任务B,追加到任务A后面'
)

run_probe() (
  local ref=$1 source=$2
  mkdir "$audit_dir/probe-$ref"
  cd "$audit_dir/probe-$ref"
  cp "$audit_docs/tools/$source.cs" Program.cs
  cat > audit.csproj <<PROJECT
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>netcoreapp3.1</TargetFramework>
    <OutputType>Exe</OutputType>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="$audit_dir/$ref/src/Cynthia.Card/src/Cynthia.Card.Server/Cynthia.Card.Server.csproj" />
  </ItemGroup>
</Project>
PROJECT
  dotnet build --nologo 2>&1 | tee "$audit_dir/$ref-probe-build.log"
  dotnet run --no-build -- registry > "$audit_dir/$ref.tsv"
  timeout 60s dotnet run --no-build 2>&1 | tee "$audit_dir/$ref-probe.log"
)
run_probe master Master
run_probe diy Diy
python3 "$audit_docs/tools/card_coverage.py" "$audit_dir/master" "$audit_dir/diy" \
  "$audit_dir/master.tsv" "$audit_dir/diy.tsv" "$audit_dir/CARD_COVERAGE.csv"
cmp "$audit_dir/CARD_COVERAGE.csv" "$audit_docs/CARD_COVERAGE.csv"
```

## Выдержки из запусков

```text
.NET Core SDK 3.1.426
LegacyGwent.Core -> .../bin/Debug/netstandard2.1/LegacyGwent.Core.dll
LegacyGwent.Core -> .../bin/Debug/netstandard2.0/LegacyGwent.Core.dll
LegacyGwent.ConsoleTester -> .../bin/Debug/netcoreapp3.0/LegacyGwent.ConsoleTester.dll
Build succeeded.
    12 Warning(s)  [CS8632]
    0 Error(s)

Cynthia.Card.Server -> .../bin/Debug/netcoreapp3.0/Cynthia.Card.Server.dll
ConsoleTest -> .../bin/Debug/netcoreapp3.0/ConsoleTest.dll
Build succeeded.
    0 Warning(s)
    0 Error(s)

这是任务A
这是任务B,追加到任务A后面

AUDIT: blue=play 2 [15,15,0]; red=pass 0 [0,0,0]; rounds=2
AUDIT: hand projection passed for both seats and explicit reveal
AUDIT: conceal and Frost passed, points 15->13

AUDIT: player projections hid both hands; spectator projection exposed both hands
DECK: GeraltNovaAI 12032 12004,12032
DECK: ReaverHunterAI 44021 44021
AUDIT: blue=1 [164,45,15]; red=2 [159,102,74]; rounds=3
```

Первая сборка diy выдала предупреждения CS1998, CS0649 и RZ10012, а стенд завершился с кодом 0. Проба master использует повторяющиеся карты в искусственной колоде напрямую через конструктор, минуя проверку матчмейкинга. Она проверяет игровой цикл и состояние, но не валидность колоды. Цвет места и счёт DIY зависят от случайности. В master первая версия стенда с базовым `Player` завершилась `InvalidCastException` в `GwentServerGame.ReceiveAsync:1578`. Итоговая проба использует реальный `ClientPlayer` и заглушку возвращаемых задач SignalR.

## Ограничения

- Полный LAN, Unity, MongoDB, лидерские эффекты, широкий каталог эффектов и сетевые проверки авторизации не прогонялись. Для них нужны отдельные пробы с локальным транспортом и, при необходимости, разрешёнными временными материалами и локальной базой.
- Сборка не подтверждает историческое поведение. Архив GWENT.ONE вернул `curl: (56) CONNECT tunnel failed, response 403`. Для продолжения исторической сверки нужна разблокировка `gwent.one` или разрешённая выгрузка версии 0.9.24.3.432. Метод описан в [LEGACY_AUDIT.md](LEGACY_AUDIT.md).
- Сводка стенда завершения матча использует структурированный `GameResult`. Демонстрация очереди задач выполнена отдельно, а пустая точка входа master `ConsoleTest` не засчитана как тест.
