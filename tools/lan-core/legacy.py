"""Translate only native Friend Match HTTP calls into the LAN control protocol."""
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from core import Refused

INVITATION = re.compile(r"/invitations(?:/(\d+)(?:/(acceptance|confirmation|declination))?)?")
DELIVERY = re.compile(r"/internal/game_invitations/(?:pending/)?(\d+)")


class Legacy:
    def __init__(self, bridge, player, game_url):
        self.bridge, self.player, self.game_url = bridge, player, game_url
        self.delivered = None

    async def route(self, method, path, body):
        match = INVITATION.fullmatch(path)
        delivery = DELIVERY.fullmatch(path)
        if not (match or delivery):
            return 404, {}
        snapshot = await self.bridge.request({"op": "status"})
        room = snapshot.get("room")
        if delivery:
            if method == "POST" and room and room["p1"] == self.player and delivery[1] == room["p2"]:
                return 200, {"status": "sent"}
            if method == "GET" and delivery[1] == self.player:
                if room and room["p2"] == self.player and room["phase"] == "invited" and self.delivered != room["match_id"]:
                    self.delivered = room["match_id"]
                    return 200, {"inv_id": str(room["game_id"]), "sender_id": room["p1"], "sender_name": "LAN"}
                return 200, {}
            return 409, {"error": "invite_unavailable"}

        alias, action = match.groups()
        if alias is None and method == "POST":
            snapshot = await self.bridge.request({"op": "invite"})
            if "error" in snapshot:
                return 409, snapshot
            return 201, self.invitation(snapshot["room"], body.get("game_version"))
        if room is None or alias != str(room["game_id"]):
            declined = snapshot.get("declined")
            if method == "GET" and action is None and declined and alias == str(declined["game_id"]):
                return 200, self.invitation(declined)
            return 404, {}
        if method == "GET" and action is None:
            return 200, self.invitation(room)
        op = {"acceptance": "accept", "confirmation": "ready", "declination": "decline"}.get(action)
        if method == "DELETE":
            op = "cancel"
        elif method != "POST":
            op = None
        if not op:
            return 405, {}
        snapshot = await self.bridge.request({"op": op, "match_id": room["match_id"]})
        if "error" in snapshot:
            return 409, snapshot
        return 200, self.invitation(snapshot["room"]) if snapshot["room"] else {}

    def invitation(self, room, version=None):
        joining = room["phase"] in ("joining", "playing")
        alias = room["game_id"]
        return {"id": alias, "user_id": int(room["p1"]),
                "invited_user_id": int(room["p2"]) if room["phase"] not in ("invited", "declined") else None,
                "game_version": version or "14",
                "declined_by": [int(room["p2"])] if room["phase"] == "declined" else [],
                "confirmation_owner": room["p1"] in room["ready"],
                "confirmation_invited": room["p2"] in room["ready"],
                "lobby_id": alias if joining else None,
                "endpoint": self.game_url + room["match_id"] if joining else None,
                "access_key": "local-adapter" if joining else None,
                "date_created": room["created"]}


def install_backend_routes(native, internal):
    """Call from the opt-in backend bootstrap before the original listeners start."""
    port = os.environ.get("REBORN_LAN_HTTP", "")
    token = os.environ.get("REBORN_LAN_LOCAL_TOKEN", "")
    if not port.isdecimal() or not 1 <= int(port) <= 65535 or len(token) != 64:
        raise Refused("Missing loopback LAN adapter configuration")
    url = f"http://127.0.0.1:{port}/{token}/legacy"
    opener = build_opener(ProxyHandler({}))

    def wrap(original, pattern, method):
        def dispatch(handler):
            path = handler.path.split("?", 1)[0]
            if not pattern.fullmatch(path):
                return original(handler)
            try:
                length = int(handler.headers.get("Content-Length", "0"))
                if not 0 <= length <= 4096:
                    handler.send_error(400)
                    return
                payload = handler.rfile.read(length) if length else b"{}"
                request = Request(url, json.dumps([method, path, json.loads(payload)]).encode(),
                                  {"Content-Type": "application/json"})
                try:
                    response = opener.open(request, timeout=8)
                except HTTPError as error:
                    response = error
                with response:
                    output = response.read(8192)
                    handler.send_response(response.code)
                    handler.send_header("Content-Type", "application/json")
                    handler.send_header("Content-Length", str(len(output)))
                    handler.end_headers()
                    handler.wfile.write(output)
            except (ValueError, URLError, TimeoutError):
                handler.send_error(503, "LAN adapter unavailable")
        return dispatch

    for cls, pattern, methods in ((native, INVITATION, ("GET", "POST", "DELETE")),
                                   (internal, DELIVERY, ("GET", "POST"))):
        for method in methods:
            name = "do_" + method
            setattr(cls, name, wrap(getattr(cls, name), pattern, method))
