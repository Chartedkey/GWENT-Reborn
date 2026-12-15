"""Run controlled GWENT Open Beta matches with the existing headless engine."""

import argparse
import contextlib
import csv
import errno
import socket
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from processes import MatchUsage, Process

sys.path.insert(0, str(HERE.parents[1] / "data/deck-library"))
import deck_library

HOST_NAME = "GwentHost.Core"
GAME_ASSEMBLY = "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f"
HOST_SHA256 = "011391f0b43a3ac6a353e729fd078af6da739e0d9e6e4691d9b7ed537b577488"
TIERS = ("easy", "normal", "hard", "impossible")
MODES = ("baseline", "candidate")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plan_matches(first, second, seed, matches, swap):
    for index in range(matches):
        swapped = swap and index % 2 == 1
        yield {
            "match": index + 1, "seed": seed + (index // 2 if swap else index), "swapped": swapped,
            "p1": second if swapped else first, "p2": first if swapped else second,
        }


def clean_environment(stage):
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("GWENT_", "DOTNET_", "COMPLUS_"))}
    env.update({
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
        "DOTNET_EnableDiagnostics": "0", "DOTNET_GCgen0size": "0x10000000",
        "DOTNET_CLI_HOME": str(stage / "dotnet-home"), "NUGET_PACKAGES": str(stage / "nuget"),
    })
    if sys.platform == "win32":
        env.update(TMP=str(stage), TEMP=str(stage))
    else:
        env.update(TMPDIR=str(stage), XDG_DATA_HOME=str(stage / "xdg-data"))
    return env


def prior_checksum(prior):
    files = sorted((prior / "roster").glob("*.json"))
    if not files:
        raise ValueError("The existing AI prior must contain roster/*.json")
    files.append(prior / "layers.json")
    data = [[path.relative_to(prior).as_posix(), digest(path)] for path in files]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def export_decks(directory, requested):
    entries, cards = deck_library.read_library()
    exports = {}
    for deck_id in sorted(set(requested)):
        entry = entries[deck_id]
        deck = deck_library.read_deck(deck_library.ROOT, entry)
        if deck_library.validate_legality(deck, cards)["status"] != "valid":
            raise ValueError(f"Deck {deck_id} did not pass legality checks")
        path = directory / f"{deck_id}.json"
        path.write_bytes((json.dumps(deck_library.to_deckspec(deck), ensure_ascii=False, indent=2) + "\n").encode())
        exports[deck_id] = {
            "sha256": digest(path), "source_sha256": entry["source"]["sha256"],
            "ordered_sha256": entry["ordered_sha256"],
        }
    return exports


def wait_for_port(process, log, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (code := process.poll()) is not None:
            raise RuntimeError(f"Search worker exited before readiness ({code})")
        match = re.search(r"\blistening (\d+)\b", log.read_text(encoding="utf-8", errors="replace"))
        if match and 0 < int(match[1]) <= 65535:
            return int(match[1])
        time.sleep(0.05)
    raise TimeoutError("Search worker startup timed out")


def read_events(path):
    events = {kind: [] for kind in ("MATCH", "DECISION", "SETTINGS")}
    if path.exists():
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                kind, _, body = line.partition(" ")
                if kind in events and line.endswith("\n"):
                    events[kind].append(json.loads(body))
    return events


def validate_result(final):
    if final["finishReason"] != "Normal" or final["ended"] != 1:
        raise ValueError("Expected one normal OnGameEnded")
    rounds = final["rounds"]
    if not 2 <= len(rounds) <= 3:
        raise ValueError("Missing completed rounds")
    crowns = [0, 0]
    for index, row in enumerate(rounds, 1):
        if row["id"] != index or max(crowns) >= 2:
            raise ValueError("Unexpected round sequence")
        a, b = row["p1"], row["p2"]
        if type(a) is not int or type(b) is not int or row["winner"] != (
                "P1" if a > b else "P2" if b > a else "draw"):
            raise ValueError("Round winner disagrees with engine points")
        crowns[0] += int(row["winner"] in ("P1", "draw"))
        crowns[1] += int(row["winner"] in ("P2", "draw"))
    if max(crowns) != 2 or crowns != [final["crownsP1"], final["crownsP2"]]:
        raise ValueError("Inconsistent engine crowns")
    expected = "draw" if crowns[0] == crowns[1] else "P1" if crowns[0] == 2 else "P2"
    if final["engineWinner"] != expected or final["winner"] != expected:
        raise ValueError("OnGameEnded and RoundManager do not agree with crowns")
    if final["turns"] <= 0 or final["turns"] != final["turnsP1"] + final["turnsP2"]:
        raise ValueError("Missing engine turn events")


def ports_closed(ports):
    for port in ports:
        deadline = time.monotonic() + 5
        while True:
            with socket.socket() as probe:
                probe.settimeout(4)
                if probe.connect_ex(("127.0.0.1", port)) in (errno.ECONNREFUSED, 10061):
                    break
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
    return True


def execute_match(plan, directory, inputs, worker_command, match_command, env, startup, timeout):
    directory.mkdir()
    ports, pids = [], []
    stdout = directory / "match.stdout"
    start = time.monotonic()
    outcome = dict(plan, result="error", error=None, cleanup_ok=False)
    workers, processes = [], []
    usage = MatchUsage(processes)

    def launch(stack, command, name):
        process = Process(command, directory=directory, env=env,
                          stdout=directory / f"{name}.stdout", stderr=directory / f"{name}.stderr")
        pids.append(process.pid)
        processes.append(process)
        stack.callback(process.close)
        return process

    try:
        with contextlib.ExitStack() as stack, usage:
            try:
                for seat in ("p1", "p2"):
                    name = f"worker-{seat}"
                    worker = launch(stack, worker_command, name)
                    workers.append(worker)
                    port = wait_for_port(worker, directory / f"{name}.stdout", startup)
                    if port in ports:
                        raise RuntimeError("Search workers announced the same port")
                    ports.append(port)
                config = dict(inputs, Seed=plan["seed"])
                for seat, port in zip(("p1", "p2"), ports):
                    side = plan[seat]
                    config[seat.upper()] = {
                        "Deck": str(directory.parent / f"{side['deck']}.json"),
                        "Tier": side["tier"], "Mode": side["mode"], "ThinkMs": side["think_ms"],
                        "Endpoint": f"127.0.0.1:{port}",
                    }
                path = directory / "match-config.json"
                path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
                driver = launch(stack, [*match_command, str(path)], "match")
                if (code := driver.wait(timeout)) != 0:
                    raise RuntimeError(f"Match driver exited with code {code}")
                if any(worker.poll() is not None for worker in workers):
                    raise RuntimeError("A search worker exited during the match")
                finals = read_events(stdout)["MATCH"]
                if len(finals) != 1 or finals[0]["winner"] not in ("P1", "P2", "draw"):
                    raise ValueError("Expected exactly one valid match result")
                validate_result(finals[0])
                outcome.update(finals[0])
                outcome["result"] = "draw" if outcome["winner"] == "draw" else plan[outcome["winner"].lower()]["id"]
            except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
                outcome["error"] = str(error)
        outcome["duration_seconds"] = round(time.monotonic() - start, 3)
        outcome.update(usage.report(time.monotonic() - start))
        outcome["processes_exited"] = all(p.poll() is not None for p in processes)
        outcome["ports_released"] = ports_closed(ports)
        if not outcome["processes_exited"] or not outcome["ports_released"]:
            raise RuntimeError("Child process or listener survived shutdown")
        outcome["cleanup_ok"] = True
    except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as error:
        outcome.update(result="error", error=f"Process cleanup: {error}")

    try:
        events = read_events(stdout)
    except (OSError, ValueError) as error:
        outcome.update(result="error", error=f"Match output: {error}")
        events = {"DECISION": [], "SETTINGS": []}
    outcome.setdefault("duration_seconds", round(time.monotonic() - start, 3))
    rows = events["DECISION"]
    outcome.update(
        ports=ports, process_ids=pids,
        decisions=len(rows), simulations=sum(row["simulations"] for row in rows),
        fallbacks=sum(row["fallback"] for row in rows), budget_keeps=sum(row["budgetKeep"] for row in rows),
        hidden_fallbacks=sum(row["hiddenFallbacks"] for row in rows),
        unfinished=sum(row["unfinished"] for row in rows), effective_settings=events["SETTINGS"],
    )
    return outcome


def save_report(output, report):
    matches = report["matches"]
    wins = {side: sum(match["result"] == side for match in matches) for side in ("A", "B")}
    report["summary"] = {
        "A_wins": wins["A"], "A_losses": wins["B"], "B_wins": wins["B"], "B_losses": wins["A"],
        "draws": sum(match["result"] == "draw" for match in matches),
        "errors": sum(match["result"] == "error" for match in matches),
        **{key: sum(match[key] for match in matches) for key in ("decisions", "simulations", "fallbacks", "unfinished")},
    }
    with (output / "matches.json.tmp").open("w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    (output / "matches.json.tmp").replace(output / "matches.json")
    simple = ("match", "seed", "swapped", "result", "winner", "finishReason", "error", "duration_seconds",
              "seconds", "moves", "requestsP1", "requestsP2", "decisions", "simulations", "fallbacks",
              "budget_keeps", "hidden_fallbacks", "unfinished", "cleanup_ok", "ended", "engineWinner",
              "crownsP1", "crownsP2", "turns", "turnsP1", "turnsP2", "turnsEnded", "cpu_seconds",
              "cpu_cores_mean", "peak_sampled_rss_bytes", "rss_samples", "sampling_error",
              "processes_exited", "ports_released")
    side_fields = ("id", "deck", "tier", "mode", "think_ms", "deck_sha256")
    round_fields = [f"round{i}_{key}" for i in (1, 2, 3) for key in ("p1", "p2", "winner", "turnIndex")]
    fields = [*simple, *round_fields, "A_win", "A_loss", "B_win", "B_loss", "draw", "failed",
              *report["engine"], *(f"{seat}_{key}" for seat in ("p1", "p2") for key in side_fields)]
    with (output / "matches.csv.tmp").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for match in matches:
            result = match["result"]
            sides = {}
            for seat in ("p1", "p2"):
                data = match[seat]
                sides.update({f"{seat}_{key}": data[key] for key in side_fields if key != "deck_sha256"})
                sides[f"{seat}_deck_sha256"] = report["decks"][data["deck"]]["sha256"]
            rounds = {f"round{i}_{key}": row[key] for i, row in enumerate(match.get("rounds", []), 1)
                      for key in ("p1", "p2", "winner", "turnIndex")}
            writer.writerow({**{key: match.get(key) for key in simple}, **rounds, **report["engine"], **sides,
                             "A_win": int(result == "A"), "A_loss": int(result == "B"),
                             "B_win": int(result == "B"), "B_loss": int(result == "A"),
                             "draw": int(result == "draw"), "failed": int(result == "error")})
    (output / "matches.csv.tmp").replace(output / "matches.csv")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("client", "loader", "host-dir", "prior", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--dotnet", default="dotnet")
    parser.add_argument("--runtime", type=Path, help="Pinned host executable for the driver and workers")
    for side, deck, mode in (("a", "open7-53714", "baseline"), ("b", "open7-53726", "candidate")):
        parser.add_argument(f"--deck-{side}", default=deck)
        parser.add_argument(f"--tier-{side}", choices=TIERS, default="easy")
        parser.add_argument(f"--mode-{side}", choices=MODES, default=mode)
        parser.add_argument(f"--think-ms-{side}", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--matches", type=int, default=2)
    parser.add_argument("--swap-sides", action="store_true")
    parser.add_argument("--worker-startup", type=float, default=30)
    parser.add_argument("--match-timeout", type=float, default=300)
    args = parser.parse_args()
    numeric = (args.matches, args.think_ms_a, args.think_ms_b, args.worker_startup, args.match_timeout)
    if not all(0 < number < float("inf") for number in numeric):
        parser.error("Match count and timeouts must be positive and finite")
    increments = (args.matches - 1) // (2 if args.swap_sides else 1)
    if not 0 <= args.seed <= args.seed + increments <= 2147483647:
        parser.error("All scheduled seeds must be between 0 and 2147483647")
    return args


def main():
    args = arguments()
    executable = shutil.which(args.dotnet)
    if not executable:
        raise FileNotFoundError(f".NET SDK executable not found: {args.dotnet}")
    dotnet = str(Path(executable).resolve())
    client, loader, original_host, prior, output = (
        path.resolve() for path in (args.client, args.loader, args.host_dir, args.prior, args.output))
    output.mkdir(parents=True)
    data = client / "Gwent_Data"
    game_hash = digest(data / "Managed/Assembly-CSharp.dll")
    host_hash = digest(original_host / f"{HOST_NAME}.dll")
    if game_hash != GAME_ASSEMBLY or host_hash != HOST_SHA256:
        raise ValueError("Unsupported client assembly or GwentHost.Core build")
    engine = {
        "rules_version": deck_library.VERSION, "engine_sha256": game_hash, "host_sha256": host_hash,
        "definitions_sha256": digest(data / "StreamingAssets/data_definitions"),
        "gwent_ai_version": "0.5.0", "ai_sha256": digest(original_host / "GwentAI.dll"),
        "loader_sha256": digest(loader / "MelonLoader.dll"),
        "harmony_sha256": digest(original_host / "0Harmony.dll"),
        "prior_sha256": prior_checksum(prior),
    }
    first = dict(id="A", deck=args.deck_a, tier=args.tier_a, mode=args.mode_a, think_ms=args.think_ms_a)
    second = dict(id="B", deck=args.deck_b, tier=args.tier_b, mode=args.mode_b, think_ms=args.think_ms_b)
    report = {
        "schema_version": 2, "engine": engine, "platform": platform.platform(), "sides": [first, second],
        "seed": args.seed, "scheduled_matches": args.matches, "swap_sides": args.swap_sides,
        "worker_startup_seconds": args.worker_startup, "match_timeout_seconds": args.match_timeout,
        "decks": export_decks(output, [args.deck_a, args.deck_b]), "matches": [],
    }
    save_report(output, report)
    try:
        with tempfile.TemporaryDirectory(prefix=".work-", dir=output) as folder:
            stage = Path(folder)
            env = clean_environment(stage)
            report["dotnet_sdk"] = subprocess.check_output([dotnet, "--version"], cwd=HERE, env=env,
                                                            timeout=15, text=True).strip()
            if args.runtime:
                dotnet = str(args.runtime.resolve(strict=True))
            report["dotnet_runtimes"] = subprocess.check_output([dotnet, "--list-runtimes"], cwd=HERE, env=env,
                                                                 timeout=15, text=True).splitlines()
            host = stage / "host"
            shutil.copytree(original_host, host)
            command = [str(Path(executable).resolve()), "build", str(HERE / "Match.csproj"), "-c", "Release", "--disable-build-servers",
                       "--artifacts-path", str(stage / "build"), "--output", str(stage / "driver"),
                       "-p:UseSharedCompilation=false",
                       f"-p:HostDir={host}", f"-p:ClientDir={client}"]
            build = Process(command, directory=stage, env=env,
                            stdout=output / "build.stdout", stderr=output / "build.stderr")
            try:
                if (code := build.wait(120)) != 0:
                    raise RuntimeError(f"Match driver build failed ({code}). See build.stdout and build.stderr.")
            finally:
                build.close()
            shutil.copyfile(stage / "driver/Match.dll", host / "Match.dll")
            worker = [dotnet, str(host / f"{HOST_NAME}.dll"), "--client", str(client), "--loader", str(loader),
                      "--search-worker", "--port", "0", "--memory-limit", "2048"]
            driver = [dotnet, "exec", "--depsfile", str(host / f"{HOST_NAME}.deps.json"),
                      "--runtimeconfig", str(host / f"{HOST_NAME}.runtimeconfig.json"), str(host / "Match.dll")]
            inputs = {"Client": str(client), "Loader": str(loader), "Prior": str(prior)}
            for plan in plan_matches(first, second, args.seed, args.matches, args.swap_sides):
                outcome = execute_match(plan, output / f"match-{plan['match']:03}", inputs,
                                        worker, driver, env, args.worker_startup, args.match_timeout)
                report["matches"].append(outcome)
                save_report(output, report)
                print(f"Match {plan['match']}: {outcome['result']}" +
                      (f" — {outcome['error']}" if outcome["error"] else ""), flush=True)
                if not outcome["cleanup_ok"]:
                    break
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        report["run_error"] = "interrupted" if isinstance(error, KeyboardInterrupt) else str(error)
        print(f"Headless harness: {report['run_error']}", file=sys.stderr)
    finally:
        save_report(output, report)
    return 1 if "run_error" in report or report["summary"]["errors"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Headless harness: {error}")
