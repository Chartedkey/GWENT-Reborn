# W5.5.3 · Проверка переноса стартовой коллекции

[Прототип и ограничения](../../tools/w4-lab/w553/README.md) · [Код на момент проверки](https://github.com/Chartedkey/GWENT-Reborn/commit/ae32c45ea2bd3669205a01b0b1a701573578f05d)

Проверка правил выполнена на Linux с Python 3.12.14 и 3.13.5. В обеих средах прошли 17 тестов, из них восемь проверяют автономный старт, девять — исходные сценарии сервера. Это синтетические команды. Проверка не охватывает запуск матча через интерфейс, сетевую привязку и реальные установки пользователей.

| Сценарий | Результат |
| --- | --- |
| 3.12 → 3.13 | 78 из 78 колод, 78 профилей и 78 матчей после повторной доставки |
| 3.13 → 3.12 | 78 из 78 колод, 78 профилей и 78 матчей после повторной доставки |
| 14 побед в каждом направлении в отдельном опыте | Уровень 4, 1750 опыта, 28 корон, сохранился незавершённый выбор из бочки |
| Потеря подтверждения | Повторная доставка и поздняя отмена возвращают ID уже принятого профиля |
| Отмена до приёма | Старый запрос отклонён, новый перенос возможен сразу |
| Существующий профиль | Данные остались прежними, после подтверждённой отмены можно продолжать локально |

Для каждого направления создавался новый набор профилей. Для каждого профиля проверяется совпадение его собственного состояния до и после переноса. Случайные результаты у разных профилей могут отличаться.

## Воспроизведение матрицы

Поместить код ниже во временный файл `catalog.py` рядом с `test_solo.py` в отдельной рабочей копии. Запускать в пустом временном каталоге с путями к скрипту и закреплённой версии сервера. Команда `from` записывает `catalog.json` в текущий каталог. В файле только синтетические журналы. Команда `to` читает их и импортирует два раза в одну временную базу. Для обратной проверки поменять версии интерпретатора местами. Не включать оптимизацию Python, чтобы работали проверки assert.

```sh
python3.12 -I -B "$LAB/catalog.py" "$SERVER" from
python3.13 -I -B "$LAB/catalog.py" "$SERVER" to
```

```python
from pathlib import Path
import sys
import json
sys.path.insert(0,str(Path(__file__).parent))
from test_solo import FirstDay, event, scratch, solo, economy, progression
from uuid import uuid4
import platform
t=FirstDay()
t.setUp()
try:
    file=Path('catalog.json')
    if sys.argv[1]=='from':
        items=[]
        for i,starter in enumerate(progression.CANDIDATES):
            t.uid=12345+i
            t.local=solo.Local(t.root/(str(i)+'.db'))
            t.local.create(t.uid,'Игрок '+str(i),starter,t.at)
            x=t.local.read()
            assert x['data']['inventory']=={'1':3}
            assert len(x['data']['decks'])==1
            t.local.submit(event(t.at,'replace',quest=x['calendar'][0]['active'][0]['id']))
            for _ in range(2):
                opening=t.local.submit(event(t.at,'open'))
                t.local.submit(event(t.at,'choose',opening=opening['opening'],index=i%3))
            t.win()
            t.local.submit(event(t.at,'open'))
            items.append(t.local.transfer(t.inst).decode())
        assert len(items)==78
        file.write_text(json.dumps(items))
    else:
        from datetime import timedelta
        t.at+=timedelta(days=1)
        t.connect()
        items=json.loads(file.read_text())
        for i,item in enumerate(items):
            raw=item.encode()
            t.uid=12345+i
            uid=t.send(raw)
            assert uid==t.send(raw)
            with solo.store.connection(t.db) as db:
                x=solo.state(db,(t.inst,t.uid,uid))
                assert x['opening'] and x['data']['experience']==125
        with solo.store.connection(t.db) as db:
            assert db.execute('select count(*) from profile').fetchone()[0]==78
            assert db.execute('select count(*) from w4_game').fetchone()[0]==78
            assert db.execute("select count(*) from w4_ledger where operation='starter'").fetchone()[0]==78
    print(platform.python_version(),sys.argv[1],len(items),'ok',flush=True)
finally:
    t.doCleanups()
    scratch.cleanup()
```
