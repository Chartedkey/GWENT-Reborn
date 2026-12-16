"""Offline regression for a failed server write and the next launcher start."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0,os.environ.get('REBORN_TEST_LAN_CORE',str(Path(__file__).resolve().parent)))
from linked import Link, ResultOutbox, Rejected
from wire import faction


async def check(folder):
    link = Link()
    await link.request(dict(op="presence",state="menu"))
    assert link.presence(None)=="menu"
    assert link.presence(dict(room=dict(phase="playing")))=="playing"
    link.last_presence -= 15
    assert link.presence(None)=="online"
    for raw, expected in [(4,4),("Nilfgaard",4),("16",16),("unknown",0),(True,0)]:
        assert faction(json.dumps(dict(FactionId=raw))) == expected
    config = dict(token="31"*32)
    report = dict(match_id=str(uuid4()), outcome=dict(winner="p2",reason="completed",rounds=[0,2]))
    summary = dict(p1="1",p2="2",f1=4,f2=8,seconds=49,Deck="PRIVATE")
    box = ResultOutbox(folder,config,lambda *_:None)
    for _ in range(2):
        await box.queue("a"*64,report,summary)
    path, = box.folder.glob('*.json')
    assert "PRIVATE" not in path.read_text() and config['token'] not in path.read_text()
    with patch('linked.request',side_effect=OSError):
        try:
            box.flush()
        except OSError:
            pass
        else:
            raise AssertionError("Missing transport failure")
    assert path.exists()
    restarted = ResultOutbox(folder,config,lambda *_:None)
    with patch('linked.request',return_value=dict(status="stored")) as send:
        restarted.flush()
        restarted.flush()
        send.assert_called_once()
        assert send.call_args.args[2]['match_id']==report['match_id']
    assert not path.exists()
    await restarted.queue("b"*64,report,summary)
    with patch('linked.request',side_effect=Rejected) as refused:
        restarted.flush()
        restarted.flush()
        refused.assert_called_once()
    assert not path.exists()
    print("PASS menu expiry, faction IDs, offline retry, deduplication, revocation, no deck or token")


if __name__=="__main__":
    with TemporaryDirectory() as temp:
        asyncio.run(check(Path(temp)))
