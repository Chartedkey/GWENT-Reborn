"""Contract checks with a fixed server day and the W4.7.1 two-win example."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(LAB), str(LAB.parent), str(LAB.parent/'reborn-server'), str(LAB/'w46/progress')]
import offline
import rewards
from w471_view import profile, definitions, plan

ZONE = timezone(timedelta(hours=3))


class Progress(unittest.TestCase):
    def response(self, clock, xp=250, crowns=4, public=False):
        at = datetime.fromisoformat('2026-12-22T'+clock).replace(tzinfo=ZONE)
        day = rewards.game_day(at, ZONE)
        view = dict(period=offline.period(dict(zone=10800, reset='04:00'), day, None),
                    preview_xp=xp, preview_crowns=crowns)
        obj = dict(progress_bar=dict(crown_pieces=0), id='11')
        if not public:
            obj['experience'] = -1
        profile(obj, view, at)
        return obj

    def test_welcome(self):
        obj = self.response('04:26')
        self.assertEqual(obj['experience'], 250)
        bar = obj['progress_bar']
        self.assertEqual((bar['level'], bar['filled_cells'], bar['crown_pieces']), (1, 3, 4))
        self.assertEqual(bar['expires_in'], 86400-26*60)
        self.assertEqual(self.response('04:26', public=True),
                         dict(id='11', progress_bar=dict(crown_pieces=4, level=1)))
        table = plan(11)
        self.assertEqual(table['levels'][0]['width'] - obj['experience'], 150)
        self.assertEqual(table['levels'][1]['award'], dict(kegs=1))
        self.assertEqual(table['daily'][0], dict(target=6, award=dict(Gold=100)))

    def test_midnight_and_boundary(self):
        before = self.response('03:59:59.999000')['progress_bar']
        after = self.response('04:00', crowns=0)['progress_bar']
        self.assertEqual((before['expires_in'], after['expires_in']), (1, 86400))
        self.assertEqual(before['date_expires'], after['date_created'])
        self.assertEqual(before['date_expires'], '2026-12-22T01:00:00Z')
        self.assertEqual(self.response('03:00')['progress_bar']['expires_in'], 3600)
        self.assertEqual(self.response('04:01', xp=500)['experience'], 100)
        self.assertEqual(self.response('04:01', xp=rewards.XP[-1])['progress_bar']['level'], 100)
        self.assertEqual(plan(11)['levels'][-1], dict(width=0, award=dict(Powder=400, kegs=10)))

    def test_catalogue(self):
        rows = definitions()
        self.assertEqual(rows, definitions())
        self.assertEqual(len(set(x['id'] for x in rows)), len(rows))
        self.assertEqual([o['chance'] for o in rows[0]['rewards']['options']], [.35,.35,.2,.1])
        self.assertEqual([x['event_params']['daily_progression_stage'] for x in rows[1:5]], [1,2,3,4])
        levels = {x['event_params']['level']: x['rewards']['options'][0]['rewards'] for x in rows[5:]}
        self.assertEqual(set(levels), set(range(2,101)) - {3,10})
        self.assertEqual(levels[2]['item_definitions'], [dict(id=1)])
        self.assertEqual(levels[20]['cards'][0]['amount'], 1)
        self.assertEqual(len(levels[100]['item_definitions']), 10)
        self.assertEqual(levels[100]['currencies'], [dict(id=3, amount=400)])


if __name__ == '__main__':
    unittest.main()
