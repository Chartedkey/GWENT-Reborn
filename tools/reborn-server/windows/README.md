# Reborn Server W1 · Windows x64

Экспериментальный комплект для синтетических данных. Служба работает в сеансе 0 без игры, Control Center, Mac, NAS и внешних подключений. Требуется Windows 10/11 x64 с обновлениями безопасности, права администратора и локальный SSD с NTFS для Program Files и ProgramData. Служба требует свободный адрес 127.0.0.1 на порту 18765. Не указывайте пути к игре и реальные данные.

## Установка

1. Скачайте артефакт Reborn-Server-W1-win-x64 успешного задания Windows SCM. Извлеките внешний архив Actions. Сравните SHA-256 внутреннего ZIP с SHA256SUMS и значением в журнале сборки. Комплект не подписан Authenticode. При расхождении остановитесь.
2. В PowerShell администратора из каталога с внутренним ZIP выполните команды ниже. Используйте новый пустой каталог распаковки. .NET и Python уже включены.
3. Команда install копирует файлы в Program Files и регистрирует отдельную службу RebornServerW1 с автоматическим типом запуска. Для первого запуска выполните start. После проверки закройте PowerShell.

~~~powershell
Get-FileHash .\Reborn-Server-W1-win-x64.zip -Algorithm SHA256
Expand-Archive .\Reborn-Server-W1-win-x64.zip .\W1
.\W1\RebornServer.exe install
$server = "$env:ProgramFiles\Reborn Server W1\RebornServer.exe"
& $server start
& $server status
& $server health
& $server probe
~~~

## Управление

В каждом новом окне PowerShell администратора определите переменную $server первой строкой. Доступ к CLI управления ограничен локальными администраторами. status сообщает состояние SCM, health проверяет чтение SQLite через GET /healthz только на loopback. probe проверяет канал управления, версию схемы и PID Python.

~~~powershell
$server = "$env:ProgramFiles\Reborn Server W1\RebornServer.exe"
& $server logs
& $server restart
& $server backup
& $server restore 'ИМЯ_СНИМКА_ИЗ_ПОЛЯ_name'
~~~

Команда restore принимает только имя из локального каталога snapshots. Восстановление всегда идёт в новый каталог Restored под именем снимка. Существующая база продолжает работать. Повторная запись в тот же каталог запрещена.

## Синтетический пример

Используйте отдельный тестовый компьютер. Профили появятся только по этим командам. Числовой local_id может совпадать у разных установок. Для повторной проверки сохраните значения id и UUID установок.

~~~powershell
$one = [guid]::NewGuid().ToString()
$two = [guid]::NewGuid().ToString()
$a = (& $server profile-create $one 42 'Windows Test' | ConvertFrom-Json).result
$b = (& $server profile-create $two 42 'Mac Test' | ConvertFrom-Json).result
$a
$b
$receipt = @{
  origin_id=$one
  match_id=[guid]::NewGuid().ToString()
  p1=$a.id
  p2=$b.id
  reporter=$a.id
  outcome=@{winner='p1'; rounds=@(2,1); reason='completed'}
}
$file = Join-Path $env:TEMP ("reborn-" + $receipt.match_id + ".json")
$receipt | ConvertTo-Json | Set-Content $file -Encoding UTF8
& $server receipt $file
$receipt.reporter = $b.id
$receipt | ConvertTo-Json | Set-Content $file -Encoding UTF8
& $server receipt $file
& $server receipt $file
& $server history $a.id
& $server profile-show $b.id
~~~

Ожидаются pending, agreed, agreed и одна партия. Противоречащая квитанция сохраняется со статусом conflicted. Начислений нет. Это локальный административный стенд, без сетевой авторизации игроков. При чтении Int64 из JSON используйте парсер с поддержкой целых 64-битных чисел.

## Файлы и копии

~~~text
%ProgramFiles%\Reborn Server W1\
  RebornServer.exe, библиотеки .NET, README.md, commit.txt
  python\                 встроенный CPython
  tools\reborn-server\    ядро и windows\core.py
  tools\                  общие помощники хранилища
%ProgramData%\RebornServerW1\
  reborn-server.sqlite3   рабочая база, возможны -wal и -shm
  service.lock            блокировка на время работы процесса
  host.log, core.log      журналы с ограничением размера
  snapshots\<имя>\        reborn-server.sqlite3 и manifest.json
  Restored\<имя>\         отдельная восстановленная база
  pre-migration\<имя>\    снимок перед обновлением существующей v1
~~~

Каталоги появляются по мере использования. База Foundation сохраняет application_id и user_version 1. Добавочная ревизия server_revision 1 вводит уникальность UUID матча независимо от источника. При повторе UUID у разных источников миграция откатывается без удаления истории. Неизвестные версии блокируют запуск.

Снимок SQLite online backup учитывает зафиксированные записи WAL. Перед публикацией проверяются формат, схема, размер, SHA-256, integrity_check и foreign_key_check. Ежедневный снимок делается при запуске и при смене даты UTC. При работающей службе проверка даты выполняется раз в минуту. Хранятся последние семь проверенных ежедневных и пять ручных копий. Предмиграционные и повреждённые копии отдельно от ротации. Копии на том же диске не защищают от отказа SSD. Перенос на SMB отсутствует.

## Перезагрузка и удаление

1. Сохраните ID, создайте ручную копию, закройте терминал. Перезагрузите тестовый ПК штатно.
2. После входа без команды start проверьте status (Running, Automatic), health, profile-show с сохранённым ID, history и logs. Сопоставьте время старта из host.log с системными событиями запуска и входа. Для проверки до входа задержите вход на несколько минут.
3. Для удаления регистрации службы используйте следующие команды.

~~~powershell
$server = "$env:ProgramFiles\Reborn Server W1\RebornServer.exe"
& $server stop
& $server uninstall
& $server status
~~~

uninstall сохраняет программу, журналы, данные и резервные копии. Чтобы зарегистрировать оставшийся комплект повторно, запустите install из установленного каталога. Поверх существующей программы комплект из другого каталога не устанавливается. При ошибке проверьте журналы и системный журнал Service Control Manager. После двух неожиданных завершений SCM использует задержки 5 и 15 секунд, затем требуется ручная проверка.
