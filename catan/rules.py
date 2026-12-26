"""Pure-Python deterministic Catan rules engine (V2 frozen specification, V1 MVP scope)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .board import Board, RESOURCES
from .longest_road import update_longest_road_holder


class GameError(ValueError):
    """Raised when a player attempts an illegal action."""


class Phase(str, Enum):
    SETUP_ROUND_1_SETTLEMENT = "SETUP_ROUND_1_SETTLEMENT"
    SETUP_ROUND_1_ROAD = "SETUP_ROUND_1_ROAD"
    SETUP_ROUND_2_SETTLEMENT = "SETUP_ROUND_2_SETTLEMENT"
    SETUP_ROUND_2_ROAD = "SETUP_ROUND_2_ROAD"
    PRE_ROLL = "PRE_ROLL"
    DISCARD = "DISCARD"
    ROBBER_MOVE = "ROBBER_MOVE"
    ROBBER_STEAL = "ROBBER_STEAL"
    ROAD_BUILDING = "ROAD_BUILDING"
    MAIN = "MAIN"
    GAME_OVER = "GAME_OVER"


DEV_CARD_TYPES: Tuple[str, ...] = (
    "knight",
    "victory_point",
    "road_building",
    "year_of_plenty",
    "monopoly",
)

STANDARD_DEV_DECK_COUNTS: Dict[str, int] = {
    "knight": 14,
    "victory_point": 5,
    "road_building": 2,
    "year_of_plenty": 2,
    "monopoly": 2,
}

BUILD_COSTS: Dict[str, Dict[str, int]] = {
    "road": {"wood": 1, "brick": 1},
    "settlement": {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1},
    "city": {"wheat": 2, "ore": 3},
    "dev_card": {"sheep": 1, "wheat": 1, "ore": 1},
}

DEFAULT_PLAYER_COLORS: Tuple[str, ...] = ("red", "blue", "green", "purple")


@dataclass
class GameConfig:
    mode: str = "standard"  # "standard" or "1v1_fast"
    victory_points: int = 10
    board_type: str = "random"  # "random" or "beginner"
    balanced_dice: bool = False
    friendly_robber: bool = False
    infinite_bank: bool = False
    discard_limit: int = 7  # strictly greater than this triggers half-discard
    trade_timeout_sec: float = 20.0
    max_offers_per_turn: int = 5

    @classmethod
    def for_mode(cls, mode: str = "standard", **overrides) -> "GameConfig":
        if mode == "1v1_fast":
            base = dict(
                mode="1v1_fast",
                victory_points=15,
                board_type="random",
                balanced_dice=True,
                friendly_robber=True,
                infinite_bank=False,
                discard_limit=9,
            )
        elif mode == "standard":
            base = dict(
                mode="standard",
                victory_points=10,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        else:
            raise GameError(f"Unsupported game mode: {mode}")
        base.update(overrides)
        return cls(**base)


class DiceDeck:
    """Supports standard 2d6 or balanced 36-card dice deck with anti-triple-7 protection."""

    def __init__(self, balanced: bool, rng: random.Random) -> None:
        self.balanced = balanced
        self.rng = rng
        self._deck: List[Tuple[int, int]] = []
        self._reshuffle_threshold: int = 8
        self.consecutive_sevens: int = 0
        if self.balanced:
            self._reshuffle()

    def _reshuffle(self) -> None:
        self._deck = [(a, b) for a in range(1, 7) for b in range(1, 7)]
        self.rng.shuffle(self._deck)
        # Hidden random threshold between 6 and 10 to prevent card counting
        self._reshuffle_threshold = self.rng.randint(6, 10)

    def roll(self) -> Tuple[int, int]:
        if not self.balanced:
            d1, d2 = self.rng.randint(1, 6), self.rng.randint(1, 6)
        else:
            if len(self._deck) <= self._reshuffle_threshold:
                self._reshuffle()
            d1, d2 = self._deck.pop()
            # Anti-triple-7 protection: if two 7s already rolled consecutively, redraw once
            if d1 + d2 == 7 and self.consecutive_sevens >= 2:
                has_non_seven = any(a + b != 7 for a, b in self._deck)
                if has_non_seven:
                    self._deck.append((d1, d2))
                    self.rng.shuffle(self._deck)
                    d1, d2 = self._deck.pop()

        if d1 + d2 == 7:
            self.consecutive_sevens += 1
        else:
            self.consecutive_sevens = 0
        return d1, d2


@dataclass
class PlayerState:
    player_id: str
    name: str
    color: str
    resources: Dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    dev_cards: List[str] = field(default_factory=list)
    new_dev_cards: List[str] = field(default_factory=list)
    knights_played: int = 0
    roads_left: int = 15
    settlements_left: int = 5
    cities_left: int = 4
    longest_road_length: int = 0
    trade_muted_this_turn: bool = False

    @property
    def hand_size(self) -> int:
        return sum(self.resources.values())

    @property
    def hidden_vp_cards(self) -> int:
        return sum(1 for c in self.dev_cards if c == "victory_point") + sum(
            1 for c in self.new_dev_cards if c == "victory_point"
        )

    @property
    def total_unplayed_dev_cards(self) -> int:
        return len(self.dev_cards) + len(self.new_dev_cards)


@dataclass
class TradeOffer:
    offer_id: str
    initiator_id: str
    give: Dict[str, int]
    want: Dict[str, int]
    target_id: Optional[str]  # None = broadcast to all non-active players
    created_at: float
    expires_at: float
    status: str = "open"  # "open", "completed", "cancelled", "expired"
    responses: Dict[str, str] = field(default_factory=dict)  # pid -> pending/accepted/rejected/countered
    # counter_offers[pid] stores {"give": ..., "want": ...} from initiator's perspective
    counter_offers: Dict[str, Dict[str, Dict[str, int]]] = field(default_factory=dict)


def _normalize_bundle(bundle: Dict[str, int]) -> Dict[str, int]:
    cleaned: Dict[str, int] = {}
    for res, amt in bundle.items():
        if res not in RESOURCES:
            raise GameError(f"Unknown resource: {res}")
        if not isinstance(amt, int) or amt < 0:
            raise GameError(f"Invalid amount for {res}: {amt}")
        if amt > 0:
            cleaned[res] = amt
    return cleaned


class CatanGame:
    """Authoritative pure-Python Catan game engine."""

    def __init__(
        self,
        players: Sequence[Tuple[str, str]],  # list of (player_id, name)
        config: Optional[GameConfig] = None,
        seed: Optional[int] = None,
        board: Optional[Board] = None,
        player_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        self.config = config or GameConfig()
        if self.config.mode == "1v1_fast":
            if len(players) != 2:
                raise GameError("1v1_fast mode requires exactly 2 players")
        else:
            if not (2 <= len(players) <= 4):
                raise GameError("Catan requires 2 to 4 players")

        self.rng = random.Random(seed)
        if board is not None:
            self.board = board
        elif self.config.board_type == "beginner":
            self.board = Board.generate_beginner()
        else:
            self.board = Board.generate_random(self.rng)

        self.player_order: List[str] = [pid for pid, _ in players]
        self.players: Dict[str, PlayerState] = {}
        color_map = player_colors or {}
        for idx, (pid, name) in enumerate(players):
            if pid in self.players:
                raise GameError(f"Duplicate player_id: {pid}")
            chosen_color = color_map.get(pid) or DEFAULT_PLAYER_COLORS[idx % len(DEFAULT_PLAYER_COLORS)]
            self.players[pid] = PlayerState(
                player_id=pid,
                name=name,
                color=chosen_color,
            )

        self.bank: Dict[str, int] = {r: 19 for r in RESOURCES}
        self.dev_deck: List[str] = []
        for card_type, count in STANDARD_DEV_DECK_COUNTS.items():
            self.dev_deck.extend([card_type] * count)
        self.rng.shuffle(self.dev_deck)

        self.dice = DiceDeck(balanced=self.config.balanced_dice, rng=self.rng)

        # Board occupancy
        self.buildings: Dict[int, Tuple[str, str]] = {}  # vertex_id -> (player_id, "settlement"|"city")
        self.roads: Dict[int, str] = {}  # edge_id -> player_id
        self.robber_tile_id: int = self.board.desert_tile_id

        # Special awards
        self.longest_road_holder: Optional[str] = None
        self.longest_road_length: int = 0
        self.largest_army_holder: Optional[str] = None
        self.largest_army_size: int = 0

        # Turn & phase state
        self.phase: Phase = Phase.SETUP_ROUND_1_SETTLEMENT
        self.current_player_index: int = 0
        self.turn_number: int = 0
        self.last_roll: Optional[Tuple[int, int]] = None
        self.setup_last_settlement_vertex: Optional[int] = None

        # Mid-turn sub-state
        self.dev_card_played_this_turn: bool = False
        self.pending_discards: Dict[str, int] = {}
        self.robber_return_phase: Phase = Phase.MAIN
        self.road_building_remaining: int = 0
        self.road_building_return_phase: Phase = Phase.MAIN

        # Domestic trading state (per turn)
        self.trade_offers: Dict[str, TradeOffer] = {}
        self.trade_offer_seq: int = 0
        self.offers_created_this_turn: int = 0

        # Victory & audit log (monotonic seq for deduplicated client animations/banners)
        self.winner_id: Optional[str] = None
        self._event_seq: int = 0
        self.event_log: List[dict] = []

    # ------------------------------------------------------------------
    # Basic queries
    # ------------------------------------------------------------------
    @property
    def current_player_id(self) -> str:
        return self.player_order[self.current_player_index]

    @property
    def current_player(self) -> PlayerState:
        return self.players[self.current_player_id]

    def _log(self, event_type: str, **data) -> None:
        self._event_seq += 1
        entry = {"seq": self._event_seq, "type": event_type, "turn": self.turn_number}
        entry.update(data)
        self.event_log.append(entry)

    def _require_active(self, player_id: str) -> PlayerState:
        if player_id != self.current_player_id:
            raise GameError(f"Not {player_id}'s turn (active: {self.current_player_id})")
        return self.players[player_id]

    def _require_phase(self, *phases: Phase) -> None:
        if self.phase not in phases:
            allowed = ", ".join(p.value for p in phases)
            raise GameError(f"Action not allowed in phase {self.phase.value} (expected: {allowed})")

    def public_vp(self, player_id: str) -> int:
        vp = 0
        for owner, btype in self.buildings.values():
            if owner == player_id:
                vp += 2 if btype == "city" else 1
        if self.longest_road_holder == player_id:
            vp += 2
        if self.largest_army_holder == player_id:
            vp += 2
        return vp

    def total_vp(self, player_id: str) -> int:
        return self.public_vp(player_id) + self.players[player_id].hidden_vp_cards

    def score_breakdown(self) -> List[dict]:
        rows: List[dict] = []
        for pid in self.player_order:
            p = self.players[pid]
            settlements = sum(1 for o, bt in self.buildings.values() if o == pid and bt == "settlement")
            cities = sum(1 for o, bt in self.buildings.values() if o == pid and bt == "city")
            la_vp = 2 if self.largest_army_holder == pid else 0
            lr_vp = 2 if self.longest_road_holder == pid else 0
            vp_cards = p.hidden_vp_cards
            total = settlements + cities * 2 + la_vp + lr_vp + vp_cards
            rows.append(
                {
                    "player_id": pid,
                    "name": p.name,
                    "color": p.color,
                    "settlements": settlements,
                    "settlements_vp": settlements,
                    "cities": cities,
                    "cities_vp": cities * 2,
                    "knights_played": p.knights_played,
                    "largest_army_vp": la_vp,
                    "longest_road_length": p.longest_road_length,
                    "longest_road_vp": lr_vp,
                    "vp_cards": vp_cards,
                    "total_vp": total,
                }
            )
        rows.sort(key=lambda r: (r["player_id"] == self.winner_id, r["total_vp"]), reverse=True)
        return rows

    def player_ports(self, player_id: str) -> Set[str]:
        ports: Set[str] = set()
        for vid, (owner, _btype) in self.buildings.items():
            if owner == player_id:
                ptype = self.board.vertices[vid].port_type
                if ptype is not None:
                    ports.add(ptype)
        return ports

    def best_bank_rate(self, player_id: str, give_resource: str) -> int:
        if give_resource not in RESOURCES:
            raise GameError(f"Unknown resource: {give_resource}")
        ports = self.player_ports(player_id)
        if give_resource in ports:
            return 2
        if "3:1" in ports:
            return 3
        return 4

    # ------------------------------------------------------------------
    # Resource & bank helpers
    # ------------------------------------------------------------------
    def _can_afford(self, player: PlayerState, cost: Dict[str, int]) -> bool:
        return all(player.resources[r] >= amt for r, amt in cost.items())

    def _pay_to_bank(self, player: PlayerState, cost: Dict[str, int]) -> None:
        if not self._can_afford(player, cost):
            raise GameError("Insufficient resources")
        for r, amt in cost.items():
            player.resources[r] -= amt
            if not self.config.infinite_bank:
                self.bank[r] += amt

    def _give_from_bank(self, player: PlayerState, resource: str, amount: int) -> int:
        if amount <= 0:
            return 0
        if self.config.infinite_bank:
            player.resources[resource] += amount
            return amount
        actual = min(amount, self.bank[resource])
        self.bank[resource] -= actual
        player.resources[resource] += actual
        return actual

    # ------------------------------------------------------------------
    # Legal move queries (useful for validation, bots, and SVG highlights)
    # ------------------------------------------------------------------
    def _distance_rule_ok(self, vertex_id: int) -> bool:
        if vertex_id in self.buildings:
            return False
        for nvid in self.board.vertices[vertex_id].neighbor_vertex_ids:
            if nvid in self.buildings:
                return False
        return True

    def legal_settlement_vertices(self, player_id: str, setup: bool = False) -> List[int]:
        if not setup and self.players[player_id].settlements_left <= 0:
            return []
        legal: List[int] = []
        for v in self.board.vertices:
            if not self._distance_rule_ok(v.id):
                continue
            if setup:
                legal.append(v.id)
            else:
                # Must connect to at least one own road
                if any(self.roads.get(eid) == player_id for eid in v.edge_ids):
                    legal.append(v.id)
        return legal

    def legal_road_edges(
        self,
        player_id: str,
        must_connect_vertex: Optional[int] = None,
    ) -> List[int]:
        if self.players[player_id].roads_left <= 0:
            return []
        legal: List[int] = []
        for edge in self.board.edges:
            if edge.id in self.roads:
                continue
            v1, v2 = edge.vertex_ids
            if must_connect_vertex is not None:
                if must_connect_vertex in (v1, v2):
                    legal.append(edge.id)
                continue
            # Regular road: must touch own building OR own road via a vertex NOT blocked by enemy building
            connected = False
            for vid in (v1, v2):
                b = self.buildings.get(vid)
                if b is not None:
                    if b[0] == player_id:
                        connected = True
                        break
                    # Enemy building blocks extending from own roads on this vertex
                    continue
                if any(self.roads.get(eid) == player_id for eid in self.board.vertices[vid].edge_ids):
                    connected = True
                    break
            if connected:
                legal.append(edge.id)
        return legal

    def legal_city_vertices(self, player_id: str) -> List[int]:
        if self.players[player_id].cities_left <= 0:
            return []
        return [
            vid
            for vid, (owner, btype) in self.buildings.items()
            if owner == player_id and btype == "settlement"
        ]

    def legal_robber_tiles(self, active_player_id: str) -> List[int]:
        """Compute legal robber destination tiles, honoring Friendly Robber deadlock fallback."""
        candidates: List[int] = []
        for tile in self.board.tiles:
            if tile.id == self.robber_tile_id:
                continue
            if self.config.friendly_robber:
                blocks_protected = False
                for vid in tile.vertex_ids:
                    b = self.buildings.get(vid)
                    if b is not None and b[0] != active_player_id:
                        if self.public_vp(b[0]) < 3:
                            blocks_protected = True
                            break
                if blocks_protected:
                    continue
            candidates.append(tile.id)

        # Friendly Robber deadlock fallback: if no legal tile exists, allow desert (if not already there)
        if not candidates and self.config.friendly_robber:
            desert_id = self.board.desert_tile_id
            if self.robber_tile_id != desert_id:
                candidates.append(desert_id)
        return candidates

    def legal_steal_targets(self, active_player_id: str, tile_id: int) -> List[str]:
        targets: Set[str] = set()
        for vid in self.board.tiles[tile_id].vertex_ids:
            b = self.buildings.get(vid)
            if b is None:
                continue
            owner = b[0]
            if owner == active_player_id:
                continue
            if self.players[owner].hand_size <= 0:
                continue
            if self.config.friendly_robber and self.public_vp(owner) < 3:
                continue
            targets.add(owner)
        return sorted(targets)

    # ------------------------------------------------------------------
    # Special awards & victory
    # ------------------------------------------------------------------
    def _recompute_longest_road(self) -> None:
        old_holder = self.longest_road_holder
        new_holder, new_len, lengths = update_longest_road_holder(
            self.board,
            self.roads,
            self.buildings,
            self.player_order,
            self.longest_road_holder,
        )
        for pid, length in lengths.items():
            self.players[pid].longest_road_length = length
        self.longest_road_holder = new_holder
        self.longest_road_length = new_len
        if new_holder != old_holder:
            self._log(
                "longest_road_changed",
                old_holder=old_holder,
                new_holder=new_holder,
                length=new_len,
            )

    def _recompute_largest_army(self, player_id: str) -> None:
        knights = self.players[player_id].knights_played
        if knights >= 3 and knights > self.largest_army_size:
            old_holder = self.largest_army_holder
            self.largest_army_holder = player_id
            self.largest_army_size = knights
            if old_holder != player_id:
                self._log(
                    "largest_army_changed",
                    old_holder=old_holder,
                    new_holder=player_id,
                    knights=knights,
                )

    def _check_active_victory(self) -> bool:
        """Official rule: only the active player can win during their own turn."""
        if self.phase in (
            Phase.SETUP_ROUND_1_SETTLEMENT,
            Phase.SETUP_ROUND_1_ROAD,
            Phase.SETUP_ROUND_2_SETTLEMENT,
            Phase.SETUP_ROUND_2_ROAD,
            Phase.GAME_OVER,
        ):
            return False
        pid = self.current_player_id
        if self.total_vp(pid) >= self.config.victory_points:
            self.winner_id = pid
            self.phase = Phase.GAME_OVER
            self._cancel_all_open_trades()
            self._log("game_over", winner_id=pid, total_vp=self.total_vp(pid))
            return True
        return False

    # ------------------------------------------------------------------
    # Setup snake draft actions
    # ------------------------------------------------------------------
    def place_setup_settlement(self, player_id: str, vertex_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT)
        if not (0 <= vertex_id < len(self.board.vertices)):
            raise GameError(f"Invalid vertex_id: {vertex_id}")
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=True):
            raise GameError("Vertex violates distance rule or is occupied")

        player = self.players[player_id]
        self.buildings[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1
        self.setup_last_settlement_vertex = vertex_id
        self._log("setup_settlement", player_id=player_id, vertex_id=vertex_id)

        if self.phase == Phase.SETUP_ROUND_1_SETTLEMENT:
            self.phase = Phase.SETUP_ROUND_1_ROAD
        else:
            # Round 2 settlement grants 1 resource from each adjacent non-desert tile
            granted: Dict[str, int] = {}
            for tid in self.board.vertices[vertex_id].tile_ids:
                res = self.board.tiles[tid].resource
                if res is not None:
                    got = self._give_from_bank(player, res, 1)
                    if got:
                        granted[res] = granted.get(res, 0) + got
            self._log("setup_resources", player_id=player_id, resources=granted)
            self.phase = Phase.SETUP_ROUND_2_ROAD

    def place_setup_road(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD)
        if not (0 <= edge_id < len(self.board.edges)):
            raise GameError(f"Invalid edge_id: {edge_id}")
        legal = self.legal_road_edges(player_id, must_connect_vertex=self.setup_last_settlement_vertex)
        if edge_id not in legal:
            raise GameError("Setup road must connect to the just-placed settlement on an empty edge")

        player = self.players[player_id]
        self.roads[edge_id] = player_id
        player.roads_left -= 1
        self._recompute_longest_road()
        self._log("setup_road", player_id=player_id, edge_id=edge_id)

        n = len(self.player_order)
        if self.phase == Phase.SETUP_ROUND_1_ROAD:
            if self.current_player_index < n - 1:
                self.current_player_index += 1
                self.phase = Phase.SETUP_ROUND_1_SETTLEMENT
            else:
                # Reverse snake: last player immediately places 2nd settlement
                self.phase = Phase.SETUP_ROUND_2_SETTLEMENT
        else:
            if self.current_player_index > 0:
                self.current_player_index -= 1
                self.phase = Phase.SETUP_ROUND_2_SETTLEMENT
            else:
                # Setup complete: P0 starts Turn 1
                self.turn_number = 1
                self.phase = Phase.PRE_ROLL
                self._log("turn_started", player_id=self.current_player_id)

    # ------------------------------------------------------------------
    # Dice roll & production / robber flow
    # ------------------------------------------------------------------
    def roll_dice(self, player_id: str, forced_dice: Optional[Tuple[int, int]] = None) -> Tuple[int, int]:
        self._require_active(player_id)
        self._require_phase(Phase.PRE_ROLL)
        if forced_dice is not None:
            d1, d2 = forced_dice
            if not (1 <= d1 <= 6 and 1 <= d2 <= 6):
                raise GameError("Forced dice values must be between 1 and 6")
        else:
            d1, d2 = self.dice.roll()

        self.last_roll = (d1, d2)
        total = d1 + d2
        self._log("dice_rolled", player_id=player_id, dice=[d1, d2], total=total)

        if total == 7:
            self._handle_seven_rolled()
        else:
            self._distribute_production(total)
            self.phase = Phase.MAIN
        return d1, d2

    def _distribute_production(self, number: int) -> None:
        owed: Dict[str, Dict[str, int]] = {r: {} for r in RESOURCES}
        for tile in self.board.tiles:
            if tile.number != number or tile.id == self.robber_tile_id:
                continue
            res = tile.resource
            if res is None:
                continue
            for vid in tile.vertex_ids:
                b = self.buildings.get(vid)
                if b is None:
                    continue
                owner, btype = b
                amt = 2 if btype == "city" else 1
                owed[res][owner] = owed[res].get(owner, 0) + amt

        distributed: Dict[str, Dict[str, int]] = {}
        shortages: List[str] = []
        for res, by_player in owed.items():
            if not by_player:
                continue
            total_needed = sum(by_player.values())
            if self.config.infinite_bank or self.bank[res] >= total_needed:
                for pid, amt in by_player.items():
                    self._give_from_bank(self.players[pid], res, amt)
                    distributed.setdefault(pid, {})[res] = amt
            else:
                shortages.append(res)
                if len(by_player) == 1:
                    sole_pid = next(iter(by_player))
                    got = self._give_from_bank(self.players[sole_pid], res, self.bank[res])
                    if got > 0:
                        distributed.setdefault(sole_pid, {})[res] = got
                # If >= 2 players are owed and bank is insufficient, nobody receives that resource.

        self._log("production", number=number, distributed=distributed, shortages=shortages)

    def _handle_seven_rolled(self) -> None:
        self.pending_discards = {}
        for pid in self.player_order:
            h = self.players[pid].hand_size
            if h > self.config.discard_limit:
                self.pending_discards[pid] = h // 2

        self.robber_return_phase = Phase.MAIN
        if self.pending_discards:
            self.phase = Phase.DISCARD
            self._log("discard_required", pending=dict(self.pending_discards))
        else:
            self._enter_robber_move(Phase.MAIN)

    def discard_resources(self, player_id: str, cards: Dict[str, int]) -> None:
        self._require_phase(Phase.DISCARD)
        if player_id not in self.pending_discards:
            raise GameError(f"Player {player_id} does not need to discard")
        required = self.pending_discards[player_id]
        cleaned = _normalize_bundle(cards)
        if sum(cleaned.values()) != required:
            raise GameError(f"Must discard exactly {required} cards")

        player = self.players[player_id]
        self._pay_to_bank(player, cleaned)
        del self.pending_discards[player_id]
        self._log("discarded", player_id=player_id, count=required)

        if not self.pending_discards:
            self._enter_robber_move(self.robber_return_phase)

    def _enter_robber_move(self, return_phase: Phase) -> None:
        self.robber_return_phase = return_phase
        legal_tiles = self.legal_robber_tiles(self.current_player_id)
        if not legal_tiles:
            # Friendly Robber deadlock fallback: robber already on desert and no legal tile exists
            self._log("robber_skipped", reason="no_legal_tile")
            self.phase = return_phase
            return
        self.phase = Phase.ROBBER_MOVE

    def move_robber(self, player_id: str, tile_id: int) -> Optional[str]:
        self._require_active(player_id)
        self._require_phase(Phase.ROBBER_MOVE)
        legal_tiles = self.legal_robber_tiles(player_id)
        if tile_id not in legal_tiles:
            raise GameError(f"Illegal robber destination tile: {tile_id}")

        self.robber_tile_id = tile_id
        self._log("robber_moved", player_id=player_id, tile_id=tile_id)

        targets = self.legal_steal_targets(player_id, tile_id)
        if not targets:
            self.phase = self.robber_return_phase
            return None
        if len(targets) == 1:
            # Auto-steal when only 1 legal victim exists
            stolen = self._execute_steal(player_id, targets[0])
            self.phase = self.robber_return_phase
            return stolen

        self.phase = Phase.ROBBER_STEAL
        return None

    def steal_resource(self, player_id: str, target_id: str) -> str:
        self._require_active(player_id)
        self._require_phase(Phase.ROBBER_STEAL)
        targets = self.legal_steal_targets(player_id, self.robber_tile_id)
        if target_id not in targets:
            raise GameError(f"Illegal steal target: {target_id}")
        stolen = self._execute_steal(player_id, target_id)
        self.phase = self.robber_return_phase
        return stolen

    def _execute_steal(self, thief_id: str, victim_id: str) -> str:
        victim = self.players[victim_id]
        pool: List[str] = []
        for res, count in victim.resources.items():
            pool.extend([res] * count)
        if not pool:
            raise GameError("Target has no resources to steal")
        chosen = self.rng.choice(pool)
        victim.resources[chosen] -= 1
        self.players[thief_id].resources[chosen] += 1
        self._log("robber_stole", thief_id=thief_id, victim_id=victim_id)
        return chosen

    # ------------------------------------------------------------------
    # Building & development cards
    # ------------------------------------------------------------------
    def build_road(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if edge_id not in self.legal_road_edges(player_id):
            raise GameError(f"Illegal road edge: {edge_id}")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["road"])
        self.roads[edge_id] = player_id
        player.roads_left -= 1
        self._recompute_longest_road()
        self._log("built_road", player_id=player_id, edge_id=edge_id)
        self._check_active_victory()

    def build_settlement(self, player_id: str, vertex_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=False):
            raise GameError(f"Illegal settlement vertex: {vertex_id}")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["settlement"])
        self.buildings[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1
        # Building a settlement can split an opponent's road
        self._recompute_longest_road()
        self._log("built_settlement", player_id=player_id, vertex_id=vertex_id)
        self._check_active_victory()

    def upgrade_city(self, player_id: str, vertex_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if vertex_id not in self.legal_city_vertices(player_id):
            raise GameError(f"Illegal city upgrade vertex: {vertex_id}")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["city"])
        self.buildings[vertex_id] = (player_id, "city")
        player.cities_left -= 1
        player.settlements_left += 1  # Original settlement returns to personal supply
        self._log("upgraded_city", player_id=player_id, vertex_id=vertex_id)
        self._check_active_victory()

    def buy_dev_card(self, player_id: str) -> str:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if not self.dev_deck:
            raise GameError("Development card deck is empty")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["dev_card"])
        card = self.dev_deck.pop()
        player.new_dev_cards.append(card)
        self._log("bought_dev_card", player_id=player_id)
        self._check_active_victory()
        return card

    def play_dev_card(
        self,
        player_id: str,
        card_type: str,
        resources: Optional[Sequence[str]] = None,
        monopoly_resource: Optional[str] = None,
    ) -> None:
        self._require_active(player_id)
        # Official rule: any 1 non-same-turn functional dev card may be played in PRE_ROLL or MAIN
        self._require_phase(Phase.PRE_ROLL, Phase.MAIN)
        if self.dev_card_played_this_turn:
            raise GameError("Already played a development card this turn")
        if card_type == "victory_point":
            raise GameError("Victory Point cards are passive and revealed automatically upon winning")
        if card_type not in DEV_CARD_TYPES:
            raise GameError(f"Unknown development card: {card_type}")

        player = self.players[player_id]
        if card_type not in player.dev_cards:
            raise GameError(f"No playable {card_type} card available (cards bought this turn are locked)")

        return_phase = self.phase

        if card_type == "knight":
            player.dev_cards.remove("knight")
            self.dev_card_played_this_turn = True
            player.knights_played += 1
            self._log("played_dev_card", player_id=player_id, card="knight")
            self._recompute_largest_army(player_id)
            if self._check_active_victory():
                return
            self._enter_robber_move(return_phase)
            return

        if card_type == "road_building":
            legal_edges = self.legal_road_edges(player_id)
            if player.roads_left <= 0 or not legal_edges:
                raise GameError("Cannot play Road Building with no legal road placements or roads left")
            player.dev_cards.remove("road_building")
            self.dev_card_played_this_turn = True
            self.road_building_remaining = min(2, player.roads_left)
            self.road_building_return_phase = return_phase
            self.phase = Phase.ROAD_BUILDING
            self._log("played_dev_card", player_id=player_id, card="road_building")
            return

        if card_type == "year_of_plenty":
            if not self.config.infinite_bank and sum(self.bank.values()) == 0:
                raise GameError("Cannot play Year of Plenty when the bank has no resources left")
            expected = 2 if (self.config.infinite_bank or sum(self.bank.values()) >= 2) else 1
            if not resources or len(resources) != expected:
                raise GameError(f"Year of Plenty requires choosing {expected} resource(s)")
            # Validate sequential stock availability before mutating
            temp_bank = dict(self.bank)
            for res in resources:
                if res not in RESOURCES:
                    raise GameError(f"Unknown resource: {res}")
                if not self.config.infinite_bank:
                    if temp_bank[res] <= 0:
                        raise GameError(f"Bank has insufficient {res} for Year of Plenty")
                    temp_bank[res] -= 1
            player.dev_cards.remove("year_of_plenty")
            self.dev_card_played_this_turn = True
            for res in resources:
                self._give_from_bank(player, res, 1)
            self._log("played_dev_card", player_id=player_id, card="year_of_plenty", resources=list(resources))
            return

        if card_type == "monopoly":
            if monopoly_resource not in RESOURCES:
                raise GameError("Monopoly requires a valid resource")
            player.dev_cards.remove("monopoly")
            self.dev_card_played_this_turn = True
            total_taken = 0
            for pid, other in self.players.items():
                if pid == player_id:
                    continue
                amt = other.resources[monopoly_resource]
                if amt > 0:
                    other.resources[monopoly_resource] = 0
                    player.resources[monopoly_resource] += amt
                    total_taken += amt
            self._log(
                "played_dev_card",
                player_id=player_id,
                card="monopoly",
                resource=monopoly_resource,
                total_taken=total_taken,
            )
            return

    def place_road_building_road(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.ROAD_BUILDING)
        if edge_id not in self.legal_road_edges(player_id):
            raise GameError(f"Illegal road edge: {edge_id}")

        player = self.players[player_id]
        self.roads[edge_id] = player_id
        player.roads_left -= 1
        self.road_building_remaining -= 1
        self._recompute_longest_road()
        self._log("built_road_free", player_id=player_id, edge_id=edge_id)

        if self._check_active_victory():
            return

        if self.road_building_remaining <= 0 or not self.legal_road_edges(player_id):
            self.road_building_remaining = 0
            self.phase = self.road_building_return_phase

    # ------------------------------------------------------------------
    # Bank / Port & Domestic Trading
    # ------------------------------------------------------------------
    def bank_trade(self, player_id: str, give_resource: str, receive_resource: str) -> int:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if give_resource not in RESOURCES or receive_resource not in RESOURCES:
            raise GameError("Invalid resource for bank trade")
        if give_resource == receive_resource:
            raise GameError("Cannot trade a resource for the same resource")
        if not self.config.infinite_bank and self.bank[receive_resource] <= 0:
            raise GameError(f"Bank has no {receive_resource} available")

        rate = self.best_bank_rate(player_id, give_resource)
        player = self.players[player_id]
        self._pay_to_bank(player, {give_resource: rate})
        self._give_from_bank(player, receive_resource, 1)
        self._log(
            "bank_trade",
            player_id=player_id,
            give={give_resource: rate},
            receive={receive_resource: 1},
            rate=rate,
        )
        return rate

    def _validate_domestic_bundles(self, give: Dict[str, int], want: Dict[str, int]) -> Tuple[Dict[str, int], Dict[str, int]]:
        g = _normalize_bundle(give)
        w = _normalize_bundle(want)
        if not g or not w:
            raise GameError("Domestic trade must include at least 1 resource on both sides (no giveaways)")
        if set(g.keys()) & set(w.keys()):
            raise GameError("Domestic trade cannot include the same resource type on both sides")
        return g, w

    def _expire_trades(self, now: float) -> None:
        for offer in self.trade_offers.values():
            if offer.status == "open" and now >= offer.expires_at:
                offer.status = "expired"
                self._log("trade_expired", offer_id=offer.offer_id)

    def _cancel_all_open_trades(self) -> None:
        for offer in self.trade_offers.values():
            if offer.status == "open":
                offer.status = "cancelled"

    def toggle_trade_mute(self, player_id: str, muted: bool) -> None:
        if player_id not in self.players:
            raise GameError(f"Unknown player: {player_id}")
        if player_id == self.current_player_id:
            raise GameError("Active player cannot mute their own trades")
        self.players[player_id].trade_muted_this_turn = muted
        if muted:
            for offer in self.trade_offers.values():
                if offer.status == "open" and offer.responses.get(player_id) == "pending":
                    offer.responses[player_id] = "rejected"

    def propose_trade(
        self,
        player_id: str,
        give: Dict[str, int],
        want: Dict[str, int],
        target_id: Optional[str] = None,
        now: float = 0.0,
    ) -> TradeOffer:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        self._expire_trades(now)

        if self.offers_created_this_turn >= self.config.max_offers_per_turn:
            raise GameError(f"Maximum {self.config.max_offers_per_turn} trade offers per turn reached")

        g, w = self._validate_domestic_bundles(give, want)
        initiator = self.players[player_id]
        if not self._can_afford(initiator, g):
            raise GameError("Initiator does not have the offered resources")

        if target_id is not None:
            if target_id == player_id or target_id not in self.players:
                raise GameError(f"Invalid trade target: {target_id}")
            recipients = [target_id]
        else:
            recipients = [pid for pid in self.player_order if pid != player_id]

        self.trade_offer_seq += 1
        self.offers_created_this_turn += 1
        offer_id = f"T{self.turn_number}_{self.trade_offer_seq}"
        responses = {
            pid: ("rejected" if self.players[pid].trade_muted_this_turn else "pending")
            for pid in recipients
        }
        offer = TradeOffer(
            offer_id=offer_id,
            initiator_id=player_id,
            give=g,
            want=w,
            target_id=target_id,
            created_at=now,
            expires_at=now + self.config.trade_timeout_sec,
            responses=responses,
        )
        self.trade_offers[offer_id] = offer
        self._log("trade_proposed", offer_id=offer_id, initiator_id=player_id, give=g, want=w, target_id=target_id)
        return offer

    def respond_trade(
        self,
        player_id: str,
        offer_id: str,
        response: str,
        counter_give: Optional[Dict[str, int]] = None,
        counter_want: Optional[Dict[str, int]] = None,
        now: float = 0.0,
    ) -> None:
        self._require_phase(Phase.MAIN)
        self._expire_trades(now)
        offer = self.trade_offers.get(offer_id)
        if offer is None or offer.status != "open":
            raise GameError("Trade offer is not open")
        if player_id not in offer.responses:
            raise GameError("Player is not a recipient of this trade offer")
        if response not in ("accept", "reject", "counter"):
            raise GameError(f"Invalid trade response: {response}")

        responder = self.players[player_id]
        if response == "accept":
            if not self._can_afford(responder, offer.want):
                raise GameError("Insufficient resources to accept trade")
            offer.responses[player_id] = "accepted"
            self._log("trade_accepted", offer_id=offer_id, player_id=player_id)
        elif response == "reject":
            offer.responses[player_id] = "rejected"
            offer.counter_offers.pop(player_id, None)
            self._log("trade_rejected", offer_id=offer_id, player_id=player_id)
        elif response == "counter":
            if counter_give is None or counter_want is None:
                raise GameError("Counter-offer requires counter_give (initiator gives) and counter_want (initiator receives)")
            cg, cw = self._validate_domestic_bundles(counter_give, counter_want)
            if not self._can_afford(responder, cw):
                raise GameError("Responder does not have resources required for counter-offer")
            offer.responses[player_id] = "countered"
            offer.counter_offers[player_id] = {"give": cg, "want": cw}
            self._log("trade_countered", offer_id=offer_id, player_id=player_id, give=cg, want=cw)

    def confirm_trade(
        self,
        player_id: str,
        offer_id: str,
        counterparty_id: str,
        now: float = 0.0,
    ) -> None:
        """Initiator finalizes a trade with an accepting or countering counterparty."""
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        self._expire_trades(now)

        offer = self.trade_offers.get(offer_id)
        if offer is None or offer.status != "open" or offer.initiator_id != player_id:
            raise GameError("Trade offer is not open or not owned by active player")

        resp = offer.responses.get(counterparty_id)
        if resp == "accepted":
            give_bundle = offer.give
            want_bundle = offer.want
        elif resp == "countered":
            co = offer.counter_offers[counterparty_id]
            give_bundle = co["give"]
            want_bundle = co["want"]
        else:
            raise GameError(f"Player {counterparty_id} has not accepted or countered this offer")

        initiator = self.players[player_id]
        counterparty = self.players[counterparty_id]
        if not self._can_afford(initiator, give_bundle):
            raise GameError("Initiator no longer has required resources")
        if not self._can_afford(counterparty, want_bundle):
            raise GameError("Counterparty no longer has required resources")

        # Atomic transfer
        for r, amt in give_bundle.items():
            initiator.resources[r] -= amt
            counterparty.resources[r] += amt
        for r, amt in want_bundle.items():
            counterparty.resources[r] -= amt
            initiator.resources[r] += amt

        offer.status = "completed"
        # Invalidate any other open offers immediately to prevent race conditions
        self._cancel_all_open_trades()
        self._log(
            "trade_completed",
            offer_id=offer_id,
            initiator_id=player_id,
            counterparty_id=counterparty_id,
            give=give_bundle,
            want=want_bundle,
        )

    def cancel_trade(self, player_id: str, offer_id: str) -> None:
        self._require_active(player_id)
        offer = self.trade_offers.get(offer_id)
        if offer is None or offer.status != "open" or offer.initiator_id != player_id:
            raise GameError("Trade offer cannot be cancelled")
        offer.status = "cancelled"
        self._log("trade_cancelled", offer_id=offer_id)

    # ------------------------------------------------------------------
    # End turn
    # ------------------------------------------------------------------
    def end_turn(self, player_id: str) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)

        # Unlock dev cards bought this turn for future turns
        player = self.players[player_id]
        if player.new_dev_cards:
            player.dev_cards.extend(player.new_dev_cards)
            player.new_dev_cards.clear()

        # Clear turn trade state and mutes
        self._cancel_all_open_trades()
        self.trade_offers.clear()
        self.offers_created_this_turn = 0
        for p in self.players.values():
            p.trade_muted_this_turn = False

        self.dev_card_played_this_turn = False
        self.current_player_index = (self.current_player_index + 1) % len(self.player_order)
        self.turn_number += 1
        self.phase = Phase.PRE_ROLL
        self._log("turn_started", player_id=self.current_player_id)

        # If the new active player reached target VP off-turn (e.g., via Longest Road transfer), they win now
        self._check_active_victory()

    # ------------------------------------------------------------------
    # Dev / testing helpers
    # ------------------------------------------------------------------
    def dev_quick_start(self) -> None:
        """Auto-complete remaining setup placements to jump straight to Turn 1 PRE_ROLL."""
        while self.phase in (
            Phase.SETUP_ROUND_1_SETTLEMENT,
            Phase.SETUP_ROUND_1_ROAD,
            Phase.SETUP_ROUND_2_SETTLEMENT,
            Phase.SETUP_ROUND_2_ROAD,
        ):
            pid = self.current_player_id
            if self.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
                v = self.rng.choice(self.legal_settlement_vertices(pid, setup=True))
                self.place_setup_settlement(pid, v)
            else:
                e = self.rng.choice(self.legal_road_edges(pid, must_connect_vertex=self.setup_last_settlement_vertex))
                self.place_setup_road(pid, e)

    def dev_grant_resources(self, player_id: str, amount_each: int = 2) -> None:
        """Grant resources from bank to player_id for local testing."""
        if player_id not in self.players:
            raise GameError(f"Unknown player: {player_id}")
        player = self.players[player_id]
        for r in RESOURCES:
            self._give_from_bank(player, r, amount_each)
