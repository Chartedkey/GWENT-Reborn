"""Reproduce the legacy match lifecycle limits on a disposable TLS loopback relay."""
import argparse
import asyncio
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lan-b0"))
from relay_probe import ALICE, BOB, make_tls, run_case


async def main(root, folder):
    tls = make_tls(root, folder)
    for departed_slot in (1, 2):
        await run_case(root, tls, ALICE, BOB, True, True, observe_disconnect=departed_slot)
    ids = await run_case(root, tls, ALICE, BOB, True, True, finish=True, attempts=2, clock=1797083300)
    if ids != [1797083300, 1797083300]:
        raise AssertionError(f"Expected reproduction of a duplicate legacy ID, got {ids}")
    print("B1 observation: two independent rooms started in one simulated second share a legacy GameServiceID")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gwent_ai", type=Path)
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="reborn-b1-") as directory:
        asyncio.run(main(arguments.gwent_ai.resolve(), Path(directory) / "certs"))
