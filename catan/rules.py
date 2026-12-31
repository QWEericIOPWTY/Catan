"""Pure-Python deterministic Catan rules engine (Base Game + CATAN: Seafarers)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .board import Board, Port, RESOURCES
from .longest_road import is_ship_closed, update_longest_road_holder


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
    GOLD_PICK = "GOLD_PICK"
    PLACE_HARBOR = "PLACE_HARBOR"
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
    "ship": {"wood": 1, "sheep": 1},
    "settlement": {"wood": 1, "brick": 1, "sheep": 1, "wheat": 1},
    "city": {"wheat": 2, "ore": 3},
    "dev_card": {"sheep": 1, "wheat": 1, "ore": 1},
}

DEFAULT_PLAYER_COLORS: Tuple[str, ...] = ("red", "blue", "green", "purple")

WONDERS_CATALOG: Dict[str, Dict[str, object]] = {
    "great_bridge": {
        "id": "great_bridge",
        "name": "跨海大桥",
        "cost": {"wood": 3, "wheat": 1, "sheep": 1},
        "prereq": "海峡沿岸建有定居点或城市",
    },
    "great_wall": {
        "id": "great_wall",
        "name": "卡坦长城",
        "cost": {"brick": 3, "wood": 1, "wheat": 1},
        "prereq": "荒地边缘建有定居点或城市",
    },
    "monument": {
        "id": "monument",
        "name": "航海纪念碑",
        "cost": {"wheat": 3, "ore": 2},
        "prereq": "港口顶点建有城市且最长商路 ≥ 5",
    },
    "cathedral": {
        "id": "cathedral",
        "name": "大教堂",
        "cost": {"brick": 1, "wood": 1, "ore": 3},
        "prereq": "至少 1 座城市且总分 ≥ 6",
    },
    "theater": {
        "id": "theater",
        "name": "大剧院",
        "cost": {"brick": 1, "wood": 1, "sheep": 3},
        "prereq": "至少 2 座城市",
    },
}


@dataclass
class GameConfig:
    mode: str = "standard"  # "standard", "1v1_fast", "seafarers_shores", "seafarers_fog", "seafarers_four_islands", "seafarers_desert", "seafarers_tribe", "seafarers_cloth", "seafarers_pirates", "seafarers_wonders"
    victory_points: int = 10
    use_longest_road: bool = True
    use_largest_army: bool = True
    use_robber: bool = True
    board_type: str = "random"  # "random" or "beginner"
    balanced_dice: bool = False
    friendly_robber: bool = False
    infinite_bank: bool = False
    discard_limit: int = 7  # strictly greater than this triggers half-discard
    trade_timeout_sec: float = 20.0
    max_offers_per_turn: int = 5

    @property
    def is_seafarers(self) -> bool:
        return self.mode.startswith("seafarers_")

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
        elif mode == "seafarers_shores":
            base = dict(
                mode="seafarers_shores",
                victory_points=14,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_fog":
            base = dict(
                mode="seafarers_fog",
                victory_points=12,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_four_islands":
            base = dict(
                mode="seafarers_four_islands",
                victory_points=13,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_desert":
            base = dict(
                mode="seafarers_desert",
                victory_points=12,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_tribe":
            base = dict(
                mode="seafarers_tribe",
                victory_points=13,
                use_longest_road=True,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_cloth":
            base = dict(
                mode="seafarers_cloth",
                victory_points=14,
                use_longest_road=False,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_pirates":
            base = dict(
                mode="seafarers_pirates",
                victory_points=10,
                use_longest_road=False,
                use_largest_army=False,
                use_robber=False,
                board_type="random",
                balanced_dice=False,
                friendly_robber=False,
                infinite_bank=False,
                discard_limit=7,
            )
        elif mode == "seafarers_wonders":
            base = dict(
                mode="seafarers_wonders",
                victory_points=10,
                use_longest_road=True,
                use_largest_army=True,
                use_robber=True,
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
        self._reshuffle_threshold = self.rng.randint(6, 10)

    def roll(self) -> Tuple[int, int]:
        if not self.balanced:
            d1, d2 = self.rng.randint(1, 6), self.rng.randint(1, 6)
        else:
            if len(self._deck) <= self._reshuffle_threshold:
                self._reshuffle()
            d1, d2 = self._deck.pop()
            if d1 + d2 == 7 and self.consecutive_sevens >= 2:
                if any(a + b != 7 for a, b in self._deck):
                    while d1 + d2 == 7:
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
    ships_left: int = 15
    settlements_left: int = 5
    cities_left: int = 4
    longest_road_length: int = 0
    starting_island_ids: Set[int] = field(default_factory=set)
    island_bonus_ids: Set[int] = field(default_factory=set)
    bonus_vp: int = 0
    cloth: int = 0
    conquered_fortress: bool = False
    wonder_id: Optional[str] = None
    wonder_level: int = 0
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
    target_id: Optional[str]
    created_at: float
    expires_at: float
    status: str = "open"
    responses: Dict[str, str] = field(default_factory=dict)
    counter_offers: Dict[str, Dict[str, Dict[str, int]]] = field(default_factory=dict)


def _normalize_bundle(bundle: Dict[str, int]) -> Dict[str, int]:
    cleaned: Dict[str, int] = {}
    for res, amt in bundle.items():
        if res not in RESOURCES:
            raise GameError(f"Unknown resource: {res}")
        if not isinstance(amt, int) or isinstance(amt, bool) or amt < 0:
            raise GameError(f"Invalid amount for {res}: {amt}")
        if amt > 0:
            cleaned[res] = amt
    return cleaned


class CatanGame:
    """Authoritative pure-Python Catan game engine (Base + Seafarers)."""

    def __init__(
        self,
        players: Sequence[Tuple[str, str]],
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
        self._fog_terrain_deck: List[str] = []
        self._fog_number_deck: List[int] = []

        self.player_order: List[str] = [pid for pid, _ in players]
        self.players: Dict[str, PlayerState] = {}
        color_map = player_colors or {}
        player_specs: List[Tuple[str, str]] = []
        for idx, (pid, name) in enumerate(players):
            if pid in self.players:
                raise GameError(f"Duplicate player_id: {pid}")
            chosen_color = color_map.get(pid) or DEFAULT_PLAYER_COLORS[idx % len(DEFAULT_PLAYER_COLORS)]
            self.players[pid] = PlayerState(
                player_id=pid,
                name=name,
                color=chosen_color,
            )
            player_specs.append((pid, chosen_color))

        if board is not None:
            self.board = board
        elif self.config.mode == "seafarers_shores":
            self.board = Board.generate_seafarers_shores(len(players), self.rng)
        elif self.config.mode == "seafarers_fog":
            (
                self.board,
                self._fog_terrain_deck,
                self._fog_number_deck,
            ) = Board.generate_seafarers_fog(self.rng)
        elif self.config.mode == "seafarers_four_islands":
            self.board = Board.generate_seafarers_four_islands(self.rng)
        elif self.config.mode == "seafarers_desert":
            self.board = Board.generate_seafarers_desert(self.rng)
        elif self.config.mode == "seafarers_tribe":
            self.board = Board.generate_seafarers_tribe(self.rng)
        elif self.config.mode == "seafarers_cloth":
            self.board = Board.generate_seafarers_cloth(self.rng)
        elif self.config.mode == "seafarers_pirates":
            self.board = Board.generate_seafarers_pirates(self.rng, player_specs)
        elif self.config.mode == "seafarers_wonders":
            self.board = Board.generate_seafarers_wonders(self.rng)
        elif self.config.board_type == "beginner":
            self.board = Board.generate_beginner()
        else:
            self.board = Board.generate_random(self.rng)

        self.bank: Dict[str, int] = {r: 19 for r in RESOURCES}
        self.dev_deck: List[str] = []
        for card_type, count in STANDARD_DEV_DECK_COUNTS.items():
            self.dev_deck.extend([card_type] * count)
        self.rng.shuffle(self.dev_deck)

        self.dice = DiceDeck(balanced=self.config.balanced_dice, rng=self.rng)

        # Board occupancy
        self.buildings: Dict[int, Tuple[str, str]] = {}
        self.roads: Dict[int, str] = {}
        self.ships: Dict[int, str] = {}
        self.robber_tile_id: Optional[int] = (
            self.board.default_robber_tile_id if self.config.use_robber else None
        )
        self.pirate_tile_id: Optional[int] = (
            self.board.default_pirate_tile_id if self.config.is_seafarers else None
        )
        self.active_raider: Optional[str] = None
        self.warships: Set[int] = set()
        self.fortress_attacked_this_turn: bool = False
        self.pirate_track_index: int = (
            self.board.pirate_track.index(self.pirate_tile_id)
            if self.pirate_tile_id is not None and self.pirate_tile_id in self.board.pirate_track
            else 0
        )
        self.wonders: Dict[str, Dict[str, object]] = (
            {wid: {"owner_id": None, "level": 0} for wid in WONDERS_CATALOG}
            if self.config.mode == "seafarers_wonders"
            else {}
        )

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
        self.ships_built_this_turn: Set[int] = set()
        self.ship_moved_this_turn: bool = False
        self.pending_discards: Dict[str, int] = {}
        self.pending_gold_picks: Dict[str, int] = {}
        self._phase_after_gold_pick: Phase = Phase.MAIN
        self.pending_harbor_type: Optional[str] = None
        self._phase_after_harbor: Phase = Phase.MAIN
        self.robber_return_phase: Phase = Phase.MAIN
        self.road_building_remaining: int = 0
        self.road_building_return_phase: Phase = Phase.MAIN

        # Domestic trading state (per turn)
        self.trade_offers: Dict[str, TradeOffer] = {}
        self.trade_offer_seq: int = 0
        self.offers_created_this_turn: int = 0

        # Victory, cumulative stats & audit log
        self.winner_id: Optional[str] = None
        self._event_seq: int = 0
        self.event_log: List[dict] = []
        self.dice_counts: Dict[int, int] = {n: 0 for n in range(2, 13)}
        self.player_stats: Dict[str, Dict[str, int]] = {
            pid: {"rolls": 0, "builds": 0, "trades": 0, "dev_cards": 0}
            for pid in self.player_order
        }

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
        if len(self.event_log) > 500:
            self.event_log = self.event_log[-500:]

        # Maintain lossless cumulative game stats (independent of event_log truncation)
        if event_type == "dice_rolled":
            total = data.get("total")
            if isinstance(total, int) and 2 <= total <= 12:
                self.dice_counts[total] = self.dice_counts.get(total, 0) + 1
            pid = data.get("player_id")
            if pid in self.player_stats:
                self.player_stats[pid]["rolls"] += 1
        elif event_type in (
            "built_road",
            "built_road_free",
            "built_ship",
            "built_ship_free",
            "built_settlement",
            "upgraded_city",
        ):
            pid = data.get("player_id")
            if pid in self.player_stats:
                self.player_stats[pid]["builds"] += 1
        elif event_type == "bank_trade":
            pid = data.get("player_id")
            if pid in self.player_stats:
                self.player_stats[pid]["trades"] += 1
        elif event_type == "trade_completed":
            for key in ("initiator_id", "counterparty_id"):
                pid = data.get(key)
                if pid in self.player_stats:
                    self.player_stats[pid]["trades"] += 1
        elif event_type == "bought_dev_card":
            pid = data.get("player_id")
            if pid in self.player_stats:
                self.player_stats[pid]["dev_cards"] += 1

    def _require_active(self, player_id: str) -> PlayerState:
        if player_id != self.current_player_id:
            raise GameError(f"Not {player_id}'s turn (active: {self.current_player_id})")
        return self.players[player_id]

    def _require_phase(self, *phases: Phase) -> None:
        if self.phase not in phases:
            allowed = ", ".join(p.value for p in phases)
            raise GameError(f"Action not allowed in phase {self.phase.value} (expected: {allowed})")

    def public_vp(self, player_id: str) -> int:
        vp = self.players[player_id].bonus_vp + (self.players[player_id].cloth // 2)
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
            bonus_vp = p.bonus_vp
            cloth_vp = p.cloth // 2
            total = settlements + cities * 2 + la_vp + lr_vp + vp_cards + bonus_vp + cloth_vp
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
                    "bonus_vp": bonus_vp,
                    "cloth": p.cloth,
                    "cloth_vp": cloth_vp,
                    "total_vp": total,
                }
            )
        rows.sort(key=lambda r: (r["player_id"] == self.winner_id, r["total_vp"], r["cloth"]), reverse=True)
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
    # Legal move queries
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
            if not self.board.is_buildable_land_vertex(v.id):
                continue
            if self.config.mode == "seafarers_pirates":
                fort = self.board.pirate_fortresses.get(v.id)
                if fort is not None and not fort.get("conquered", False):
                    continue
            if setup:
                if self.config.is_seafarers:
                    if self.config.mode == "seafarers_four_islands":
                        # Free setup on any of the 4 islands
                        pass
                    elif self.config.mode == "seafarers_desert":
                        # Strictly forbid any vertex touching outer strip/islands (island_id >= 1)
                        land_iids = [
                            self.board.tiles[tid].island_id
                            for tid in v.tile_ids
                            if self.board.tiles[tid].island_id is not None
                        ]
                        if not land_iids or any(iid != 0 for iid in land_iids):
                            continue
                    else:
                        # Setup settlements must be on starting/main island (island_id == 0)
                        if not any(
                            self.board.tiles[tid].island_id == 0
                            for tid in v.tile_ids
                        ):
                            continue
                legal.append(v.id)
            else:
                if any(
                    self.roads.get(eid) == player_id or self.ships.get(eid) == player_id
                    for eid in v.edge_ids
                ):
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
            if edge.id in self.roads or edge.id in self.ships:
                continue
            if self.board.edge_kind(edge.id) not in ("land", "land_fog", "coastal"):
                continue
            v1, v2 = edge.vertex_ids
            if must_connect_vertex is not None:
                if must_connect_vertex in (v1, v2):
                    legal.append(edge.id)
                continue
            connected = False
            for vid in (v1, v2):
                b = self.buildings.get(vid)
                if b is not None:
                    if b[0] == player_id:
                        connected = True
                        break
                    continue
                if any(self.roads.get(eid) == player_id for eid in self.board.vertices[vid].edge_ids):
                    connected = True
                    break
            if connected:
                legal.append(edge.id)
        return legal

    def legal_ship_edges(
        self,
        player_id: str,
        must_connect_vertex: Optional[int] = None,
        ships_override: Optional[Dict[int, str]] = None,
        ignore_ships_left: bool = False,
    ) -> List[int]:
        if not self.config.is_seafarers:
            return []
        if not ignore_ships_left and self.players[player_id].ships_left <= 0:
            return []

        ships_map = self.ships if ships_override is None else ships_override
        pirate_edges: Set[int] = (
            set(self.board.tiles[self.pirate_tile_id].edge_ids)
            if self.pirate_tile_id is not None
            else set()
        )
        legal: List[int] = []
        for edge in self.board.edges:
            if edge.id in self.roads or edge.id in ships_map:
                continue
            if self.board.edge_kind(edge.id) not in ("sea", "coastal"):
                continue
            if edge.id in pirate_edges:
                continue
            v1, v2 = edge.vertex_ids
            if must_connect_vertex is not None:
                if must_connect_vertex in (v1, v2):
                    legal.append(edge.id)
                continue
            connected = False
            for vid in (v1, v2):
                b = self.buildings.get(vid)
                if b is not None:
                    if b[0] == player_id:
                        connected = True
                        break
                    # Enemy building blocks ship extension through this vertex
                    continue
                if any(ships_map.get(eid) == player_id for eid in self.board.vertices[vid].edge_ids):
                    connected = True
                    break
            if connected:
                if (
                    self.config.mode == "seafarers_pirates"
                    and not self.players[player_id].conquered_fortress
                    and not self._is_single_non_branching_lane(player_id, ships_map, edge.id)
                ):
                    continue
                legal.append(edge.id)
        return legal

    def _is_single_non_branching_lane(
        self,
        player_id: str,
        ships_map: Dict[int, str],
        candidate_edge_id: int,
    ) -> bool:
        """In The Pirate Islands, ships must form a single non-branching chain until fortress is conquered."""
        own_edges = [eid for eid, owner in ships_map.items() if owner == player_id]
        if not own_edges:
            return True
        all_edges = own_edges + [candidate_edge_id]
        adj: Dict[int, List[int]] = {}
        for eid in all_edges:
            u, v = self.board.edges[eid].vertex_ids
            adj.setdefault(u, []).append(v)
            adj.setdefault(v, []).append(u)
        # No branching (degree <= 2)
        if any(len(nbrs) > 2 for nbrs in adj.values()):
            return False
        # Must be a single connected acyclic path (edges == vertices - 1 and 1 component)
        if len(all_edges) != len(adj) - 1:
            return False
        start = next(iter(adj))
        seen = {start}
        stack = [start]
        while stack:
            cur = stack.pop()
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        return len(seen) == len(adj)

    def legal_movable_ships(self, player_id: str) -> Dict[str, List[int]]:
        """Return {str(from_edge_id): [valid_to_edge_ids]} for player_id in MAIN phase."""
        if (
            not self.config.is_seafarers
            or self.phase != Phase.MAIN
            or self.ship_moved_this_turn
        ):
            return {}

        pirate_edges: Set[int] = (
            set(self.board.tiles[self.pirate_tile_id].edge_ids)
            if self.pirate_tile_id is not None
            else set()
        )

        ship_deg: Dict[int, int] = {}
        own_ship_edges: List[int] = []
        for eid, owner in self.ships.items():
            if owner == player_id:
                own_ship_edges.append(eid)
                u, v = self.board.edges[eid].vertex_ids
                ship_deg[u] = ship_deg.get(u, 0) + 1
                ship_deg[v] = ship_deg.get(v, 0) + 1

        own_ship_edges.sort()
        movable: Dict[str, List[int]] = {}
        for eid in own_ship_edges:
            if eid in self.ships_built_this_turn:
                continue
            if eid in self.warships:
                continue
            if eid in pirate_edges:
                continue
            u, v = self.board.edges[eid].vertex_ids
            # Must be an open end: at least one endpoint has no own building and ship degree == 1
            open_u = self.buildings.get(u, (None,))[0] != player_id and ship_deg.get(u, 0) == 1
            open_v = self.buildings.get(v, (None,))[0] != player_id and ship_deg.get(v, 0) == 1
            if not (open_u or open_v):
                continue
            if is_ship_closed(self.board, self.ships, self.buildings, player_id, eid):
                continue

            residual = {k: val for k, val in self.ships.items() if k != eid}
            targets = [
                t
                for t in self.legal_ship_edges(
                    player_id, ships_override=residual, ignore_ships_left=True
                )
                if t != eid
            ]
            if targets:
                movable[str(eid)] = targets

        return movable

    def legal_city_vertices(self, player_id: str) -> List[int]:
        if self.players[player_id].cities_left <= 0:
            return []
        return [
            vid
            for vid, (owner, btype) in self.buildings.items()
            if owner == player_id and btype == "settlement"
        ]

    def _find_desert_tile_id(self) -> Optional[int]:
        for tile in self.board.tiles:
            if tile.terrain == "desert":
                return tile.id
        return None

    def legal_robber_tiles(self, active_player_id: str) -> List[int]:
        """Compute legal land robber destination tiles, honoring Friendly Robber & desertless fallback."""
        if not self.config.use_robber:
            return []
        candidates: List[int] = []
        for tile in self.board.tiles:
            if tile.is_fog or tile.terrain in ("sea", "fog"):
                continue
            if tile.id == self.robber_tile_id:
                continue
            if self.config.friendly_robber and tile.terrain != "desert":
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

        if not candidates and self.config.friendly_robber:
            desert_id = self._find_desert_tile_id()
            if desert_id is not None and self.robber_tile_id != desert_id:
                return [desert_id]
            # Desertless fallback: any revealed land tile with no opponent buildings
            for tile in self.board.tiles:
                if tile.is_fog or tile.terrain in ("sea", "fog") or tile.id == self.robber_tile_id:
                    continue
                has_opponent = any(
                    self.buildings.get(vid) is not None and self.buildings[vid][0] != active_player_id
                    for vid in tile.vertex_ids
                )
                if not has_opponent:
                    candidates.append(tile.id)
        return candidates

    def legal_pirate_tiles(self, active_player_id: str) -> List[int]:
        """Compute legal sea pirate destination tiles, honoring Friendly Robber."""
        if not self.config.is_seafarers or self.config.mode == "seafarers_pirates":
            return []
        candidates: List[int] = []
        for tile in self.board.tiles:
            if tile.is_fog or tile.terrain != "sea":
                continue
            if tile.id == self.pirate_tile_id:
                continue
            if self.config.friendly_robber:
                blocks_protected = False
                for eid in tile.edge_ids:
                    owner = self.ships.get(eid)
                    if owner is not None and owner != active_player_id:
                        if self.public_vp(owner) < 3:
                            blocks_protected = True
                            break
                if blocks_protected:
                    continue
            candidates.append(tile.id)

        if not candidates and self.config.friendly_robber:
            for tile in self.board.tiles:
                if tile.is_fog or tile.terrain != "sea" or tile.id == self.pirate_tile_id:
                    continue
                has_opponent_ship = any(
                    self.ships.get(eid) is not None and self.ships[eid] != active_player_id
                    for eid in tile.edge_ids
                )
                if not has_opponent_ship:
                    candidates.append(tile.id)
        return candidates

    def legal_harbor_placement_edges(self, player_id: str) -> List[int]:
        """Return coastal main-island edges touching player_id's building with no existing port."""
        if self.config.mode != "seafarers_tribe":
            return []
        legal: List[int] = []
        for edge in self.board.edges:
            if self.board.edge_kind(edge.id) != "coastal":
                continue
            if not any(
                self.board.tiles[tid].island_id == 0 and self.board.tiles[tid].buildable
                for tid in edge.tile_ids
            ):
                continue
            v1, v2 = edge.vertex_ids
            if self.board.vertices[v1].port_type is not None or self.board.vertices[v2].port_type is not None:
                continue
            if not (
                self.buildings.get(v1, (None, None))[0] == player_id
                or self.buildings.get(v2, (None, None))[0] == player_id
            ):
                continue
            legal.append(edge.id)
        return sorted(legal)

    def legal_steal_targets(
        self,
        active_player_id: str,
        tile_id: Optional[int] = None,
        raider: Optional[str] = None,
    ) -> List[str]:
        """Return legal steal victim IDs for either robber (adjacent buildings) or pirate (adjacent ships)."""
        effective_raider = raider or self.active_raider or ("seven" if not self.config.use_robber else "robber")
        if effective_raider == "seven":
            return sorted(
                pid
                for pid in self.player_order
                if pid != active_player_id and self.players[pid].hand_size > 0
            )
        if tile_id is None:
            tile_id = self.pirate_tile_id if effective_raider == "pirate" else self.robber_tile_id
        if tile_id is None:
            return []

        targets: Set[str] = set()
        tile = self.board.tiles[tile_id]
        if effective_raider == "pirate":
            for eid in tile.edge_ids:
                owner = self.ships.get(eid)
                if owner is None or owner == active_player_id:
                    continue
                has_stealable = self.players[owner].hand_size > 0 or (
                    self.config.mode == "seafarers_cloth" and self.players[owner].cloth > 0
                )
                if not has_stealable:
                    continue
                if self.config.friendly_robber and self.public_vp(owner) < 3:
                    continue
                targets.add(owner)
        else:
            for vid in tile.vertex_ids:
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
    # Special awards, Fog discovery, Gold pick & victory
    # ------------------------------------------------------------------
    def _recompute_longest_road(self) -> None:
        if not self.config.use_longest_road:
            return
        old_holder = self.longest_road_holder
        new_holder, new_len, lengths = update_longest_road_holder(
            self.board,
            self.roads,
            self.buildings,
            self.player_order,
            self.longest_road_holder,
            ships_by_edge=self.ships if self.config.is_seafarers else None,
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
        if not self.config.use_largest_army:
            return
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
        won = False
        if self.config.mode == "seafarers_pirates":
            won = self.players[pid].conquered_fortress and self.total_vp(pid) >= self.config.victory_points
        elif self.config.mode == "seafarers_wonders":
            p_lv = self.players[pid].wonder_level
            max_other_lv = max(
                (self.players[oid].wonder_level for oid in self.player_order if oid != pid),
                default=0,
            )
            won = p_lv >= 4 or (self.total_vp(pid) >= self.config.victory_points and p_lv > max_other_lv)
        else:
            won = self.total_vp(pid) >= self.config.victory_points

        if won:
            self.winner_id = pid
            self.phase = Phase.GAME_OVER
            self._cancel_all_open_trades()
            self._log("game_over", winner_id=pid, total_vp=self.total_vp(pid))
            return True
        return False

    def _trim_pending_gold_picks(self) -> None:
        if self.config.infinite_bank:
            for pid in list(self.pending_gold_picks.keys()):
                if self.pending_gold_picks[pid] <= 0:
                    del self.pending_gold_picks[pid]
            return
        bank_total = sum(self.bank.values())
        for pid in list(self.pending_gold_picks.keys()):
            capped = min(self.pending_gold_picks[pid], bank_total)
            if capped <= 0:
                del self.pending_gold_picks[pid]
                self._log("gold_skipped_empty_bank", player_id=pid)
            else:
                self.pending_gold_picks[pid] = capped

    def _enter_gold_pick(self, picks_by_player: Dict[str, int], return_phase: Phase) -> None:
        self.pending_gold_picks = {
            pid: cnt for pid, cnt in picks_by_player.items() if cnt > 0
        }
        self._trim_pending_gold_picks()
        if self.pending_gold_picks:
            self._phase_after_gold_pick = return_phase
            self.phase = Phase.GOLD_PICK
        else:
            self.phase = return_phase

    def _pop_fog_number(self, tile_id: int) -> Optional[int]:
        if not self._fog_number_deck:
            return None
        tile = self.board.tiles[tile_id]
        has_red_neighbor = any(
            self.board.tiles[nid].number in (6, 8) for nid in tile.neighbor_tile_ids
        )
        if has_red_neighbor and self._fog_number_deck[-1] in (6, 8):
            # Swap once with the next non-red number in the deck if available
            for idx in range(len(self._fog_number_deck) - 2, -1, -1):
                if self._fog_number_deck[idx] not in (6, 8):
                    self._fog_number_deck[-1], self._fog_number_deck[idx] = (
                        self._fog_number_deck[idx],
                        self._fog_number_deck[-1],
                    )
                    break
        return self._fog_number_deck.pop()

    def _reveal_fog_for_edge(self, player_id: str, edge_id: int) -> int:
        """Reveal any fog tiles adjacent to either endpoint of edge_id. Returns gold pick count."""
        if not self.config.is_seafarers:
            return 0
        fog_tids: Set[int] = set()
        for vid in self.board.edges[edge_id].vertex_ids:
            for tid in self.board.vertices[vid].tile_ids:
                if self.board.tiles[tid].is_fog:
                    fog_tids.add(tid)
        if not fog_tids:
            return 0

        player = self.players[player_id]
        fog_gold_picks = 0
        for tid in sorted(fog_tids):
            tile = self.board.tiles[tid]
            terrain = self._fog_terrain_deck.pop() if self._fog_terrain_deck else "sea"
            tile.terrain = terrain
            tile.is_fog = False
            bonus_resource: Optional[str] = None

            if terrain not in ("sea", "desert"):
                tile.number = self._pop_fog_number(tid)
                if terrain == "gold":
                    fog_gold_picks += 1
                else:
                    res = tile.resource
                    if res is not None:
                        got = self._give_from_bank(player, res, 1)
                        if got > 0:
                            bonus_resource = res
            else:
                tile.number = None

            self._log(
                "fog_revealed",
                player_id=player_id,
                tile_id=tid,
                terrain=tile.terrain,
                number=tile.number,
                bonus_resource=bonus_resource,
            )
        return fog_gold_picks

    def _check_tribe_gift_for_edge(self, player_id: str, edge_id: int) -> Optional[str]:
        """Claim an unclaimed tribe gift on edge_id (Scenario 5). Returns pending port_type if harbor."""
        if self.config.mode != "seafarers_tribe":
            return None
        gift = self.board.tribe_gifts.get(edge_id)
        if gift is None or gift.get("claimed_by") is not None:
            return None
        gift["claimed_by"] = player_id
        kind = gift["kind"]
        if kind == "vp":
            vp = int(gift.get("vp", 1))
            self.players[player_id].bonus_vp += vp
            self._log("tribe_gift_claimed", player_id=player_id, edge_id=edge_id, kind="vp", vp=vp)
            return None
        if kind == "dev_card":
            if self.dev_deck:
                card = self.dev_deck.pop()
                self.players[player_id].new_dev_cards.append(card)
                self._log(
                    "tribe_gift_claimed",
                    player_id=player_id,
                    edge_id=edge_id,
                    kind="dev_card",
                    card_drawn=True,
                )
            else:
                self._log(
                    "tribe_gift_claimed",
                    player_id=player_id,
                    edge_id=edge_id,
                    kind="dev_card",
                    card_drawn=False,
                )
            return None
        if kind == "harbor":
            port_type = str(gift["port_type"])
            self._log(
                "tribe_gift_claimed",
                player_id=player_id,
                edge_id=edge_id,
                kind="harbor",
                port_type=port_type,
            )
            return port_type
        return None

    def _check_cloth_depletion_victory(self) -> bool:
        """Scenario 6 depletion endgame: <= 3 native villages with cloth remaining ends game immediately."""
        if self.config.mode != "seafarers_cloth" or self.phase == Phase.GAME_OVER:
            return False
        remaining = sum(1 for v in self.board.villages.values() if v["cloth_left"] > 0)
        if remaining > 3:
            return False
        ranked = sorted(
            self.player_order,
            key=lambda pid: (
                self.total_vp(pid),
                self.players[pid].cloth,
                pid == self.current_player_id,
            ),
            reverse=True,
        )
        winner_id = ranked[0]
        self.winner_id = winner_id
        self.phase = Phase.GAME_OVER
        self._cancel_all_open_trades()
        self._log(
            "game_over",
            winner_id=winner_id,
            total_vp=self.total_vp(winner_id),
            reason="cloth_depleted",
        )
        return True

    def _check_cloth_village_connection(self, player_id: str, edge_id: int) -> bool:
        """Scenario 6: first ship reaching a native village grants 1 cloth. Returns True if game ended."""
        if self.config.mode != "seafarers_cloth":
            return False
        for vid in self.board.edges[edge_id].vertex_ids:
            village = self.board.villages.get(vid)
            if village is None:
                continue
            if player_id not in village["connected_players"]:
                village["connected_players"].append(player_id)
                if village["cloth_left"] > 0:
                    village["cloth_left"] -= 1
                    self.players[player_id].cloth += 1
                    self._log(
                        "cloth_collected",
                        player_id=player_id,
                        vertex_id=vid,
                        amount=1,
                        reason="connect",
                        cloth_left=village["cloth_left"],
                    )
                    if self._check_cloth_depletion_victory():
                        return True
        return False

    def _distribute_cloth_production(self, number: int) -> bool:
        """Scenario 6: distribute cloth on matching dice rolls clockwise from active player."""
        if self.config.mode != "seafarers_cloth":
            return False
        n_players = len(self.player_order)
        ordered_pids = [
            self.player_order[(self.current_player_index + offset) % n_players]
            for offset in range(n_players)
        ]
        for vid in sorted(self.board.villages.keys()):
            village = self.board.villages[vid]
            if village["number"] != number or village["cloth_left"] <= 0:
                continue
            connected = set(village["connected_players"])
            for pid in ordered_pids:
                if pid not in connected:
                    continue
                if village["cloth_left"] <= 0:
                    break
                village["cloth_left"] -= 1
                self.players[pid].cloth += 1
                self._log(
                    "cloth_collected",
                    player_id=pid,
                    vertex_id=vid,
                    amount=1,
                    reason="dice",
                    number=number,
                    cloth_left=village["cloth_left"],
                )
            if village["cloth_left"] == 0:
                if self._check_cloth_depletion_victory():
                    return True
        return self._check_active_victory()

    def place_tribe_harbor(self, player_id: str, edge_id: int) -> None:
        """Place a claimed Forgotten Tribe harbor onto a legal main-island coastal edge."""
        self._require_active(player_id)
        self._require_phase(Phase.PLACE_HARBOR)
        if not self.pending_harbor_type:
            raise GameError("No pending harbor to place")
        legal = self.legal_harbor_placement_edges(player_id)
        if edge_id not in legal:
            raise GameError(f"Illegal harbor placement edge: {edge_id}")

        port_type = self.pending_harbor_type
        v1, v2 = self.board.edges[edge_id].vertex_ids
        self.board.vertices[v1].port_type = port_type
        self.board.vertices[v2].port_type = port_type
        edge_obj = self.board.edges[edge_id]
        sea_tid = next((tid for tid in edge_obj.tile_ids if self.board.tiles[tid].terrain == "sea"), None)
        if sea_tid is not None:
            px, py = self.board.tiles[sea_tid].x, self.board.tiles[sea_tid].y
        else:
            px = (self.board.vertices[v1].x + self.board.vertices[v2].x) / 2
            py = (self.board.vertices[v1].y + self.board.vertices[v2].y) / 2
        self.board.ports.append(
            Port(
                id=len(self.board.ports),
                port_type=port_type,
                edge_id=edge_id,
                vertex_ids=(v1, v2),
                x=round(px, 4),
                y=round(py, 4),
            )
        )
        self._log("tribe_harbor_placed", player_id=player_id, edge_id=edge_id, port_type=port_type)
        self.pending_harbor_type = None

        next_phase = self._phase_after_harbor
        self._phase_after_harbor = Phase.MAIN
        if next_phase == Phase.ROAD_BUILDING:
            can_continue = self.road_building_remaining > 0 and (
                bool(self.legal_road_edges(player_id))
                or (self.config.is_seafarers and bool(self.legal_ship_edges(player_id)))
            )
            if not can_continue:
                self.road_building_remaining = 0
                next_phase = self.road_building_return_phase
        self.phase = next_phase

    def _finalize_edge_placement(
        self,
        player_id: str,
        edge_id: int,
        in_road_building: bool = False,
    ) -> None:
        """Enforce strict post-placement sequence:
        1) Fog/Tribe/Cloth -> 2) Recompute longest route -> 3) Victory check -> 4) PLACE_HARBOR / GOLD_PICK / next phase.
        """
        fog_gold = self._reveal_fog_for_edge(player_id, edge_id)
        pending_harbor = self._check_tribe_gift_for_edge(player_id, edge_id)
        if self._check_cloth_village_connection(player_id, edge_id):
            return
        self._recompute_longest_road()
        if self._check_active_victory():
            return

        if in_road_building:
            can_continue = self.road_building_remaining > 0 and (
                bool(self.legal_road_edges(player_id))
                or (self.config.is_seafarers and bool(self.legal_ship_edges(player_id)))
            )
            if can_continue:
                next_phase = Phase.ROAD_BUILDING
            else:
                self.road_building_remaining = 0
                next_phase = self.road_building_return_phase
        else:
            next_phase = Phase.MAIN

        if pending_harbor is not None:
            if self.legal_harbor_placement_edges(player_id):
                self.pending_harbor_type = pending_harbor
                self._phase_after_harbor = next_phase
                self.phase = Phase.PLACE_HARBOR
                return
            self._log("tribe_harbor_forfeited", player_id=player_id, port_type=pending_harbor)

        if fog_gold > 0:
            self._enter_gold_pick({player_id: fog_gold}, next_phase)
        else:
            self.phase = next_phase

    # ------------------------------------------------------------------
    # Setup snake draft actions
    # ------------------------------------------------------------------
    def place_setup_settlement(self, player_id: str, vertex_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT)
        if not (0 <= vertex_id < len(self.board.vertices)):
            raise GameError(f"Invalid vertex_id: {vertex_id}")
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=True):
            raise GameError("Vertex violates distance rule, is occupied, or is not on starting island")

        player = self.players[player_id]
        self.buildings[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1
        for tid in self.board.vertices[vertex_id].tile_ids:
            iid = self.board.tiles[tid].island_id
            if iid is not None:
                player.starting_island_ids.add(iid)
        self.setup_last_settlement_vertex = vertex_id
        self._log("setup_settlement", player_id=player_id, vertex_id=vertex_id)

        if self.phase == Phase.SETUP_ROUND_1_SETTLEMENT:
            self.phase = Phase.SETUP_ROUND_1_ROAD
        else:
            granted: Dict[str, int] = {}
            for tid in self.board.vertices[vertex_id].tile_ids:
                res = self.board.tiles[tid].resource
                if res is not None:
                    got = self._give_from_bank(player, res, 1)
                    if got:
                        granted[res] = granted.get(res, 0) + got
            self._log("setup_resources", player_id=player_id, resources=granted)
            self.phase = Phase.SETUP_ROUND_2_ROAD

    def _advance_after_setup_edge(self) -> None:
        n = len(self.player_order)
        if self.phase == Phase.SETUP_ROUND_1_ROAD:
            if self.current_player_index < n - 1:
                self.current_player_index += 1
                self.phase = Phase.SETUP_ROUND_1_SETTLEMENT
            else:
                self.phase = Phase.SETUP_ROUND_2_SETTLEMENT
        else:
            if self.current_player_index > 0:
                self.current_player_index -= 1
                self.phase = Phase.SETUP_ROUND_2_SETTLEMENT
            else:
                self.turn_number = 1
                self.phase = Phase.PRE_ROLL
                self._log("turn_started", player_id=self.current_player_id)

    def place_setup_road(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD)
        if not (0 <= edge_id < len(self.board.edges)):
            raise GameError(f"Invalid edge_id: {edge_id}")
        legal = self.legal_road_edges(player_id, must_connect_vertex=self.setup_last_settlement_vertex)
        if edge_id not in legal:
            raise GameError("Setup road must connect to the just-placed settlement on an empty land/coastal edge")

        player = self.players[player_id]
        self.roads[edge_id] = player_id
        player.roads_left -= 1
        self._recompute_longest_road()
        self._log("setup_road", player_id=player_id, edge_id=edge_id)
        self._advance_after_setup_edge()

    def place_setup_ship(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD)
        if not self.config.is_seafarers:
            raise GameError("Ships are only available in Seafarers modes")
        if not (0 <= edge_id < len(self.board.edges)):
            raise GameError(f"Invalid edge_id: {edge_id}")
        legal = self.legal_ship_edges(player_id, must_connect_vertex=self.setup_last_settlement_vertex)
        if edge_id not in legal:
            raise GameError("Setup ship must connect to the just-placed coastal settlement on a sea/coastal edge")

        player = self.players[player_id]
        self.ships[edge_id] = player_id
        player.ships_left -= 1
        self._recompute_longest_road()
        self._log("setup_ship", player_id=player_id, edge_id=edge_id)
        self._advance_after_setup_edge()

    # ------------------------------------------------------------------
    # Dice roll & production / gold / robber & pirate flow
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

        if self.config.mode == "seafarers_pirates" and self.board.pirate_track:
            self._advance_pirate_fleet(min(d1, d2))

        if total == 7:
            self._handle_seven_rolled()
        else:
            self._distribute_production(total)
            if self.config.mode == "seafarers_cloth":
                if self._distribute_cloth_production(total):
                    return d1, d2
            gold_owed = self._collect_gold_owed(total)
            if gold_owed:
                self._enter_gold_pick(gold_owed, Phase.MAIN)
            else:
                self.phase = Phase.MAIN
        return d1, d2

    def _collect_gold_owed(self, number: int) -> Dict[str, int]:
        if not self.config.is_seafarers:
            return {}
        owed: Dict[str, int] = {}
        for tile in self.board.tiles:
            if tile.is_fog or tile.terrain != "gold":
                continue
            if tile.number != number or tile.id == self.robber_tile_id:
                continue
            for vid in tile.vertex_ids:
                b = self.buildings.get(vid)
                if b is None:
                    continue
                owner, btype = b
                amt = 2 if btype == "city" else 1
                owed[owner] = owed.get(owner, 0) + amt
        return owed

    def _distribute_production(self, number: int) -> None:
        owed: Dict[str, Dict[str, int]] = {r: {} for r in RESOURCES}
        for tile in self.board.tiles:
            if tile.is_fog or tile.number != number or tile.id == self.robber_tile_id:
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

        self._log("production", number=number, distributed=distributed, shortages=shortages)

    def pick_gold_resources(self, player_id: str, cards: Dict[str, int]) -> None:
        self._require_phase(Phase.GOLD_PICK)
        if player_id not in self.pending_gold_picks:
            raise GameError(f"Player {player_id} does not have pending gold picks")
        required = self.pending_gold_picks[player_id]
        cleaned = _normalize_bundle(cards)
        if sum(cleaned.values()) != required:
            raise GameError(f"Must pick exactly {required} resource(s) from Gold Fields")
        if not self.config.infinite_bank:
            for res, amt in cleaned.items():
                if amt > self.bank[res]:
                    raise GameError(f"Bank has insufficient {res} (requested {amt}, available {self.bank[res]})")

        player = self.players[player_id]
        for res, amt in cleaned.items():
            self._give_from_bank(player, res, amt)
        del self.pending_gold_picks[player_id]
        self._log("gold_picked", player_id=player_id, resources=cleaned)

        # Dynamically trim remaining players against updated bank stock to prevent deadlocks
        self._trim_pending_gold_picks()
        if not self.pending_gold_picks:
            self.phase = self._phase_after_gold_pick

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
        self.active_raider = None
        if self.config.mode == "seafarers_pirates" and not self.config.use_robber:
            self.active_raider = "seven"
            targets = self.legal_steal_targets(self.current_player_id, raider="seven")
            if not targets:
                self.active_raider = None
                self.phase = return_phase
                return
            if len(targets) == 1:
                self._execute_steal(self.current_player_id, targets[0])
                self.active_raider = None
                if not self._check_active_victory():
                    self.phase = return_phase
                return
            self.phase = Phase.ROBBER_STEAL
            return
        legal_r = self.legal_robber_tiles(self.current_player_id)
        legal_p = self.legal_pirate_tiles(self.current_player_id)
        if not legal_r and not legal_p:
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
        self.active_raider = "robber"
        self._log("robber_moved", player_id=player_id, tile_id=tile_id)

        targets = self.legal_steal_targets(player_id, tile_id, raider="robber")
        if not targets:
            self.active_raider = None
            self.phase = self.robber_return_phase
            return None
        if len(targets) == 1:
            stolen = self._execute_steal(player_id, targets[0])
            self.active_raider = None
            self.phase = self.robber_return_phase
            return stolen

        self.phase = Phase.ROBBER_STEAL
        return None

    def move_pirate(self, player_id: str, tile_id: int) -> Optional[str]:
        self._require_active(player_id)
        self._require_phase(Phase.ROBBER_MOVE)
        if not self.config.is_seafarers:
            raise GameError("Pirate is only available in Seafarers modes")
        legal_tiles = self.legal_pirate_tiles(player_id)
        if tile_id not in legal_tiles:
            raise GameError(f"Illegal pirate destination tile: {tile_id}")

        self.pirate_tile_id = tile_id
        self.active_raider = "pirate"
        self._log("pirate_moved", player_id=player_id, tile_id=tile_id)

        targets = self.legal_steal_targets(player_id, tile_id, raider="pirate")
        if not targets:
            self.active_raider = None
            self.phase = self.robber_return_phase
            return None
        if len(targets) == 1:
            stolen = self._execute_steal(player_id, targets[0])
            self.active_raider = None
            if not self._check_active_victory():
                self.phase = self.robber_return_phase
            return stolen

        self.phase = Phase.ROBBER_STEAL
        return None

    def steal_resource(self, player_id: str, target_id: str) -> str:
        self._require_active(player_id)
        self._require_phase(Phase.ROBBER_STEAL)
        targets = self.legal_steal_targets(player_id)
        if target_id not in targets:
            raise GameError(f"Illegal steal target: {target_id}")
        stolen = self._execute_steal(player_id, target_id)
        self.active_raider = None
        if not self._check_active_victory():
            self.phase = self.robber_return_phase
        return stolen

    def _execute_steal(self, thief_id: str, victim_id: str) -> str:
        victim = self.players[victim_id]
        pool: List[str] = []
        for res, count in victim.resources.items():
            pool.extend([res] * count)
        if self.active_raider == "pirate" and self.config.mode == "seafarers_cloth" and victim.cloth > 0:
            pool.extend(["__cloth__"] * victim.cloth)
        if not pool:
            raise GameError("Target has no resources to steal")
        chosen = self.rng.choice(pool)
        if chosen == "__cloth__":
            victim.cloth -= 1
            self.players[thief_id].cloth += 1
            self._log("pirate_stole_cloth", thief_id=thief_id, victim_id=victim_id)
            return "cloth"
        victim.resources[chosen] -= 1
        self.players[thief_id].resources[chosen] += 1
        if self.active_raider == "seven":
            event_name = "seven_stole"
        elif self.active_raider == "pirate":
            event_name = "pirate_stole"
        else:
            event_name = "robber_stole"
        self._log(event_name, thief_id=thief_id, victim_id=victim_id)
        return chosen

    # ------------------------------------------------------------------
    # Building, ships & development cards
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
        self._log("built_road", player_id=player_id, edge_id=edge_id)
        self._finalize_edge_placement(player_id, edge_id, in_road_building=False)

    def build_ship(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if not self.config.is_seafarers:
            raise GameError("Ships are only available in Seafarers modes")
        if edge_id not in self.legal_ship_edges(player_id):
            raise GameError(f"Illegal ship edge: {edge_id}")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["ship"])
        self.ships[edge_id] = player_id
        player.ships_left -= 1
        self.ships_built_this_turn.add(edge_id)
        self._log("built_ship", player_id=player_id, edge_id=edge_id)
        self._finalize_edge_placement(player_id, edge_id, in_road_building=False)

    def move_ship(self, player_id: str, from_edge_id: int, to_edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if not self.config.is_seafarers:
            raise GameError("Ships are only available in Seafarers modes")
        movable = self.legal_movable_ships(player_id)
        valid_targets = movable.get(str(from_edge_id))
        if valid_targets is None:
            raise GameError(f"Ship on edge {from_edge_id} cannot be moved")
        if to_edge_id not in valid_targets:
            raise GameError(f"Illegal destination edge {to_edge_id} for ship from {from_edge_id}")

        # Atomic relocation so Longest Route is recomputed only after landing
        del self.ships[from_edge_id]
        self.ships[to_edge_id] = player_id
        self.ship_moved_this_turn = True
        self._log(
            "moved_ship",
            player_id=player_id,
            from_edge_id=from_edge_id,
            to_edge_id=to_edge_id,
        )
        self._finalize_edge_placement(player_id, to_edge_id, in_road_building=False)

    def build_settlement(self, player_id: str, vertex_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if vertex_id not in self.legal_settlement_vertices(player_id, setup=False):
            raise GameError(f"Illegal settlement vertex: {vertex_id}")
        player = self.players[player_id]
        self._pay_to_bank(player, BUILD_COSTS["settlement"])
        self.buildings[vertex_id] = (player_id, "settlement")
        player.settlements_left -= 1

        # First-landing +2 permanent public VP bonuses
        if self.config.mode in ("seafarers_shores", "seafarers_desert"):
            outer_ids = sorted(
                {
                    self.board.tiles[tid].island_id
                    for tid in self.board.vertices[vertex_id].tile_ids
                    if self.board.tiles[tid].island_id is not None
                    and self.board.tiles[tid].island_id >= 1
                }
            )
            for iid in outer_ids:
                if iid not in player.island_bonus_ids:
                    player.island_bonus_ids.add(iid)
                    player.bonus_vp += 2
                    self._log("island_bonus_earned", player_id=player_id, island_id=iid, vp=2)
        elif self.config.mode == "seafarers_four_islands":
            target_ids = sorted(
                {
                    self.board.tiles[tid].island_id
                    for tid in self.board.vertices[vertex_id].tile_ids
                    if self.board.tiles[tid].island_id is not None
                    and self.board.tiles[tid].island_id not in player.starting_island_ids
                }
            )
            for iid in target_ids:
                if iid not in player.island_bonus_ids:
                    player.island_bonus_ids.add(iid)
                    player.bonus_vp += 2
                    self._log("island_bonus_earned", player_id=player_id, island_id=iid, vp=2)
        elif self.config.mode == "seafarers_wonders":
            target_ids = sorted(
                {
                    self.board.tiles[tid].island_id
                    for tid in self.board.vertices[vertex_id].tile_ids
                    if self.board.tiles[tid].island_id is not None
                    and self.board.tiles[tid].island_id in (1, 2)
                }
            )
            for iid in target_ids:
                if iid not in player.island_bonus_ids:
                    player.island_bonus_ids.add(iid)
                    player.bonus_vp += 1
                    self._log("island_bonus_earned", player_id=player_id, island_id=iid, vp=1)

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
        player.settlements_left += 1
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
            if self.config.mode == "seafarers_pirates":
                target_ship = self._closest_regular_ship_to_home(player_id)
                if target_ship is None:
                    raise GameError("No regular ship available to upgrade into a warship")
                player.dev_cards.remove("knight")
                self.dev_card_played_this_turn = True
                player.knights_played += 1
                self.warships.add(target_ship)
                self._log(
                    "ship_upgraded_warship",
                    player_id=player_id,
                    edge_id=target_ship,
                    total_warships=self._player_warship_count(player_id),
                )
                return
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
            can_road = player.roads_left > 0 and bool(self.legal_road_edges(player_id))
            can_ship = (
                self.config.is_seafarers
                and player.ships_left > 0
                and bool(self.legal_ship_edges(player_id))
            )
            if not (can_road or can_ship):
                raise GameError("Cannot play Road Building with no legal road/ship placements left")
            player.dev_cards.remove("road_building")
            self.dev_card_played_this_turn = True
            total_pieces = player.roads_left + (player.ships_left if self.config.is_seafarers else 0)
            self.road_building_remaining = min(2, total_pieces)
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
        self._log("built_road_free", player_id=player_id, edge_id=edge_id)
        self._finalize_edge_placement(player_id, edge_id, in_road_building=True)

    def place_road_building_ship(self, player_id: str, edge_id: int) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.ROAD_BUILDING)
        if not self.config.is_seafarers:
            raise GameError("Ships are only available in Seafarers modes")
        if edge_id not in self.legal_ship_edges(player_id):
            raise GameError(f"Illegal ship edge: {edge_id}")

        player = self.players[player_id]
        self.ships[edge_id] = player_id
        player.ships_left -= 1
        self.ships_built_this_turn.add(edge_id)
        self.road_building_remaining -= 1
        self._log("built_ship", player_id=player_id, edge_id=edge_id)
        self._finalize_edge_placement(player_id, edge_id, in_road_building=True)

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
            offer.counter_offers.pop(player_id, None)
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

        for r, amt in give_bundle.items():
            initiator.resources[r] -= amt
            counterparty.resources[r] += amt
        for r, amt in want_bundle.items():
            counterparty.resources[r] -= amt
            initiator.resources[r] += amt

        offer.status = "completed"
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
    # PR 3: The Pirate Islands & Wonders of Catan mechanics
    # ------------------------------------------------------------------
    def _player_warship_count(self, player_id: str) -> int:
        return sum(1 for eid in self.warships if self.ships.get(eid) == player_id)

    def _bfs_vertex_distances(self, start_vertices: Sequence[int]) -> Dict[int, int]:
        dist: Dict[int, int] = {}
        queue: List[int] = []
        for sv in start_vertices:
            if sv not in dist:
                dist[sv] = 0
                queue.append(sv)
        head = 0
        while head < len(queue):
            u = queue[head]
            head += 1
            du = dist[u]
            for eid in self.board.vertices[u].edge_ids:
                a, b = self.board.edges[eid].vertex_ids
                nb = b if a == u else a
                if nb not in dist:
                    dist[nb] = du + 1
                    queue.append(nb)
        return dist

    def _closest_regular_ship_to_home(self, player_id: str) -> Optional[int]:
        regular_ships = sorted(
            eid for eid, owner in self.ships.items() if owner == player_id and eid not in self.warships
        )
        if not regular_ships:
            return None
        home_coastal = [
            vid
            for vid, (owner, _bt) in self.buildings.items()
            if owner == player_id
            and any(self.board.tiles[tid].island_id == 0 for tid in self.board.vertices[vid].tile_ids)
            and any(self.board.edge_kind(eid) in ("coastal", "sea") for eid in self.board.vertices[vid].edge_ids)
        ]
        if not home_coastal:
            home_coastal = [vid for vid, (owner, _bt) in self.buildings.items() if owner == player_id]
        if not home_coastal:
            return regular_ships[0]
        dist = self._bfs_vertex_distances(home_coastal)
        return min(
            regular_ships,
            key=lambda eid: (
                min(dist.get(v, 9999) for v in self.board.edges[eid].vertex_ids),
                eid,
            ),
        )

    def _advance_pirate_fleet(self, steps: int) -> None:
        track = self.board.pirate_track
        if not track:
            return
        self.pirate_track_index = (self.pirate_track_index + steps) % len(track)
        self.pirate_tile_id = track[self.pirate_track_index]
        tile = self.board.tiles[self.pirate_tile_id]
        self._log("pirate_fleet_moved", tile_id=self.pirate_tile_id, steps=steps)

        affected: Set[str] = set()
        for vid in tile.vertex_ids:
            b = self.buildings.get(vid)
            if b is not None:
                affected.add(b[0])
        for eid in tile.edge_ids:
            owner = self.ships.get(eid)
            if owner is not None:
                affected.add(owner)

        for pid in self.player_order:
            if pid not in affected:
                continue
            w = self._player_warship_count(pid)
            if w > steps:
                self._log("pirate_raid_repelled", player_id=pid, warships=w, strength=steps)
            elif w == steps:
                self._log("pirate_raid_draw", player_id=pid, warships=w, strength=steps)
            else:
                has_city = any(self.buildings.get(vid) == (pid, "city") for vid in tile.vertex_ids)
                target_loss = 2 if has_city else 1
                player = self.players[pid]
                lost = 0
                for _ in range(min(target_loss, player.hand_size)):
                    pool = [r for r, c in player.resources.items() for _ in range(c)]
                    if not pool:
                        break
                    chosen = self.rng.choice(pool)
                    player.resources[chosen] -= 1
                    self.bank[chosen] += 1
                    lost += 1
                self._log("pirate_raid_lost", player_id=pid, count=lost, warships=w, strength=steps)

    def _own_fortress(self, player_id: str) -> Optional[Dict[str, object]]:
        for fort in self.board.pirate_fortresses.values():
            if fort.get("owner_id") == player_id:
                return fort
        return None

    def can_attack_fortress(self, player_id: str) -> bool:
        if (
            self.config.mode != "seafarers_pirates"
            or self.phase != Phase.MAIN
            or self.current_player_id != player_id
            or self.fortress_attacked_this_turn
            or self.players[player_id].conquered_fortress
        ):
            return False
        fort = self._own_fortress(player_id)
        if fort is None or fort.get("conquered", False):
            return False
        f_vid = int(fort["vertex_id"])
        return any(self.ships.get(eid) == player_id for eid in self.board.vertices[f_vid].edge_ids)

    def attack_fortress(self, player_id: str, forced_roll: Optional[int] = None) -> Dict[str, object]:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if not self.can_attack_fortress(player_id):
            raise GameError("Cannot attack pirate fortress right now")
        fort = self._own_fortress(player_id)
        assert fort is not None
        f_vid = int(fort["vertex_id"])

        if forced_roll is not None:
            if not (1 <= forced_roll <= 6):
                raise GameError("Forced roll must be between 1 and 6")
            roll = forced_roll
        else:
            roll = self.rng.randint(1, 6)

        self.fortress_attacked_this_turn = True
        w = self._player_warship_count(player_id)

        if w > roll:
            fort["layers"] = max(0, int(fort["layers"]) - 1)
            outcome = "hit"
            if fort["layers"] == 0:
                fort["conquered"] = True
                self.players[player_id].conquered_fortress = True
                self.buildings[f_vid] = (player_id, "settlement")
                if self.players[player_id].settlements_left > 0:
                    self.players[player_id].settlements_left -= 1
                outcome = "conquered"
            self._log(
                "fortress_attacked",
                player_id=player_id,
                vertex_id=f_vid,
                roll=roll,
                warships=w,
                outcome=outcome,
                layers_left=fort["layers"],
                ships_lost=0,
            )
            self._check_active_victory()
            return {
                "roll": roll,
                "warships": w,
                "outcome": outcome,
                "layers_left": fort["layers"],
                "ships_lost": 0,
            }

        to_lose = 1 if w == roll else 2
        outcome = "draw" if w == roll else "lost"
        dist = self._bfs_vertex_distances([f_vid])
        own_ships = [eid for eid, owner in self.ships.items() if owner == player_id]
        own_ships.sort(
            key=lambda eid: (
                min(dist.get(v, 9999) for v in self.board.edges[eid].vertex_ids),
                1 if eid in self.warships else 0,
                eid,
            )
        )
        removed = 0
        for eid in own_ships[:to_lose]:
            del self.ships[eid]
            self.warships.discard(eid)
            self.ships_built_this_turn.discard(eid)
            self.players[player_id].ships_left += 1
            removed += 1

        self._log(
            "fortress_attacked",
            player_id=player_id,
            vertex_id=f_vid,
            roll=roll,
            warships=w,
            outcome=outcome,
            layers_left=fort["layers"],
            ships_lost=removed,
        )
        return {
            "roll": roll,
            "warships": w,
            "outcome": outcome,
            "layers_left": fort["layers"],
            "ships_lost": removed,
        }

    def check_wonder_prereq(self, player_id: str, wonder_id: str) -> bool:
        if wonder_id not in WONDERS_CATALOG:
            return False
        if wonder_id == "great_bridge":
            return any(
                self.buildings.get(vid, (None, None))[0] == player_id
                for vid in self.board.strait_vertices
            )
        if wonder_id == "great_wall":
            return any(
                self.buildings.get(vid, (None, None))[0] == player_id
                for vid in self.board.wasteland_vertices
            )
        if wonder_id == "monument":
            has_port_city = any(
                b == (player_id, "city") and self.board.vertices[vid].port_type is not None
                for vid, b in self.buildings.items()
            )
            return has_port_city and self.players[player_id].longest_road_length >= 5
        if wonder_id == "cathedral":
            cities = sum(1 for b in self.buildings.values() if b == (player_id, "city"))
            return cities >= 1 and self.total_vp(player_id) >= 6
        if wonder_id == "theater":
            cities = sum(1 for b in self.buildings.values() if b == (player_id, "city"))
            return cities >= 2
        return False

    def legal_buildable_wonders(self, player_id: str) -> List[str]:
        if (
            self.config.mode != "seafarers_wonders"
            or self.phase != Phase.MAIN
            or self.current_player_id != player_id
        ):
            return []
        p = self.players[player_id]
        if p.wonder_id is not None:
            if p.wonder_level < 4 and self._can_afford(p, WONDERS_CATALOG[p.wonder_id]["cost"]):  # type: ignore[arg-type]
                return [p.wonder_id]
            return []
        out: List[str] = []
        for wid, wdef in WONDERS_CATALOG.items():
            if self.wonders.get(wid, {}).get("owner_id") is not None:
                continue
            if self.check_wonder_prereq(player_id, wid) and self._can_afford(p, wdef["cost"]):  # type: ignore[arg-type]
                out.append(wid)
        return out

    def build_wonder(self, player_id: str, wonder_id: str) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)
        if self.config.mode != "seafarers_wonders":
            raise GameError("Wonders are only available in Wonders of Catan")
        if wonder_id not in WONDERS_CATALOG:
            raise GameError(f"Unknown wonder: {wonder_id}")
        p = self.players[player_id]
        if p.wonder_id is not None:
            if p.wonder_id != wonder_id:
                raise GameError(f"Player already claimed wonder {p.wonder_id}")
            if p.wonder_level >= 4:
                raise GameError("Wonder is already at maximum level 4")
        else:
            if self.wonders[wonder_id]["owner_id"] is not None:
                raise GameError(f"Wonder {wonder_id} has already been claimed")
            if not self.check_wonder_prereq(player_id, wonder_id):
                raise GameError(f"Prerequisite not met for wonder {wonder_id}")

        cost = WONDERS_CATALOG[wonder_id]["cost"]
        self._pay_to_bank(p, cost)  # type: ignore[arg-type]
        if p.wonder_id is None:
            p.wonder_id = wonder_id
            self.wonders[wonder_id]["owner_id"] = player_id
        p.wonder_level += 1
        self.wonders[wonder_id]["level"] = p.wonder_level
        self._log(
            "wonder_built",
            player_id=player_id,
            wonder_id=wonder_id,
            wonder_name=WONDERS_CATALOG[wonder_id]["name"],
            level=p.wonder_level,
        )
        self._check_active_victory()

    # ------------------------------------------------------------------
    # End turn
    # ------------------------------------------------------------------
    def end_turn(self, player_id: str) -> None:
        self._require_active(player_id)
        self._require_phase(Phase.MAIN)

        player = self.players[player_id]
        if player.new_dev_cards:
            player.dev_cards.extend(player.new_dev_cards)
            player.new_dev_cards.clear()

        self._cancel_all_open_trades()
        self.trade_offers.clear()
        self.offers_created_this_turn = 0
        for p in self.players.values():
            p.trade_muted_this_turn = False

        self.dev_card_played_this_turn = False
        self.ships_built_this_turn.clear()
        self.ship_moved_this_turn = False
        self.fortress_attacked_this_turn = False
        self.current_player_index = (self.current_player_index + 1) % len(self.player_order)
        self.turn_number += 1
        self.phase = Phase.PRE_ROLL
        self._log("turn_started", player_id=self.current_player_id)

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
                roads = self.legal_road_edges(pid, must_connect_vertex=self.setup_last_settlement_vertex)
                if roads:
                    self.place_setup_road(pid, self.rng.choice(roads))
                else:
                    ships = self.legal_ship_edges(pid, must_connect_vertex=self.setup_last_settlement_vertex)
                    self.place_setup_ship(pid, self.rng.choice(ships))

    def dev_grant_resources(self, player_id: str, amount_each: int = 2) -> None:
        """Grant resources from bank to player_id for local testing."""
        if player_id not in self.players:
            raise GameError(f"Unknown player: {player_id}")
        player = self.players[player_id]
        for r in RESOURCES:
            self._give_from_bank(player, r, amount_each)

    # ------------------------------------------------------------------
    # Lossless Save / Load Serialization
    # ------------------------------------------------------------------
    def to_save_dict(self) -> dict:
        """Serialize complete authoritative game state for JSON save files."""
        return {
            "config": {
                "mode": self.config.mode,
                "victory_points": self.config.victory_points,
                "use_longest_road": self.config.use_longest_road,
                "use_largest_army": self.config.use_largest_army,
                "use_robber": self.config.use_robber,
                "board_type": self.config.board_type,
                "balanced_dice": self.config.balanced_dice,
                "friendly_robber": self.config.friendly_robber,
                "infinite_bank": self.config.infinite_bank,
                "discard_limit": self.config.discard_limit,
                "trade_timeout_sec": self.config.trade_timeout_sec,
                "max_offers_per_turn": self.config.max_offers_per_turn,
            },
            "board": self.board.to_save_dict(),
            "player_order": list(self.player_order),
            "players": {
                pid: {
                    "player_id": p.player_id,
                    "name": p.name,
                    "color": p.color,
                    "resources": {r: int(p.resources.get(r, 0)) for r in RESOURCES},
                    "dev_cards": list(p.dev_cards),
                    "new_dev_cards": list(p.new_dev_cards),
                    "knights_played": p.knights_played,
                    "roads_left": p.roads_left,
                    "ships_left": p.ships_left,
                    "settlements_left": p.settlements_left,
                    "cities_left": p.cities_left,
                    "longest_road_length": p.longest_road_length,
                    "starting_island_ids": sorted(p.starting_island_ids),
                    "island_bonus_ids": sorted(p.island_bonus_ids),
                    "bonus_vp": p.bonus_vp,
                    "cloth": p.cloth,
                    "conquered_fortress": p.conquered_fortress,
                    "wonder_id": p.wonder_id,
                    "wonder_level": p.wonder_level,
                    "trade_muted_this_turn": p.trade_muted_this_turn,
                }
                for pid, p in self.players.items()
            },
            "bank": {r: int(self.bank.get(r, 0)) for r in RESOURCES},
            "dev_deck": list(self.dev_deck),
            "dice": {
                "balanced": self.dice.balanced,
                "deck": [[a, b] for a, b in self.dice._deck],
                "reshuffle_threshold": self.dice._reshuffle_threshold,
                "consecutive_sevens": self.dice.consecutive_sevens,
            },
            "fog_terrain_deck": list(self._fog_terrain_deck),
            "fog_number_deck": list(self._fog_number_deck),
            "buildings": {str(vid): [pid, btype] for vid, (pid, btype) in self.buildings.items()},
            "roads": {str(eid): pid for eid, pid in self.roads.items()},
            "ships": {str(eid): pid for eid, pid in self.ships.items()},
            "robber_tile_id": self.robber_tile_id,
            "pirate_tile_id": self.pirate_tile_id,
            "active_raider": self.active_raider,
            "warships": sorted(self.warships),
            "fortress_attacked_this_turn": self.fortress_attacked_this_turn,
            "pirate_track_index": self.pirate_track_index,
            "wonders": {wid: dict(info) for wid, info in self.wonders.items()},
            "longest_road_holder": self.longest_road_holder,
            "longest_road_length": self.longest_road_length,
            "largest_army_holder": self.largest_army_holder,
            "largest_army_size": self.largest_army_size,
            "phase": self.phase.value,
            "current_player_index": self.current_player_index,
            "turn_number": self.turn_number,
            "last_roll": list(self.last_roll) if self.last_roll is not None else None,
            "setup_last_settlement_vertex": self.setup_last_settlement_vertex,
            "dev_card_played_this_turn": self.dev_card_played_this_turn,
            "ships_built_this_turn": sorted(self.ships_built_this_turn),
            "ship_moved_this_turn": self.ship_moved_this_turn,
            "pending_discards": dict(self.pending_discards),
            "pending_gold_picks": dict(self.pending_gold_picks),
            "phase_after_gold_pick": self._phase_after_gold_pick.value,
            "pending_harbor_type": self.pending_harbor_type,
            "phase_after_harbor": self._phase_after_harbor.value,
            "robber_return_phase": self.robber_return_phase.value,
            "road_building_remaining": self.road_building_remaining,
            "road_building_return_phase": self.road_building_return_phase.value,
            "trade_offer_seq": self.trade_offer_seq,
            "offers_created_this_turn": self.offers_created_this_turn,
            "winner_id": self.winner_id,
            "event_seq": self._event_seq,
            "event_log": list(self.event_log[-200:]),
            "dice_counts": {str(k): int(v) for k, v in self.dice_counts.items()},
            "player_stats": {pid: dict(st) for pid, st in self.player_stats.items()},
        }

    @classmethod
    def from_save_dict(cls, data: dict) -> "CatanGame":
        """Reconstruct a CatanGame instance from a JSON save snapshot."""
        if not isinstance(data, dict) or "config" not in data or "board" not in data or "players" not in data:
            raise GameError("存档数据格式不完整，缺少核心字段")

        cfg_raw = dict(data["config"])
        mode = str(cfg_raw.pop("mode", "standard"))
        config = GameConfig.for_mode(mode, **{
            k: v for k, v in cfg_raw.items()
            if k in {
                "victory_points", "use_longest_road", "use_largest_army", "use_robber",
                "board_type", "balanced_dice", "friendly_robber", "infinite_bank",
                "discard_limit", "trade_timeout_sec", "max_offers_per_turn",
            }
        })
        board = Board.from_save_dict(data["board"])
        player_order = [str(pid) for pid in data.get("player_order", [])]
        players_raw = data["players"]
        if not player_order or any(pid not in players_raw for pid in player_order):
            raise GameError("存档玩家顺序数据无效")

        player_specs = [(pid, str(players_raw[pid]["name"])) for pid in player_order]
        player_colors = {pid: str(players_raw[pid]["color"]) for pid in player_order}
        game = cls(players=player_specs, config=config, board=board, player_colors=player_colors)

        for pid in player_order:
            pr = players_raw[pid]
            ps = game.players[pid]
            ps.resources = {r: int(pr.get("resources", {}).get(r, 0)) for r in RESOURCES}
            ps.dev_cards = [str(c) for c in pr.get("dev_cards", [])]
            ps.new_dev_cards = [str(c) for c in pr.get("new_dev_cards", [])]
            ps.knights_played = int(pr.get("knights_played", 0))
            ps.roads_left = int(pr.get("roads_left", 15))
            ps.ships_left = int(pr.get("ships_left", 15))
            ps.settlements_left = int(pr.get("settlements_left", 5))
            ps.cities_left = int(pr.get("cities_left", 4))
            ps.longest_road_length = int(pr.get("longest_road_length", 0))
            ps.starting_island_ids = {int(x) for x in pr.get("starting_island_ids", [])}
            ps.island_bonus_ids = {int(x) for x in pr.get("island_bonus_ids", [])}
            ps.bonus_vp = int(pr.get("bonus_vp", 0))
            ps.cloth = int(pr.get("cloth", 0))
            ps.conquered_fortress = bool(pr.get("conquered_fortress", False))
            ps.wonder_id = pr.get("wonder_id")
            ps.wonder_level = int(pr.get("wonder_level", 0))
            ps.trade_muted_this_turn = bool(pr.get("trade_muted_this_turn", False))

        game.bank = {r: int(data.get("bank", {}).get(r, 19)) for r in RESOURCES}
        game.dev_deck = [str(c) for c in data.get("dev_deck", [])]
        dice_raw = data.get("dice") or {}
        game.dice.balanced = bool(dice_raw.get("balanced", config.balanced_dice))
        game.dice._deck = [(int(p[0]), int(p[1])) for p in dice_raw.get("deck", [])]
        game.dice._reshuffle_threshold = int(dice_raw.get("reshuffle_threshold", 8))
        game.dice.consecutive_sevens = int(dice_raw.get("consecutive_sevens", 0))
        game._fog_terrain_deck = [str(x) for x in data.get("fog_terrain_deck", [])]
        game._fog_number_deck = [int(x) for x in data.get("fog_number_deck", [])]

        game.buildings = {int(k): (str(v[0]), str(v[1])) for k, v in data.get("buildings", {}).items()}
        game.roads = {int(k): str(v) for k, v in data.get("roads", {}).items()}
        game.ships = {int(k): str(v) for k, v in data.get("ships", {}).items()}
        game.robber_tile_id = int(data["robber_tile_id"]) if data.get("robber_tile_id") is not None else None
        game.pirate_tile_id = int(data["pirate_tile_id"]) if data.get("pirate_tile_id") is not None else None
        game.active_raider = data.get("active_raider")
        game.warships = {int(x) for x in data.get("warships", [])}
        game.fortress_attacked_this_turn = bool(data.get("fortress_attacked_this_turn", False))
        game.pirate_track_index = int(data.get("pirate_track_index", 0))
        game.wonders = {str(wid): dict(info) for wid, info in data.get("wonders", {}).items()}

        game.longest_road_holder = data.get("longest_road_holder")
        game.longest_road_length = int(data.get("longest_road_length", 0))
        game.largest_army_holder = data.get("largest_army_holder")
        game.largest_army_size = int(data.get("largest_army_size", 0))

        game.phase = Phase(str(data["phase"]))
        game.current_player_index = int(data.get("current_player_index", 0)) % len(game.player_order)
        game.turn_number = int(data.get("turn_number", 0))
        lr = data.get("last_roll")
        game.last_roll = (int(lr[0]), int(lr[1])) if isinstance(lr, (list, tuple)) and len(lr) == 2 else None
        sv = data.get("setup_last_settlement_vertex")
        game.setup_last_settlement_vertex = int(sv) if sv is not None else None

        game.dev_card_played_this_turn = bool(data.get("dev_card_played_this_turn", False))
        game.ships_built_this_turn = {int(x) for x in data.get("ships_built_this_turn", [])}
        game.ship_moved_this_turn = bool(data.get("ship_moved_this_turn", False))
        game.pending_discards = {str(k): int(v) for k, v in data.get("pending_discards", {}).items()}
        game.pending_gold_picks = {str(k): int(v) for k, v in data.get("pending_gold_picks", {}).items()}
        game._phase_after_gold_pick = Phase(str(data.get("phase_after_gold_pick", "MAIN")))
        game.pending_harbor_type = data.get("pending_harbor_type")
        game._phase_after_harbor = Phase(str(data.get("phase_after_harbor", "MAIN")))
        game.robber_return_phase = Phase(str(data.get("robber_return_phase", "MAIN")))
        game.road_building_remaining = int(data.get("road_building_remaining", 0))
        game.road_building_return_phase = Phase(str(data.get("road_building_return_phase", "MAIN")))

        game.trade_offers = {}
        game.trade_offer_seq = int(data.get("trade_offer_seq", 0))
        game.offers_created_this_turn = int(data.get("offers_created_this_turn", 0))

        game.winner_id = data.get("winner_id")
        game._event_seq = int(data.get("event_seq", 0))
        game.event_log = [dict(e) for e in data.get("event_log", []) if isinstance(e, dict)][-500:]
        dc = data.get("dice_counts") or {}
        game.dice_counts = {n: int(dc.get(str(n), dc.get(n, 0))) for n in range(2, 13)}
        ps_raw = data.get("player_stats") or {}
        game.player_stats = {
            pid: {
                "rolls": int(ps_raw.get(pid, {}).get("rolls", 0)),
                "builds": int(ps_raw.get(pid, {}).get("builds", 0)),
                "trades": int(ps_raw.get(pid, {}).get("trades", 0)),
                "dev_cards": int(ps_raw.get(pid, {}).get("dev_cards", 0)),
            }
            for pid in game.player_order
        }
        return game
