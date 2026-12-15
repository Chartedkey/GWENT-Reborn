import csv
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest

import run


LISTENER = """
import socket, time
with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    print('listening', listener.getsockname()[1], flush=True)
    while True:
        time.sleep(1)
"""
WORKER = f"""
import subprocess, sys
sys.exit(subprocess.call([sys.executable, '-c', {LISTENER!r}]))
"""
DRIVER = """
import json, socket, sys
with open(sys.argv[1], encoding='utf-8') as source:
    config = json.load(source)
for seat in ('P1', 'P2'):
    host, port = config[seat]['Endpoint'].split(':')
    with socket.create_connection((host, int(port)), timeout=2):
        print('SETTINGS', json.dumps({'seat': seat, 'mode': config[seat]['Mode']}))
print('DECISION {"simulations":13,"fallback":1,"budgetKeep":2,"hiddenFallbacks":0,"unfinished":0}')
print("MATCH", json.dumps(dict(winner="P1", engineWinner="P1", finishReason="Normal", ended=1,
    turns=2, turnsP1=1, turnsP2=1, crownsP1=2, crownsP2=0,
    rounds=[dict(id=i, winner="P1", p1=4, p2=2, turnIndex=1) for i in (1, 2)])))
"""

FIRST = dict(id="A", deck="open7-53714", tier="normal", mode="baseline", think_ms=500)
SECOND = dict(id="B", deck="open7-53726", tier="hard", mode="candidate", think_ms=250)
THIRD = "open7-53718"


def command(code):
    return [sys.executable, "-c", code]


class HarnessTests(unittest.TestCase):
    def test_schedule_swaps_settings_and_keeps_pair_seed(self):
        plans = list(run.plan_matches(FIRST, SECOND, 41, 3, True))
        self.assertEqual([plan["seed"] for plan in plans], [41, 41, 42])
        self.assertEqual([plan["p1"] for plan in plans], [FIRST, SECOND, FIRST])
        self.assertEqual([plan["p2"] for plan in plans], [SECOND, FIRST, SECOND])
        self.assertEqual([p["seed"] for p in run.plan_matches(FIRST, SECOND, 41, 3, False)], [41, 42, 43])

    def test_control_decks_export_from_library(self):
        names = (FIRST["deck"], SECOND["deck"], THIRD)
        entries, _ = run.deck_library.read_library()
        with tempfile.TemporaryDirectory() as stage:
            directory = Path(stage)
            exports = run.export_decks(directory, names)
            self.assertEqual(set(exports), set(names))
            for name in names:
                entry = entries[name]
                expected = run.deck_library.read_deck(run.deck_library.ROOT, entry)
                path = directory / f"{name}.json"
                self.assertEqual(json.loads(path.read_bytes()), run.deck_library.to_deckspec(expected))
                self.assertEqual(exports[name]["sha256"], run.digest(path))
                self.assertEqual(exports[name]["ordered_sha256"], entry["ordered_sha256"])
                self.assertEqual(exports[name]["source_sha256"], entry["source"]["sha256"])

    def execute_fixture(self, folder, driver, *, worker=WORKER, startup=5, timeout=5):
        plan = list(run.plan_matches(FIRST, SECOND, 41, 2, True))[1]
        outcome = run.execute_match(plan, folder / "match-002", {}, command(worker), command(driver),
                                    os.environ.copy(), startup, timeout)
        self.assertTrue(outcome["cleanup_ok"], outcome["error"])
        for port in outcome["ports"]:
            deadline = time.monotonic() + 3
            while True:
                with socket.socket() as probe:
                    probe.settimeout(0.2)
                    if probe.connect_ex(("127.0.0.1", port)):
                        break
                if time.monotonic() >= deadline:
                    self.fail(f"Descendant listener on port {port} survived cleanup")
                time.sleep(0.05)
        return outcome

    def test_success_and_reports(self):
        with tempfile.TemporaryDirectory() as stage:
            directory = Path(stage)
            outcome = self.execute_fixture(directory, DRIVER)
            self.assertEqual(len(set(outcome["ports"])), 2)
            self.assertEqual(outcome["result"], "B")
            self.assertEqual(outcome["decisions"], 1)
            self.assertEqual(outcome["simulations"], 13)
            self.assertEqual(outcome["fallbacks"], 1)
            self.assertEqual(outcome["budget_keeps"], 2)
            report = {"engine": {"rules_version": "0.9.24.3.432"}, "matches": [outcome],
                      "decks": run.export_decks(directory, [FIRST["deck"], SECOND["deck"]])}
            run.save_report(directory, report)
            result = json.loads((directory / "matches.json").read_bytes())
            self.assertEqual(result["summary"]["A_losses"], 1)
            self.assertEqual(result["summary"]["B_wins"], 1)
            with (directory / "matches.csv").open(newline="", encoding="utf-8") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["B_win"], "1")
            self.assertEqual(row["p1_deck_sha256"], report["decks"][SECOND["deck"]]["sha256"])
            self.assertEqual(row["simulations"], "13")

    def test_rounds_and_both_winners_on_a_draw(self):
        row = dict(winner="draw", engineWinner="draw", finishReason="Normal", ended=1,
                   turns=4, turnsP1=2, turnsP2=2, crownsP1=2, crownsP2=2,
                   rounds=[dict(id=i, p1=3, p2=3, winner="draw", turnIndex=2) for i in (1, 2)])
        run.validate_result(row)
        for invalid in (dict(winner="P1"), dict(ended=0), dict(ended=2), dict(rounds=[]),
                        dict(finishReason="Aborted"), dict(crownsP1=1), dict(engineWinner="P2"),
                        dict(rounds=[row["rounds"][0], row["rounds"][1] | {"p1": 4}])):
            with self.assertRaises(ValueError):
                run.validate_result(row | invalid)

    def test_process_metrics_with_longer_fixture(self):
        with tempfile.TemporaryDirectory() as stage:
            row = self.execute_fixture(Path(stage), "import time; time.sleep(0.35)\n" + DRIVER)
            self.assertEqual(row["result"], "B")
            self.assertTrue(row["ports_released"] and row["processes_exited"])
            self.assertGreater(row["cpu_seconds"], 0)
            if sys.platform.startswith(("linux", "win")):
                self.assertIsNone(row["sampling_error"])
                self.assertGreater(row["peak_sampled_rss_bytes"], 0)
                self.assertGreaterEqual(len(row["sampled_pids"]), 5 if os.name == "nt" else 3)

    def test_match_timeout_cleans_all_processes(self):
        with tempfile.TemporaryDirectory() as stage:
            outcome = self.execute_fixture(Path(stage), "import time; time.sleep(60)", timeout=0.3)
            self.assertEqual(outcome["result"], "error")
            self.assertIn("timed out", outcome["error"])
            self.assertEqual(len(set(outcome["ports"])), 2)

    def test_worker_startup_failure(self):
        with tempfile.TemporaryDirectory() as stage:
            outcome = self.execute_fixture(Path(stage), DRIVER, worker="raise SystemExit(4)")
            self.assertEqual(outcome["result"], "error")
            self.assertIn("exited before readiness (4)", outcome["error"])
            self.assertEqual(outcome["ports"], [])

    def test_successful_exit_without_result_is_error(self):
        with tempfile.TemporaryDirectory() as stage:
            outcome = self.execute_fixture(Path(stage), "pass")
            self.assertEqual(outcome["result"], "error")
            self.assertIn("one valid match result", outcome["error"])


if __name__ == "__main__":
    unittest.main()
