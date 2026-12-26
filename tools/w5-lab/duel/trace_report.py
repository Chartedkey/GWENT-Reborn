"""Verify event order against engine results and export counts only. No raw hands."""

from collections import Counter
import csv
from fractions import Fraction
import json
from pathlib import Path
import sys
import re

from analyze import blocks, records

SEATS = ("P1", "P2")


def exact(values):
    """Two-sided blocked sign flip. DP keeps the test cheap with many blocks."""
    hist = Counter({0: 1})
    for delta in values:
        nxt = Counter()
        for x, n in hist.items():
            nxt[x - delta] += n
            nxt[x + delta] += n
        hist = nxt
    return Fraction(
        sum(n for k, n in hist.items() if abs(k) >= abs(sum(values))), sum(hist.values())
    )


def winner(a, b):
    return "draw" if a == b else "P1" if a > b else "P2"


def position(state, prefix):
    return {
        f"{prefix}_{s}_{k}": state[s][k] for s in ("p1", "p2") for k in ("hand", "leader", "score")
    }


def check_round(r, events, score):
    decisions = [x for kind, x in events if kind == "DECISION" and x["request"] == "PlayCard"]
    passes = [x for kind, x in events if kind == "PASS"]
    ends = [x for kind, x in events if kind == "END"]
    assert len(ends) == 1 and ends[0]["scores"] == score
    assert len(passes) == 2 and {p["seat"] for p in passes} == set(SEATS), (r, passes)
    assert [x["seat"] for x in decisions if x["choice"] == "pass"] == [
        x["seat"] for x in passes if not x["automatic"]
    ]
    end = ends[0]["state"]
    assert score == [end[s.lower()]["score"] for s in SEATS]
    assert all(x["state"]["r"] == r for x in decisions + passes + ends)
    assert decisions, ("no PlayCard request", r)
    start = decisions[0]
    row = dict(
        r=r,
        first_action=start["seat"],
        first_action_pass=int(start["choice"] == "pass"),
        winner=winner(*score),
        plays=len(decisions),
        **position(start["state"], "open"),
    )
    for j, p in enumerate(passes, 1):
        row[f"pass{j}"] = p["seat"]
        row[f"auto{j}"] = int(p["automatic"])
        row.update(position(p["state"], f"pass{j}"))
    row.update(position(end, "end"))
    return row


def streams(name):
    data = []
    warnings = Counter()
    with open(name + ".log") as f:
        for line in f:
            if "but there was no request for it" in line:
                warnings["no_request"] += 1
                warnings["seltkirk"] += int("Card: Seltkirk " in line)
            if "already in Execution Stack" in line:
                warnings["in_stack"] += 1
            kind, _, payload = line.partition(" ")
            if kind not in {"DECISION", "PASS", "END", "MATCH"}:
                continue
            row = json.loads(payload)
            if kind == "MATCH":
                row["warnings"] = warnings
                yield data, row
                warnings = Counter()
                data = []
            else:
                data.append((kind, row))
    assert not data, "partial game"


def worker_stats(decisions, expected):
    fields = Counter()
    for d in decisions:
        source = d["source"]
        if not source.startswith("workers "):
            continue
        done, active, asked = map(int, re.match(r"workers (\d+)/(\d+)/(\d+) ", source).groups())
        assert 0 <= done <= active <= asked == expected
        fields["used"] += 1
        fields["full"] += int(done == expected)
        fields["partial"] += int(done != expected)
    return dict(
        workers=expected,
        worker_replies=fields["used"],
        full_replies=fields["full"],
        partial_replies=fields["partial"],
    )


def detail(name):
    config = json.loads(Path(name + ".json").read_text())
    expected = 0 if isinstance(config, list) else len(config["P1"]["Endpoint"].split(","))
    for g, (events, final) in zip(records(name, allow_local=True), streams(name), strict=True):
        gid = f"{g['seed']}-{g['opener']}-{g['p1']}"
        g["game"] = gid
        for key in ("no_request", "seltkirk", "in_stack"):
            g["driver_" + key] = final["warnings"][key]
        decisions = [x for k, x in events if k == "DECISION"]
        assert len(decisions) == g["decisions"]
        for d in decisions:
            assert d["state"]["r"] == d["round"]
        g["fallback_mulligan"] = sum(d["fallback"] for d in decisions if d["request"] == "Mulligan")
        for seat in SEATS:
            g[seat + "_fallback_initial"] = sum(
                d["fallback"]
                for d in decisions
                if d["request"] == "Mulligan" and d["round"] == 0 and d["seat"] == seat
            )
        g["fallback_play"] = sum(d["fallback"] for d in decisions if d["request"] == "PlayCard")
        g["pass_win"] = sum(d["source"] == "pass-to-win" for d in decisions)
        g["unfinished"] = sum(d["unfinished"] for d in decisions)
        g.update(worker_stats(decisions, expected))
        assert not g["fallbacks"] or expected
        if expected:
            assert g["worker_replies"] + g["pass_win"] + g["fallbacks"] + g["budget_keeps"] == len(
                decisions
            )
        for tier in ("hard", "impossible"):
            seat = "P1" if g["p1"] == tier else "P2"
            plays = [d for d in decisions if d["request"] == "PlayCard" and d["seat"] == seat]
            g[tier + "_passes"] = sum(d["choice"] == "pass" for d in plays)
            g[tier + "_extended"] = (
                sum(d["milliseconds"] > (3400 if tier == "hard" else 6800) for d in plays)
                if expected
                else ""
            )

        rounds = []
        scores = final["scores"]
        assert winner(sum(a >= b for a, b in scores), sum(a <= b for a, b in scores)) == g["winner"]
        for r, score in enumerate(scores, 1):
            rs = [(k, x) for k, x in events if x["state"]["r"] == r]
            rounds.append(dict(game=gid, **check_round(r, rs, score)))
        assert rounds[0]["first_action"] == g["opener"]
        assert len(rounds) == sum(kind == "END" for kind, _ in events)
        assert 2 * len(rounds) == sum(kind == "PASS" for kind, _ in events)
        yield g, rounds


def write_csv(name, rows):
    with open(name, "w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def balance(games):
    groups = blocks(games)
    for var, focus in (("side", "second"), ("tier", "impossible"), ("winner", "P2")):
        v = [
            sum(0 if g[var] == "draw" else 1 if g[var] == focus else -1 for g in group)
            for group in groups
        ]
        print(var, dict(Counter(g[var] for g in games)), v, round(float(exact(v)), 5))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) < 2:
        raise SystemExit("Pass game stems and enable assertions")
    data = [item for name in sys.argv[1:] for item in detail(name)]
    games = [g for g, rs in data]
    assert len(set(g["game"] for g in games)) == len(games)
    for mode in ("clock", "short"):
        subset = [g for g in games if g["mode"] == mode]
        if subset:
            print(mode, len(subset))
            balance(subset)
    write_csv("games.csv", games)
    write_csv("rounds.csv", [r for g, rs in data for r in rs])
