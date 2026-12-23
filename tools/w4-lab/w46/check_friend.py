"""Exercise the staged relay's result journal without local credentials or a live device."""
import asyncio
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

tools = Path(sys.argv[1]).resolve(strict=True) / 'tools'
sys.path[:0] = [str(tools / 'lan-core'), str(tools), str(tools / 'w45')]
import linked


async def check(folder, surrender):
    events = []
    def trace(*event):
        events.append(event[2])
    config = dict(player='11', token='ab'*32, w4=str(uuid4()))
    box = linked.ResultOutbox(folder,config,trace)
    report = dict(op='receipt', match_id=str(uuid4()),
                  outcome=dict(rounds=[1,2], winner='p2', reason='completed'))
    if surrender:
        report['outcome'].update(rounds=[0,0], reason='conceded')
    summary = dict(p1='11', p2='22', seconds=180, f1=2, f2=4, finished_ms=1766451599000)

    class Relay:
        async def request(self, data):
            return dict(status='pending', summary=summary)

    link = linked.Link()
    link.remote, link.outbox, link.pair_id = Relay(), box, 'b'*64
    with patch.object(box, 'save', side_effect=OSError):
        assert 'status' not in await link.request(report)
    for _ in range(2):
        assert (await link.request(report)) == dict(status='pending')
    path, = box.folder.glob('*.json')
    later = linked.ResultOutbox(folder, dict(config,player='33',w4=str(uuid4())), trace)
    with patch.object(linked,'request',return_value=dict(status='stored')) as send:
        later.flush()
        later.flush()
        send.assert_called_once()
        sender, operation, body = send.call_args.args
        assert sender['player']=='11' and operation=='result'
        assert body == dict(summary,pair=link.pair_id,match_id=report['match_id'],
                            winner='p2',reason=report['outcome']['reason'],a=report['outcome']['rounds'][0],b=report['outcome']['rounds'][1])
    assert not path.exists()
    if (tools.parent/'mac').is_dir():
        assert events == ['result_unavailable','result_queued','result_queued','result_stored']
        with patch.object(linked,'request',return_value={}):
            await link.request(report)
            try:
                box.flush()
            except OSError:
                pass
            else:
                raise AssertionError('No confirmation must be retried')
        assert events[-1] == 'result_unconfirmed' and path.exists()
        with patch.object(linked,'request',side_effect=OSError):
            try:
                box.flush()
            except OSError:
                pass
        assert events[-1] == 'result_retry' and path.exists()
        with patch.object(linked,'request',side_effect=linked.Rejected):
            box.flush()
        assert events[-1] == 'result_rejected' and not path.exists()
    else:
        assert events == ['result_unavailable','result_stored']


with tempfile.TemporaryDirectory() as temp:
    for surrender in (False, True):
        asyncio.run(check(Path(temp), surrender))
print('PASS W4.9 disk failure, retry, delivery after profile change and original end time')
