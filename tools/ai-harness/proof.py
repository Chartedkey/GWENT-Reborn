"""Pinned 4B-1C replay. Only aggregate reports cross the private work boundary."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run

REFERENCE = json.loads((HERE.parents[1] / "docs/ai-performance/comparative-mulligan.json").read_bytes())
LOCK = json.loads((HERE / "proof-lock.json").read_bytes())
PAIR_A = ("open7-53714", "open7-53726", 1729)
PAIR_B = ("open7-53726", "open7-53718", 2731)


def verify(root):
    expected_files = {
        "client/Gwent_Data/Managed/Assembly-CSharp.dll": "engine_sha256",
        "client/Gwent_Data/StreamingAssets/data_definitions": "definitions_sha256",
        "host/GwentHost.Core.dll": "host_sha256", "host/GwentAI.dll": "ai_sha256",
        "host/0Harmony.dll": "harmony_sha256", "loader/MelonLoader.dll": "loader_sha256",
    }
    engine = REFERENCE["engine"]
    if (engine["rules_version"] != "0.9.24.3.432" or engine["gwent_ai_version"] != "0.5.0"
            or any(LOCK[file] != engine[field] for file, field in expected_files.items())):
        raise ValueError("Proof lock disagrees with 4B-1C")
    for name, expected in LOCK.items():
        if run.digest(root / name) != expected:
            raise ValueError(f"Different proof input: {name}")
    if run.prior_checksum(root / "prior") != REFERENCE["engine"]["prior_sha256"]:
        raise ValueError("Different roster/layers")
    for group in ("host", "client", "loader"):
        for path in (root / group).rglob("*"):
            if path.is_file() and path.relative_to(root).as_posix() not in LOCK:
                raise ValueError("Unexpected input file in " + group)


def check_report(report, count):
    if report["engine"] != REFERENCE["engine"] or report["dotnet_sdk"] != "10.0.404":
        raise ValueError("Different engine or SDK")
    if len(report["matches"]) != count or report["summary"]["errors"]:
        raise ValueError("Incomplete real series")
    for key, value in report["decks"].items():
        if value != REFERENCE["decks"][key]:
            raise ValueError("Different deck: " + key)
    for row in report["matches"]:
        run.validate_result(row)
        if not (row["cleanup_ok"] and row["ports_released"] and row["processes_exited"]
                and len(set(row["ports"])) == 2 and len(set(row["process_ids"])) == 3
                and row["cpu_seconds"] > 0 and row["peak_sampled_rss_bytes"] and not row["sampling_error"]
                and row["simulations"] > 0 and row["decisions"] > 0):
            raise ValueError("Missing process, search or resource evidence")
        if [(s["seat"], s["timeBudgetMs"]) for s in row["effective_settings"]] != [("P1", 38), ("P2", 38)]:
            raise ValueError("Unexpected Easy settings")


def check_windows_reports(output):
    for folder, schedule in ((output / "pilot", (PAIR_A,)), (output, (PAIR_A, PAIR_B, PAIR_A))):
        count = 1 if folder != output else 6
        report = json.loads((folder / "matches.json").read_bytes())
        check_report(report, count)
        if not report["platform"].startswith("Windows-") or "Microsoft.NETCore.App 10.0.15" not in report["dotnet_runtimes"]:
            raise ValueError("Expected the Windows 4B-1C runtime")
        with (folder / "matches.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != count:
            raise ValueError("Incomplete CSV")
        for index, (row, flat) in enumerate(zip(report["matches"], rows)):
            a, b, seed = schedule[index // 2]
            seats = [(a, "A", "baseline"), (b, "B", "candidate")]
            if index % 2:
                seats.reverse()
            if (row["match"] != index + 1 or row["seed"] != seed
                    or row["result"] == "error" or row["error"] is not None
                    or row["turnsEnded"] != row["turns"]
                    or sum(r["turnIndex"] for r in row["rounds"]) != row["turns"]):
                raise ValueError("Unverified completion, turns or schedule")
            for seat, (deck, side, mode) in zip(("p1", "p2"), seats):
                if row[seat] != dict(deck=deck, id=side, mode=mode, tier="easy", think_ms=250):
                    raise ValueError("Unexpected seat settings")
            for key in ("match", "winner", "crownsP1", "crownsP2", "turns", "result", "cpu_seconds",
                        "peak_sampled_rss_bytes", "decisions", "simulations", "fallbacks", "unfinished"):
                if flat[key] != str(row[key]):
                    raise ValueError("CSV and JSON disagree")
            for number, round_ in enumerate(row["rounds"], 1):
                if any(flat[f"round{number}_{key}"] != str(round_[key]) for key in ("p1", "p2", "winner")):
                    raise ValueError("Round evidence mismatch")


def proof(root, output, sdk, runtime):
    verify(root)
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="real-matches-") as work:
        stage = Path(work)
        decks = run.export_decks(stage, PAIR_A[:2] + PAIR_B[:2])
        if any(value != REFERENCE["decks"][key] for key, value in decks.items()):
            raise ValueError("Different deck export")
        for index, (a, b, seed) in enumerate((PAIR_A, PAIR_A, PAIR_B, PAIR_A)):
            count = 1 if index == 0 else 2
            path = stage / str(index)
            command = [sys.executable, "-B", str(HERE / "run.py"), "--dotnet", sdk,
                       "--client", str(root / "client"), "--loader", str(root / "loader"),
                       "--host-dir", str(root / "host"), "--prior", str(root / "prior"),
                       "--deck-a", a, "--deck-b", b, "--seed", str(seed), "--matches", str(count),
                       "--think-ms-a", "250", "--think-ms-b", "250", "--swap-sides", "--output", str(path)]
            if runtime:
                command.extend(["--runtime", runtime])
            subprocess.run(command, check=True)
            report = json.loads((path / "matches.json").read_bytes())
            check_report(report, count)
            report["dotnet_runtimes"] = [v.split(" [")[0] for v in report["dotnet_runtimes"]]
            if index == 0:
                pilot = output / "pilot"
                pilot.mkdir()
                run.save_report(pilot, report)
                print("Control completed and verified. Starting six matches.", flush=True)
                continue
            if index == 1:
                series = {**report, "scheduled_matches": 6, "matches": [], "decks": decks}
                del series["seed"], series["sides"]
            for row in report["matches"]:
                row["match"] = len(series["matches"]) + 1
                series["matches"].append(row)
            run.save_report(output, series)
        check_report(series, 6)
        if sys.platform == "win32":
            check_windows_reports(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--runtime")
    args = parser.parse_args()
    proof(args.inputs.resolve(), args.output.resolve(), args.dotnet, args.runtime)
