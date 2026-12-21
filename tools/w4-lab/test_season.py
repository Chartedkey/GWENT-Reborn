"""Cross-check accelerated W4 trials against server transactions and profile limits."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import season as s
from horizon import inventory, materialize, LIMIT_V1
import economy as e
import matches
import quests
import rewards
from profile_contract import encode, parse
from test_economy import session
from test_progression import fresh, inspect, issue


class Season(unittest.TestCase):
    def test_control_and_xp_projection(self):
        fixed = next(c for c in s.CASES if c.fixed)
        trial = s.Trial(fixed, 0)
        trial.play_day(1)
        self.assertEqual((trial.data["experience"], trial.data["level"]), (450, 2))
        self.assertEqual(trial.totals["crowns"], 6)
        self.assertEqual(trial.totals["quest_ore"], 140)
        result = s.Trial(fixed, 0).run()
        self.assertEqual(result[365]["max_day"], 1166)
        for day in s.DAYS:
            self.assertEqual(result[day]["xp"], 450 * day)
            self.assertEqual(result[day]["quests"], 3 * day)
            self.assertEqual(result[day]["level"], rewards.progress(450 * day)["level"])

    def test_reproducibility_and_paired_choices(self):
        case = s.CASES[2]
        baseline = s.Trial(case, 7).run()
        self.assertEqual(baseline, s.Trial(case, 7).run())
        first = s.Trial(case._replace(first=True), 7).run()
        for day in s.DAYS:
            for field in ("crowns", "quests", "xp", "ore", "kegs", "direct", "scraps", "dust"):
                self.assertEqual(baseline[day][field], first[day][field])
        self.assertGreater(baseline[365]["unique"], first[365]["unique"])

    def test_year_end_v1_and_mass_mill(self):
        self.assertEqual((len(s.CARDS), s.LIMIT), (479, 875))
        for index, case in enumerate(s.CASES[:5]):
            trial = s.Trial(case, index)
            report = trial.run()[365]
            data = materialize(trial)
            encode(data, 42)
            self.assertEqual(inventory(data), trial.collection.by_id)
            before = s.templates(data)
            self.assertEqual(len(before), report["unique"])
            self.assertEqual(sum(min(s.CARDS[t].limit, n) for t, n in before.items()), report["usable"])
            result = e._collection(data, "mill_spares", {})
            self.assertEqual(len(result["removed"]), report["spares"])
            self.assertEqual(data["currencies"][1]["amount"], report["budget"])
            self.assertEqual(result["powder"], report["mill_dust"])
            self.assertEqual(s.templates(data).keys(), before.keys())
            encode(data, 42)

    def test_another_deck_actually_craftable_on_first_affordable_day(self):
        for index in range(len(s.DECKS)):
            trial = s.Trial(s.CASES[2], index)
            for day in range(1, 366):
                trial.play_day(day)
                if trial.alt_day:
                    break
            self.assertEqual(trial.alt_day, day)
            data = materialize(trial)
            e._collection(data, "mill_spares", {})
            need = [deck - s.templates(data) for i, deck in enumerate(s.DECKS) if i != index]
            cheapest = min(need, key=lambda ids: sum(s.COST[t] for t in ids.elements()))
            remaining = trial.budget()
            for tid in cheapest.elements():
                e._collection(data, "craft", dict(template=tid, premium=False))
                remaining -= s.COST[tid]
            self.assertEqual(data["currencies"][1]["amount"], remaining)
            self.assertGreaterEqual(remaining, 0)
            self.assertTrue(any(not (d - s.templates(data)) for i, d in enumerate(s.DECKS) if i != index))
            encode(data, 42)

    def test_transactional_replay(self):
        # Independent server path including actual buys, openings, choice and ledger.
        index = 3
        trial = s.Trial(s.CASES[2], index)
        battle, goals, grants, rolls = [s.stream(index, k) for k in ("match", "quest", "grant", "keg")]
        with tempfile.TemporaryDirectory() as temp, patch.object(
                matches, "SystemRandom", return_value=grants), patch.object(e, "SystemRandom", return_value=rolls):
            lab, a, _ = fresh(Path(temp).resolve() / "season")
            issue(lab, a, s.progression.CANDIDATES[index])
            args = session(lab, a)
            rev = 1

            def execute(action, **kwargs):
                nonlocal rev
                result = e.execute(*args, request=str(uuid4()), base=rev, action=action, **kwargs)
                rev = result["revision"]
                return result

            def spend():
                state = parse(inspect(lab, a)[0]["payload"])
                owned = s.templates(state)
                buy = state["currencies"][0]["amount"] // e.KEG_COST
                for _ in range(buy):
                    execute("buy")
                for _ in range(buy + state["inventory"]["1"]):
                    packet = execute("open")
                    def order(fid):
                        tid = fid // 100
                        return (owned[tid] == 0, owned[tid] < s.CARDS[tid].limit, fid % 100)
                    choices = packet["offers"][4:]
                    chosen = choices.index(max(choices, key=order))
                    cards = execute("choose", opening=packet["opening"], index=chosen)["cards"]
                    owned.update(fid // 100 for fid in cards)

            spend()
            for day in range(1, 11):
                at = datetime(2026, 12, day, 12, tzinfo=timezone.utc)
                with lab.transaction() as db:
                    packet = quests.schedule(db, a["id"], at, timezone.utc, rewards.DEFAULT_RESET, 1)[0]
                    # Align only the assignment draws. Actual progress and grants use the server.
                    for i, desired in enumerate(s.daily(goals)["active"]):
                        if packet["active"][i]["kind"] != desired["kind"]:
                            packet["active"][i], packet["spare"][i] = packet["spare"][i], packet["active"][i]
                        self.assertEqual(packet["active"][i]["target"], desired["target"])
                    quests.save(db, a["id"], packet)
                for score, winner in s.scores(trial.case, battle):
                    game = str(uuid4())
                    at += timedelta(minutes=10)
                    matches.register(lab, game, mode="casual", p1=a["id"], finished=at, zone=timezone.utc)
                    result = matches.submit(*args, game=game, score=score, winner=winner)
                    rev = result["receipt"]["revision"]
                spend()
                trial.play_day(day)
                snapshot = parse(inspect(lab, a)[0]["payload"])
                for key in ("level", "experience", "filled_cells", "currencies", "inventory"):
                    self.assertEqual(snapshot[key], trial.data[key])
                self.assertEqual(inventory(snapshot), trial.collection.by_id)

    def test_v1_limit_blocks_open_without_debit_then_manual_mill_unblocks(self):
        with tempfile.TemporaryDirectory() as temp:
            lab, a, _ = fresh(Path(temp).resolve() / "boundary")
            issue(lab, a)
            args = session(lab, a)
            trial = s.Trial(s.Case("6", 6), 0)
            for day in range(1, 2001):
                trial.play_day(day)
                if sum(trial.collection.by_id.values()) > LIMIT_V1:
                    break
            data = materialize(trial)
            data["inventory"]["1"] = 1
            data["cards"] = data["cards"][:LIMIT_V1 + 1]
            with self.assertRaises(ValueError):
                encode(data, 42)
            data["cards"].pop()
            self.assertEqual(len(data["cards"]), LIMIT_V1)
            with lab.transaction() as db:
                s.progression._record(db, a["id"], 42, 1, "fixture/full", data, {})
            before = inspect(lab, a)
            request = str(uuid4())
            with self.assertRaises(ValueError):
                e.execute(*args, request=request, action="open", base=2)
            self.assertEqual(inspect(lab, a), before)
            self.assertIsNone(e.pending(*args))
            e.execute(*args, request=str(uuid4()), action="mill_spares", base=2)
            after = parse(inspect(lab, a)[0]["payload"])
            self.assertEqual(after["decks"], data["decks"])
            self.assertEqual(s.templates(after).keys(), s.templates(data).keys())
            self.assertEqual(after["inventory"]["1"], 1)
            result = e.execute(*args, request=request, action="open", base=3)
            e.execute(*args, request=str(uuid4()), action="choose", base=result["revision"],
                      opening=request, index=0)
            final = parse(inspect(lab, a)[0]["payload"])
            self.assertEqual(final["inventory"]["1"], 0)
            self.assertEqual(len(final["cards"]), len(after["cards"]) + 5)

    def test_one_match_swap_works_only_for_wins(self):
        for i in range(10):
            base, reroll = (s.Trial(c, i) for c in s.CASES if c.games == 1)
            battle = s.stream(i, "match")
            wins = 0
            for day in range(1, 21):
                wins += next(s.scores(base.case, battle))[1] == "p1"
                base.play_day(day)
                reroll.play_day(day)
                self.assertEqual(base.data["experience"], reroll.data["experience"])
                self.assertEqual(base.totals["crowns"], reroll.totals["crowns"])
                self.assertLessEqual(base.totals["quests"], reroll.totals["quests"])
                self.assertEqual(reroll.totals["quests"], wins)
