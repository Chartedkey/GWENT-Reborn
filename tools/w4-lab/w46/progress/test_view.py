"""Contract checks with a fixed server day and the W4.7.1 two-win example."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(LAB), str(LAB.parent), str(LAB.parent/'reborn-server'), str(LAB/'w46/progress')]
import offline
import quests
import w473_daily
import rewards
from w471_view import profile, definitions, plan, outcome, Results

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

    def test_daily(self):
        start = datetime(2026, 12, 22, 4, tzinfo=ZONE)

        def example(at):
            packet = quests.create(at.date(), at, at, at+timedelta(days=1))
            goals = [next(g for g in pair if g['kind'] == kind) for pair, kind in
                     zip(zip(packet['active'], packet['spare']), ('play', 'win', 'win'))]
            return dict(period=(at, at+timedelta(days=1)), goals=goals)

        view = example(start)
        before = w473_daily.assignments(11, view)
        for goal in view['goals']:
            goal['progress'] = 2
        after = w473_daily.assignments(11, view)
        self.assertEqual(list(before), list(after))
        self.assertEqual([r['state'] for r in after.values()], ['complete','complete','active'])
        for row, target, ore in zip(after.values(), (2,2,3), (40,40,60)):
            self.assertEqual(row['date_created'], '2026-12-22T01:00:00Z')
            self.assertEqual(plan(11)['quest_ore'][str(row['quest_definition']['id'])], ore)
            objective, = row['user_quest_objectives']
            self.assertEqual(objective['current_value'], 2)
            self.assertEqual(objective['quest_objective_definition']['value'], target)
        self.assertEqual(w473_daily.merged([], before, after), list(after.values()))
        tomorrow = w473_daily.assignments(11, example(start+timedelta(days=1)))
        arena = dict(id=1, state='active')
        merged = w473_daily.merged([arena], after, tomorrow)
        self.assertEqual(merged[:4], [arena, *tomorrow.values()])
        self.assertEqual(merged[4:], [dict(r, state='expired') for r in after.values()])
        self.assertEqual(w473_daily.merged([], after, {}), merged[4:])
        with self.assertRaises(ValueError):
            view['goals'][0]['ore'] = 9999
            w473_daily.assignments(11, view)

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
        levels = {x['event_params']['level']: x['rewards']['options'][0]['rewards'] for x in rows if x['event_type'] == 'level_up'}
        self.assertEqual(set(levels), set(range(2,101)) - {3,10})
        self.assertEqual(levels[2]['item_definitions'], [dict(id=1)])
        self.assertEqual(levels[20]['cards'][0]['amount'], 1)
        self.assertEqual(len(levels[100]['item_definitions']), 10)
        self.assertEqual(levels[100]['currencies'], [dict(id=3, amount=400)])


class ResultsTest(unittest.TestCase):
    def win(self, total=125, start=2):
        result = dict(score=[2, 1], winner='p1', reason='completed')
        return dict(rewards.preview(total, start, mode='casual', seat='p1', **result),
                    result=result, mode='casual', grants=[])

    def test_two_wins(self):
        row = self.win()
        row['grants'] = [dict(crowns=4, goods=dict(Gold=15)), dict(quest='a', goods=dict(Gold=40)),
                         dict(quest='b', goods=dict(Gold=40))]
        view = outcome(row)
        self.assertEqual(view['progress']['experience_change'], {'from':125, 'to':250})
        self.assertEqual(view['progress']['crown_pieces'], {'from':2, 'to':4})
        self.assertEqual(view['quests'], [40,40])
        self.assertEqual(view['packs']['game_finish_reward']['currencies_added'], [dict(id=1, amount_added=80)])
        self.assertEqual(view['packs']['tier_progress_reward']['currencies_added'], [dict(id=1, amount_added=15)])

    def test_level_crossing_and_card(self):
        row = self.win(375, 0)
        fid = 100 * next(iter(rewards.GOLD_FRAME)) + 1
        row['grants'] = [dict(level=2, goods=dict(kegs=1)), dict(crowns=2, goods=dict(definition=fid, instance=55))]
        view = outcome(row)
        self.assertEqual(view['progress']['experience_change'], {'from':375, 'to':100})
        self.assertEqual(view['progress']['level_change'], {'from':1, 'to':2})
        self.assertEqual(len(view['packs']['profile_progress_reward']['items_added']), 1)
        card, = view['packs']['tier_progress_reward']['cards_added']
        self.assertEqual((card['id'], card['card_definition']['id']), (55, fid))
        self.assertTrue(card['card_definition']['premium'])

    def test_friend_both_seats(self):
        from uuid import uuid4
        game = str(uuid4())
        query = dict(op='w472.result', report='friend/'+game)
        record = dict(match_id=game, p1='11', p2='22', a=2, b=1, winner='p1', reason='completed')
        for seat, account, xp, crowns in (('p1','11',125,2), ('p2','22',50,1)):
            profile = str(uuid4())
            row = self.win(0,0)
            row.update(rewards.preview(0,0,mode='friend',seat=seat,**row['result']))
            row.update(profile=profile,game=game,mode='friend',seat=seat,revision=2)
            result = dict(receipt=None)
            reply = dict(profile=profile, account=account, result=result)
            reader = Results(dict(player=account,w4=profile),lambda _: (200,reply))
            for invalid in (None, dict(row,profile=str(uuid4())),dict(row,mode='casual'),
                            dict(row,game=str(uuid4())),dict(row,seat='other')):
                result['receipt'] = invalid
                self.assertFalse(reader.friend(record))
                self.assertEqual(reader.read(query),{})
            result['receipt'] = row
            self.assertTrue(reader.friend(record))
            self.assertEqual(reader.read(query)['progress']['experience_change']['to'],xp)
            self.assertEqual(reader.read(query)['progress']['crown_pieces']['to'],crowns)
            self.assertEqual(reader.read(dict(query,account='other')), {})
            self.assertEqual(reader.revision,2)

    def test_only_confirmed_session_result(self):
        from uuid import uuid4, uuid5
        profile = uuid4()
        report = '20261222-042600--123.json'
        game = str(uuid5(profile, 'casual-record/' + report))
        query = dict(op='w472.result', report=report)
        row = dict(self.win(), game=game, profile=str(profile))
        response = dict(status='pending', receipt=row)
        reply = dict(profile=str(profile), account='11', result=dict(responses=[response]))
        events = [dict(action='casual', id=game, **row['result'])]
        request = dict(action='sync', args=dict(events=events))
        def cache():
            return Results(dict(player=11, w4=str(profile)), lambda _: (200, reply))
        reader = cache()
        for status in ('pending','conflicted','excluded'):
            response['status'] = status
            self.assertEqual(reader(request), (200, reply))
            self.assertEqual(reader.read(query), {})
        response['status'] = 'settled'
        reply['account'] = '22'
        reader(request)
        self.assertEqual(reader.read(query), {})
        reply['account'] = '11'
        reader(request)
        self.assertEqual(reader.read(query)['progress']['crown_pieces']['to'], 4)
        self.assertEqual(cache().read(query), {})
        self.assertEqual(reader.read(dict(query, account='11')), {})


if __name__ == '__main__':
    unittest.main()
