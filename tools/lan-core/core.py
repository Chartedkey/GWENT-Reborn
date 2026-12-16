"""Private two-player LAN session and durable result receipts."""
from dataclasses import dataclass, field
import json
from datetime import datetime, timezone
import sqlite3
import time
from uuid import uuid4

VERSION = "reborn-lan/1"
TTL = 12
ROOM_TTL = 90
DATABASE_ID = 0x47574C4E


class Refused(ValueError):
    pass


@dataclass
class Room:
    uuid: str
    alias: int
    owner: str
    guest: str
    phase: str = "invited"
    created: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    deadline: float = field(default_factory=lambda: time.monotonic() + ROOM_TTL)
    ready: set = field(default_factory=set)
    sockets: dict = field(default_factory=dict)
    task: object = None
    finished: bool = False

    @property
    def players(self):
        return (self.owner, self.guest)

    def view(self):
        return {"match_id": self.uuid, "game_id": self.alias, "phase": self.phase, "p1": self.owner,
                "p2": self.guest, "created": self.created, "ready": sorted(self.ready)}


class Session:
    def __init__(self, path, players):
        if len(players) != 2 or len(set(players)) != 2 or any(
            not p.isascii() or not p.isdigit() or len(p) > 20 or p.startswith("0") or int(p) >= 2**64
            for p in players
        ):
            raise ValueError("Exactly two distinct numeric participant IDs are required.")
        self.players = tuple(players)
        self.id = str(uuid4())
        self.presence = {}
        self.launchers = {}
        self.summaries = None  # opt-in only for linked Reborn Server sessions
        self.room = None
        self.last_decline = None
        self.db = sqlite3.connect(path)
        app_id = self.db.execute("PRAGMA application_id").fetchone()[0]
        if app_id != DATABASE_ID:
            if app_id or self.db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                self.db.close()
                raise ValueError("This database does not belong to LAN Core.")
            self.db.execute(f"PRAGMA application_id={DATABASE_ID}")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS match (
                alias INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                session TEXT NOT NULL, p1 TEXT NOT NULL, p2 TEXT NOT NULL,
                status TEXT NOT NULL, ended INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS receipt (
                id TEXT NOT NULL REFERENCES match(id), player TEXT NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY (id, player, data)
            );
        """)
        with self.db:
            # A stopped gateway cannot resume a running game. Already received
            # terminal receipts retain their status.
            self.db.execute("UPDATE match SET status='aborted', ended=1 WHERE ended=0")

    def peer(self, player):
        return self.players[1] if player == self.players[0] else self.players[0]

    def presence_of(self, player):
        state, seen = self.presence.get(player, ("offline", 0))
        return state if time.monotonic() - seen <= TTL else "offline"

    def expire(self):
        if self.room and self.room.phase != "playing" and time.monotonic() > self.room.deadline:
            self.close_room(self.room)

    def dispatch(self, player, body):
        self.expire()
        op = body.get("op")
        peer = self.peer(player)
        if op == "presence":
            state = body.get("state")
            if state not in ("menu", "busy"):
                raise Refused("bad_presence")
            self.presence[player] = (state, time.monotonic())
            if state == "busy" and self.room and self.room.phase == "invited" and self.room.guest == player:
                self.close_room(self.room)
        elif op == "launcher":
            self.launchers[player] = time.monotonic()
        elif op == "invite":
            if self.room:
                raise Refused("room_busy")
            if self.presence_of(player) != "menu" or self.presence_of(peer) != "menu":
                raise Refused("peer_busy_or_offline")
            match_id = str(uuid4())
            with self.db:
                alias = self.db.execute(
                    "INSERT INTO match(id, session, p1, p2, status) VALUES (?, ?, ?, ?, 'pending')",
                    (match_id, self.id, player, peer),
                ).lastrowid
                if alias >= 2**31:
                    raise Refused("legacy_id_exhausted")
            self.room = Room(match_id, alias, player, peer)
        elif op in ("accept", "decline", "ready", "cancel"):
            room = self.require_room(body.get("match_id"))
            if op in ("accept", "decline"):
                if room.phase != "invited" or player != room.guest or self.presence_of(player) != "menu":
                    raise Refused("invite_unavailable")
                if op == "accept":
                    room.phase = "choosing"
                    room.deadline = time.monotonic() + ROOM_TTL
                else:
                    self.last_decline = dict(room.view(), phase="declined")
                    self.close_room(room)
            elif op == "cancel":
                if room.phase == "playing":
                    raise Refused("room_playing")
                self.close_room(room)
            elif room.phase in ("choosing", "joining"):
                room.ready.add(player)
                if room.phase == "choosing" and room.ready == set(self.players):
                    room.phase = "joining"
                    room.deadline = time.monotonic() + ROOM_TTL
            else:
                raise Refused("not_choosing")
        elif op == "receipt":
            result = {"status": self.record(player, body)}
            if self.summaries is not None and body["match_id"] in self.summaries:
                result["summary"] = self.summaries[body["match_id"]]
            return result
        elif op != "status":
            raise Refused("unknown_operation")
        return {"session": self.id, "peer": peer, "peer_state": self.presence_of(peer),
                "peer_connected": peer in self.launchers and time.monotonic() - self.launchers[peer] <= TTL,
                "room": self.room.view() if self.room else None, "declined": self.last_decline}

    def require_room(self, match_id):
        if not self.room or self.room.uuid != match_id:
            raise Refused("unknown_room")
        return self.room

    def finish_room(self, room):
        with self.db:
            self.db.execute("UPDATE match SET ended=1 WHERE id=?", (room.uuid,))
        room.finished = True

    def close_room(self, room):
        if self.room is not room:
            return
        with self.db:
            self.db.execute(
                "UPDATE match SET ended=1, status=CASE WHEN ? OR status='conflicted' THEN status ELSE 'aborted' END WHERE id=?",
                (room.finished, room.uuid),
            )
        self.room = None

    def record(self, player, body):
        id_ = body.get("match_id")
        if not isinstance(id_, str):
            raise Refused("unknown_result")
        row = self.db.execute("SELECT session, p1, p2, status FROM match WHERE id=?", (id_,)).fetchone()
        if not row or row[0] != self.id or player not in row[1:3] or row[3] == "aborted":
            raise Refused("unknown_result")
        room = self.room
        if room and room.uuid == id_ and not room.finished:
            raise Refused("result_not_ready")
        result = body.get("outcome")
        if not isinstance(result, dict):
            raise Refused("bad_result")
        winner, rounds, reason = result.get("winner"), result.get("rounds"), result.get("reason")
        if (winner not in ("p1", "p2", "draw") or reason not in ("completed", "conceded")
                or not isinstance(rounds, list) or len(rounds) != 2
                or any(type(n) is not int or not 0 <= n <= 2 for n in rounds)):
            raise Refused("bad_result")
        payload = json.dumps({"winner": winner, "rounds": rounds, "reason": reason}, sort_keys=True)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO receipt VALUES (?, ?, ?)", (id_, player, payload))
            count, variants = self.db.execute(
                "SELECT COUNT(DISTINCT player), COUNT(DISTINCT data) FROM receipt WHERE id=?", (id_,)
            ).fetchone()
            status = "conflicted" if variants > 1 else "agreed" if count == 2 else "pending"
            self.db.execute("UPDATE match SET status=? WHERE id=?", (status, id_))
        return status
