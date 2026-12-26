"""One isolated process per full game, with dedicated search endpoints."""

from pathlib import Path
import os, json, subprocess, re, sys

root = Path.cwd()
host = Path(os.environ.get("H", root / "runtime/ai/dist/host-core"))
roster = root / "runtime/ai/data/decks"


def config(seed, first, hard, a, b, ports=(), limit=0):
    def side(n, deck):
        ishard = n == hard
        prefix = "gwentdb-" + deck + "-" if deck.isdigit() else "snapshot3-" + deck + ".json"
        (path,) = list((roster / "roster").glob(prefix + "*"))
        return dict(
            Deck=str(path),
            Tier="hard" if ishard else "impossible",
            Mode="baseline",
            ThinkMs=20000,
            Endpoint=ports[n - 1] if ports else "",
            Clock=3333 if ishard else 6666,
            Limit=limit * (1 if ishard else 2),
        )

    return dict(
        Client=str(root / "client"),
        Loader=str(root / "loader/MelonLoader"),
        Prior=str(roster),
        First=f"P{first}",
        Seed=seed,
        P1=side(1, a),
        P2=side(2, b),
    )


def run(name, data, exe="Match"):
    file = Path(name + ".json")
    file.write_text(json.dumps(data))
    with open(name + ".log", "w") as stream:
        subprocess.run(
            [
                "dotnet",
                "exec",
                "--depsfile",
                host / "GwentHost.Core.deps.json",
                "--runtimeconfig",
                host / "GwentHost.Core.runtimeconfig.json",
                host / (exe + ".dll"),
                file,
            ],
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
        )


if __name__ == "__main__":
    lane = int(sys.argv[1])
    ports = [
        re.search("listening ([0-9]+)", Path("p" + str(i)).read_text())[1]
        for i in [lane * 2, lane * 2 + 1]
    ]
    if len(sys.argv) < 3:
        for hard in [1, 2]:
            run(f"full{lane}{hard}", config(3712, 1 + lane, hard, "53726", "53726", ports))
        sys.exit(0)
    if sys.argv[2] != "prior":
        raise ValueError("use prior for the W5.2 control")
    # Separate historical control: the two Nilfgaard seeds used in W5.2.
    for seed in [1729, 1730]:
        for hard in [1, 2]:
            c = config(seed, 1 + lane, hard, "53714", "53714", ports)
            for s in ["P1", "P2"]:
                h = c[s]["Tier"] == "hard"
                c[s].update(Clock=500 if h else 1250, ThinkMs=500 if h else 1000, Mode="candidate")
            run(f"prior{seed}{lane}{hard}", c, "Prior")
