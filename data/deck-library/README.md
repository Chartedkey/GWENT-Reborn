# Historical Meta Deck Library

Библиотека описывает колоды для GWENT Open Beta 0.9.24.3.432 и работает на Python 3.10+ без сторонних пакетов. Её читают отдельные инструменты проверки и экспорта. Активный ростер ИИ остаётся отдельным. Стенд headless-матчей использует экспорт DeckSpec с прежними контрольными ID по умолчанию.

## Данные

- `library.json` хранит 19 канонических идентификаторов архетипов, записи колод и три логических каталога. Каждый каталог ссылается на тот же `deck_id`, например `open7-53714`. Несколько составов одного архетипа могут иметь разные `deck_id` и общий `archetype_id`.
- `sources/open7/` и `sources/snapshot3/` содержат по одному побайтно сохранённому JSON на колоду. Поля `leader` и `cards` задают лидера, количества и порядок строк DeckSpec. `source.sha256` проверяет файл целиком. `ordered_sha256` проверяет компактный ASCII JSON вида `[rules_version, faction, leader_id, [[card_id, count], …]]`.
- `card-index.json` хранит только ID, фракцию, цвет и коллекционность карточек девяти колод, лидеров и двух одноимённых альтернатив. Это проекция проверенного локального `data_definitions`. SHA-256 исходных данных и проекции записаны в библиотеке. Новый ID требует пополнения индекса по данным той же версии.

Все девять колод доступны в `MetaDeckPresets` и `HistoricalMetaDecks`. В `AIStressTestDecks` остаются три контрольные колоды 53714, 53726 и 53718. Метки Nilfgaard Alchemy для 53714 и 53725 и Tempo Brouver для 53726 назначены по составу. Для 53718 поле `archetype_id` остаётся пустым.

## Проверка и экспорт

```sh
python3 -B data/deck-library/deck_library.py validate
python3 -B data/deck-library/deck_library.py validate --archive-dir /path/to/archive-html
python3 -B data/deck-library/deck_library.py export open7-53714
python3 -B -m unittest discover -s data/deck-library -v
```

Исторический статус `archive_matched` означает совпадение с архивным источником. Для GwentDB сверены названия, количества, цветовые группы, фракция и лидер. Страница 53725 содержит метку `Swap Update` и дату 13 октября 2018 года. Полная версия подтверждается отдельной проверкой на данных клиента. GwentDB показывает названия и группы, а соответствие игровым ID устанавливается по ростеру и каталогу клиента. Так, коллекционный Swallow `113310` отделён от альтернативы `201708`. Для Snapshot #3 сверены игровые ID, кратность, лидер и фракция непосредственно по HTML. В публикации от 27 июля 2018 года указан патч `0.9.24.3.432`. Порядок строк DeckSpec сохранён из ростера Gwent AI. [Аудит источников](https://github.com/Chartedkey/GWENT-Reborn/blob/92e5177/docs/research/BETA_DECK_AUDIT.md)

Валидатор сверяет архивную ссылку и контрольный хеш нормализованного DeckSpec. Для дополнительной проверки байтов архивов командой `--archive-dir` поместите в один локальный каталог снимок Snapshot #3 как `aretuza.html` и снимки GwentDB с именами соответствующих исходных JSON и расширением `.html`. Архивные HTML, игровые данные и изображения не входят в библиотеку.

Техническая проверка отдельно проверяет фракцию и тип лидера, коллекционность, нейтральные карты и карты своей фракции, 25–40 карт, до четырёх золотых и шести серебряных, по одной копии каждой золотой и серебряной карты и до трёх копий бронзовой. Неизвестный ID даёт статус `unverified`, если не найдено известное нарушение. Экспорт требует сохранённой целостности и технического статуса `valid`. Он выводит только `name`, `faction`, `leader` и `cards`, сохраняя исходные IDs и порядок. Ни одна команда не записывает данные в ростер.

Локально все шесть новых исходных файлов и все девять результатов экспорта прошли `GwentHost.Core --validate-decks` на клиентских данных 0.9.24.3.432. CI запускает независимый валидатор и тесты на Linux и Windows без клиента, запуска матчей или сборки игры. [Контракт DeckSpec](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/GwentAI/Practice/DeckSpec.cs) · [Проверка движком](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/GwentHost/DeckCheck.cs)

## Происхождение

Все исходные JSON взяты из `brittain9/gwent-ai` на коммите `a2fefd2eed67bb9e520f1ef74064e09691fb067f`. В `sources/` приложены исходные PolyForm Noncommercial 1.0.0 и уведомление автора. Архивные ссылки и SHA-256 каждого снимка хранятся в `library.json`. [Реестр источников Gwent AI](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/SOURCES.md)


## Пополнение 4B-1D

| ID | Архетип | Фракция | Лидер | Карт | Исторический источник | Проверка клиента |
| --- | --- | --- | --- | ---: | --- | --- |
| `open7-53725` | Nilfgaard Alchemy | Nilfgaard | Jan Calveit `200164` | 27 | [Open #7, GwentDB, kacper322](https://web.archive.org/web/20190113150715/https://www.gwentdb.com/decks/53725-kacper322s-nilfgaard-gwent-open-7) | DeckValidator и DeckSpec прошли |
| `snapshot3-monsters-nekker-consume` | Consume / Nekkers | Monsters | Arachas Queen `201743` | 25 | Snapshot #3 | DeckValidator и DeckSpec прошли |
| `snapshot3-nilfgaard-spies` | Emhyr Spies | Nilfgaard | Emhyr var Emreis `200162` | 25 | Snapshot #3 | DeckValidator и DeckSpec прошли |
| `snapshot3-northernrealms-foltest-40` | 40-Card Foltest | Northern Realms | King Foltest `200168` | 40 | Snapshot #3 | DeckValidator и DeckSpec прошли |
| `snapshot3-scoiatael-dwarfs` | Scoia’tael Dwarves | Scoia’tael | Eithné `200166` | 25 | Snapshot #3 | DeckValidator и DeckSpec прошли |
| `snapshot3-skellige-veterans` | Veterans | Skellige | Crach an Craite `200160` | 25 | Snapshot #3 | DeckValidator и DeckSpec прошли |

Добавлено 69 ID в проекцию `Templates.xml` из того же `data_definitions`, что использовался для контрольных колод. В индексе теперь 114 записей. Составы, лидеры, ID, кратность, порядок и исходные байты JSON сохранены. [Архив Team Aretuza / Team Nova Snapshot #3](https://web.archive.org/web/20180820172642id_/http://teamaretuza.com/meta-snapshot/)

Без подтверждённой записи в библиотеке остаются Savage Bear Skellige, Skellige Greatswords, Dagon, Imlerith: Sabbath, Henselt Machines, Radovid Armor, Discard Bran, Axemen, Spell’tael, Mulligan Francesca, Reveal и Shupe. Для них этот этап не устанавливает статус архивного и технического подтверждения.
