"""Recompute descriptive results from portable CSVs, without the client."""

from collections import Counter, defaultdict
import csv
import sys
from trace_report import balance, winner


def relative(seat, won):
    if seat == "draw":
        return "tied"
    return "draw" if won == "draw" else "win" if seat == won else "loss"


def compare(row, prefix, seat, include_leader):
    def value(p):
        key = f"{prefix}_{p}_"
        return int(row[key + "hand"]) + include_leader * int(row[key + "leader"])

    return (value("p1") - value("p2")) * (1 if seat == "P1" else -1)


def label(delta):
    return "more" if delta > 0 else "less" if delta < 0 else "even"


def read_pair(gpath, rpath):
    with open(gpath) as f:
        games = list(csv.DictReader(f))
    with open(rpath) as f:
        rounds = defaultdict(list)
        for row in csv.DictReader(f):
            rounds[row["game"]].append(row)
    assert len(rounds) == len(games) == len({g["game"] for g in games})
    for g in games:
        rs = rounds[g["game"]]
        assert [int(r["r"]) for r in rs] == list(range(1, len(rs) + 1))
        assert len(rs) in (2, 3) and rs[0]["first_action"] == g["opener"]
        assert [winner(*map(int, s.split(":"))) for s in g["rounds"].split()] == [
            r["winner"] for r in rs
        ]
        assert " ".join(r["end_p1_score"] + ":" + r["end_p2_score"] for r in rs) == g["rounds"]
        yield g, rs


def describe(pairs):
    games = [g for g, _ in pairs]
    balance(games)
    for k in (
        "decisions",
        "worker_replies",
        "full_replies",
        "partial_replies",
        "fallbacks",
        "fallback_mulligan",
        "fallback_play",
        "pass_win",
        "unfinished",
    ):
        print(k, sum(int(g[k]) for g in games))
    for tier in ("hard", "impossible"):
        play = sim = ms = 0
        for g in games:
            p = "P1" if g["p1"] == tier else "P2"
            play += int(g[p + "_plays"])
            sim += int(g[p + "_play_sims"])
            ms += int(g[p + "_play_ms"])
        print(tier, "PlayCard", play, "sim", round(sim / play, 2), "ms", round(ms / play, 2))
    info = defaultdict(Counter)
    for g, rs in pairs:
        a, b = rs[:2]
        w = a["winner"]
        win = g["winner"]
        op = g["opener"]
        firstpass = a["pass1"]
        dry = int(b["first_action_pass"])
        info["local search"][bool(int(g["fallbacks"])), g["tier"]] += 1
        for seat in ("P1", "P2"):
            info["fallback start"][seat, g[seat.lower()]] += int(g[seat + "_fallback_initial"])
        info["rounds"][len(rs)] += 1
        info["pass type"].update((r["r"], int(r["auto1"]), int(r["auto2"])) for r in rs)
        info["opening R1,match"][relative(op, w), relative(op, win)] += 1
        info["winner R1,dry,match"][dry, relative(w, win)] += 1
        info["pairing"][("mirror" if g["deck1"] == g["deck2"] else "mixed"), g["side"]] += 1
        info["reply by tier"][g[op.lower()], g["side"]] += 1
        info["R1 automatic"][int(a["auto1"])] += 1
        if not int(a["auto1"]):
            hand = int(a["pass1_" + firstpass.lower() + "_hand"])
            margin = (int(a["pass1_p1_score"]) - int(a["pass1_p2_score"])) * (
                1 if firstpass == "P1" else -1
            )
            info["first pass R1"][relative(firstpass, w), relative(firstpass, win)] += 1
            info["first pass lead R1"][label(margin), relative(firstpass, w)] += 1
            if margin > 0:
                info["R1 passed ahead,round/match"][
                    relative(firstpass, w), relative(firstpass, win)
                ] += 1
                info["R1 passed ahead,hand change"][
                    relative(firstpass, w), label(compare(a, "end", firstpass, False))
                ] += 1
            info["first pass hand R1"][hand] += 1
            info["first pass by opener"][firstpass == op, relative(firstpass, win)] += 1
        if len(rs) == 3:
            info["last round opener"][relative(rs[2]["first_action"], win)] += 1
            for inc in (False, True):
                adv = compare(rs[2], "open", "P1", inc)
                ahead = winner(adv, 0)
                info["R3 advantage" + ("+L" if inc else "")][relative(ahead, win)] += 1
        if w != "draw":
            assert b["first_action"] == w
            lead = (int(b["open_p1_score"]) - int(b["open_p2_score"])) * (1 if w == "P1" else -1)
            info["R2 first pass"][g[w.lower()], dry] += 1
            info["R2 zero zero, pass"][
                int(b["open_p1_score"]) == int(b["open_p2_score"]) == 0, dry
            ] += 1
            info["R2 score, pass"][label(lead), dry] += 1
            info["R2 hand, pass"][label(compare(b, "open", w, False)), dry] += 1
            info["R2 by deck"][g["deck" + w[1]], dry] += 1
            info["R2 close match"][dry, len(rs)] += 1
        else:
            continue
        for inc in (False, True):
            for moment, row, prefix in [
                ("after1", a, "end"),
                ("before2", b, "open"),
                ("after2", b, "end"),
            ] + ([("before3", rs[2], "open")] if len(rs) == 3 else []):
                d = compare(row, prefix, w, inc)
                info[moment + ("+L" if inc else "")][label(d), relative(w, win)] += 1
        if len(rs) == 3:
            if compare(a, "end", w, False) < 0:
                info["R1 deficit, R3 hand and win"][
                    label(compare(rs[2], "open", w, False)), relative(w, win)
                ] += 1
            info["after1 deficit vs start3"][
                label(compare(a, "end", w, False)), label(compare(rs[2], "open", w, False))
            ] += 1
            info["first mover start3"][
                label(compare(rs[2], "open", op, True)), relative(op, win)
            ] += 1
            info["R1 winner responds R3"][w != rs[2]["first_action"]] += 1
            info["pass into gain"][
                dry, compare(rs[2], "open", w, True) - compare(b, "open", w, True)
            ] += 1
    for k, c in info.items():
        print(k, dict(c))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    data = list(read_pair(*(sys.argv[1:] or ["games.csv", "rounds.csv"])))
    for mode in ("clock", "short"):
        part = [(g, rs) for g, rs in data if g["mode"] == mode]
        if part:
            print(mode, len(part))
            describe(part)
            if mode == "clock":
                for count in sorted({g["workers"] for g, rs in part}):
                    print("workers", count)
                    describe([(g, rs) for g, rs in part if g["workers"] == count])
