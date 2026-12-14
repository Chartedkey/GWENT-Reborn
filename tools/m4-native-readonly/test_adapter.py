"""Loopback HTTP tests, with optional execution of the original managed DTOs."""

from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from http.client import HTTPConnection
import csv
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from adapter import DECK, INVENTORY, PROFILE, QUESTS, RANKINGS, REWARDS, make_server
from fixtures import ACTIVE_SEASON, OLD_SEASON, PLAYER, TABLE, Fixtures

USER = f"/users/{PLAYER}"


@contextmanager
def serve(fixtures):
    with make_server(0, fixtures) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def request(port, host, target, verb="GET"):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(verb, target, headers={"Host": host})
        with connection.getresponse() as response:
            data = response.read()
            return response.status, response.headers, json.loads(data) if data else None
    finally:
        connection.close()


class AdapterTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.port = stack.enter_context(serve(Fixtures(now=datetime(2026, 12, 14, tzinfo=timezone.utc))))
        self.empty = stack.enter_context(serve(Fixtures(empty=True)))

    def get(self, host, path, *, empty=False):
        status, headers, body = request(self.empty if empty else self.port, host, path)
        self.assertEqual(status, 200, (host, path, body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers.get_content_charset(), "utf-8")
        return body

    def test_service_host_selects_different_public_profile_models(self):
        self.assertIn("stats", self.get(PROFILE, USER + "/public"))
        self.assertIn("equipped", self.get(INVENTORY, USER + "/public"))
        self.assertIn("current_season", self.get(RANKINGS, USER + "/public"))
        self.assertEqual(request(self.port, DECK, USER + "/public")[0], 404)

    def test_profile_and_collection_reference_same_account(self):
        user = self.get(PROFILE, USER)
        self.assertEqual(user["id"], PLAYER)
        self.assertEqual(user["progress_bar"]["level"], 12)
        self.assertEqual(user["accomplishments"][0]["type"], "challenge_fundamentals_1")
        self.assertEqual(self.get(PROFILE, USER + "/public")["stats"]["wins"]["Nilfgaard"], 17)
        cards = self.get(DECK, USER + "/cards")["items"]
        decks = self.get(DECK, USER + "/decks?is_current=1&expand=card_definition")["items"]
        self.assertEqual(decks[0]["user_id"], PLAYER)
        self.assertEqual(decks[0]["user_cards"], cards[:26])
        self.assertEqual(len({card["id"] for card in cards}), len(cards))
        public = self.get(DECK, USER + "/cards/public")
        self.assertEqual(public["collection"]["non_premium"]["Nilfgaard"], 26)
        self.assertEqual(public["collection"]["premium"]["Neutral"], 1)

    def test_stable_synthetic_currencies_inventory_and_reward_links(self):
        self.assertEqual([x["amount"] for x in self.get(INVENTORY, USER + "/currencies")["items"]], [420, 160, 80])
        definitions = {d["id"] for d in self.get(INVENTORY, "/item_definitions")["items"]}
        reward_defs = self.get(REWARDS, "/rewards")["items"]
        self.assertEqual({row["event_type"] for row in reward_defs},
                         {"quest_complete", "accomplishment", "level_up", "rank_up", "season_end"})
        items = [item["id"] for row in reward_defs for item in row["rewards"]["options"][0]["rewards"]["item_definitions"]]
        self.assertEqual(set(items), definitions)
        self.assertEqual(reward_defs[1]["rewards"]["options"][0]["rewards"]["cards"][0]["card_definition_id"], 20016201)

    def test_daily_has_one_objective_a_definition_and_preview_reward(self):
        quests = self.get(QUESTS, USER + "/quests?state=active&type=daily_quest")["items"]
        self.assertEqual(len(quests), 1)
        quest = quests[0]
        self.assertEqual(len(quest["user_quest_objectives"]), 1)
        objective = quest["user_quest_objectives"][0]
        self.assertEqual(objective["current_value"], 2)
        definition = self.get(QUESTS, "/quest_definitions")["items"][0]
        self.assertEqual(definition["date_to"], "2026-12-15T00:00:00Z")
        self.assertEqual(quest["quest_definition"]["id"], definition["id"])
        self.assertEqual(objective["quest_objective_definition"], definition["objective_definitions"][0])
        self.assertEqual(objective["quest_objective_definition"]["filters"],
                         {"player_results": ["win"], "deck_factions": ["Nilfgaard"]})
        self.assertEqual(self.get(QUESTS, USER + f"/quests/{quest['id']}"), quest)
        reward = self.get(REWARDS, "/rewards")["items"][0]
        self.assertEqual(reward["event_params"]["quest_definition_id"], definition["id"])
        self.assertEqual(reward["rewards"]["options"][0]["rewards"]["currencies"][0]["id"], 1)
        self.assertEqual(self.get(QUESTS, USER + "/quests?type=arena")["items"], [])

    def test_active_closed_seasons_and_leaderboard(self):
        all_seasons = self.get(RANKINGS, "/seasons")["items"]
        self.assertEqual([item["id"] for item in all_seasons], [OLD_SEASON, ACTIVE_SEASON])
        self.assertEqual(self.get(RANKINGS, "/rankings/seasons?is_current=1")["items"], all_seasons[1:])
        self.assertEqual(self.get(RANKINGS, "/seasons/current"), all_seasons[1])
        self.assertEqual(len(self.get(RANKINGS, USER + f"/seasons?season_ids={OLD_SEASON}")["items"]), 1)
        self.assertEqual(self.get(RANKINGS, USER + "/seasons?season_ids=999")["items"], [])
        base = f"/seasons/{ACTIVE_SEASON}/leaderboards/{TABLE}/users"
        page_one = self.get(RANKINGS, base + "?limit=7")
        page_two = self.get(RANKINGS, base + "?page=2&limit=7")
        self.assertEqual((len(page_one["items"]), len(page_two["items"])), (7, 1))
        self.assertEqual((page_one["next_page_token"], page_two["next_page_token"]), ("2", None))
        self.assertTrue(page_one["items"][1]["username"].startswith("[M4 BOT]"))
        eu = self.get(RANKINGS, base + "?continent=EU")
        self.assertTrue(all(record["continent"] == "EU" for record in eu["items"]))
        self.assertEqual(self.get(RANKINGS, f"/seasons/{ACTIVE_SEASON}{USER}")["username"], "[M4] Мира")

    def test_empty_lists_preserve_envelopes(self):
        for host, path in ((DECK, USER + "/cards"), (DECK, USER + "/decks"), (INVENTORY, USER + "/items"),
                           (QUESTS, USER + "/quests"), (QUESTS, "/quest_definitions"),
                           (REWARDS, "/rewards"), (RANKINGS, "/seasons"), (RANKINGS, "/rankings/seasons")):
            with self.subTest(path=path):
                data = self.get(host, path, empty=True)
                self.assertEqual(data["items"], [])
                self.assertEqual(data["total_count"], 0)

    def test_operations_cannot_change_snapshots_or_enable_other_services(self):
        before = self.get(PROFILE, USER)
        for verb, host, path in (
            ("POST", PROFILE, USER + "/accomplishments"), ("POST", QUESTS, USER + "/quests"),
            ("POST", QUESTS, USER + "/quests/9503/abandonment"), ("DELETE", DECK, USER + "/decks/401"),
            ("POST", RANKINGS, f"/seasons/{ACTIVE_SEASON}/leaderboards/{TABLE}/users"),
            ("PUT", INVENTORY, USER + "/items/1001"), ("POST", "seawolf-matchmaking.gog.com", "/tickets"),
        ):
            with self.subTest(verb=verb, path=path):
                self.assertEqual(request(self.port, host, path, verb)[0], 405)
        self.assertEqual(self.get(PROFILE, USER), before)
        self.assertEqual(request(self.port, "seawolf-matchmaking.gog.com", "/tickets")[0], 421)
        self.assertEqual(request(self.port, PROFILE, "/login")[0], 404)
        self.assertEqual(request(self.port, PROFILE, "/users/123")[0], 404)

    def test_http_head_and_malformed_requests(self):
        status, headers, body = request(self.port, PROFILE, USER, "HEAD")
        self.assertEqual(status, 200)
        self.assertGreater(int(headers["Content-Length"]), 0)
        self.assertIsNone(body)
        self.assertEqual(request(self.port, RANKINGS, USER + "/seasons?season_ids=abc")[0], 400)
        self.assertEqual(request(self.port, RANKINGS, USER + "/seasons?season_ids=1&season_ids=2")[0], 400)
        base = f"/seasons/{ACTIVE_SEASON}/leaderboards/{TABLE}/users"
        for query in ("page=-1", "limit=101", "continent=bad"):
            self.assertEqual(request(self.port, RANKINGS, base + "?" + query)[0], 400)
        self.assertEqual(request(self.port, PROFILE, "http://example.test" + USER)[0], 400)


@unittest.skipUnless(os.environ.get("M4_CARD_LOCALES"), "pass the extracted original card locales")
class CardLocaleTests(unittest.TestCase):
    def test_existing_card_and_faction_names_in_english_and_russian(self):
        catalogs = {}
        for language in ("en_us", "ru_ru"):
            path = Path(os.environ["M4_CARD_LOCALES"]) / f"{language}.csv"
            with path.open(encoding="utf-8-sig", newline="") as stream:
                catalogs[language] = {
                    row["Key"]: row[language] for row in csv.DictReader(stream, delimiter=";")
                }
        for key in ("102_name", "112101_name", "200162_name"):
            with self.subTest(key=key):
                self.assertTrue(all(catalog.get(key) for catalog in catalogs.values()))
                self.assertNotEqual(catalogs["en_us"][key], catalogs["ru_ru"][key])
        # These extracted card tables are not the UI localization bundles.
        ui_keys = {"quests_title", "daily_quest_completed", "daily_quest_play_x_maches",
                   "daily_quest_win_x_maches", "daily_quest_win_x_games_as_faction_y"}
        print("Daily UI keys in the supplied card tables:",
              {language: len(ui_keys & catalog.keys()) for language, catalog in catalogs.items()})


@unittest.skipUnless(os.environ.get("M4_ORIGINAL_MANAGED"), "pass the original Managed directory to run the native DTO check")
class OriginalContractTests(unittest.TestCase):
    def test_original_dto_and_quest_projection(self):
        project = Path(__file__).with_name("contract-check") / "ContractCheck.csproj"
        dotnet = os.environ.get("M4_DOTNET", "dotnet")
        cecil = os.environ.get("M4_CECIL_DLL")
        permissions = os.environ.get("M4_PERMISSIONS_DLL")
        if not cecil or not permissions:
            self.fail("Set M4_CECIL_DLL and M4_PERMISSIONS_DLL for the managed DTO check.")
        with ExitStack() as stack:
            artifacts = stack.enter_context(TemporaryDirectory(prefix="m4-contract-check-"))
            ports = [stack.enter_context(serve(fixtures)) for fixtures in (
                Fixtures(), Fixtures("matches"), Fixtures("wins"), Fixtures(empty=True)
            )]
            subprocess.run([
                dotnet, "run", "--project", str(project), "--artifacts-path", artifacts,
                "-p:NuGetAudit=false", f"-p:CecilPath={Path(cecil).resolve()}",
                f"-p:PermissionsPath={Path(permissions).resolve()}",
                "--", os.environ["M4_ORIGINAL_MANAGED"], *map(str, ports),
            ], check=True, timeout=120)


if __name__ == "__main__":
    unittest.main()
