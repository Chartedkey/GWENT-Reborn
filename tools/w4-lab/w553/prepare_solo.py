"""Stage only the disposable rules copy used by the transfer test."""

def stage(target):
    for name in ('economy','matches','quests'):
        src = target / (name+'.py')
        code = src.read_text(encoding='utf8')
        assert code.count('SystemRandom()')==1
        code = code.replace('from random import SystemRandom','from solo_draws import drawing').replace('SystemRandom()', 'drawing()')
        if name=='quests':
            assert code.count('uuid4()')==1
            code = code.replace('from uuid import uuid4', 'from solo_draws import quest_id').replace('uuid4()','quest_id()')
        src.write_text(code,encoding='utf8')
