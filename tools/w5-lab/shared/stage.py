"""Install the same validated snapshot reader on top of staged W5.5.5 launchers."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
roles = json.loads((HERE.parent/'opponents/roles.json').read_bytes())
decks = json.loads((LAB/'w4-lab/candidates.json').read_bytes())['decks']
keys = sorted(decks)
contract = [(k, f, [i for i, d in enumerate(keys) if
                     (d in roles[k] if f=='*' else decks[d]['faction']==f)])
            for k, _, f, _ in roles['bots']]


def apply(path, changes):
    text = path.read_text(encoding="utf-8")
    for old,new in changes:
        if text.count(old)!=1:
            raise ValueError(f"{path}: expected one anchor {old[:60]}")
        text = text.replace(old,new)
    path.write_text(text, encoding="utf-8")


def install(root, platform):
    helper = (HERE/'roster.py.inc').read_text(encoding='utf-8')
    helper = helper.replace('__CASUAL__',repr(contract)).replace('__KEYS__',repr(keys))
    apply(root/'tools/lan-core/linked.py', [
        ('def request(config, op, body):',helper+'\n\ndef request(config, op, body):'),
        ("limit = 24_000_000 if op == 'profile' else 4096","limit = 24_000_000 if op == 'profile' else 65536 if op == 'bots' else 4096"),
        ("        link=Link()", """        await asyncio.to_thread(_sync_roster,args.state,config)
        link=Link()"""),
        ("                        status('revoked')","                        _forget_roster(args.state)\n                        status('revoked')"),
        ("                        status('searching')","                        refresh_roster=True\n                        status('searching')"),
        ("async def monitor(args, config, scratch, link, emit, trace):",
         "async def monitor(args, config, scratch, link, emit, trace):\n    refresh_roster=False"),
        ("                    if link.remote:\n                        if state.get('session')", """                    if refresh_roster:
                        refresh_roster=False
                        await asyncio.to_thread(_sync_roster,args.state,config)
                    if link.remote:
                        if state.get('session')""")])
    if platform == "mac":
        apply(root/'mac/app/main.swift', [('__ALLOWED__',json.dumps([r[2] for r in contract])),
                                           ('__DECKKEYS__',json.dumps(keys))])


if __name__ == '__main__':
    install(Path(sys.argv[1]),sys.argv[2])
