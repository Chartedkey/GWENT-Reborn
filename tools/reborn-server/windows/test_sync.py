"""Synthetic end-to-end test with the actual TLS transport, backend SQLite and Python core."""
import ast
import importlib.util
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

here = Path(__file__).resolve().parent
adapter, host, schema = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
# Keep the old adapter unmodified. Only the two approved capacity limits differ.
legacy = (adapter/"profile_contract.py").read_text()
modern = (here.parents[1]/"profile_contract.py").read_text()
assert 'MAX_SIZE = 1_500_000' in legacy and 'items(data["cards"], 10000)' in legacy
assert legacy.replace('MAX_SIZE = 1_500_000', 'MAX_SIZE = 20_000_000').replace(
    'items(data["cards"], 10000)', 'items(data["cards"], 100000)') == modern
sys.path[:0] = [str(adapter), str(adapter/"lan-core")]
from linked import request, Rejected, CertificateMismatch
from profile_sync import sync
from profile_contract import encode, project
from unified_profiles import connect, database

for name, digest in [("db.py","a292327656e02aa004ca22a84301563950b84cb4b7575517358f4ab8a56426f7"),
                     ("server.py","354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258")]:
    assert sha256((schema/name).read_bytes()).hexdigest() == digest
source = ast.parse((schema/"server.py").read_bytes())
starters, = [ast.literal_eval(n.value) for n in source.body if isinstance(n, ast.Assign)
             and getattr(n.targets[0], "id", "") == "STARTER_DECKS"]
assert len(starters) == 5


def backend(root):
    path = database(root, "offline").parent
    path.mkdir(exist_ok=True,parents=True)
    os.environ["GWENT_DATA_DIR"] = str(path)
    spec = importlib.util.spec_from_file_location("test_backend", schema/"db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.DB_PATH) == path/"gwent.db"
    module.init_db()
    return module


proof = None
uid = 2**53 + 101
other = uid + 1


def cli(*args):
    p = subprocess.run([host, *args], capture_output=True, timeout=60)
    if p.returncode:
        raise RuntimeError("Service control failed: "+args[0])
    return p.stdout.decode("utf-8-sig")


def admin(op, value=""):
    if proof:
        proof.stdin.write(json.dumps(dict(op=op, value=value))+"\n")
        proof.stdin.flush()
        response = proof.stdout.readline()
    else:
        response = cli("devices", op, value)
    result = json.loads(response)
    assert result["ok"], op
    return result["result"]


def enroll(player, replace=""):
    card = admin("replace" if replace else "invite", replace)["card"].split()
    if replace:
        assert card[:2] == ["RS2",str(player)]
    address, pin, ticket = card[-3:]
    config = dict(player=str(player), address=address, pin=pin, token=secrets.token_hex(32))
    device = sha256(bytes.fromhex(config["token"])).hexdigest()
    request(config, "enroll", dict(name="Synthetic", nickname="Тест", installation=str(uuid4()), ticket=ticket))
    assert admin("status")["pending"]["id"] == device
    admin("approve-replacement" if replace else "approve", device)
    assert request(config, "check", {})["status"] == "linked"
    return config, device


def fixture(player):
    cards = [dict(id=i+100001, state="New", card_definition=dict(
        id=(110000+i)*100+i%2, card_template_id=110000+i, rarity=4, premium=bool(i%2), is_deleted=False))
        for i in range(2200)]
    deck = dict(id=1, name="Тестовая", user_id=player, faction="Scoiatael", is_current=True,
                user_cards=[dict(id=c["id"], card_definition=None, state="New") for c in cards[:26]])
    deck["id"] = 6
    return dict(cards=cards, decks=[dict(d,user_id=player) for d in starters]+[deck], next_card_id=102201, experience=4321, level=7, filled_cells=2,
                inventory={"1": 7}, card_packs={}, currencies=[
                    dict(currency=dict(id=n,name=name), amount=99999, expiration=[])
                    for n,name in enumerate(("Gold","Scraps","Powder"),1)], local_only="not transferred")


def create(root, player):
    module = backend(root)
    module.save_user(dict(id=player,username="Тест"))
    data = module.load_data(player)
    assert "experience" not in project(data,player)
    data.update(fixture(player))
    module.save_data(data,player)
    module._get_conn().close()


def load(root, player=uid):
    with connect(database(root,"offline"),read_only=True) as db:
        return json.loads(db.execute("SELECT data FROM users WHERE id=?", (player,)).fetchone()[0])


def edit(root, **values):
    data = dict(load(root), **values)
    with connect(database(root,"offline")) as db, db:
        db.execute("UPDATE users SET data=? WHERE id=?", (json.dumps(data), uid))


def rejects(error, func, *args):
    try:
        func(*args)
    except error:
        return
    raise AssertionError("Expected refusal")


def test(folder):
    a, b, fresh = (folder/name for name in ("первый","второй","новый"))
    create(a, uid)
    create(b, other)
    admin("enable","127.0.0.1")
    one, first = enroll(uid)
    two, second = enroll(other)
    rejects(Rejected, sync, a, one, "adopt")
    admin("sync-on", first)
    admin("sync-on", second)
    rejects(CertificateMismatch, request, dict(one,pin="0"*64), "profile", {"op":"read"})
    rejects(Rejected, request, dict(one,player=str(other)), "profile", {"op":"read"})
    assert sync(a,one) == "consent-required"
    assert request(one,"profile",{"op":"read"})["head"] == [0,""]
    assert sync(a,one,"adopt") == sync(b,two,"adopt") == "published"
    assert sync(a,one) == "current"
    read = lambda: request(one,"profile",{"op":"read"})
    original = read()
    assert original["data"] == project(load(a),uid) and "local_only" not in original["data"]
    assert request(two,"profile",{"op":"read"})["profile"] != original["profile"]
    print("PASS consent, pinned TLS, two devices with matching nicknames and distinct IDs, 2200 cards")
    data = original["data"]
    packet = dict(op="publish",profile=original["profile"],base=[0,""],data=data,digest=original["head"][1])
    assert request(one,"profile",packet)["status"] == "unchanged"
    rejects(ValueError, request, one,"profile",dict(packet,digest="a"*64))
    rejects(ValueError, request, one,"profile",dict(packet,data=dict(data,token="forbidden")))
    rejects(ValueError, request, two,"profile",packet)
    invalid = fixture(uid)
    invalid["decks"][0]["user_cards"][0]["id"] = 999
    rejects(ValueError,project,invalid,uid)
    rejects(ValueError,project,dict(data,card_packs={"1":{}}),uid)
    assert read() == original
    print("PASS replay, digest and owner checks, dangling cards and unfinished kegs rejected")
    if not proof:
        view=json.loads(cli("profile-view",original["profile"]))["result"]
        assert view["requested"] and view["copies"]==2200 and len(view["decks"])==6 and view["Gold"]==99999
        assert len(view["collection"])==2200 and view["level"]==7 and view["experience"]==4321
        assert any("Цири (112101)" in name for name in view["collection"])
        profile = original["profile"]
        token = json.loads(cli("profile-copy", profile, "1"))["result"]["token"]
        cli("profile-label",profile,"","Тестовая метка")
        cli("restart")
        assert read() == original
        bundle=json.loads(cli("backup"))["result"]["name"]
        restored=json.loads(cli("restore",bundle))["result"]["database"]
        with sqlite3.connect(Path(restored).as_uri()+"?mode=ro",uri=True) as db:
            assert db.execute("SELECT digest FROM profile_state_v1 WHERE profile_id=?",
                              (original["profile"],)).fetchone()[0] == original["head"][1]
        print("PASS Windows SCM restart, verified snapshot and isolated restore")
    admin("disable")
    edit(a,experience=4500)
    assert sync(a,one) == "offline" and load(a)["experience"] == 4500
    admin("enable","127.0.0.1")
    def lost(*args):
        response = request(*args)
        if args[2]["op"] == "publish":
            raise TimeoutError()
        return response
    assert sync(a,one,transport=lost) == "unconfirmed"
    assert sync(a,one) == "acknowledged" and read()["head"][0] == 2
    assert sync(a,one,"restore") == "occupied"
    assert sync(fresh,one,"restore") == "restored"
    assert project(load(fresh),uid) == project(load(a),uid)
    edit(fresh,level=8)
    assert sync(fresh,one) == "published"
    assert sync(a,one) == "downloaded"
    assert load(a)["local_only"] == "not transferred" and load(a)["level"] == 8
    assert len(list(a.glob("Backups/ProfileSync/*/gwent.db"))) == 2
    print("PASS offline progress, lost acknowledgement, restore and download with verified backups")
    edit(a,experience=4900)
    edit(fresh,experience=5000)
    assert sync(a,one) == "published"
    assert sync(fresh,one) == "conflict" and load(fresh)["experience"] == 5000
    assert read()["data"]["experience"] == 4900
    stale = dict(data,experience=5533)
    assert request(one,"profile",dict(packet,base=original["head"],data=stale,
                                      digest=encode(stale,uid)[1]))["status"] == "conflict"
    assert read()["head"][0] == 4
    assert sync(b,two) == "current"
    assert sync(a,one,transport=lambda *_: original) == "diverged"
    race = folder/"race"
    assert sync(race,one,"restore") == "restored"
    edit(race,experience=5010)

    def concurrent_edit(*args):
        response = request(*args)
        if args[2]["op"] == "publish":
            edit(race,experience=5020)
        return response

    assert sync(race,one,transport=concurrent_edit) == "local-changed"
    assert load(race)["experience"] == 5020 and sync(race,one) == "conflict"
    assert read()["data"]["experience"] == 5010
    # Force an interruption between the user row update and revision write.
    with connect(database(a,"offline")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO users(id,username,created_date,data) VALUES(?,?,?,?)",
                   (other, "Second", "synthetic", '{"untouched":true}'))
        db.execute("""CREATE TRIGGER abort_revision BEFORE UPDATE ON reborn_sync_v1
            BEGIN SELECT RAISE(ABORT, 'test interruption'); END""")
        db.commit()
        rejects(sqlite3.IntegrityError,sync,a,one)
        assert load(a)["experience"] == 4900
        assert db.execute("SELECT revision FROM reborn_sync_v1 WHERE uid=?", (uid,)).fetchone() == (4,)
        db.execute("DROP TRIGGER abort_revision")
        db.commit()
        assert sync(a,one) == "downloaded"
        assert load(a)["experience"] == 5010 and load(a,other) == {"untouched":True}
    assert sync(a,dict(one,pin="0"*64)) == "wrong-server"
    print("PASS active WAL, interrupted local transaction, retry and isolation within one database")
    print("PASS older server state and racing local write do not replace local progress")
    if not proof:
        rejects(RuntimeError,cli,"profile-restore",profile,"5",token)
        admin("sync-off",first)
        assert request(one,"presence",{})["status"]=="waiting"
        rejects(RuntimeError,cli,"profile-restore",profile,"5",token)
        assert request(one,"leave",{})["status"]=="offline"
        result = json.loads(cli("profile-restore",profile,"5",token))["result"]
        assert result == dict(changed=True,revision=6)
        admin("sync-on",first)
        assert sync(a,one) == "downloaded" and load(a)["experience"]==4321
        assert sync(race,one)=="conflict" and load(race)["experience"]==5020
        assert sync(b,two)=="current"
        journal=json.loads(cli("profile-events",profile))["result"]
        assert journal["label"]=="Тестовая метка"
        safety,=[e for e in journal["events"] if e["kind"]=="safety"]
        admin("sync-off",first)
        cli("profile-restore",profile,"6",safety["token"])
        admin("sync-on",first)
        assert sync(a,one)=="downloaded" and load(a)["experience"]==5010
        print("PASS pause gate, archive, undo, nickname preserved, offline edits isolated")
    new, device = enroll(uid,first)
    rejects(Rejected,request,one,"profile",{"op":"read"})
    assert request(new,"profile",{"op":"read"})["profile"] == original["profile"]
    assert sync(folder/"replacement",new,"restore") == "restored"
    assert project(load(folder/"replacement"),uid) == project(load(a),uid)
    module = backend(folder/"replacement")
    try:
        assert module.get_user_by_id(uid)["username"] == "Тест"
        assert project(module.load_data(uid),uid) == project(load(a),uid)
    finally:
        module._get_conn().close()
    print("PASS GwentAI 0.5.0 DB reader, five starter deck layouts and user deck on synthetic collection")
    admin("sync-off",device)
    rejects(Rejected,request,new,"profile",{"op":"read"})
    assert request(new,"presence",{})["status"] == "waiting"
    assert request(two,"presence",{})["status"] == "paired"
    print("PASS divergent edits, stale write, approved replacement, revocation, independent presence")


with TemporaryDirectory() as tmp:
    if host.suffix == ".dll":
        # macOS aliases /var to /private/var. Give the proof host a canonical
        # temporary parent without weakening the core's symlink guard.
        proof = subprocess.Popen(["dotnet",host,sys.executable,here/"core.py"], stdin=subprocess.PIPE,
                                 env=dict(os.environ, TMPDIR=str(Path(tmp).resolve())),
                                 stdout=subprocess.PIPE, encoding="utf8", text=True)
    else:
        assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
        assert not (Path(os.environ["ProgramData"])/"RebornServerW1").exists()
        assert not json.loads(cli("status"))["installed"]
        cli("install")
        cli("start")
    try:
        test(Path(tmp).resolve())
    finally:
        if proof:
            proof.stdin.close()
            assert proof.wait(timeout=20) == 0
        else:
            cli("uninstall")
