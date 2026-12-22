"""Check W4.8 against a disposable 0.2.14 Core, including old profile routes.

Usage: python -I -B collection48.py <staged launcher> <server checkout> <pinned deploy>
Runs the profile worker separately so it cannot import the client profile limits.
Only loopback requests, temporary accounts and generated balances. No assets required.
"""
from contextlib import contextmanager, closing
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from http.client import HTTPConnection
from http.server import HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from threading import Thread
from unittest.mock import patch


def worker(server):
    sys.path.insert(0, str(server / "tools/reborn-server/windows"))
    from test_progress import Integration, packet, w4
    import economy
    from profile_contract import encode

    from test_progress import bind

    class ElfProfile(Integration):
        def start(self, installation, anchor, local):
            index = w4.CANDIDATES.index("snapshot3-scoiatael-elf-swarm")
            body = bind(anchor, local, index=index)
            account = self.link(installation, body)
            return dict(body, profile=account["profile"])

    test = ElfProfile()
    try:
        test.setUp()
        row = test.p
        snapshot = test.link(test.home, packet(row))["result"]["snapshot"]
        data = snapshot["data"]
        # A second valid deck and one true spare. The public starter always has one deck.
        data["decks"].append(dict(data["decks"][0], id=2, is_current=False, name="Second"))
        spare = economy._add(data, data["cards"][1]["card_definition"]["id"])
        data.update(level=3, experience=900)
        for currency in data["currencies"]:
            currency["amount"] = 2000
        with w4.Progress(test.config.database).transaction() as db:
            w4._record(db, row["profile"], 11, snapshot["head"][0], "audit", data, {})
        large = dict(data, cards=list(data["cards"]))
        while len(large["cards"]) < 10001:
            economy._add(large, data["cards"][1]["card_definition"]["id"])
        size = len(encode(large, 11)[0])
        while len(large["cards"]) < 100000:
            economy._add(large, data["cards"][1]["card_definition"]["id"])
        full_size = len(encode(large, 11)[0])
        economy._add(large, data["cards"][1]["card_definition"]["id"])
        with test.assertRaises(ValueError):
            encode(large, 11)
        del large
        print(json.dumps([row["profile"], spare, size, full_size]), flush=True)
        for line in sys.stdin:
            action, args = json.loads(line)
            reply = test.link(test.home, packet(row, action, **args))["result"]
            print(json.dumps(reply), flush=True)
    finally:
        test.doCleanups()


@contextmanager
def serve(handler):
    with HTTPServer(("127.0.0.1", 0), handler) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()

        def request(method, path, body=None, expected=200):
            with closing(HTTPConnection(*http.server_address, timeout=10)) as conn:
                conn.request(method, path, json.dumps(body) if body is not None else None)
                with conn.getresponse() as result:
                    raw = result.read()
                    assert result.status == expected, (method, path, result.status, expected)
                    if raw and expected == 200:
                        return json.loads(raw)
        try:
            yield request
        finally:
            http.shutdown()
            thread.join()


def native(deploy, directory):
    for name, digest in {
        "server.py": "354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258",
        "arena.py": "2882c42415adf46cad365c7a831b0d0c5b86393c4e2da1971f64d8815f6ec248",
    }.items():
        assert sha256((deploy / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() == digest
    source = deploy / "server.py"
    code, marker, _ = source.read_text(encoding="utf8").partition(
        "server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)")
    assert marker
    values = dict(__file__=str(source), __name__="audit")
    sys.path.insert(0, str(deploy))
    with patch.dict(os.environ, GWENT_USE_SQLITE="0", GWENT_DATA_DIR=str(directory),
                    GWENT_BIND_HOST="127.0.0.1"):
        exec(compile(code, str(source), "exec"), values)
    return values


def run(root, launcher, deploy, server):
    tools = launcher / "tools"
    sys.path[:0] = [str(tools / x) for x in ("w45", "lan-core", ".")]
    import w46_runtime as runtime
    import w4_client
    import progression
    import delivery
    import economy
    from profile_contract import encode
    from kegs import CARDS
    profile, spare, size, full_size = json.loads(server.stdout.readline())
    account = "/users/11/"
    battle = "/internal/user_battle_deck/11"

    class Client(w4_client.Client):
        def call(self, action, **args):
            server.stdin.write(json.dumps([action, args]) + "\n")
            server.stdin.flush()
            return json.loads(server.stdout.readline())

        def _install(self, snapshot):
            assert snapshot["profile"] == profile
            assert encode(snapshot["data"], self.player)[1] == snapshot["head"][1]

        def sync(self):
            self.refresh()
            return dict(conflicts=self.device.view(w4_client.now())["conflicts"])

    def start():
        config = dict(player="11", address="127.0.0.1", pin="a"*64)
        resume = (root / "client").exists()
        c = Client(root / "client", config, resume=resume)
        if not resume:
            c.owner = [config["pin"], 11, profile]
            c.identity.write_text(json.dumps(c.owner), encoding="utf8")
        c.refresh()
        return c

    client = start()
    scope = native(deploy, root)
    original = client.device.view(w4_client.now())["data"]
    scope["save_data"](original, "11")
    deck = dict(original["decks"][0], name="Clone", is_current=False)
    batch = {"items": [{"id": spare}]}
    with serve(scope["GwentHandler"]) as req:
        created = req("POST", account+"decks", deck)
        assert created["id"] == 3
        req("DELETE", account+"decks/3")
        assert len(req("GET", account+"decks")["items"]) == 2
        req("POST", account+"cards/mill", batch)
        assert spare not in {c["id"] for c in scope["load_data"]("11")["cards"]}
        req("PUT", account+"cards", {"items":[dict(user_card_id=100002, state="Seen")]})
        assert scope["load_data"]("11")["cards"][1]["state"] == "Seen"
        print("PASS legacy create, delete, mill spare, mark seen")
    with serve(scope["InternalHandler"]) as internal:
        for key in progression.CANDIDATES:
            data = progression._initial(11, key)
            selected, = data["decks"]
            delivery.edit(data, 1, selected["name"], [ref["id"] for ref in selected["user_cards"]])
            encode(data, 11)
            scope["save_data"](data, "11")
            actual = internal("GET", battle)
            expected = [c["card_definition"]["card_template_id"] for c in data["cards"]]
            assert actual["Leader"]["TemplateId"] == expected[0]
            assert [c["TemplateId"] for c in actual["Cards"]] == expected[1:]
        print("PASS", len(progression.CANDIDATES), "starting deck validations and battle readbacks")
    scope["save_data"](original, "11")
    pilot = runtime.Pilot(client)
    pilot.poll = lambda: None  # no game reports or launcher process in this test
    pilot.install(scope)
    with serve(scope["GwentHandler"]) as req, serve(scope["InternalHandler"]) as internal:
        def get(path):
            return req("GET", account+path)["items"]

        def balances():
            return [x["amount"] for x in get("currencies")]

        for path in ("cards", "currencies", "decks"):
            assert get(path) == original[path]
        # Both a complete clone and the empty DTO used by the game.
        assert req("POST", account+"decks", deck)["id"] == 3
        blank = req("POST", account+"decks", dict(name="Черновик", user_cards=None))
        assert not blank["is_current"] and blank["id"] == 4
        req("PUT", account+"decks/4", dict(is_current=True), 409)
        req("DELETE", account+"decks/3")
        req("PUT", account+"decks/4", dict(deck, is_current=True))
        assert internal("GET", battle)["Name"] == "Clone"
        req("DELETE", account+"decks/4")
        # OnlineCollectionController.AddDeck reads ModifiedDate.Value BEFORE
        # notifying the UI that it can dismiss the Saving Deck popup.
        request = dict(id=0, user_id=0, name="###1", faction=deck["faction"],
                       date_created=None, date_modified=None, user_cards=deck["user_cards"][:1])
        assert original["cards"][0]["card_definition"]["card_template_id"] == 200166
        create_path = account+"decks?_version=14&_data_version=431"
        # A non-leader must not produce a success response or consume a deck ID.
        before = get("decks")
        req("POST", create_path, dict(request, user_cards=deck["user_cards"][1:2]), 409)
        assert get("decks") == before
        new = req("POST", create_path, request)
        assert new["id"] == 5 and not new["is_current"] and new["name"] == request["name"]
        assert new["user_cards"] == request["user_cards"]
        for field in ("date_modified", "date_created"):
            datetime.strptime(new[field], "%Y-%m-%dT%H:%M:%S")
        assert new["date_created"] == new["date_modified"]
        pilot.client = client = start()
        restored = get("decks")
        assert len(restored) == len(before) + 1 and restored[:-1] == before
        saved = restored[-1]
        assert saved == {k:v for k,v in new.items() if k not in ("date_created", "date_modified")}
        # DBSaveDeckState calls UpdateDeck even on an unchanged editable copy.
        # UserDeck then omits user_cards, name and faction but still sets is_current.
        exit_path = account+"decks/5?_version=14&_data_version=431"
        leave = dict(id=5, is_current=True, date_created=None, date_modified=None)
        with patch.object(pilot, "update_collection", wraps=pilot.update_collection) as writes:
            assert req("PUT", exit_path, leave) == saved
            assert req("PUT", exit_path, dict(id=5, is_current=True)) == saved
            writes.assert_not_called()
        assert get("decks") == restored
        req("PUT", exit_path, dict(leave, id=1), 409)
        req("PUT", account+"decks/5", dict(is_current=True), 409)
        partial = dict(leave, name="Черновик Эитнэ", faction=deck["faction"],
                       user_cards=deck["user_cards"][:3], user_id=0)
        edited = req("PUT", exit_path, partial)
        assert not edited["is_current"] and edited["user_cards"] == partial["user_cards"]
        assert edited["name"] == partial["name"]
        req("PUT", exit_path, dict(partial, user_cards=partial["user_cards"][1:]), 409)
        req("PUT", exit_path, dict(partial, user_cards=partial["user_cards"][:2]*2), 409)
        req("PUT", exit_path, dict(partial, user_cards=[dict(id=999999)]), 409)
        pilot.client = client = start()
        assert get("decks") == before + [edited]
        assert req("PUT", exit_path, leave) == edited
        print("PASS draft exit, no redundant write, partial edit, validation and restart")
        assert internal("GET", battle)["Name"] == original["decks"][0]["name"]
        req("PUT", account+"decks/5", dict(deck, is_current=True, name="Новая колода"))
        assert internal("GET", battle)["Name"] == "Новая колода"
        req("DELETE", account+"decks/5")
        print("PASS Saving Deck: leader only, creation dates, restart, completion and selection")
        req("DELETE", account+"decks/5", expected=409)
        req("POST", account+"cards/mill", dict(items=[dict(id=100001)]), 409)
        req("POST", account+"cards/mill", dict(items=batch["items"]*2), 409)
        assert get("decks") == original["decks"] and get("cards") == original["cards"]
        assert balances() == [2000]*3
        print("PASS create, draft, delete, fallback and stale spare preview")
        card = original["cards"][1]["card_definition"]["id"]
        req("POST", account+"cards/favourite", dict(card_definition_id=card))
        req("POST", account+"factions/favourite", dict(faction="Monster"))
        first, second = get("decks")
        second.update(name="Выбрана")
        req("PUT", account+"decks/2", second)
        req("PUT", account+"decks/2", dict(id=2,is_current=True))
        req("PUT", account+"cards", {"items":[dict(user_card_id=spare, state="Seen")]})
        pilot.client = client = start()
        view = scope["load_data"]("11")
        assert view["favourite_faction"] == "Monster" and view["favourite_card_id"] == card
        assert get("decks")[1]["name"] == second["name"]
        assert [d["is_current"] for d in get("decks")] == [False, True]
        assert internal("GET", battle)["Name"] == second["name"]
        assert next(x for x in get("cards") if x["id"] == spare)["state"] == "Seen"
        print("PASS selection, rename, seen and favorites after restart")
        second["is_current"] = True
        refs = second["user_cards"]
        for invalid in [refs[:-1], refs[:-1]+refs[-2:-1], refs[:-1]+[dict(id=999999)],
                        refs[1:]+refs[:1]]:
            req("PUT", account+"decks/2", dict(second, user_cards=invalid), 409)
        req("PUT", account+"decks/2", dict(second, faction="Neutral"), 409)
        assert get("decks")[1]["user_cards"] == refs
        changed = refs[:1] + refs[:0:-1]
        req("PUT", account+"decks/1", dict(first, user_cards=changed))
        client.refresh()
        assert get("decks")[0]["user_cards"] == changed
        req("PUT", account+"decks/1", first)
        assert internal("GET", battle)["Name"] == first["name"]
        req("POST", account+"cards/100001/mill", {}, 409)
        req("GET", "/users/12/decks", expected=409)
        assert balances() == [2000]*3 and get("decks")[0] == first
        print("PASS invalid deck, leader in use and other profile rejected")
        template = next(t for t, c in CARDS.items() if c.rarity == 1 and c.tier != 1
                        and t not in {x["card_definition"]["card_template_id"] for x in original["cards"]})
        cid = req("POST", account+"cards/craft", dict(card_definition_id=template*100))["user_card"]["id"]
        assert balances() == [2000,1970,2000]
        req("POST", account+f"cards/{cid}/upgrade", {})
        assert balances() == [2000,1970,1900]
        req("POST", account+f"cards/{cid}/mill", {})
        req("POST", account+f"cards/{cid}/mill", {}, 409)
        assert balances() == [2000,1980,1920]
        req("POST", account+"cards/mill", batch)
        after = balances()
        assert after[1] == 1980 + economy.PRICES[original["cards"][1]["card_definition"]["rarity"]].mill
        req("POST", account+"cards/mill", batch, 409)
        assert balances() == after and spare not in {r["id"] for r in get("cards")}
        print("PASS craft, upgrade, single and batch mill, repeated request")
        product = dict(products=[dict(product_id=runtime.KEG, count=1)], total_price=100)
        def consume(item):
            return account+f"items/{item}/consumption?_version=14&_data_version=431"

        def ticks():
            # The in-game shop constructs a UserItem using DateTime.UtcNow.Ticks.
            return 621355968000000000 + time.time_ns() // 100

        def finish(item):
            pack = req("POST", consume(item), {})["user_card_pack_id"]
            req("POST", account+f"card_packs/{pack}/choice", dict(chosen_card_index=1))

        slots = [x["id"] for x in get("items") if x["item_definition"]["id"] == 1]
        assert slots == [1001, 1002, 1003], slots
        req("POST", account+"transactions", dict(product, total_price=0), 409)
        req("POST", consume(ticks()), {}, 409)
        txn = req("POST", account+"transactions", product)["transaction"]["id"]
        for _ in range(2):
            req("POST", account+f"transactions/{txn}/delivery", {})
        item = ticks()
        assert balances()[0] == 1900
        n = len(get("cards"))
        for bad in (0, 1005, item - 6000000000, item + 6000000000):
            req("POST", consume(bad), {}, 409)
        opening = req("POST", consume(item), {})
        url = account+"card_packs/"+str(opening["user_card_pack_id"])
        initial = req("GET", url)
        pilot.client = start()
        assert req("POST", consume(item), {}) == opening
        assert req("GET", url)["choosable_card_definitions"] == initial["choosable_card_definitions"]
        req("POST", url+"/choice", dict(chosen_card_index=3), 409)
        req("POST", url+"/choice", dict(chosen_card_index=0))
        req("POST", url+"/choice", dict(chosen_card_index=0), 409)
        req("POST", consume(item), {}, 409)
        req("POST", consume(ticks()), {}, 409)
        assert len(get("cards")) == n+5 and pilot.data()["inventory"]["1"] == 3
        assert balances()[0] == 1900
        print("PASS shop ticks, duplicate delivery, retry, choose once and add exactly five")
        finish(slots[0])
        req("POST", consume(slots[0]), {}, 409)
        finish(slots[1])
        assert [x["id"] for x in get("items") if x["item_definition"]["id"] == 1] == slots[2:]
        req("POST", account+"transactions", product)
        other = ticks()
        req("POST", consume(item), {}, 409)
        finish(other)
        finish(slots[2])
        assert pilot.data()["inventory"]["1"] == 0 and len(get("cards")) == n+25 and balances()[0] == 1800
        print("PASS consecutive starter and shop kegs in one session")
        # A fresh inventory fetch after buying replaces temporary shop items.
        for _ in range(2):
            req("POST", account+"transactions", product)
        stale = ticks()
        restored = [x["id"] for x in get("items") if x["item_definition"]["id"] == 1]
        assert len(restored) == 2 and not set(restored).intersection(slots)
        req("POST", consume(stale), {}, 409)
        finish(restored[1])
        finish(restored[0])
        assert pilot.data()["inventory"]["1"] == 0 and len(get("cards")) == n+35
        assert balances()[0] == 1600
        print("PASS inventory refresh after two purchases and opening in reverse order")
        # Test in-use cards before altering the deck. A premium upgrade must preserve its ID.
        req("POST", account+"cards/100002/upgrade", {})
        assert internal("GET", battle)["Cards"][0]["Premium"]
        for d in get("decks"):
            assert d["user_cards"][1]["id"] == 100002
        req("POST", account+"cards/100002/mill", {})
        assert all(len(d["user_cards"]) == len(first["user_cards"])-1 for d in get("decks"))
        internal("GET", battle, expected=409)
        print("PASS incomplete deck blocked before match")
    large = deepcopy(original)
    while len(large["cards"]) < 10000:
        economy._add(large, original["cards"][1]["card_definition"]["id"])
    encode(large, 11)
    economy._add(large, original["cards"][1]["card_definition"]["id"])
    print("PASS server encoded 100000 cards,", full_size, "bytes, rejected 100001")
    assert len(encode(large, 11)[0]) == size
    while len(large["cards"]) < 100000:
        economy._add(large, original["cards"][1]["card_definition"]["id"])
    assert len(encode(large, 11)[0]) == full_size
    economy._add(large, original["cards"][1]["card_definition"]["id"])
    try:
        encode(large, 11)
    except ValueError:
        print("PASS client encoded 10001 and 100000, rejected 100001")
    else:
        raise AssertionError("Recheck client limit")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    if sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]))
    else:
        staged, checkout, deploy = [Path(x).resolve(strict=True) for x in sys.argv[1:]]
        with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(
            [sys.executable, "-I", "-B", __file__, "--worker", str(checkout)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8"
        ) as process:
            try:
                # macOS exposes temporary files via the /var symlink. Resolve only our fixture.
                run(Path(tmp).resolve(strict=True), staged, deploy, process)
            finally:
                process.stdin.close()
                if process.wait(timeout=20):
                    raise RuntimeError("Test server failed")
