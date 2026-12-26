"""Multi-room manager, player token reconnection, trade timers, and minimal disconnect autopilot."""

from __future__ import annotations

from dataclasses import dataclass, field
import queue
import random
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .projection import project_game_state
from .rules import CatanGame, GameConfig, GameError, Phase


class RoomError(ValueError):
    """Raised for invalid room, auth, or lobby operations."""


@dataclass
class RoomSeat:
    player_id: str
    name: str
    token: str
    connected: bool = True
    autopilot: bool = False
    last_seen: float = field(default_factory=time.time)

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "connected": self.connected,
            "autopilot": self.autopilot,
        }


def _roll_opening_order(seats: List[RoomSeat], rng: random.Random) -> Tuple[List[RoomSeat], List[Dict[str, Any]]]:
    """Roll 2d6 per player with recursive tie-breaking to determine clockwise seating order."""
    roll_history: List[Dict[str, Any]] = []

    def resolve_group(group: List[RoomSeat], round_idx: int) -> List[RoomSeat]:
        if len(group) <= 1:
            return list(group)
        scored: List[Tuple[int, RoomSeat]] = []
        round_rolls: Dict[str, List[int]] = {}
        for seat in group:
            d1, d2 = rng.randint(1, 6), rng.randint(1, 6)
            round_rolls[seat.player_id] = [d1, d2]
            scored.append((d1 + d2, seat))
        roll_history.append({"round": round_idx, "rolls": round_rolls})

        # Group by total descending
        by_total: Dict[int, List[RoomSeat]] = {}
        for total, seat in scored:
            by_total.setdefault(total, []).append(seat)

        ordered: List[RoomSeat] = []
        for total in sorted(by_total.keys(), reverse=True):
            tied = by_total[total]
            if len(tied) == 1:
                ordered.append(tied[0])
            else:
                ordered.extend(resolve_group(tied, round_idx + 1))
        return ordered

    return resolve_group(seats, 1), roll_history


class Room:
    """Authoritative room state holding lobby seats, active CatanGame, and SSE subscribers."""

    def __init__(
        self,
        room_code: str,
        host_name: str,
        config: Optional[GameConfig] = None,
        turn_timeout_sec: Optional[float] = None,
    ) -> None:
        self.room_code = room_code
        self.config: GameConfig = config or GameConfig()
        self.turn_timeout_sec: Optional[float] = turn_timeout_sec  # None = relaxed friends mode
        self.status: str = "lobby"  # "lobby" | "playing" | "finished"
        self.created_at: float = time.time()
        self.updated_at: float = self.created_at
        self.version: int = 1
        self.turn_started_at: float = self.created_at

        self._seat_seq: int = 1
        host_token = secrets.token_hex(16)
        host_seat = RoomSeat(player_id="p1", name=host_name.strip() or "Player 1", token=host_token)
        self.seats: List[RoomSeat] = [host_seat]
        self.host_player_id: str = host_seat.player_id

        self.opening_rolls: List[Dict[str, Any]] = []
        self.game: Optional[CatanGame] = None
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[queue.Queue]] = {}

    @property
    def max_players(self) -> int:
        return 2 if self.config.mode == "1v1_fast" else 4

    def _bump(self, now: Optional[float] = None) -> None:
        self.version += 1
        self.updated_at = time.time() if now is None else now
        self._notify_subscribers()

    def _find_seat_by_id(self, player_id: str) -> Optional[RoomSeat]:
        for s in self.seats:
            if s.player_id == player_id:
                return s
        return None

    def authenticate(self, token: Optional[str]) -> RoomSeat:
        if not token:
            raise RoomError("Missing player token")
        with self._lock:
            for seat in self.seats:
                if secrets.compare_digest(seat.token, token):
                    seat.last_seen = time.time()
                    seat.connected = True
                    return seat
        raise RoomError("Invalid player token for this room")

    def join(self, name: Optional[str] = None, token: Optional[str] = None) -> Tuple[RoomSeat, bool]:
        """Join room as a new player (in lobby) or seamlessly reconnect via saved token (any status)."""
        with self._lock:
            if token:
                for seat in self.seats:
                    if secrets.compare_digest(seat.token, token):
                        seat.connected = True
                        seat.last_seen = time.time()
                        self._bump()
                        return seat, True
                raise RoomError("Reconnect token does not match any seat in this room")

            if self.status != "lobby":
                raise RoomError("Game already started; reconnect requires your saved player token")
            if len(self.seats) >= self.max_players:
                raise RoomError(f"Room is full (max {self.max_players} players)")

            self._seat_seq += 1
            pid = f"p{self._seat_seq}"
            clean_name = (name or "").strip() or f"Player {self._seat_seq}"
            seat = RoomSeat(player_id=pid, name=clean_name, token=secrets.token_hex(16))
            self.seats.append(seat)
            self._bump()
            return seat, False

    def mark_disconnected(self, player_id: str) -> None:
        with self._lock:
            seat = self._find_seat_by_id(player_id)
            if seat is None:
                return
            if seat.connected:
                seat.connected = False
                self._bump()

    def leave(self, player_id: str) -> None:
        with self._lock:
            seat = self._find_seat_by_id(player_id)
            if seat is None:
                return
            if self.status == "lobby":
                self.seats = [s for s in self.seats if s.player_id != player_id]
                if self.seats and self.host_player_id == player_id:
                    self.host_player_id = self.seats[0].player_id
            else:
                seat.connected = False
            self._bump()

    def update_config(self, host_id: str, updates: Dict[str, Any]) -> None:
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can update room settings")
            if self.status != "lobby":
                raise RoomError("Cannot change settings after the game has started")

            mode = updates.get("mode", self.config.mode)
            if mode == "1v1_fast" and len(self.seats) > 2:
                raise RoomError("Cannot switch to 1v1_fast with more than 2 players in lobby")

            if "mode" in updates and updates["mode"] != self.config.mode:
                base = GameConfig.for_mode(mode)
            else:
                base = GameConfig(**self.config.__dict__)

            allowed_fields = {
                "victory_points",
                "board_type",
                "balanced_dice",
                "friendly_robber",
                "infinite_bank",
                "discard_limit",
                "trade_timeout_sec",
                "max_offers_per_turn",
            }
            for k, v in updates.items():
                if k in allowed_fields:
                    setattr(base, k, v)
            if "turn_timeout_sec" in updates:
                val = updates["turn_timeout_sec"]
                self.turn_timeout_sec = None if val in (None, 0, "") else float(val)

            self.config = base
            self._bump()

    def set_autopilot(self, host_id: str, target_player_id: str, enabled: bool) -> None:
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can toggle minimal autopilot")
            seat = self._find_seat_by_id(target_player_id)
            if seat is None:
                raise RoomError(f"Unknown seat: {target_player_id}")
            seat.autopilot = bool(enabled)
            self._bump()

    def start_game(self, host_id: str, seed: Optional[int] = None) -> None:
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can start the game")
            if self.status != "lobby":
                raise RoomError("Game has already started")
            if self.config.mode == "1v1_fast" and len(self.seats) != 2:
                raise RoomError("1v1_fast mode requires exactly 2 players")
            if not (2 <= len(self.seats) <= 4):
                raise RoomError("Need 2 to 4 players to start")

            rng = random.Random(seed)
            ordered_seats, roll_history = _roll_opening_order(self.seats, rng)
            self.seats = ordered_seats
            self.opening_rolls = roll_history
            players = [(s.player_id, s.name) for s in self.seats]
            self.game = CatanGame(players=players, config=self.config, seed=seed)
            self.status = "playing"
            self.turn_started_at = time.time()
            self._bump()

    def handle_action(
        self,
        player_id: str,
        action: str,
        payload: Dict[str, Any],
        now: Optional[float] = None,
    ) -> None:
        now_ts = time.time() if now is None else now
        with self._lock:
            if self.game is None or self.status != "playing":
                raise RoomError("Game is not currently active")
            g = self.game
            prev_turn = g.turn_number

            if action == "place_setup_settlement":
                g.place_setup_settlement(player_id, int(payload["vertex_id"]))
            elif action == "place_setup_road":
                g.place_setup_road(player_id, int(payload["edge_id"]))
            elif action == "roll_dice":
                forced = payload.get("forced_dice")
                g.roll_dice(player_id, forced_dice=tuple(forced) if forced else None)
            elif action == "discard_resources":
                g.discard_resources(player_id, dict(payload["cards"]))
            elif action == "move_robber":
                g.move_robber(player_id, int(payload["tile_id"]))
            elif action == "steal_resource":
                g.steal_resource(player_id, str(payload["target_id"]))
            elif action == "build_road":
                g.build_road(player_id, int(payload["edge_id"]))
            elif action == "build_settlement":
                g.build_settlement(player_id, int(payload["vertex_id"]))
            elif action == "upgrade_city":
                g.upgrade_city(player_id, int(payload["vertex_id"]))
            elif action == "buy_dev_card":
                g.buy_dev_card(player_id)
            elif action == "play_dev_card":
                g.play_dev_card(
                    player_id,
                    str(payload["card_type"]),
                    resources=payload.get("resources"),
                    monopoly_resource=payload.get("monopoly_resource"),
                )
            elif action == "place_road_building_road":
                g.place_road_building_road(player_id, int(payload["edge_id"]))
            elif action == "bank_trade":
                g.bank_trade(player_id, str(payload["give_resource"]), str(payload["receive_resource"]))
            elif action == "propose_trade":
                g.propose_trade(
                    player_id,
                    dict(payload["give"]),
                    dict(payload["want"]),
                    target_id=payload.get("target_id"),
                    now=now_ts,
                )
            elif action == "respond_trade":
                g.respond_trade(
                    player_id,
                    str(payload["offer_id"]),
                    str(payload["response"]),
                    counter_give=payload.get("counter_give"),
                    counter_want=payload.get("counter_want"),
                    now=now_ts,
                )
            elif action == "confirm_trade":
                g.confirm_trade(player_id, str(payload["offer_id"]), str(payload["counterparty_id"]), now=now_ts)
            elif action == "cancel_trade":
                g.cancel_trade(player_id, str(payload["offer_id"]))
            elif action == "toggle_trade_mute":
                g.toggle_trade_mute(player_id, bool(payload["muted"]))
            elif action == "end_turn":
                g.end_turn(player_id)
            else:
                raise GameError(f"Unknown action: {action}")

            if g.turn_number != prev_turn:
                self.turn_started_at = now_ts
            if g.phase == Phase.GAME_OVER:
                self.status = "finished"
            self._bump(now_ts)

    # ------------------------------------------------------------------
    # Watchdog tick: trade expiration + minimal disconnect autopilot
    # ------------------------------------------------------------------
    def _run_minimal_autopilot_step(self, now_ts: float) -> bool:
        """Perform 1 safe non-destructive autopilot step if an autopiloted or timed-out seat is blocking."""
        g = self.game
        if g is None or g.phase == Phase.GAME_OVER:
            return False

        # Case 1: Parallel discard phase — act for any pending discarder on autopilot (or timed out)
        if g.phase == Phase.DISCARD:
            timed_out = (
                self.turn_timeout_sec is not None
                and (now_ts - self.turn_started_at) >= self.turn_timeout_sec
            )
            acted = False
            for dpid in list(g.pending_discards.keys()):
                seat = self._find_seat_by_id(dpid)
                if (seat and seat.autopilot) or timed_out:
                    need = g.pending_discards[dpid]
                    dp = g.players[dpid]
                    pool: List[str] = []
                    for r, c in dp.resources.items():
                        pool.extend([r] * c)
                    chosen = g.rng.sample(pool, need)
                    bundle: Dict[str, int] = {}
                    for r in chosen:
                        bundle[r] = bundle.get(r, 0) + 1
                    g.discard_resources(dpid, bundle)
                    acted = True
            return acted

        # Case 2: Active player is on autopilot OR turn timer expired
        active_id = g.current_player_id
        seat = self._find_seat_by_id(active_id)
        timed_out = (
            self.turn_timeout_sec is not None
            and (now_ts - self.turn_started_at) >= self.turn_timeout_sec
        )
        if not ((seat and seat.autopilot) or timed_out):
            return False

        prev_turn = g.turn_number
        if g.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
            v = g.rng.choice(g.legal_settlement_vertices(active_id, setup=True))
            g.place_setup_settlement(active_id, v)
        elif g.phase in (Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD):
            e = g.rng.choice(g.legal_road_edges(active_id, must_connect_vertex=g.setup_last_settlement_vertex))
            g.place_setup_road(active_id, e)
        elif g.phase == Phase.PRE_ROLL:
            g.roll_dice(active_id)
        elif g.phase == Phase.ROBBER_MOVE:
            tiles = g.legal_robber_tiles(active_id)
            if tiles:
                g.move_robber(active_id, g.rng.choice(tiles))
        elif g.phase == Phase.ROBBER_STEAL:
            targets = g.legal_steal_targets(active_id, g.robber_tile_id)
            if targets:
                g.steal_resource(active_id, g.rng.choice(targets))
        elif g.phase == Phase.ROAD_BUILDING:
            edges = g.legal_road_edges(active_id)
            if edges:
                g.place_road_building_road(active_id, g.rng.choice(edges))
        elif g.phase == Phase.MAIN:
            # Minimal non-destructive autopilot: never spends player's resources or trades; just ends turn
            g.end_turn(active_id)
        else:
            return False

        if g.turn_number != prev_turn:
            self.turn_started_at = now_ts
        if g.phase == Phase.GAME_OVER:
            self.status = "finished"
        return True

    def tick(self, now: Optional[float] = None) -> bool:
        """Advance timers (trade expiration + minimal autopilot). Returns True if state changed."""
        now_ts = time.time() if now is None else now
        with self._lock:
            if self.game is None or self.status != "playing":
                return False
            changed = False

            # Expire overdue trade offers
            open_before = sum(1 for o in self.game.trade_offers.values() if o.status == "open")
            self.game._expire_trades(now_ts)
            open_after = sum(1 for o in self.game.trade_offers.values() if o.status == "open")
            if open_after != open_before:
                changed = True

            if self._run_minimal_autopilot_step(now_ts):
                changed = True

            if changed:
                self._bump(now_ts)
            return changed

    # ------------------------------------------------------------------
    # Projection & SSE pub/sub
    # ------------------------------------------------------------------
    def project_for(self, viewer_id: Optional[str], now: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            now_ts = time.time() if now is None else now
            turn_remaining = None
            if self.status == "playing" and self.turn_timeout_sec is not None:
                turn_remaining = max(0.0, round(self.turn_timeout_sec - (now_ts - self.turn_started_at), 1))

            return {
                "room_code": self.room_code,
                "status": self.status,
                "version": self.version,
                "host_player_id": self.host_player_id,
                "viewer_id": viewer_id,
                "max_players": self.max_players,
                "turn_timeout_sec": self.turn_timeout_sec,
                "turn_remaining_sec": turn_remaining,
                "config": {
                    "mode": self.config.mode,
                    "victory_points": self.config.victory_points,
                    "board_type": self.config.board_type,
                    "balanced_dice": self.config.balanced_dice,
                    "friendly_robber": self.config.friendly_robber,
                    "infinite_bank": self.config.infinite_bank,
                    "discard_limit": self.config.discard_limit,
                    "trade_timeout_sec": self.config.trade_timeout_sec,
                    "max_offers_per_turn": self.config.max_offers_per_turn,
                },
                "seats": [s.to_public_dict() for s in self.seats],
                "opening_rolls": list(self.opening_rolls),
                "game": project_game_state(self.game, viewer_id, now=now_ts) if self.game else None,
            }

    def subscribe(self, player_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.setdefault(player_id, []).append(q)
            seat = self._find_seat_by_id(player_id)
            if seat and not seat.connected:
                seat.connected = True
                seat.last_seen = time.time()
                self._bump()
        return q

    def unsubscribe(self, player_id: str, q: queue.Queue) -> None:
        with self._lock:
            lst = self._subscribers.get(player_id)
            if lst and q in lst:
                lst.remove(q)
            if lst is not None and not lst:
                self._subscribers.pop(player_id, None)
                seat = self._find_seat_by_id(player_id)
                if seat and seat.connected:
                    seat.connected = False
                    self._bump()

    def _notify_subscribers(self) -> None:
        for pid, queues in list(self._subscribers.items()):
            for q in list(queues):
                try:
                    q.put_nowait(self.version)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(self.version)
                    except queue.Empty:
                        pass


class RoomManager:
    """Thread-safe registry of active rooms indexed by 4-digit room code."""

    def __init__(self, stale_room_ttl_sec: float = 6 * 3600.0) -> None:
        self._rooms: Dict[str, Room] = {}
        self._lock = threading.RLock()
        self.stale_room_ttl_sec = stale_room_ttl_sec

    def _generate_code(self) -> str:
        for _ in range(200):
            code = f"{random.randint(1000, 9999)}"
            if code not in self._rooms:
                return code
        raise RoomError("No available 4-digit room codes")

    def create_room(
        self,
        host_name: str,
        config_dict: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Room, RoomSeat]:
        cfg_dict = dict(config_dict or {})
        mode = cfg_dict.pop("mode", "standard")
        turn_timeout = cfg_dict.pop("turn_timeout_sec", None)
        if turn_timeout in (0, ""):
            turn_timeout = None
        elif turn_timeout is not None:
            turn_timeout = float(turn_timeout)

        allowed = {
            "victory_points",
            "board_type",
            "balanced_dice",
            "friendly_robber",
            "infinite_bank",
            "discard_limit",
            "trade_timeout_sec",
            "max_offers_per_turn",
        }
        filtered = {k: v for k, v in cfg_dict.items() if k in allowed}
        config = GameConfig.for_mode(mode, **filtered)

        with self._lock:
            code = self._generate_code()
            room = Room(code, host_name=host_name, config=config, turn_timeout_sec=turn_timeout)
            self._rooms[code] = room
            return room, room.seats[0]

    def get_room(self, room_code: str) -> Room:
        with self._lock:
            room = self._rooms.get(room_code.strip())
            if room is None:
                raise RoomError(f"Room {room_code} not found")
            return room

    def room_count(self) -> int:
        with self._lock:
            return len(self._rooms)

    def tick_all(self, now: Optional[float] = None) -> None:
        now_ts = time.time() if now is None else now
        with self._lock:
            rooms = list(self._rooms.values())
        stale_codes: List[str] = []
        for room in rooms:
            room.tick(now_ts)
            if (now_ts - room.updated_at) > self.stale_room_ttl_sec and not room._subscribers:
                stale_codes.append(room.room_code)
        if stale_codes:
            with self._lock:
                for code in stale_codes:
                    self._rooms.pop(code, None)
