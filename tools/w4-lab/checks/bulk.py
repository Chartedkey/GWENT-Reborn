"""Extra queue recovery test. The loopback server and databases are disposable."""
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capacity_link import stage, listener, TOOLS, check


def run(root, config):
    import progression
    from w4_client import Client, now

    client = Client(root / 'bulk', config)
    client.start(progression.CANDIDATES[-1])
    for _ in range(65):
        client.device.play(str(uuid4()), finished=now(), score=[2, 1], winner='p1')
    transport = client.transport
    sizes = []

    def lost(*args):
        sizes.append(len(args[-1]['args']['events']))
        response = transport(*args)
        if len(sizes) == 2:
            raise ConnectionResetError('Simulated missing last reply')
        return response

    client.transport = lost
    try:
        client.refresh()
    except ConnectionResetError:
        pass
    check(sizes == [64, 1], 'Wrong batch sizes')
    client = Client(client.root, config, resume=True)
    check(client.device.view(now())['pending'] == 65, 'Partial acknowledgement')
    replies = client.refresh()
    view = client.device.view(now())
    check(len(replies) == 65 and view['data']['experience'] == 8125 and view['data']['level'] == 10
          and view['preview_crowns'] == 66 and not view['pending'], 'Wrong settlement')
    check(len(view['goals']) == 3 and all(g['progress'] == g['target'] for g in view['goals']),
          'Missing quests')
    count = view['data']['inventory']['1']
    check(client.execute('buy')['ore'] == -100, 'Wrong price')
    check(client.device.view(now())['data']['inventory']['1'] == count + 1, 'Wrong inventory')
    print('W4 replay 64+1, 8125 XP, level 10, 66 crowns, 3 goals and purchase OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else TOOLS / 'reborn-server'
        cmd = stage(root, Path(sys.argv[1]).resolve(), server, integration=True)
        with listener(cmd, root) as config:
            run(root, config)
