"""Loopback HTTP read-only proof for native GWENT service contracts."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from urllib.parse import parse_qs, urlsplit

from fixtures import ACTIVE_SEASON, DAILIES, OLD_SEASON, PLAYER, TABLE, Fixtures, collection

PROFILE = "seawolf-profile.gog.com"
DECK = "seawolf-deck.gog.com"
INVENTORY = "seawolf-inventory.gog.com"
QUESTS = "gwent-quests.gog.com"
REWARDS = "seawolf-rewards.gog.com"
RANKINGS = "seawolf-rankings.gog.com"
HOSTS = frozenset((PROFILE, DECK, INVENTORY, QUESTS, REWARDS, RANKINGS))
REGIONS = frozenset(("GLOBAL", "EU", "NA", "AS", "SA", "OC", "AF", "AN"))


def route(fixtures, host, target):
    url = urlsplit(target)
    if url.scheme or url.netloc or url.fragment:
        raise ValueError("Expected an origin-form request target.")
    query = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
    if any(len(values) != 1 for values in query.values()):
        raise ValueError("Repeated query parameter.")
    query = {key: values[0] for key, values in query.items()}
    path = url.path
    user = f"/users/{PLAYER}"

    # The same public profile path has different DTOs on separate services.
    handlers = {
        PROFILE: {user: fixtures.user, f"{user}/public": fixtures.public_profile},
        DECK: {f"{user}/cards": collection(fixtures.cards), f"{user}/cards/public": fixtures.public_collection},
        INVENTORY: {
            f"{user}/currencies": collection(fixtures.currencies), f"{user}/items": collection(fixtures.items),
            f"{user}/public": {"equipped": fixtures.equipped},
            "/item_definitions": collection(fixtures.item_definitions),
        },
        QUESTS: {"/quest_definitions": collection(fixtures.quest_definitions)},
        REWARDS: {"/rewards": collection(fixtures.rewards)},
    }
    if host in handlers and path in handlers[host]:
        return handlers[host][path]

    if host == DECK and path == f"{user}/decks":
        decks = fixtures.decks
        if query.get("is_current") in ("1", "true"):
            decks = [deck for deck in decks if deck["is_current"]]
        if query.get("expand") == "card_definition":
            owned = {card["id"]: card for card in fixtures.cards}
            decks = [{**deck, "user_cards": [owned[row["id"]] for row in deck["user_cards"]]} for deck in decks]
        return collection(decks)

    if host == QUESTS:
        if path == f"{user}/quests":
            eligible = query.get("type", "daily_quest") == "daily_quest" and query.get("state", "active") == "active"
            return collection([fixtures.quest] if not fixtures.empty and eligible else [])
        if not fixtures.empty and path == f"{user}/quests/{fixtures.quest['id']}":
            return fixtures.quest

    if host != RANKINGS:
        return None

    if path == "/seasons":
        return collection(list(fixtures.seasons.values()))
    if path == "/rankings/seasons":
        candidate = fixtures.seasons.get(ACTIVE_SEASON)
        return collection([candidate] if candidate else [])
    if path == "/seasons/current":
        return fixtures.seasons.get(ACTIVE_SEASON)
    if path == f"{user}/public":
        if fixtures.empty:
            return {}
        return {"current_season": fixtures.season_status(ACTIVE_SEASON),
                "best_season": fixtures.season_status(OLD_SEASON)}
    if path == f"{user}/seasons":
        requested = query.get("season_ids")
        if requested is not None and not re.fullmatch(r"[0-9]{1,20}(,[0-9]{1,20})*", requested):
            raise ValueError("Invalid season IDs.")
        selected = set(requested.split(",")) if requested else {str(sid) for sid in fixtures.seasons}
        return collection([fixtures.season_status(sid) for sid in fixtures.seasons if str(sid) in selected])
    table = re.fullmatch(fr"/seasons/([0-9]{{1,20}})/leaderboards/{TABLE}/users", path)
    if table and (records := fixtures.standings.get(int(table[1]))) is not None:
        region = query.get("continent", "GLOBAL")
        if region not in REGIONS:
            raise ValueError("Invalid region.")
        page, limit = int(query.get("page", "1")), int(query.get("limit", "7"))
        if not 1 <= page <= 1000 or not 1 <= limit <= 100:
            raise ValueError("Invalid pagination.")
        visible = [row for row in records.values() if region == "GLOBAL" or row["continent"] == region]
        return collection(visible, page=page, limit=limit)
    row = re.fullmatch(r"/seasons/([0-9]{1,20})/users/([0-9]{1,20})", path)
    if row:
        return fixtures.standings.get(int(row[1]), {}).get(int(row[2]))
    return None


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status == 405:
            self.send_header("Allow", "GET, HEAD")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].lower() not in HOSTS:
            self.send_json(421, {"error": "unknown_service"})
            return
        try:
            payload = route(self.server.fixtures, hosts[0].lower(), self.path)
        except ValueError:
            self.send_json(400, {"error": "invalid_query"})
            return
        if payload is None:
            self.send_json(404, {"error": "not_in_fixture"})
        else:
            self.send_json(200, payload)

    do_HEAD = do_GET

    def reject_write(self):
        self.send_json(405, {"error": "read_only"})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = reject_write

    def log_message(self, _format, *_args):
        # The proof needs no request logs, tokens, cookies or source profile data.
        pass


def make_server(port, fixtures):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.fixtures = fixtures
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--daily", choices=DAILIES, default="wins-by-faction")
    parser.add_argument("--empty", action="store_true")
    args = parser.parse_args()
    with make_server(args.port, Fixtures(args.daily, args.empty)) as server:
        print(f"M4 read-only fixture on 127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
