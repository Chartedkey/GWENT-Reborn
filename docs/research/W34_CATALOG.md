# W3.4 · Исторические колоды в лаунчере

**Тестовый выпуск от 20 декабря 2026 года.** [План проекта](../../PROJECT.md) · [Исследование и архивные страницы](LATE_OPEN_BETA_META.md) · [Три варианта с Имлерихом](#чудовища)

В W3.4 доступны **78 составов пяти фракций**. Сюда вошли все девять колод W3.3. Каталог предназначен для просмотра. Получение карт и выбор стартовой колоды для профиля обсудим при проектировании прогрессии.

## Как выбрать колоду

Сначала выберите фракцию и категорию. Для «Всех фракций» и «Всех колод» в основном списке будет 51 позиция. У 13 из них несколько вариантов. Например, у «Алхимии» их восемь. Второй список справа переключает составы внутри группы. При смене фильтра остаются только подходящие варианты. Для некоторых сочетаний пока нет составов, например для турнирных колод Скеллиге.

В категории «Метовые» собраны 35 списков Snapshot №3, в «Турнирных» — девять с Open №7, в «Авторских» — ещё 34 из GwentDB. Среди них отмечены 19 необычных колод и десять рекомендаций. «Стартовые» показывают десять кандидатов для будущей выдачи. Категории пересекаются.

### Две рекомендации на фракцию

| Фракция | С чего начать | Что попробовать дальше | Snapshot №3 | Open №7 | Сообщество | Всего |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| [Чудовища](#чудовища) | Завещания | Имлерих: Шабаш и Лунный свет | 9 | 0 | 3 | **12** |
| [Скеллиге](#скеллиге) | Мечники | Ветераны | 6 | 0 | 7 | **13** |
| [Королевства Севера](#королевства-севера) | Темерцы Фольтеста | Машины | 7 | 0 | 4 | **11** |
| [Скоя’таэли](#скоятаэли) | Брувер и Лавк | Эитнэ и Казнь | 7 | 1 | 6 | **14** |
| [Нильфгаард](#нильфгаард) | Солдаты | Алхимия | 6 | 8 | 14 | **28** |
| **Все фракции** | | | **35** | **9** | **34** | **78** |

«Имлерих: Шабаш» (201781) встречается в трёх полных составах. **Шепчущий холм** ближе всего к идее сохранения Имлериха между раундами. **Эредин с дуэлями** использует мороз и троллей. В авторском **Dampfschiff** второй план строится на драккарах. Вариант Дагона у Adzikov упомянут в [отчёте Open №7](https://masters.playgwent.com/en/news/23423/gwent-open-7-after-the-storm). Для него пока нет полного списка карт.

### Когда разница всего в одной карте

В таблице учтены все пары одинакового размера с одним лидером, где отличается только один экземпляр. Слева и справа указаны карты на заменяемом месте.

| Состав А | Карта А | Состав Б | Карта Б |
| --- | --- | --- | --- |
| Алхимия с Лютиком · 49493 | Лютик: поэт | Алхимия · Snapshot | Кагыр аэп Кеаллах |
| Лавк и ведьмы · 50663 | Коратская жара | Дагон и Лавк · Snapshot | Лютик: поэт |
| Алхимия · Adzikov · 53714 | Ласточка | Алхимия · kams134 · 53732 | Мардрём |
| Алхимия · Adzikov · 53714 | Свирс | Алхимия · Snapshot | Страж |
| Солдаты · GameKingAT · 53723 | Притирка | Солдаты · TailBot · 53743 | Мардрём |
| Алхимия · Nujwk · 53733 | Микель из Лисьих Ям | Алхимия · Snapshot | Плотва |
| Солдаты · radu.andrada · 53737 | Круг призыва | Солдаты · Snapshot | Вангемар |
| Темп на вскрытии · 53783 | Огненный скорпион | Темповый Кальвейт · Snapshot | Медик из Виковаро |

## Как читать список

Нажмите на название, чтобы открыть полный состав с лидером, ID и количеством карт. **◆** обозначает колоды из W3.3. **★** отмечает редакторские рекомендации для знакомства с разными механиками. Метка **Старт** означает кандидата на стартовую выдачу, **Необычная** — колоду с нетипичной механикой. Подсказки напоминают ключевую связку. Имена авторских сборок адаптированы для русского меню.

Оценки Tier относятся только к [обзору Team Aretuza и Team Nova от 27 июля 2018 года](https://web.archive.org/web/20180820172642id_/http://teamaretuza.com/meta-snapshot/). У остальных указан турнир или номер публикации GwentDB. Заявления авторов о проценте побед не используем как статистику.

## Чудовища

| Сборка | Лидер | Карт | Источник | Подсказка |
| --- | --- | ---: | --- | --- |
| [Поглощение с накерами](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-nekker-consume.json) ◆ · **Старт** | Королева главоглазов | 25 | Snapshot · High Tier 2 | Скопируйте накеров до того, как начнёте их поедать. Следите, сколько замен осталось в колоде. |
| [Завещания](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-deathwish.json) ★ · **Старт** | Дагон | 25 | Snapshot · High Tier 2 | Циклоп позволяет самому выбрать момент, когда сработает завещание, и заодно ударить по противнику. |
| [Лунный свет](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-moonlight.json) | Дагон | 25 | Snapshot · Low Tier 2 | Совместите выход волколаков с Полной луной. Сирены сыграют Лунный свет из колоды. |
| [Имлерих: Шабаш и Лунный свет](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-sabbath.json) ★ · **Необычная** | Шепчущий холм | 25 | Snapshot · Tier 3 | Проверьте, переживёт ли Имлерих первую дуэль. Стойкость поможет сохранить его на следующий раунд. |
| [Дуэли Эредина](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-eredin-duels.json) · **Необычная** | Эредин Бреакк Глас | 25 | Snapshot · Tier 3 | Переместите цель под мороз. Ледяной тролль нанесёт двойной урон в дуэли, а Имлерих останется отдельной угрозой. |
| [Мороз и Цири](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-frost-nova.json) · **Необычная** | Эредин Бреакк Глас | 26 | Snapshot · Tier 3 | Мороз сдерживает соперника. По две копии каждой бронзовой карты открывают сильный финиш Цири. |
| [Рой главоглазов](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-consume-swarm.json) | Королева главоглазов | 25 | Snapshot · Tier 3 | Размножайте мелкие отряды. Перед массовым усилением Йеннифэр пересчитайте обе половины поля. |
| [Дагон и Лавк](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-mo-shupe.json) · **Необычная** | Дагон | 25 | Snapshot · Tier 3 | Ведьмы дают быстрый выход из колоды, Дагон создаёт погоду. Роль Лавка зависит от оставшихся раундов. |
| [Реликты](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-monsters-relicts.json) | Дагон | 25 | Snapshot · Tier 3 | Сыграйте «Пряху: заговор» пораньше, чтобы укрепить реликты в руке и колоде. |
| [Лавк и ведьмы](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-50663-haiku-s-4-4k-monster-shupe-full-guide.json) | Дагон | 25 | GwentDB 50663 | Оставьте двух ведьм в колоде для выхода всей троицы. Погода Дагона пригодится в длинном раунде. |
| [Враны и завещания](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53806-all-you-can-eat.json) | Королева главоглазов | 26 | GwentDB 53806 | Ставьте добычу справа от врана. Кухарка вернёт из сброса бронзовые отряды с завещанием. |
| [Имлерих и драккары](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53809-dampfschiff.json) · **Необычная** | Эредин Бреакк Глас | 25 | GwentDB 53809 | Чародеи выводят копии драккаров Дикой Охоты. Приберегите Имлериха до момента, когда он переживёт первую дуэль. |

## Скеллиге

| Сборка | Лидер | Карт | Источник | Подсказка |
| --- | --- | ---: | --- | --- |
| [Мечники](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-greatswords.json) ★ · **Старт** | Крах ан Крайт | 25 | Snapshot · Tier 1 | Поставьте мечника справа от лёгкого драккара. Дайте ему время исцелиться и укрепиться до следующего воскрешения. |
| [Ветераны](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-veterans.json) ★ ◆ · **Старт** | Крах ан Крайт | 25 | Snapshot · High Tier 2 | Сыграйте ветеранов, пока Тиршах ещё в руке и колоде. Оставьте усиленного ловчего или дрессировщика на короткий раунд. |
| [Контроль Скеллиге](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-control-skellige.json) | Крах ан Крайт | 25 | Snapshot · High Tier 2 | Заранее выберите цель для нескольких ударов боевого корабля. Корсар позволяет вернуть корабль. |
| [Топорники](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-axemen.json) | Харальд Хромой | 25 | Snapshot · Low Tier 2 | Ставьте топорника напротив ряда, где погода и корабли смогут нанести много отдельных ударов. |
| [Драккары](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-boats.json) | Бран Тиршах | 25 | Snapshot · Low Tier 2 | Подставляйте под лёгкие драккары союзников, на которых выгодно оставить урон. Мародер вознаградит за раненых. |
| [Проклятые и Керис](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-skellige-cursed-cerys.json) · **Необычная** | Бран Тиршах | 25 | Snapshot · Tier 3 | Сначала отправьте Керис в сброс. Только затем начинайте цепочку воскрешений. |
| [Камби и Лавк](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-51041-kambi-shupeeeee.json) · **Необычная** | Бран Тиршах | 25 | GwentDB 51041 | После гибели Камби Хеймдалль расчистит стол. Заранее прикиньте, кому останется последний ход. |
| [Звери и Олаф](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-51786-b-e-a-r-s-and-wolves-and-a-boar-and-a-co.json) · **Необычная** | Крах ан Крайт | 26 | GwentDB 51786 | Каждый сыгранный зверь уменьшает урон, который Олаф нанесёт себе. Не спешите выпускать его первым. |
| [Лавк и сброс](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53558-top-50-at-season-end-bran-shupe.json) | Бран Тиршах | 25 | GwentDB 53558 | Сбросьте Моркварга и налётчика Браном. Они вернутся на поле, а Лавк останется на другой раунд. |
| [Лавк и мечник](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53664-shupe.json) | Бран Тиршах | 25 | GwentDB 53664 | Здесь всего один мечник. Поставьте его справа от лёгкого драккара, если раунд обещает быть долгим. |
| [Керис и Камби](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53812-is-that-a-meme.json) · **Необычная** | Бран Тиршах | 25 | GwentDB 53812 | Отправьте Керис в сброс до воскрешений. Считайте, сколько возвращений осталось до её выхода. |
| [Ловчие и дуэль](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53821-something-contrololol.json) | Крах ан Крайт | 25 | GwentDB 53821 | Подготовьте цель для дуэли ударами ловчих. Защитник Хэймэй поможет достать предмет из колоды. |
| [Медведи и Цири](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53822-maiden-and-bears-fair.json) · **Необычная** | Крах ан Крайт | 26 | GwentDB 53822 | Медведям нужно время, чтобы наказать выход противников. Цири удобно оставить на короткий раунд. |

## Королевства Севера

| Сборка | Лидер | Карт | Источник | Подсказка |
| --- | --- | ---: | --- | --- |
| [Темерцы Фольтеста](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-temerian-foltest.json) ★ · **Старт** | Король Фольтест | 25 | Snapshot · High Tier 2 | Подготовьте выход «Полосок» и темерской пехоты. Сохраните копии в колоде, чтобы они вышли вместе. |
| [Броня](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-armor.json) | Король Фольтест | 26 | Snapshot · Low Tier 2 | У Каэдвенской конницы есть выбор. Можно обратить в очки свою броню или отнять чужую. |
| [Проклятые и броня](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-cursed-armor.json) | Король Фольтест | 25 | Snapshot · Tier 3 | Поберегите броню оруженосца. Ослабленного проклятого союзника можно превратить в нового рыцаря. |
| [Фольтест на 40 карт](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-foltest-40.json) ◆ · **Необычная** | Король Фольтест | 40 | Snapshot · Tier 3 | Разные способы вытянуть отряды помогают добраться до нужных карт. Уничтожая врагов, вы растите Барона. |
| [Машины](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-machines.json) ★ · **Старт** | Король Хенсельт | 25 | Snapshot · Tier 3 | Оставьте копии машин в колоде для Хенсельта и цель на поле. Осадный мастер повторит выстрел. |
| [Радовид и Лавк](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-nr-shupe.json) · **Необычная** | Король Радовид V | 25 | Snapshot · Tier 3 | Сохраните блокировки Радовида для ключевых угроз. У каждой машины здесь только один экземпляр. |
| [Темповый Хенсельт](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-northernrealms-tempo-henselt.json) | Король Хенсельт | 25 | Snapshot · Tier 3 | Решите, кого вытянуть лидером, пока нужные копии ещё в колоде. Шани даст отряду второй выход. |
| [Баллисты и Барон](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-52589-pearpain-s-baron.json) | Король Хенсельт | 26 | GwentDB 52589 | Ищите врагов с одинаковой силой для баллисты. Каждое уничтожение вражеского отряда усиливает Барона. |
| [Пехота Радовида](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53798-soldier-swarm.json) | Король Радовид V | 25 | GwentDB 53798 | Распределите пехоту по рядам, чтобы Одрин при перемещении чаще находил союзников для усиления. |
| [Проклятые и Сигилль](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53803-cursed-war.json) · **Необычная** | Король Радовид V | 25 | GwentDB 53803 | Следите за чётностью силы вражеских отрядов. Удары Рагнарека меняют выгодный момент для Сигилля. |
| [Рыцари и оруженосцы](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53824-northern-mulligan-knights.json) | Король Фольтест | 25 | GwentDB 53824 | Оставьте рыцарей в колоде для выхода с усилением. Оруженосец с бронёй усиливает отряды по обе стороны. |

## Скоя’таэли

| Сборка | Лидер | Карт | Источник | Подсказка |
| --- | --- | ---: | --- | --- |
| [Брувер и Лавк](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-brouver-shupe.json) ★ · **Старт** · **Необычная** | Брувер Гоог | 25 | Snapshot · Tier 1 | В колоде нет дублей. Брувер находит нужный отряд, а приключение Лавка можно приберечь до решающего хода. |
| [Эитнэ и Лавк](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-eithn-shupe.json) · **Необычная** | Эитнэ | 25 | Snapshot · High Tier 2 | Второй раз сыграйте подходящую особую карту из сброса. Сам Лавк золотой, его Эитнэ не повторяет. |
| [Краснолюды](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-dwarfs.json) ◆ | Эитнэ | 25 | Snapshot · Low Tier 2 | Оставьте в колоде цель для Барклая и копии Махакамской рати. Помните о Казни от Ширру. |
| [Эльфийский рой](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-elf-swarm.json) · **Старт** | Эитнэ | 25 | Snapshot · Low Tier 2 | Считайте эльфов на поле, чтобы Аэлирэнн вышла из колоды в нужный раунд. |
| [Контроль Эитнэ](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-control.json) | Эитнэ | 25 | Snapshot · Tier 3 | Не тратьте все точечные ответы сразу. Ширру даёт выбор между Казнью и Эпидемией. |
| [Скоя’таэли на заклинаниях](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-spella-tael.json) | Эитнэ | 26 | Snapshot · Tier 3 | Каждая особая карта усиливает часовых Дол Блатанны, даже пока они ждут своего выхода. |
| [Мастера меча](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-scoiatael-swordmasters-handbuff.json) | Брувер Гоог | 25 | Snapshot · Tier 3 | Усиливайте мастера в руке. При выходе его сила определяет урон по врагу. |
| [Темповый Брувер · kacper322](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53726-kacper322-s-scoia-tael-gwent-open-7.json) ◆ | Брувер Гоог | 25 | Open №7 · 53726 | Верните лишних диверсантов в колоду. Они выйдут вместе и помогут призвать Аэлирэнн. |
| [Эитнэ и Казнь](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-52103-full-out-scorch.json) ★ · **Необычная** | Эитнэ | 25 | GwentDB 52103 | Сравняйте силу нескольких крупных врагов под Казнь. Перед повтором через Эитнэ пересчитайте и свои отряды. |
| [Лавк и засады](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-52762-92-winrate-shupe-rank18-20.json) | Брувер Гоог | 25 | GwentDB 52762 | У каждой карты одна копия. Спрятанная Торувьель заставит соперника гадать, сколько очков у вас перед пасом. |
| [Стойкость Махакама](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53801-power-ranger.json) | Брувер Гоог | 25 | GwentDB 53801 | Защитник Махакама может остаться на следующий раунд. Махакамская рать выводит сразу все копии. |
| [Магия и часовые](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53808-magic.json) | Эитнэ | 25 | GwentDB 53808 | Особые карты усиливают часовых даже в колоде. Знающий позволяет ещё раз сыграть бронзовое заклятие. |
| [Мастера меча Францески](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53811-elf-handbuff.json) | Францеска Финдабаир | 25 | GwentDB 53811 | Гавенкарская подмога усиливает мастера в руке. На выходе он нанесёт столько урона, сколько у него силы. |
| [Мастера меча и Белый Хлад](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53813-eithne-ac-mandrake-whitefrost-sm-deck.json) | Эитнэ | 25 | GwentDB 53813 | Подготовьте мастера меча в руке. Выбирая повтор для Эитнэ, сравните пользу погоды и Мандрагоры. |

## Нильфгаард

| Сборка | Лидер | Карт | Источник | Подсказка |
| --- | --- | ---: | --- | --- |
| [Солдаты](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-soldiers.json) ★ · **Старт** | Ян Кальвейт | 25 | Snapshot · Tier 1 | Сыграйте Невольничью пехоту до Караула. Он усилит сразу все копии. |
| [Алхимия](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-alchemy.json) ★ · **Старт** | Ян Кальвейт | 26 | Snapshot · High Tier 2 | Алхимия в стартовой колоде определяет урон ведьмаков школы Змеи. Берегите их для отрядов, которые растут каждый ход. |
| [Усиление в руке](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-handbuff.json) · **Необычная** | Эмгыр вар Эмрейс | 25 | Snapshot · High Tier 2 | Укрепите рыцаря и верните его Эмгыром. Вскрытая карта даст силу разведчикам и урон Бонарту. |
| [Темповый Кальвейт](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-tempo-calveit.json) | Ян Кальвейт | 25 | Snapshot · Low Tier 2 | Вскрывайте солдат, когда их выход и выстрелы скорпионов дадут преимущество в этом раунде. |
| [Шпионы](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-spies.json) ◆ | Эмгыр вар Эмрейс | 25 | Snapshot · Tier 3 | Поставьте бойцов «Импера» перед чередой шпионов. Следите за очками, которые дарите сопернику. |
| [Вскрытие](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/snapshot3-nilfgaard-reveal.json) | Морвран Воорхис | 26 | Snapshot · Tier 3 | Сначала поставьте мангонелы. Оставьте скорпионов в руке, чтобы они выстрелили при вскрытии. |
| [Алхимия · Adzikov](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53714-adzikov-s-nilfgaard-gwent-open-7.json) ◆ | Ян Кальвейт | 26 | Open №7 · 53714 | Снимайте растущие угрозы ведьмаками. Кагыр даст ещё один выбор из верхних карт через Кальвейта. |
| [Солдаты · Freddybabes](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53718-freddybabes-nilfgaard-gwent-open-7.json) ◆ | Ян Кальвейт | 25 | Open №7 · 53718 | Разверните пехоту до выхода Караула. Ламберт пригодится против соперника, который тоже ставит много копий. |
| [Солдаты · GameKingAT](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53723-gameking-s-nilfgaard-gwent-open-7.json) | Ян Кальвейт | 25 | Open №7 · 53723 | Соберите несколько копий пехоты. Чучело позволяет снова сыграть Караул и усилить их ещё раз. |
| [Алхимия · kacper322](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53725-kacper322-s-nilfgaard-gwent-open-7.json) ◆ | Ян Кальвейт | 27 | Open №7 · 53725 | Помимо ведьмаков здесь есть Раинфарн. Оставьте для него в колоде Иоахима или Кантареллу. |
| [Алхимия · kams134](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53732-kams134-s-nilfgaard-gwent-open-7.json) | Ян Кальвейт | 26 | Open №7 · 53732 | В сравнении с Adzikov третью Ласточку заменили Мардрёмом. Свирс пригодится, пока копии вражеского отряда ещё в колоде. |
| [Алхимия · Nujwk](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53733-nujwk-s-nilfgaard-gwent-open-7.json) | Ян Кальвейт | 26 | Open №7 · 53733 | Используйте ведьмаков для точечного урона. Страж подложит сопернику Малого стража перед добором. |
| [Солдаты · radu.andrada](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53737-radu-andrada-s-nilfgaard-gwent-open-7.json) | Ян Кальвейт | 25 | Open №7 · 53737 | Круг призыва помнит последний подходящий отряд с любой стороны. Проверьте, чью копию он создаст. |
| [Солдаты · TailBot](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53743-tailbot-s-nilfgaard-gwent-open-7.json) | Ян Кальвейт | 25 | Open №7 · 53743 | Рекруты выводят солдат из колоды. Мардрём может ослабить усиленный отряд соперника. |
| [Алхимия с Лютиком](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-49493-ccg-lewt-s-alchemy-guide-gm-76-4150-4313.json) | Ян Кальвейт | 26 | GwentDB 49493 | Разведите отряды по трём рядам под Махакамский эль. Ведьмаков оставьте для опасных целей. |
| [Ведьмаки и Оператор](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-50551-big-witchers.json) | Ян Кальвейт | 26 | GwentDB 50551 | Оператор может дать ещё одного ведьмака обеим сторонам. Его урон зависит от алхимии в колоде каждого игрока. |
| [Шпионы и Ирис](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53597-rank1-ultimate-ng-spy-guide-video-gamepl.json) | Эмгыр вар Эмрейс | 25 | GwentDB 53597 | Дождитесь, пока у вас будет кого усилить. Мэнно может уничтожить Ирис на стороне соперника и запустить её завещание. |
| [Големы Морврана](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53690-easy-r20-the-last-reveal-tempo-morvran.json) | Морвран Воорхис | 25 | GwentDB 53690 | Оставьте големов в колоде. Вскрывайте чужие карты для их выхода, а своих скорпионов для выстрелов. |
| [Вскрытие и Цири](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53693-nova-mix-3500.json) · **Необычная** | Ян Кальвейт | 26 | GwentDB 53693 | Вскрытый рыцарь даёт силу разведчику. По две копии каждой бронзовой карты позволяют закончить раунд Цири. |
| [Солдаты с Чучелом](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53771-tier-1-soldiers.json) | Ян Кальвейт | 25 | GwentDB 53771 | В колоде три рекрута. Следите, сколько целей для них осталось, и ловите удобный момент для повторного Караула. |
| [Алхимия с Раинфарном](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53774-high-tier-2-alchemy.json) | Ян Кальвейт | 25 | GwentDB 53774 | Распределите цели для эля по рядам. Раинфарн поможет достать Кантареллу, пока она ещё в колоде. |
| [Лето и Регис](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53775-letho-regis-buff.json) · **Необычная** | Ян Кальвейт | 25 | GwentDB 53775 | Лето отнимает силу у отрядов в одном ряду. Регис может забрать его усиление, если Лето останется на поле. |
| [Рыцари и щиты](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53776-high-tier-2-handbuff.json) | Эмгыр вар Эмрейс | 25 | GwentDB 53776 | Укреплённого рыцаря можно вернуть в руку Эмгыром. Его базовая сила пригодится и щиту, и Бонарту. |
| [Темп на вскрытии](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53783-low-tier-2-tempo-calveit.json) | Ян Кальвейт | 25 | GwentDB 53783 | Вскройте скорпиона в руке для выстрела, а затем сыграйте его. Кагыр позволит снова использовать Кальвейта. |
| [Рыцари и Рагнарек](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53800-point-knight.json) | Эмгыр вар Эмрейс | 25 | GwentDB 53800 | Рагнарек давит на сильнейшего в каждом ряду. Аард меняет расположение целей перед следующим ударом. |
| [Разведчики Морврана](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53814-on-the-spott.json) | Морвран Воорхис | 25 | GwentDB 53814 | Вскройте сильный отряд для разведчиков. Големы выйдут из колоды, когда вы вскроете карты соперника. |
| [Скорпионы Кальвейта](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53815-jan-scorpion.json) | Ян Кальвейт | 25 | GwentDB 53815 | Вскрывайте скорпиона для выстрела. Мастер маскировки может снова скрыть его для следующего вскрытия. |
| [Вскрытие и Тибор](https://github.com/brittain9/gwent-ai/blob/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster/gwentdb-53819-mighty-mighty-tyborg.json) | Ян Кальвейт | 25 | GwentDB 53819 | Перед выходом Тибора проверьте, сможет ли противник воспользоваться дополнительной бронзовой картой. |

## Проверки и границы

Составы сверены с архивными страницами по [методике исследования](LATE_OPEN_BETA_META.md#методика). В архиве GwentDB карта определяется по имени и цвету. Для 22 использованных карт с одноимёнными вариантами в данных клиента найдено по одному коллекционному ID. Каждый совпал с ID в составе. Списки сравнивались по фракции, лидеру, ID и количеству карт независимо от порядка строк. Размер колоды указан без лидера.

Для всех 342 уникальных ID карт и лидеров локально проверено чтение названий, описаний и иллюстраций из клиента 0.9.24.3.432 модулем W3.4. При проверке интерфейса пригодится Сигилль с самым длинным текстом в выборке (217 символов). Игровые эффекты, баланс и отображение всего каталога на компьютерах игроков ещё предстоит проверить.

[Источник составов](https://github.com/brittain9/gwent-ai/tree/a2fefd2eed67bb9e520f1ef74064e09691fb067f/data/decks/roster) · Copyright brittain9 (https://github.com/brittain9). Архивные ссылки и сведения о турнирах собраны в [исследовании](LATE_OPEN_BETA_META.md).
