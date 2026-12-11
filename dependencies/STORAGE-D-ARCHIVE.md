# Личный архив опубликованных версий Storage D

Архив включает Windows `v0.3.3-test.6` и macOS `mac-v0.1.8-test.7` вместе с ранее принятыми установщиками. Эта инструкция использует реестр из ветки документации. Реестры, встроенные в проверенные установщики, остались на момент сборки. Обновлённый реестр добавляет архивные записи о выпусках, поэтому пересобирать лаунчеры не требуется.

Пакеты тестовые. Успешная проверка поставки через GitHub Releases не заменяет игровой тест и проверку восстановления на пользовательских машинах.

## 1. Соберите полный архив при доступной сети

1. Выберите папку вне действующих установок. На переносном диске используйте файловую систему с поддержкой крупных файлов и сохраните достаточно места для клиентского ZIP, установщиков и инструментов. Используйте один каталог `GWENT Reborn Archive` для обеих платформ.
2. Получите эту ветку с документацией и теги обеих версий. Для архивных команд нужны Git и Python 3.11 или выше. Сохраните локально актуальные `dependencies/registry.json` и `tools/{dependency_archive,archive_source,audit_preservation}.py`.
3. Импортируйте имеющиеся файлы из перечня ниже через «Хранилище» либо через команду `import`. Папка с файлами должна содержать исходные имена из реестра. Повторите импорт отдельно для каждой платформы, если файлы хранятся на разных машинах.
4. Запустите обе команды `collect` с одинаковым местом назначения и `--full`. Они сохраняют проверенные установщики, runtime, сборочные пакеты Python и NuGet, SDK, исходники сторонних компонентов и закреплённые версии Actions. Существующие архивы с совпадающими хешами используются повторно. Ошибки сохраняются в отчёте. Добавьте локально отсутствующие файлы и повторите команду.
5. Снимите исходники опубликованных тегов. `archive_source.py` сохраняет исходные файлы коммита, JSON с тегом, Git SHA, SHA-256 и сведения об исходных подмодулях. У обеих зафиксированных ревизий нет gitlink. Внешние подмодули DXMT сохраните как отдельные архивы из реестра.
6. Добавьте оригинальный ZIP только явной командой `export-original`. Отдельно скопируйте документацию и инструменты архивации в `Registry`. Храните весь архив в личной папке. Профили и прогресс из установленной игры в него не включаются.

Откройте терминал в каталоге этой ветки. Замените примеры путей на фактические. Если обе платформы работают с одним внешним диском, выполните команды последовательно.

```text
git fetch origin tag v0.3.3-test.6 tag mac-v0.1.8-test.7
python dependencies/storage_d_export.py "GWENT Reborn Archive"
python tools/dependency_archive.py --registry dependencies/registry.json --platform windows --root "Папка Windows" import "Папка с ZIP и DLL"
python tools/dependency_archive.py --registry dependencies/registry.json --platform macos --root "Папка macOS" import "Папка с архивами Wine"
python tools/dependency_archive.py --registry dependencies/registry.json --platform windows --root "Папка Windows" --log "windows-archive.log" --full collect "GWENT Reborn Archive"
python tools/dependency_archive.py --registry dependencies/registry.json --platform macos --root "Папка macOS" --log "macos-archive.log" --full collect "GWENT Reborn Archive"
python tools/archive_source.py --repo . --platform windows --ref refs/tags/v0.3.3-test.6 "GWENT Reborn Archive"
python tools/archive_source.py --repo . --platform macos --ref refs/tags/mac-v0.1.8-test.7 "GWENT Reborn Archive"
python tools/dependency_archive.py --registry dependencies/registry.json --platform windows --root "Папка Windows" export-original "GWENT Reborn Archive" --original "Путь к оригинальному ZIP"
```

`collect-local` вместо `collect` формирует экспорт из уже имеющихся файлов без сетевых обращений. Для проверки внешних зависимостей доступны `python tools/audit_preservation.py dependencies/registry.json` и флаг `--redownload`. Проверку ОС, MSVC, Windows SDK, Xcode, Rosetta, системного доверия и GitHub Actions выполняйте отдельно. Наличие архивов инструментов разработки само по себе не подтверждает полностью автономную пересборку.

## 2. Восстановите игру автономно в отдельной тестовой папке

1. Заранее подготовьте подходящую ОС, а на Apple Silicon с macOS 15+ установите Rosetta штатными средствами, пока сеть доступна. Подготовьте личный архив и проверьте наличие оригинального клиента и локальных файлов в таблице ниже. Сверьте хеш установщика из реестра с `Get-FileHash -Algorithm SHA256` в PowerShell или `shasum -a 256` на macOS.
2. Закройте действующую игру. Оставьте её папку и базы без изменений. Отключите доступ тестовой машины к интернету перед началом восстановления. Локальный loopback оставьте доступным. Системные средства защиты продолжают работать штатно.
3. Распакуйте установщик соответствующей платформы в новую пустую папку. На macOS сохраняйте весь каталог `GWENT Reborn` вокруг подписанного `.app`. Запустите лаунчер из новой папки. При запросе миграции выберите продолжение с чистой установкой.
4. В «Хранилище» выберите **«Импортировать зависимости»** и укажите папку `GWENT Reborn Archive`. Вариант с командной строкой ниже выполняет только проверенный локальный импорт. Для Windows подготовьте `UnityPlayerP.dll`. Локальный runtime уже входит в установщик. Для macOS подготовьте `gwent-ai-v0.5.0.zip`, `MelonLoader.x64.zip`, `UnityPlayerP.dll`, `wine-stable-11.0_1-macos-x64.tar.xz`, `dxvk-macOS-async-v1.10.3-20230507-repack.tar.gz`, `uv-aarch64-apple-darwin.tar.gz` и колесо `websockets-15.0.1-cp312-cp312-macosx_11_0_arm64.whl`. Для проверки DXMT добавьте также `WS12WineSikarugir10.0_8.tar.xz`, `Template-1.0.26.tar.xz` и `dxmt-v0.81.tar.gz`.
5. Укажите оригинальный клиент из `Original` через штатный диалог импорта игры. Подготовьте тестовую установку. Для первой проверки macOS выберите DXVK. DXMT проверяйте после импорта его полного набора. Создайте тестовый профиль. Проверьте запуск, Practice, Casual и повторный вход с сохранением данных.
6. При отсутствии файла остановите подготовку, посмотрите точное имя в журнале «Хранилища» и добавьте проверенный файл из архива. «Скачать недостающие файлы» оставьте для подключения к сети. Автономное восстановление может вызвать штатную проверку обновлений, которая не получит ответа при отключённом интернете. Игровую установку из другой папки для заполнения пробелов не используйте.

```text
python tools/dependency_archive.py --registry dependencies/registry.json --platform windows --root "Новая папка Windows/GWENT Reborn" import "GWENT Reborn Archive"
python tools/dependency_archive.py --registry dependencies/registry.json --platform macos --root "Новая папка macOS/GWENT Reborn" import "GWENT Reborn Archive"
```

## 3. Файлы вне публичного зеркала

Здесь перечислены закреплённые файлы, для которых архиватору нужен оригинальный источник либо ваша копия. Содержимое вашего личного диска не проверялось. В колонке «Назначение» отмечено, что нужно игре и что требуется для полного архива разработки.

| Файл и прямая ссылка | Байт | SHA-256 | Назначение |
|---|---:|---|---|
| [fmod_toolkit-0.1.3-cp38-abi3.abi3t-win_amd64.whl](https://files.pythonhosted.org/packages/d2/3d/0bc89ec60114514bae299c589ebece9b46361e6f6b64d521f905a029b855/fmod_toolkit-0.1.3-cp38-abi3.abi3t-win_amd64.whl) | 795,709 | `a56432c291d0cfbf9e88dcb94e144bc9f244672590871398f8e1891d5d6f3c2e` | Сборка Windows runtime, колесо есть внутри готового runtime |
| [typetreegeneratorapi-0.0.10-cp36-abi3-win_amd64.whl](https://files.pythonhosted.org/packages/ed/bc/f911995cae93fa8fd882a677f6bc304965db6f066bbabdee6e761762d512/typetreegeneratorapi-0.0.10-cp36-abi3-win_amd64.whl) | 7,859,632 | `e96003e973c8d52d221b4ae50f377bcaf7538f2098e437d5383a1b7f13fa72ba` | Сборка Windows runtime, колесо есть внутри готового runtime |
| [UnityPlayerP.dll](https://security-patches.unity.com/bc0977e0-21a9-4f6e-9414-4f44b242110a/winplayers/9a4698ca96b3035c16bd3f2ec27880782d21d0bd/UnityPlayerP.dll) | 22,307,248 | `9af1cd57294d0435213661096aab7c50b6ff19ea64a95cec24045e731d9cb817` | Подготовка Windows и macOS |
| [UnityApplicationPatcher-1.3.3-Win.zip](https://security-patches.unity.com/bc0977e0-21a9-4f6e-9414-4f44b242110a/unity-patcher/UnityApplicationPatcher-1.3.3-Win.zip) | 142,083,339 | `89bad7cd814804393926d2e29aa54df897c16482a02eba7af58046524e958aca` | Разработка и проверка исправления Unity |
| [WS12WineSikarugir10.0_8.tar.xz](https://github.com/Sikarugir-App/Engines/releases/download/v1.0/WS12WineSikarugir10.0_8.tar.xz) | 166,321,980 | `2a6bcf2a3bf13cddf825599b6bc1e3659cbf71e1282c6d77141a92f6ac8d4c68` | DXMT |
| [Template-1.0.26.tar.xz](https://github.com/Sikarugir-App/Template/releases/download/v1.0/Template-1.0.26.tar.xz) | 96,202,912 | `547ae98121ca80ce1c259eff44c4365d62c915ac47d5453e9480ef1f3f51eb9f` | DXMT, требуется локальная копия |
| [wine-stable-11.0_1-macos-x64.tar.xz](https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.0_1/wine-stable-11.0_1-macos-x64.tar.xz) | 185,303,032 | `b50dc50ec7f41d58b115a6b685d4d1315ba3c797bd3aa0f49213f2703cb82388` | Подготовка macOS и DXVK |
| [gwent-0.9.24.3.432.zip](https://archive.org/download/gwent-0.9.24.3.432/Gwent%200.9.24.3.432.zip) | 2,428,834,206 | `145cb314466fae0c8db0347875d2468f20d8281c3cee0fcdbe32758aee1235ff` | Оригинальный клиент, личная копия |
| [dotnet-sdk-10.0.404-win-x64.zip](https://builds.dotnet.microsoft.com/dotnet/Sdk/10.0.404/dotnet-sdk-10.0.404-win-x64.zip) | 303,618,098 | `f94f02eb8451605a893164bbd9c14e7f00ac8914c370c322822e6ac91b106bcc` | Сборка Windows |
| [nvapi-d08488fcc82eef313b0464db37d2955709691e94.tar.gz](https://codeload.github.com/NVIDIA/nvapi/tar.gz/d08488fcc82eef313b0464db37d2955709691e94) | 6,878,595 | `436936c965f711f743c8606cb7c2621736cecf41e0fd6557555b2f1903b0350f` | Исходники DXMT, NVAPI |
| [mingw-directx-headers-9df86f2341616ef1888ae59919feaa6d4fad693d.tar.gz](https://codeload.github.com/misyltoad/mingw-directx-headers/tar.gz/9df86f2341616ef1888ae59919feaa6d4fad693d) | 473,287 | `9c1b8bbfd2d6c758fac4d93c2808a46bc1eee429fe656b4f21b29e02615aa8aa` | Исходники DXMT, DirectX Headers |

Оригинальная ссылка на Template приведена для сверки происхождения. Выпуск этого файла отсутствовал в публичном источнике. Используйте ранее сохранённый локальный файл с указанными размером и SHA-256.
