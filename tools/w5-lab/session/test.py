import importlib.util
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import time
import zipfile

spec = importlib.util.spec_from_file_location('diagnostic_export',Path(sys.argv[1])/'diagnostic_export.py')
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)


def tests(root):
    secret = "SecretFixture612"
    assert e.add_event("[W5.4.1] selected strategist pool=78", "melonloader") == "event=opponent_selected role=strategist pool=78"
    assert e.add_event("[W5.4.1] selected forest-5 pool=78", "melonloader") == "event=opponent_selected role=forest-5 pool=78"
    assert e.add_event("[W5.4.1] recorded experimenter", "melonloader") == "event=opponent_recorded role=experimenter"
    assert e.add_event("[W5.4.1] selected " + secret, "melonloader") == "event=opponent_fallback"
    verbs = ("play 3 P1 Melee 1","pass","mulligan 5","finish-mulligan","target 1","untarget 1",
             "target-row P2 Siege","untarget-row P2 Ranged","finish-targets","choose 2","unchoose 2","finish-choice")
    clean=e.clean_match(dict(moves=[dict(move="P1 "+v+" # "+secret) for v in verbs]+
                                [None,dict(move="P1 target-row P2 "+secret),dict(move="P1 target 1 1")],
                            ai_decisions=[dict(Request="TargetLocations"),dict(Request=secret)]))
    assert clean==e.clean_match(clean) and secret not in json.dumps(clean)
    assert [m["move"] for m in clean["moves"]]==["P1 "+v for v in verbs]
    assert clean["moves_missing"]==3 and clean["unknown_requests"]==1
    assert clean["ai_decisions"][0]["Request"]=="TargetLocations"
    config = root/'Settings'
    config.mkdir()
    (config/'BotTuning-macOS.json').write_text(json.dumps(dict(key=secret,samples=[dict(workers=2,rate=204)])))
    path=root/"Profiles/History/ByProfile/1234567"
    path.mkdir(parents=True)
    melon=root/"Game/Client/MelonLoader"
    melon.mkdir(parents=True)
    t = int(time.time()*1000)-120000
    item = dict(moves=[dict(move="P1 play 3 P1 Melee 1 # "+secret,round=1),dict(move=secret)],
        kind="casual",seed=12,profile_id=secret,agent=dict(workers=2),tier="hard",
        ai_decisions=[dict(Ms=1700,Request="PlayCard",Source="workers 2/2/2 1700 ms",
                           Work=dict(Simulations=3400),Top=[secret])])
    if len(sys.argv)>2:
        fixture = json.loads(Path(sys.argv[2]).read_text())
        clean = e.clean_match(fixture)
        assert len(clean['moves'])==len(fixture['moves'])
        print("Verified private replay:",len(clean['moves']),len(clean['ai_decisions']))
    for i in range(2):
        (path/f"20261222-222710-{i}.json").write_text(json.dumps(item))
    (melon/"Latest.log").write_text("[GwentAI] replay failed: no request for replayed move 33 "+secret)
    meta=dict(tier="hard",workers=2,automatic=1,started_ms=t,worker_cap=4,cpu_choice=4,pressure=2)
    e.save_session(root,'macOS',meta)
    assert e.adaptive_workers(root,"hard",4,4)==(4,1)
    assert e.adaptive_workers(root,"normal",6,6)==(4,0)
    (melon/"Latest.log").write_text("Search workers unavailable "+secret)
    e.save_session(root,'macOS',dict(meta,started_ms=t+1))
    assert e.adaptive_workers(root,"hard",4,4)==(1,0)
    for i in range(2,12):
        e.save_session(root,"macOS",dict(meta,started_ms=t+i,tier="normal" if i==11 else "hard"))
    folder=e.store_folder(root,"macOS")
    assert len(e.recent(folder))==10
    last=e.recent(folder)[0]
    content=json.loads(last.read_text())
    content["meta"]["raw"]=secret
    content["matches"][0]["moves"].append({"move":secret})
    last.write_text(json.dumps(content))
    (root/"Settings"/"device.v1").write_text(secret)
    assert e.document(root,"../bad")=={}
    if sys.platform!="win32":
        (root/'link.log').symlink_to(root/"Settings"/"device.v1")
        try:
            e.checked_file(root,"link.log",100)
            raise AssertionError("symlink accepted")
        except OSError:
            pass
    with zipfile.ZipFile(e.export(root,"macOS","0.1.8-test.47")) as z:
        assert z.testzip() is None
        assert not any(secret.encode() in z.read(n) for n in z.namelist())
        summary=json.loads(z.read("Summary.json"))
        assert len(summary["sessions"])==10 and summary["matches"]==20
        assert summary["sessions"][0]["tier"]=="normal"
        assert summary["sessions"][0]["worker_fallback"]==1
        assert json.loads(z.read("Performance/Calibration.json"))["samples"][0]["rate"]==204
    assert e.adaptive_workers(root,"hard",4,4,"Windows")== (4,0)
    e.capture_windows(root,meta)
    assert e.adaptive_workers(root,"hard",4,4,"Windows")== (1,0)
    assert e.adaptive_workers(root,"hard",2,4,"Windows")== (2,0)
    cli = [sys.executable,"-I","-B",e.__file__,"--root",str(root),"--platform","Windows",
           "--version","0.3.3-test.57","--recommend","hard","4"]
    assert subprocess.check_output(cli).strip()==b"1 0"
    with zipfile.ZipFile(e.export(root,"Windows","0.3.3-test.57")) as z:
        assert json.loads(z.read("Summary.json"))["matches"]==2
        assert not any(secret.encode() in z.read(n) for n in z.namelist())


def adaptation(root):
    for platform in ("Windows","macOS"):
        folder=e.store_folder(root,platform,True)
        def record(i,n,speed,**extra):
            data=dict(tier="hard",workers=n,automatic=1,worker_cap=4,cpu_choice=4,pressure=2,
                      decisions=30,sim_per_second=speed,measured_ms=2000)
            data.update(extra)
            (folder/f"{1700000000000+i}-aaaaaaaa.json").write_text(json.dumps(dict(meta=data)))
        def pick():
            return e.adaptive_workers(root,"hard",4,4,platform)[0]
        record(0,4,90,automatic=0,worker_fallback=1)
        record(1,4,90,cpu_choice=6,worker_fallback=1)
        assert pick()==4
        record(2,4,80,partial_decisions=9)
        assert pick()==2
        record(3,2,100)
        assert pick()==4
        record(4,4,108)
        record(5,2,100)
        record(6,4,110)
        assert pick()==2
        record(7,4,180)
        record(8,4,180)
        assert pick()==4
        assert e.adaptive_workers(root,"hard",1,4,platform)==(1,0)


with tempfile.TemporaryDirectory() as test:
    adaptation(Path(test))
with tempfile.TemporaryDirectory() as test:
    tests(Path(test))
print("PASS W5.3 diagnostic rotation, matches, real throughput, fallback, tier isolation and privacy")
