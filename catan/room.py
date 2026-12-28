"""Multi-room manager, player token reconnection, trade timers, and minimal disconnect autopilot."""

from __future__ import annotations

from dataclasses import dataclass, field
import queue
import random
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .ai import run_ai_step
from .board import RESOURCES
from .projection import project_game_state
from .rules import CatanGame, DEFAULT_PLAYER_COLORS, GameConfig, GameError, Phase

ALLOWED_EMOTES: Tuple[str, ...] = (
    "👍", "😂", "😱", "😡", "🔥", "🎉", "😭", "🤝", "🎲", "👑", "💀", "🤔",
)
ROLL_REMINDER_SEC: float = 30.0
AI_STEP_INTERVAL_SEC: float = 1.4
AI_SETUP_STEP_INTERVAL_SEC: float = 0.95
AI_POST_ROLL_PAUSE_SEC: float = 2.0
AI_POST_EVENT_PAUSE_SEC: float = 2.5
AI_POST_TURN_PAUSE_SEC: float = 1.6
AI_AFTER_HUMAN_PAUSE_SEC: float = 0.85
AI_NAMES: Tuple[str, ...] = ("电脑小红", "电脑小蓝", "电脑小绿", "电脑小紫")


class RoomError(ValueError):
    """Raised for invalid room, auth, or lobby operations."""


@dataclass
class RoomSeat:
    player_id: str
    name: str
    token: str
    color: str = "red"
    is_ai: bool = False
    connected: bool = True
    autopilot: bool = False
    last_seen: float = field(default_factory=time.time)

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "color": self.color,
            "is_ai": self.is_ai,
            "connected": self.connected,
            "autopilot": self.autopilot,
        }


@dataclass
class Spectator:
    spectator_id: str
    name: str
    token: str
    connected: bool = True
    last_seen: float = field(default_factory=time.time)

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "spectator_id": self.spectator_id,
            "name": self.name,
            "connected": self.connected,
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
        self._spec_seq: int = 0
        host_token = secrets.token_hex(16)
        host_seat = RoomSeat(
            player_id="p1",
            name=host_name.strip() or "Player 1",
            token=host_token,
            color=DEFAULT_PLAYER_COLORS[0],
        )
        self.seats: List[RoomSeat] = [host_seat]
        self.host_player_id: str = host_seat.player_id
        self.first_player_id: Optional[str] = None  # None = random opening dice order

        self.spectators: Dict[str, Spectator] = {}
        self.chat_messages: List[Dict[str, Any]] = []
        self._next_chat_id: int = 1
        self.recent_emotes: List[Dict[str, Any]] = []
        self._next_emote_id: int = 1

        # 30s gentle roll reminder (never reset by reconnect/chat/emotes)
        self._roll_wait_turn: int = -1
        self._roll_wait_started: float = 0.0
        self._roll_reminder_sent: bool = False
        self._roll_reminder_seq: int = 0
        self.roll_reminder: Optional[Dict[str, Any]] = None
        self._last_ai_step_at: float = 0.0
        self._next_ai_step_at: float = 0.0

        self.opening_rolls: List[Dict[str, Any]] = []
        self.game_seq: int = 0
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

    def _next_available_color(self) -> str:
        used = {s.color for s in self.seats}
        for c in DEFAULT_PLAYER_COLORS:
            if c not in used:
                return c
        return DEFAULT_PLAYER_COLORS[len(self.seats) % len(DEFAULT_PLAYER_COLORS)]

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

    def authenticate_any(self, token: Optional[str]) -> Tuple[str, bool, str, str]:
        """Authenticate either a player seat or a spectator.

        Returns (principal_id, is_spectator, display_name, color).
        """
        if not token:
            raise RoomError("Missing token")
        with self._lock:
            for seat in self.seats:
                if secrets.compare_digest(seat.token, token):
                    seat.last_seen = time.time()
                    seat.connected = True
                    return seat.player_id, False, seat.name, seat.color
            for spec in self.spectators.values():
                if secrets.compare_digest(spec.token, token):
                    spec.last_seen = time.time()
                    spec.connected = True
                    return spec.spectator_id, True, spec.name, "slate"
        raise RoomError("Invalid token for this room")

    def join_spectator(self, name: Optional[str] = None, token: Optional[str] = None) -> Tuple[Spectator, bool]:
        """Join room as spectator (any status) or reconnect via saved spectator token."""
        with self._lock:
            if token:
                for spec in self.spectators.values():
                    if secrets.compare_digest(spec.token, token):
                        spec.connected = True
                        spec.last_seen = time.time()
                        self._bump()
                        return spec, True
                raise RoomError("Reconnect token does not match any spectator in this room")

            self._spec_seq += 1
            sid = f"spec{self._spec_seq}"
            clean_name = (name or "").strip()[:16] or f"观战者 {self._spec_seq}"
            spec = Spectator(spectator_id=sid, name=clean_name, token=secrets.token_hex(16))
            self.spectators[sid] = spec
            self._bump()
            return spec, False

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
            seat = RoomSeat(
                player_id=pid,
                name=clean_name,
                token=secrets.token_hex(16),
                color=self._next_available_color(),
            )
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
            if player_id in self.spectators:
                del self.spectators[player_id]
                self._bump()
                return
            seat = self._find_seat_by_id(player_id)
            if seat is None:
                return
            if self.status == "lobby":
                self.seats = [s for s in self.seats if s.player_id != player_id]
                if self.first_player_id == player_id:
                    self.first_player_id = None
                if self.seats and self.host_player_id == player_id:
                    self.host_player_id = self.seats[0].player_id
            else:
                seat.connected = False
            self._bump()

    def pick_color(self, player_id: str, color: str) -> None:
        with self._lock:
            if self.status != "lobby":
                raise RoomError("Cannot change color after game has started")
            if color not in DEFAULT_PLAYER_COLORS:
                raise RoomError(f"Unsupported color: {color}")
            seat = self._find_seat_by_id(player_id)
            if seat is None:
                raise RoomError("Only seated players can pick a color")
            for other in self.seats:
                if other.player_id != player_id and other.color == color:
                    raise RoomError("That color is already taken by another player")
            seat.color = color
            self._bump()

    def set_first_player(self, host_id: str, target_player_id: Optional[str]) -> None:
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can choose the first player")
            if self.status != "lobby":
                raise RoomError("Cannot change first player after game has started")
            if target_player_id in (None, "", "random"):
                self.first_player_id = None
            else:
                if self._find_seat_by_id(target_player_id) is None:
                    raise RoomError(f"Unknown seat: {target_player_id}")
                self.first_player_id = target_player_id
            self._bump()

    def push_chat(self, sender_id: str, is_spectator: bool, text: str) -> Dict[str, Any]:
        clean = (text or "").strip()[:200]
        if not clean:
            raise RoomError("Chat message cannot be empty")
        with self._lock:
            if is_spectator:
                spec = self.spectators.get(sender_id)
                if spec is None:
                    raise RoomError("Unknown spectator")
                name, color = spec.name, "slate"
            else:
                seat = self._find_seat_by_id(sender_id)
                if seat is None:
                    raise RoomError("Unknown player")
                name, color = seat.name, seat.color
            item = {
                "id": self._next_chat_id,
                "sender_id": sender_id,
                "name": name,
                "color": color,
                "is_spectator": is_spectator,
                "text": clean,
                "ts": round(time.time(), 2),
            }
            self._next_chat_id += 1
            self.chat_messages.append(item)
            if len(self.chat_messages) > 60:
                self.chat_messages = self.chat_messages[-60:]
            self._bump()
            return item

    def push_emote(self, sender_id: str, is_spectator: bool, emote: str) -> Dict[str, Any]:
        if emote not in ALLOWED_EMOTES:
            raise RoomError(f"Unsupported emote: {emote}")
        with self._lock:
            if is_spectator:
                spec = self.spectators.get(sender_id)
                if spec is None:
                    raise RoomError("Unknown spectator")
                name, color = spec.name, "slate"
            else:
                seat = self._find_seat_by_id(sender_id)
                if seat is None:
                    raise RoomError("Unknown player")
                name, color = seat.name, seat.color
            item = {
                "id": self._next_emote_id,
                "sender_id": sender_id,
                "name": name,
                "color": color,
                "is_spectator": is_spectator,
                "emote": emote,
                "ts": round(time.time(), 2),
            }
            self._next_emote_id += 1
            self.recent_emotes.append(item)
            if len(self.recent_emotes) > 12:
                self.recent_emotes = self.recent_emotes[-12:]
            self._bump()
            return item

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

    def add_ai(self, host_id: str, name: Optional[str] = None) -> RoomSeat:
        """Add a heuristic AI opponent seat in the lobby (host only)."""
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can add AI players")
            if self.status != "lobby":
                raise RoomError("Cannot add AI after the game has started")
            if len(self.seats) >= self.max_players:
                raise RoomError(f"Room is full (max {self.max_players} players)")
            self._seat_seq += 1
            pid = f"p{self._seat_seq}"
            color = self._next_available_color()
            color_idx = DEFAULT_PLAYER_COLORS.index(color) if color in DEFAULT_PLAYER_COLORS else 0
            clean_name = (name or "").strip()[:16] or AI_NAMES[color_idx % len(AI_NAMES)]
            seat = RoomSeat(
                player_id=pid,
                name=clean_name,
                token=secrets.token_hex(16),
                color=color,
                is_ai=True,
                connected=True,
            )
            self.seats.append(seat)
            self._bump()
            return seat

    def remove_ai(self, host_id: str, target_player_id: str) -> None:
        """Remove an AI seat in the lobby (host only)."""
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can remove AI players")
            if self.status != "lobby":
                raise RoomError("Cannot remove AI after the game has started")
            seat = self._find_seat_by_id(target_player_id)
            if seat is None or not seat.is_ai:
                raise RoomError("Target is not an AI seat")
            self.seats = [s for s in self.seats if s.player_id != target_player_id]
            if self.first_player_id == target_player_id:
                self.first_player_id = None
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
            if self.first_player_id and any(s.player_id == self.first_player_id for s in self.seats):
                idx = next(i for i, s in enumerate(self.seats) if s.player_id == self.first_player_id)
                self.seats = self.seats[idx:] + self.seats[:idx]
                self.opening_rolls = []
            else:
                ordered_seats, roll_history = _roll_opening_order(self.seats, rng)
                self.seats = ordered_seats
                self.opening_rolls = roll_history
            players = [(s.player_id, s.name) for s in self.seats]
            player_colors = {s.player_id: s.color for s in self.seats}
            self.game = CatanGame(
                players=players,
                config=self.config,
                seed=seed,
                player_colors=player_colors,
            )
            self.game_seq += 1
            self.status = "playing"
            self.turn_started_at = time.time()
            self._roll_wait_turn = -1
            self._roll_reminder_sent = False
            self.roll_reminder = None
            self._bump()

    def rematch(self, host_id: str, seed: Optional[int] = None) -> None:
        """Start a fresh game with the same seats, colors, and room config after GAME_OVER (host only)."""
        with self._lock:
            if host_id != self.host_player_id:
                raise RoomError("Only the host can start a rematch")
            if self.status != "finished" and not (self.game is not None and self.game.phase == Phase.GAME_OVER):
                raise RoomError("Rematch is only available after the current game finishes")
            if self.config.mode == "1v1_fast" and len(self.seats) != 2:
                raise RoomError("1v1_fast mode requires exactly 2 players")
            if not (2 <= len(self.seats) <= 4):
                raise RoomError("Need 2 to 4 players to start a rematch")

            rng = random.Random(seed)
            if self.first_player_id and any(s.player_id == self.first_player_id for s in self.seats):
                idx = next(i for i, s in enumerate(self.seats) if s.player_id == self.first_player_id)
                self.seats = self.seats[idx:] + self.seats[:idx]
                self.opening_rolls = []
            else:
                ordered_seats, roll_history = _roll_opening_order(self.seats, rng)
                self.seats = ordered_seats
                self.opening_rolls = roll_history
            players = [(s.player_id, s.name) for s in self.seats]
            player_colors = {s.player_id: s.color for s in self.seats}
            self.game = CatanGame(
                players=players,
                config=self.config,
                seed=seed,
                player_colors=player_colors,
            )
            self.game_seq += 1
            self.status = "playing"
            self.turn_started_at = time.time()
            self._roll_wait_turn = -1
            self._roll_reminder_sent = False
            self.roll_reminder = None
            self._next_ai_step_at = 0.0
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
            elif action == "place_setup_ship":
                g.place_setup_ship(player_id, int(payload["edge_id"]))
            elif action == "roll_dice":
                forced = payload.get("forced_dice")
                g.roll_dice(player_id, forced_dice=tuple(forced) if forced else None)
            elif action == "discard_resources":
                g.discard_resources(player_id, dict(payload["cards"]))
            elif action == "pick_gold_resources":
                g.pick_gold_resources(player_id, dict(payload["cards"]))
            elif action == "move_robber":
                g.move_robber(player_id, int(payload["tile_id"]))
            elif action == "move_pirate":
                g.move_pirate(player_id, int(payload["tile_id"]))
            elif action == "steal_resource":
                g.steal_resource(player_id, str(payload["target_id"]))
            elif action == "build_road":
                g.build_road(player_id, int(payload["edge_id"]))
            elif action == "build_ship":
                g.build_ship(player_id, int(payload["edge_id"]))
            elif action == "move_ship":
                g.move_ship(player_id, int(payload["from_edge_id"]), int(payload["to_edge_id"]))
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
            elif action == "place_road_building_ship":
                g.place_road_building_ship(player_id, int(payload["edge_id"]))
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
            if g.phase != Phase.PRE_ROLL:
                self.roll_reminder = None
            if g.phase == Phase.GAME_OVER:
                self.status = "finished"
            self._next_ai_step_at = max(self._next_ai_step_at, now_ts + AI_AFTER_HUMAN_PAUSE_SEC)
            self._bump(now_ts)

    def handle_dev_action(self, player_id: str, kind: str) -> None:
        """Local dev helpers: quick-skip setup or grant resources."""
        with self._lock:
            if self.game is None or self.status != "playing":
                raise RoomError("Game is not currently active")
            if kind == "quick_start":
                self.game.dev_quick_start()
                self.turn_started_at = time.time()
            elif kind == "fill_resources":
                self.game.dev_grant_resources(player_id, amount_each=2)
            else:
                raise RoomError(f"Unknown dev action: {kind}")
            self._bump()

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
                if dpid not in g.pending_discards:
                    continue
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

        # Case 1b: Parallel gold-river pick phase — distribute evenly across available bank stock
        if g.phase == Phase.GOLD_PICK:
            timed_out = (
                self.turn_timeout_sec is not None
                and (now_ts - self.turn_started_at) >= self.turn_timeout_sec
            )
            acted = False
            for gpid in list(g.pending_gold_picks.keys()):
                if gpid not in g.pending_gold_picks:
                    continue
                seat = self._find_seat_by_id(gpid)
                if (seat and seat.autopilot) or timed_out:
                    need = g.pending_gold_picks[gpid]
                    rem_bank = dict(g.bank)
                    bundle: Dict[str, int] = {}
                    picked = 0
                    while picked < need:
                        avail = [r for r in RESOURCES if g.config.infinite_bank or rem_bank.get(r, 0) > 0]
                        if not avail:
                            break
                        avail.sort(key=lambda r: (bundle.get(r, 0), -rem_bank.get(r, 0)))
                        r = avail[0]
                        bundle[r] = bundle.get(r, 0) + 1
                        if not g.config.infinite_bank:
                            rem_bank[r] -= 1
                        picked += 1
                    g.pick_gold_resources(gpid, bundle)
                    acted = True
            if g.phase == Phase.GAME_OVER:
                self.status = "finished"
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
            edges = g.legal_road_edges(active_id, must_connect_vertex=g.setup_last_settlement_vertex)
            if edges:
                g.place_setup_road(active_id, g.rng.choice(edges))
            elif g.config.is_seafarers:
                ship_edges = g.legal_ship_edges(active_id, must_connect_vertex=g.setup_last_settlement_vertex)
                if ship_edges:
                    g.place_setup_ship(active_id, g.rng.choice(ship_edges))
                else:
                    return False
            else:
                return False
        elif g.phase == Phase.PRE_ROLL:
            g.roll_dice(active_id)
        elif g.phase == Phase.ROBBER_MOVE:
            tiles = g.legal_robber_tiles(active_id)
            if tiles:
                g.move_robber(active_id, g.rng.choice(tiles))
            elif g.config.is_seafarers:
                ptiles = g.legal_pirate_tiles(active_id)
                if ptiles:
                    g.move_pirate(active_id, g.rng.choice(ptiles))
                else:
                    return False
            else:
                return False
        elif g.phase == Phase.ROBBER_STEAL:
            targets = g.legal_steal_targets(active_id)
            if targets:
                g.steal_resource(active_id, g.rng.choice(targets))
            else:
                return False
        elif g.phase == Phase.ROAD_BUILDING:
            edges = g.legal_road_edges(active_id)
            if edges:
                g.place_road_building_road(active_id, g.rng.choice(edges))
            elif g.config.is_seafarers:
                ship_edges = g.legal_ship_edges(active_id)
                if ship_edges:
                    g.place_road_building_ship(active_id, g.rng.choice(ship_edges))
                else:
                    return False
            else:
                return False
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

    def _sync_roll_reminder(self, now_ts: float) -> bool:
        """Send a single gentle reminder after 30s of inactivity in PRE_ROLL (relaxed mode)."""
        g = self.game
        if g is None or g.phase != Phase.PRE_ROLL:
            if self.roll_reminder is not None:
                self.roll_reminder = None
                return True
            return False

        if self._roll_wait_turn != g.turn_number:
            self._roll_wait_turn = g.turn_number
            self._roll_wait_started = now_ts
            self._roll_reminder_sent = False
            self.roll_reminder = None
            return False

        if not self._roll_reminder_sent and (now_ts - self._roll_wait_started) >= ROLL_REMINDER_SEC:
            self._roll_reminder_sent = True
            self._roll_reminder_seq += 1
            self.roll_reminder = {
                "id": self._roll_reminder_seq,
                "turn": g.turn_number,
                "player_id": g.current_player_id,
                "name": g.current_player.name,
            }
            return True
        return False

    def tick(self, now: Optional[float] = None) -> bool:
        """Advance timers (trade expiration + roll reminder + minimal autopilot). Returns True if state changed."""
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

            if self._sync_roll_reminder(now_ts):
                changed = True

            # Heuristic AI seats (paced with action-aware pauses so humans never miss moves)
            ai_ids = {s.player_id for s in self.seats if s.is_ai}
            if ai_ids and now_ts >= self._next_ai_step_at:
                prev_turn = self.game.turn_number
                prev_phase = self.game.phase
                prev_log_len = len(self.game.event_log)
                if run_ai_step(self.game, ai_ids, now_ts):
                    self._last_ai_step_at = now_ts
                    new_events = self.game.event_log[prev_log_len:]
                    new_types = {e.get("type") for e in new_events}
                    is_setup = prev_phase in (
                        Phase.SETUP_ROUND_1_SETTLEMENT,
                        Phase.SETUP_ROUND_1_ROAD,
                        Phase.SETUP_ROUND_2_SETTLEMENT,
                        Phase.SETUP_ROUND_2_ROAD,
                    )
                    if is_setup:
                        pause = AI_SETUP_STEP_INTERVAL_SEC
                    elif new_types & {
                        "played_dev_card",
                        "robber_moved",
                        "robber_stole",
                        "pirate_moved",
                        "pirate_stole",
                        "fog_revealed",
                        "island_bonus_earned",
                        "longest_road_changed",
                        "largest_army_changed",
                    }:
                        pause = AI_POST_EVENT_PAUSE_SEC
                    elif "dice_rolled" in new_types:
                        pause = AI_POST_ROLL_PAUSE_SEC
                    elif self.game.turn_number != prev_turn:
                        pause = AI_POST_TURN_PAUSE_SEC
                    else:
                        pause = AI_STEP_INTERVAL_SEC
                    self._next_ai_step_at = now_ts + pause
                    if self.game.turn_number != prev_turn:
                        self.turn_started_at = now_ts
                    if self.game.phase == Phase.GAME_OVER:
                        self.status = "finished"
                    changed = True

            if self._run_minimal_autopilot_step(now_ts):
                changed = True

            if changed:
                self._bump(now_ts)
            return changed

    # ------------------------------------------------------------------
    # Projection & SSE pub/sub
    # ------------------------------------------------------------------
    def project_for(
        self,
        viewer_id: Optional[str],
        now: Optional[float] = None,
        is_spectator: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            now_ts = time.time() if now is None else now
            turn_remaining = None
            if self.status == "playing" and self.turn_timeout_sec is not None:
                turn_remaining = max(0.0, round(self.turn_timeout_sec - (now_ts - self.turn_started_at), 1))

            game_viewer = None if is_spectator else viewer_id
            return {
                "room_code": self.room_code,
                "status": self.status,
                "version": self.version,
                "game_seq": self.game_seq,
                "host_player_id": self.host_player_id,
                "first_player_id": self.first_player_id,
                "available_colors": list(DEFAULT_PLAYER_COLORS),
                "viewer_id": viewer_id,
                "is_spectator": is_spectator,
                "max_players": self.max_players,
                "turn_timeout_sec": self.turn_timeout_sec,
                "turn_remaining_sec": turn_remaining,
                "roll_reminder": dict(self.roll_reminder) if self.roll_reminder else None,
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
                "spectators": [sp.to_public_dict() for sp in self.spectators.values()],
                "chat": list(self.chat_messages),
                "recent_emotes": list(self.recent_emotes),
                "opening_rolls": list(self.opening_rolls),
                "game": project_game_state(self.game, game_viewer, now=now_ts) if self.game else None,
            }

    def subscribe(self, principal_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.setdefault(principal_id, []).append(q)
            seat = self._find_seat_by_id(principal_id)
            if seat and not seat.connected:
                seat.connected = True
                seat.last_seen = time.time()
                self._bump()
            elif principal_id in self.spectators:
                spec = self.spectators[principal_id]
                if not spec.connected:
                    spec.connected = True
                    spec.last_seen = time.time()
                    self._bump()
        return q

    def unsubscribe(self, principal_id: str, q: queue.Queue) -> None:
        with self._lock:
            lst = self._subscribers.get(principal_id)
            if lst and q in lst:
                lst.remove(q)
            if lst is not None and not lst:
                self._subscribers.pop(principal_id, None)
                seat = self._find_seat_by_id(principal_id)
                if seat and seat.connected:
                    seat.connected = False
                    self._bump()
                elif principal_id in self.spectators:
                    spec = self.spectators[principal_id]
                    if spec.connected:
                        spec.connected = False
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
        ai_count_raw = cfg_dict.pop("ai_count", 0)
        try:
            ai_count = max(0, int(ai_count_raw or 0))
        except (TypeError, ValueError):
            ai_count = 0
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
            max_ai = room.max_players - 1
            for _ in range(min(ai_count, max_ai)):
                room.add_ai(room.host_player_id)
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

    def list_open_rooms(self) -> List[Dict[str, Any]]:
        """Return public summary of active rooms for the lobby browser."""
        with self._lock:
            rooms = list(self._rooms.values())
        out: List[Dict[str, Any]] = []
        for r in rooms:
            with r._lock:
                host = r._find_seat_by_id(r.host_player_id)
                out.append(
                    {
                        "room_code": r.room_code,
                        "status": r.status,
                        "host_name": host.name if host else "房主",
                        "players_count": len(r.seats),
                        "max_players": r.max_players,
                        "spectators_count": len(r.spectators),
                        "mode": r.config.mode,
                        "victory_points": r.config.victory_points,
                    }
                )
        out.sort(key=lambda item: (item["status"] != "lobby", -item["players_count"], item["room_code"]))
        return out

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
