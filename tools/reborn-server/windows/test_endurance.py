"""W2.12, published Windows service on an empty hosted runner, synthetic devices only."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from uuid import uuid4

if (__name__ != "__main__" or not __debug__ or os.name != "nt" or
        os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
    raise SystemExit("Requires a clean GitHub-hosted Windows runner with assertions enabled")

import test_devices as api
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from profile_contract import encode

root = Path(Path(os.environ["RUNNER_TEMP"]).anchor) / "Reborn Server"
api.cli = root / "App/RebornServer.exe"
installer = Path('candidate/RebornServerSetup.exe').resolve(strict=True)
assert hashlib.sha256(installer.read_bytes()).hexdigest() == "bbd676a8df4ba4aabe1e0d8df4d7dda2e347515bd2440b2b505e097e2de2a667"
assert not root.exists() and root.drive.lower() != os.environ["SystemDrive"].lower()
assert not (Path(os.environ['ProgramData'])/'RebornServerW1').exists()
assert not (Path(os.environ['ProgramFiles'])/'Reborn Server W1').exists()
assert subprocess.run(['sc.exe','query','RebornServerW1'],capture_output=True).returncode == 1060
duration = int(os.getenv("SOAK_SECONDS", "600"))
assert 60 <= duration <= 10800


def result(*args):
    return json.loads(api.run(*args))["result"]


class Memory(ctypes.Structure):
    _fields_ = [('size', w.DWORD), ('faults', w.DWORD)] + [
        (key, ctypes.c_size_t) for key in ('peak', 'rss', 'pp', 'p', 'np', 'n', 'swap', 'high')]


def measure(pid, expected, terminate=False):
    # Check the image on the very handle used for measurement and crash injection.
    dll = ctypes.windll.kernel32
    dll.OpenProcess.restype = w.HANDLE
    handle = w.HANDLE(dll.OpenProcess(0x410 | int(terminate), False, pid))
    assert handle
    try:
        path, length = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
        assert dll.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length))
        assert Path(path.value).samefile(expected)
        if terminate:
            assert dll.TerminateProcess(handle, 1)
            return
        cpu = [ctypes.c_ulonglong() for _ in range(4)]
        assert dll.GetProcessTimes(handle, *(ctypes.byref(t) for t in cpu))
        mem = Memory(size=ctypes.sizeof(Memory))
        assert dll.K32GetProcessMemoryInfo(handle, ctypes.byref(mem), ctypes.sizeof(mem))
        return (cpu[2].value + cpu[3].value)/1e7, mem.rss, mem.peak
    finally:
        dll.CloseHandle(handle)


def processes():
    assert json.loads(api.run('health'))["status"] == "ok"
    status = result('overview')
    return (status['host_pid'], status['pid'])


images = [api.cli, api.cli.parent/'python/python.exe']


def recover(which):
    old = processes()
    start = time.monotonic()
    measure(old[which], images[which], True)
    while time.monotonic()-start < 75:
        time.sleep(1)
        if json.loads(api.run("status"))["status"] != "Running":
            continue
        try:
            new = processes()
        except (AssertionError, OSError):
            continue
        if not set(old).intersection(new):
            return round(time.monotonic()-start, 2)
    raise AssertionError("SCM did not bring both processes back")


def payload(player, rev):
    base = int(player[-1])*10000
    cards = [dict(id=i, state="New", card_definition=dict(id=(100000+base+i)*100, card_template_id=100000+base+i,
        premium=False, rarity=4, is_deleted=False)) for i in range(1,1751)]
    deck = dict(id=1, name="Synthetic", user_id=int(player), faction="Scoiatael", is_current=True,
                user_cards=[dict(id=i) for i in range(1,27)])
    return dict(cards=cards, next_card_id=1751, decks=[deck], experience=base+rev, level=1, inventory={},
                currencies=[dict(currency=dict(id=i,name=k), amount=base+i, expiration=[])
                            for i,k in enumerate(("Gold","Scraps","Powder"),1)])


class Player:
    def __init__(self, number):
        self.client = api.Client(str(1000000000000+number))
        self.client.enroll(("Windows","Mac")[number-1])
        api.admin("sync-on", self.client.identity)
        self.player = self.client.player
        state = self.ask("read")
        self.profile, self.head, self.data = state["profile"], state["head"], None
        assert self.head == [0,""]

    def ask(self, op, **args):
        return self.client.request('profile', op=op, player=self.client.player, **args)

    def verify(self):
        state = self.ask("read")
        assert state["profile"] == self.profile and state["head"] == self.head and state["data"] == self.data

    def write(self):
        rev = self.head[0]+1
        data = payload(self.player, rev)
        digest = encode(data, self.player)[1]
        msg = dict(profile=self.profile, base=self.head, data=data, digest=digest)
        ack = self.ask("publish", **msg)
        assert ack["status"] == "published" and ack["head"] == [rev,digest]
        self.head, self.data = ack["head"], data
        if rev == 1:
            assert self.ask("publish", **msg)["status"] == "unchanged"
            stale = payload(self.player, 99)
            assert self.ask("publish", profile=self.profile, base=[0,""], data=stale,
                            digest=encode(stale,self.player)[1])["status"] == "conflict"
        self.verify()


def receipt(players):
    a,b = (p.client for p in players)
    a.request()
    pair = b.request(player=b.player,activity="menu")["pair"]
    packet = dict(pair=pair,match_id=str(uuid4()),p1=a.player,p2=b.player,winner='p1',a=2,b=1,
                  f1=2,f2=8,seconds=92,reason="completed")
    for client in (a,a,b,b):
        assert client.request("result",player=client.player,**packet)["status"] == "stored"


def check(players):
    assert set(p["id"] for p in result("profile-list")) == set(p.profile for p in players)
    for p in players:
        p.verify()
        match, = result("history",p.profile)
        assert match["status"] == "agreed" and match["rounds"] == [2,1]


def exercise():
    assert api.admin('enable','127.0.0.1')['active']
    players = [Player(1), Player(2)]
    receipt(players)
    stats = {"version":"0.2.9","restarts":0,"crash_recovery_seconds":{}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        def together(write):
            barrier = threading.Barrier(2,timeout=10)
            def operation(p):
                barrier.wait()
                p.write() if write else p.verify()
            list(pool.map(operation,players))
        together(True)
        check(players)
        for _ in range(5):
            old = processes()
            api.run("restart")
            assert old != processes()
            check(players)
            stats["restarts"] += 1
        for index,name in ((1,"core"),(0,"host")):
            stats["crash_recovery_seconds"][name] = recover(index)
            check(players)
        print("PASS concurrent TLS, stale writes, duplicate receipts, restart and crash recovery",flush=True)
        pids = processes()
        readings = []
        start = time.monotonic()
        cycles = snapshots = 0
        while True:
            if cycles%5 == 0:
                assert processes() == pids
                mem = [measure(pid,path) for pid,path in zip(pids,images)]
                elapsed = time.monotonic()-start
                readings.append([elapsed,sum(x[0] for x in mem),sum(x[1] for x in mem)])
                if elapsed >= duration:
                    break
            if cycles%30 == 0:
                assert len(result("backup")["sha256"]) == 64
                snapshots += 1
                print(f"{int(time.monotonic()-start)}s · {cycles} concurrent cycles",flush=True)
            together(cycles%5 == 0)
            cycles += 1
            time.sleep(max(0,start+2*cycles-time.monotonic()))
    check(players)
    assert cycles >= duration//3
    assert all(row["valid"] for row in result("backup-list")["items"])
    logs = "".join(p.read_text(encoding="utf-8",errors="replace") for p in (root/"Logs").glob("*.log*"))
    assert not any(token in logs for token in api.private)
    cpu = [(b[1]-a[1])/(b[0]-a[0])*100/os.cpu_count() for a,b in zip(readings,readings[1:])]
    rss = [r[2]/1048576 for r in readings]
    stats.update(seconds=round(readings[-1][0],1),paired_cycles=cycles,versions_per_player=players[0].head[0],
                 snapshots=snapshots,logical_processors=os.cpu_count(),samples=len(readings),
                 mean_cpu_percent=round((readings[-1][1]-readings[0][1])*100/os.cpu_count()/(readings[-1][0]-readings[0][0]),3),
                 max_interval_cpu_percent=round(max(cpu),2),max_sampled_rss_mib=round(max(rss),1),
                 rss_first_samples_mib=round(statistics.median(rss[:5]),1),rss_last_samples_mib=round(statistics.median(rss[-5:]),1),
                 peak_rss_mib_by_process=dict(zip(("host","core"), [round(x[2]/1048576,1) for x in mem])))
    api.run("stop")
    with sqlite3.connect((root/"Data/reborn-server.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchall()==[("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT COUNT(*) FROM match").fetchone()==(1,)
        assert db.execute("SELECT COUNT(*) FROM receipt").fetchone()==(2,)
    db.close()
    api.run("start")
    check(players)
    print("PASS endurance",json.dumps(stats),flush=True)
    Path("metrics.json").write_text(json.dumps(stats,indent=2)+"\n",encoding="utf-8")


subprocess.run([installer,"--ci"], env=dict(os.environ,REBORN_CI_VOLUME=root.anchor),check=True,timeout=170)
try:
    assert (api.cli.parent/"server-version.txt").read_text().strip()=="0.2.9.0"
    exercise()
finally:
    api.run("uninstall")
