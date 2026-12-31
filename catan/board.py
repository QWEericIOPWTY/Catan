"""Hexagonal Catan board topology, coordinate geometry, and fair map generation.

Supports:
- Standard 19-tile pointy-top hex island (54 vertices, 72 edges, 9 ports)
- Seafarers: Heading for New Shores (4P 42-tile & 3P/2P 35-tile)
- Seafarers: The Fog Islands (42-tile with private server-side fog decks)
- Seafarers: The Four Islands (42-tile, 4 disconnected islands)
- Seafarers: Through the Desert (42-tile, main continent + desert barrier + outer zones)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

RESOURCES: Tuple[str, ...] = ("wood", "brick", "sheep", "wheat", "ore")

TERRAIN_TO_RESOURCE: Dict[str, Optional[str]] = {
    "forest": "wood",
    "hills": "brick",
    "pasture": "sheep",
    "fields": "wheat",
    "mountains": "ore",
    "desert": None,
    "gold": None,   # Produces via GOLD_PICK
    "sea": None,
    "fog": None,    # Unrevealed fog placeholder (anti-cheat)
}

TERRAINS: Tuple[str, ...] = tuple(TERRAIN_TO_RESOURCE.keys())

STANDARD_TERRAIN_COUNTS: Dict[str, int] = {
    "forest": 4,
    "pasture": 4,
    "fields": 4,
    "hills": 3,
    "mountains": 3,
    "desert": 1,
}

STANDARD_NUMBER_TOKENS: Tuple[int, ...] = (
    2,
    3, 3,
    4, 4,
    5, 5,
    6, 6,
    8, 8,
    9, 9,
    10, 10,
    11, 11,
    12,
)

# Official Catan A–R spiral number token order (outer ring -> inner ring -> center)
SPIRAL_NUMBER_ORDER: Tuple[int, ...] = (
    5, 2, 6, 3, 8, 10, 9, 12, 11, 4, 8, 10, 9, 4, 5, 6, 3, 11,
)

# 9 ports: 4 generic 3:1 and 5 specific 2:1
STANDARD_PORT_TYPES: Tuple[str, ...] = (
    "3:1", "3:1", "3:1", "3:1",
    "wood", "brick", "sheep", "wheat", "ore",
)

# 8 ports for compact 3P/2P New Shores & Fog Islands: 3 generic 3:1 + 5 specific 2:1
COMPACT_PORT_TYPES: Tuple[str, ...] = (
    "3:1", "3:1", "3:1",
    "wood", "brick", "sheep", "wheat", "ore",
)

# Evenly spaced indices along the 30-edge coastal perimeter (gaps: 3,3,4,3,3,4,3,3,4).
# Guarantees no two ports share a coastal vertex.
COASTAL_PORT_EDGE_INDICES: Tuple[int, ...] = (0, 3, 6, 10, 13, 16, 20, 23, 26)

# Axial neighbor offsets for pointy-top hexes
AXIAL_DIRECTIONS: Tuple[Tuple[int, int], ...] = (
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, 0),
    (-1, 1),
    (0, 1),
)

# Official beginner balanced layout (ordered by canonical axial sort: r asc, q asc)
BEGINNER_LAYOUT: Tuple[Tuple[str, Optional[int]], ...] = (
    # r = -2: q = 0, 1, 2
    ("mountains", 10), ("pasture", 2), ("forest", 9),
    # r = -1: q = -1, 0, 1, 2
    ("fields", 12), ("hills", 6), ("pasture", 4), ("hills", 10),
    # r = 0: q = -2, -1, 0, 1, 2
    ("fields", 9), ("forest", 11), ("desert", None), ("forest", 3), ("mountains", 8),
    # r = 1: q = -2, -1, 0, 1
    ("forest", 8), ("mountains", 3), ("fields", 4), ("pasture", 5),
    # r = 2: q = -2, -1, 0
    ("hills", 5), ("fields", 6), ("pasture", 11),
)

# ---------------------------------------------------------------------------
# Seafarers verified axial (q, r) coordinate templates (V2 Spec)
# ---------------------------------------------------------------------------

# Heading for New Shores — 4P Standard (42 tiles)
SHORES_4P_OUTER_ISLANDS: Tuple[Tuple[Tuple[int, int], ...], ...] = (
    ((4, -2), (5, -2), (4, -1)),       # Island 1 (NE)
    ((5, 0), (4, 1), (5, 1)),          # Island 2 (E)
    ((2, 2), (1, 3), (2, 3)),          # Island 3 (SE)
)
SHORES_4P_SEA_COORDS: Tuple[Tuple[int, int], ...] = (
    (3, -2), (3, -1), (5, -1),
    (3, 0), (4, 0),
    (2, 1), (3, 1),
    (1, 2), (3, 2), (4, 2),
    (-2, 3), (-1, 3), (0, 3), (3, 3),
)
SHORES_4P_OUTER_TERRAINS: Tuple[str, ...] = (
    "gold", "gold",
    "hills", "hills",
    "mountains", "mountains",
    "fields", "pasture", "forest",
)
SHORES_4P_OUTER_NUMBERS: Tuple[int, ...] = (2, 3, 4, 5, 6, 8, 9, 10, 11)

# Heading for New Shores — 3P/2P Compact (35 tiles)
SHORES_3P_MAIN_COORDS: Tuple[Tuple[int, int], ...] = (
    (0, -2), (1, -2), (2, -2),
    (-1, -1), (0, -1), (1, -1), (2, -1),
    (-1, 0), (0, 0), (1, 0), (2, 0),
    (-1, 1), (0, 1), (1, 1),
)
SHORES_3P_MAIN_TERRAINS: Tuple[str, ...] = (
    "pasture", "pasture", "pasture", "pasture",
    "forest", "forest", "forest",
    "fields", "fields", "fields",
    "hills", "hills",
    "mountains", "mountains",
)
SHORES_3P_MAIN_NUMBERS: Tuple[int, ...] = (
    2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11,
)
SHORES_3P_OUTER_ISLANDS: Tuple[Tuple[Tuple[int, int], ...], ...] = (
    ((4, -2), (5, -2), (4, -1)),       # Island 1 (NE)
    ((5, 0), (4, 1), (4, 2)),          # Island 2 (E)
    ((0, 3), (1, 3)),                  # Island 3 (S)
)
SHORES_3P_SEA_COORDS: Tuple[Tuple[int, int], ...] = (
    (3, -2), (3, -1), (5, -1),
    (3, 0), (4, 0),
    (2, 1), (3, 1),
    (-1, 2), (0, 2), (1, 2), (2, 2), (3, 2),
    (2, 3),
)
SHORES_3P_OUTER_TERRAINS: Tuple[str, ...] = (
    "gold", "gold",
    "hills", "hills",
    "mountains", "mountains",
    "fields", "forest",
)
SHORES_3P_OUTER_NUMBERS: Tuple[int, ...] = (3, 4, 5, 6, 8, 9, 10, 12)

# The Fog Islands — 42 tiles (2/3/4P)
FOG_NW_ISLAND_COORDS: Tuple[Tuple[int, int], ...] = (
    (0, -2), (1, -2),
    (-1, -1), (0, -1), (1, -1),
    (-2, 0), (-1, 0), (0, 0),
)
FOG_SE_ISLAND_COORDS: Tuple[Tuple[int, int], ...] = (
    (5, 0), (6, 0),
    (4, 1), (5, 1), (6, 1),
    (3, 2), (4, 2), (5, 2),
)
FOG_START_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest", "forest",
    "pasture", "pasture", "pasture",
    "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains", "mountains",
)
FOG_START_NUMBERS: Tuple[int, ...] = (
    2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11, 12,
)
FOG_SEA_COORDS: Tuple[Tuple[int, int], ...] = (
    (2, -2), (5, -2),
    (2, -1), (5, -1), (6, -1),
    (1, 0), (4, 0),
    (-1, 1), (0, 1), (3, 1),
    (-1, 2), (2, 2),
    (2, 3), (3, 3),
)
FOG_HIDDEN_COORDS: Tuple[Tuple[int, int], ...] = (
    (3, -2), (4, -2),
    (3, -1), (4, -1),
    (2, 0), (3, 0),
    (1, 1), (2, 1),
    (0, 2), (1, 2),
    (0, 3), (1, 3),
)
FOG_TERRAIN_DECK: Tuple[str, ...] = (
    "gold", "gold",
    "sea", "sea", "sea", "sea",
    "forest",
    "hills", "hills",
    "mountains", "mountains",
    "pasture",
)
FOG_NUMBER_DECK: Tuple[int, ...] = (3, 4, 5, 6, 8, 9, 10, 11)

# Unified 42-tile 6x7 Seafarers frame (aspect ratio 1.40)
SEAFARERS_FRAME_42: Tuple[Tuple[int, int], ...] = (
    # r = -2: q in [0..6]
    (0, -2), (1, -2), (2, -2), (3, -2), (4, -2), (5, -2), (6, -2),
    # r = -1: q in [-1..5]
    (-1, -1), (0, -1), (1, -1), (2, -1), (3, -1), (4, -1), (5, -1),
    # r = 0: q in [-1..5]
    (-1, 0), (0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0),
    # r = 1: q in [-2..4]
    (-2, 1), (-1, 1), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1),
    # r = 2: q in [-2..4]
    (-2, 2), (-1, 2), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2),
    # r = 3: q in [-3..3]
    (-3, 3), (-2, 3), (-1, 3), (0, 3), (1, 3), (2, 3), (3, 3),
)

# Scenario 2: The Four Islands — 42 tiles (22 land across 4 disconnected islands + 20 sea)
FOUR_ISLANDS_GROUPS: Tuple[Tuple[Tuple[int, int], ...], ...] = (
    # Island 0 (NW, 6 tiles)
    ((0, -2), (1, -2), (2, -2), (-1, -1), (0, -1), (1, -1)),
    # Island 1 (NE, 5 tiles)
    ((5, -2), (6, -2), (4, -1), (5, -1), (4, 0)),
    # Island 2 (SW, 5 tiles)
    ((-2, 1), (-1, 1), (-2, 2), (-1, 2), (-2, 3)),
    # Island 3 (SE, 6 tiles)
    ((2, 2), (3, 2), (4, 2), (1, 3), (2, 3), (3, 3)),
)
FOUR_ISLANDS_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest", "forest", "forest",
    "pasture", "pasture", "pasture", "pasture", "pasture",
    "fields", "fields", "fields", "fields",
    "hills", "hills", "hills", "hills",
    "mountains", "mountains", "mountains", "mountains",
)
FOUR_ISLANDS_NUMBERS: Tuple[int, ...] = (
    2, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 8, 8, 9, 9, 9, 10, 10, 10, 11, 11, 12,
)

# Scenario 4: Through the Desert — 42 tiles (14 main + 3 desert + 9 outer + 16 sea)
DESERT_MAIN_COORDS: Tuple[Tuple[int, int], ...] = (
    (2, -2), (3, -2), (4, -2),
    (1, -1), (2, -1), (3, -1),
    (1, 0), (2, 0), (3, 0),
    (0, 1), (1, 1), (2, 1),
    (0, 2), (1, 2),
)
DESERT_BARRIER_COORDS: Tuple[Tuple[int, int], ...] = (
    (1, -2), (0, -1), (0, 0),
)
DESERT_OUTER_GROUPS: Tuple[Tuple[Tuple[int, int], ...], ...] = (
    # Island 1: NW Beyond-Desert strip (3 tiles, contains 1 gold)
    ((0, -2), (-1, -1), (-1, 0)),
    # Island 2: E Outer Island (3 tiles, contains 1 gold)
    ((6, -2), (5, -1), (5, 0)),
    # Island 3: SE Outer Island (3 tiles)
    ((3, 2), (2, 3), (3, 3)),
)
DESERT_MAIN_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest",
    "pasture", "pasture", "pasture",
    "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains",
)
DESERT_MAIN_NUMBERS: Tuple[int, ...] = (
    2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11,
)
DESERT_OUTER_NON_GOLD_TERRAINS: Tuple[str, ...] = (
    "hills", "hills", "mountains", "mountains", "fields", "pasture", "forest",
)
DESERT_OUTER_NUMBERS: Tuple[int, ...] = (3, 4, 5, 6, 8, 9, 10, 11, 12)

# Unified 48-tile 6x8 Seafarers frame (aspect ratio 1.58)
SEAFARERS_FRAME_48: Tuple[Tuple[int, int], ...] = (
    # r = -2: q in [0..7]
    (0, -2), (1, -2), (2, -2), (3, -2), (4, -2), (5, -2), (6, -2), (7, -2),
    # r = -1: q in [-1..6]
    (-1, -1), (0, -1), (1, -1), (2, -1), (3, -1), (4, -1), (5, -1), (6, -1),
    # r = 0: q in [-1..6]
    (-1, 0), (0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0),
    # r = 1: q in [-2..5]
    (-2, 1), (-1, 1), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 1),
    # r = 2: q in [-2..5]
    (-2, 2), (-1, 2), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (5, 2),
    # r = 3: q in [-3..4]
    (-3, 3), (-2, 3), (-1, 3), (0, 3), (1, 3), (2, 3), (3, 3), (4, 3),
)

# Scenario 5: The Forgotten Tribe — 48 tiles (15 main + 6 tribe small islands + 27 sea)
TRIBE_MAIN_COORDS: Tuple[Tuple[int, int], ...] = (
    (2, -1), (3, -1), (4, -1),
    (1, 0), (2, 0), (3, 0), (4, 0),
    (1, 1), (2, 1), (3, 1), (4, 1),
    (0, 2), (1, 2), (2, 2), (3, 2),
)
TRIBE_MAIN_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest",
    "pasture", "pasture", "pasture",
    "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains",
    "desert",
)
TRIBE_MAIN_NUMBERS: Tuple[int, ...] = (
    2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11,
)
TRIBE_ISLAND_COORDS: Tuple[Tuple[int, int], ...] = (
    (0, -2), (7, -2), (6, 0), (4, 3), (-2, 3), (-1, 0),
)
TRIBE_HARBOR_TYPES: Tuple[str, ...] = (
    "wood", "brick", "sheep", "wheat", "ore", "3:1",
)

# Scenario 6: Cloth for Catan — 48 tiles (9 west + 9 east + 4 native islands + 26 sea)
CLOTH_WEST_COORDS: Tuple[Tuple[int, int], ...] = (
    (0, -2), (1, -2),
    (-1, -1), (0, -1),
    (-1, 0), (0, 0),
    (-2, 1), (-1, 1),
    (-2, 2),
)
CLOTH_EAST_COORDS: Tuple[Tuple[int, int], ...] = (
    (7, -2),
    (5, -1), (6, -1),
    (5, 0), (6, 0),
    (4, 1), (5, 1),
    (3, 2), (4, 2),
)
CLOTH_MAIN_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest", "forest",
    "pasture", "pasture", "pasture", "pasture",
    "fields", "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains", "mountains",
)
CLOTH_MAIN_NUMBERS: Tuple[int, ...] = (
    2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12,
)
CLOTH_NATIVE_COORDS: Tuple[Tuple[int, int], ...] = (
    (3, -2), (2, 0), (0, 2), (1, 3),
)
CLOTH_VILLAGE_NUMBERS: Tuple[int, ...] = (2, 3, 4, 5, 6, 8, 9, 10)


@dataclass
class Tile:
    id: int
    q: int
    r: int
    x: float
    y: float
    terrain: str
    number: Optional[int]
    vertex_ids: List[int] = field(default_factory=list)
    edge_ids: List[int] = field(default_factory=list)
    neighbor_tile_ids: List[int] = field(default_factory=list)
    island_id: Optional[int] = None
    is_fog: bool = False
    buildable: bool = True
    is_wasteland: bool = False

    @property
    def resource(self) -> Optional[str]:
        return TERRAIN_TO_RESOURCE[self.terrain]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "q": self.q,
            "r": self.r,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "terrain": "fog" if self.is_fog else self.terrain,
            "resource": None if self.is_fog else self.resource,
            "number": None if self.is_fog else self.number,
            "island_id": self.island_id,
            "is_fog": self.is_fog,
            "buildable": self.buildable,
            "is_wasteland": self.is_wasteland,
            "vertex_ids": list(self.vertex_ids),
            "edge_ids": list(self.edge_ids),
            "neighbor_tile_ids": list(self.neighbor_tile_ids),
        }


@dataclass
class Vertex:
    id: int
    x: float
    y: float
    tile_ids: List[int] = field(default_factory=list)
    edge_ids: List[int] = field(default_factory=list)
    neighbor_vertex_ids: List[int] = field(default_factory=list)
    port_type: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "tile_ids": list(self.tile_ids),
            "edge_ids": list(self.edge_ids),
            "neighbor_vertex_ids": list(self.neighbor_vertex_ids),
            "port_type": self.port_type,
        }


@dataclass
class Edge:
    id: int
    vertex_ids: Tuple[int, int]
    tile_ids: List[int] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0

    @property
    def is_coastal(self) -> bool:
        return len(self.tile_ids) == 1

    def to_dict(self, edge_kind: Optional[str] = None) -> dict:
        d = {
            "id": self.id,
            "vertex_ids": list(self.vertex_ids),
            "tile_ids": list(self.tile_ids),
            "is_coastal": self.is_coastal,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
        }
        if edge_kind is not None:
            d["edge_kind"] = edge_kind
        return d


@dataclass
class Port:
    id: int
    port_type: str  # "3:1" or one of RESOURCES
    edge_id: int
    vertex_ids: Tuple[int, int]
    x: float
    y: float

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "port_type": self.port_type,
            "edge_id": self.edge_id,
            "vertex_ids": list(self.vertex_ids),
            "x": round(self.x, 4),
            "y": round(self.y, 4),
        }


def _axial_to_pixel(q: int, r: int, size: float = 1.0) -> Tuple[float, float]:
    """Convert pointy-top axial coordinates (q, r) to 2D Cartesian (x, y)."""
    x = size * math.sqrt(3.0) * (q + r / 2.0)
    y = size * 1.5 * r
    return x, y


def _hex_corners(cx: float, cy: float, size: float = 1.0) -> List[Tuple[float, float]]:
    """Return the 6 corner coordinates of a pointy-top hex in clockwise order."""
    corners: List[Tuple[float, float]] = []
    for i in range(6):
        angle_rad = math.radians(60 * i - 30)
        corners.append((cx + size * math.cos(angle_rad), cy + size * math.sin(angle_rad)))
    return corners


def _spiral_axial_coords(rng: random.Random) -> List[Tuple[int, int]]:
    """Return the 19 axial coordinates in official outer-to-inner spiral order from a random corner."""
    dirs = ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1))
    start_dir = rng.randrange(6)
    coords: List[Tuple[int, int]] = []
    for radius in (2, 1):
        q = dirs[start_dir][0] * radius
        r = dirs[start_dir][1] * radius
        for side in range(6):
            dq, dr = dirs[(start_dir + side + 2) % 6]
            for _ in range(radius):
                coords.append((q, r))
                q += dq
                r += dr
    coords.append((0, 0))
    return coords


def _canonical_axial_coords() -> List[Tuple[int, int]]:
    """Return the 19 axial coordinates sorted by row (r asc) then column (q asc)."""
    coords: List[Tuple[int, int]] = []
    for r in range(-2, 3):
        for q in range(-2, 3):
            if abs(q + r) <= 2:
                coords.append((q, r))
    return coords


def _are_axial_neighbors(c1: Tuple[int, int], c2: Tuple[int, int]) -> bool:
    dq = c2[0] - c1[0]
    dr = c2[1] - c1[1]
    return (dq, dr) in AXIAL_DIRECTIONS


def _assign_numbers_no_adj_red(
    coords: Sequence[Tuple[int, int]],
    numbers: Sequence[int],
    rng: random.Random,
    gold_coords: Optional[Set[Tuple[int, int]]] = None,
    max_attempts: int = 400,
) -> List[int]:
    """Assign numbers to coords ensuring no two adjacent coords both get 6/8,
    and if gold_coords is provided, at most 1 gold tile gets a red number."""
    n = len(coords)
    if n != len(numbers):
        raise ValueError(f"Coord count {n} != number count {len(numbers)}")
    adj: List[List[int]] = [[] for _ in range(n)]
    coord_idx = {c: i for i, c in enumerate(coords)}
    for i, (q, r) in enumerate(coords):
        for dq, dr in AXIAL_DIRECTIONS:
            j = coord_idx.get((q + dq, r + dr))
            if j is not None:
                adj[i].append(j)

    gold_indices = {coord_idx[c] for c in (gold_coords or set()) if c in coord_idx}
    pool = list(numbers)
    for _ in range(max_attempts):
        rng.shuffle(pool)
        ok = True
        red_on_gold = 0
        for i, num in enumerate(pool):
            if num in (6, 8):
                if i in gold_indices:
                    red_on_gold += 1
                    if red_on_gold > 1:
                        ok = False
                        break
                for j in adj[i]:
                    if pool[j] in (6, 8):
                        ok = False
                        break
                if not ok:
                    break
        if ok:
            return list(pool)

    # Deterministic backtracking fallback if random trials missed
    red_nums = [x for x in numbers if x in (6, 8)]
    non_red = [x for x in numbers if x not in (6, 8)]
    rng.shuffle(red_nums)
    rng.shuffle(non_red)
    indices = list(range(n))
    rng.shuffle(indices)
    chosen_red: List[int] = []

    def backtrack(pos: int, gold_reds: int) -> bool:
        if len(chosen_red) == len(red_nums):
            return True
        if pos >= n:
            return False
        if len(chosen_red) + (n - pos) < len(red_nums):
            return False
        idx = indices[pos]
        can_place = all(idx not in adj[prev] for prev in chosen_red)
        new_gold_reds = gold_reds + (1 if idx in gold_indices else 0)
        if can_place and new_gold_reds <= 1:
            chosen_red.append(idx)
            if backtrack(pos + 1, new_gold_reds):
                return True
            chosen_red.pop()
        return backtrack(pos + 1, gold_reds)

    if not backtrack(0, 0):
        raise RuntimeError("Impossible to assign numbers without adjacent red numbers")
    out = [0] * n
    red_set = set(chosen_red)
    for idx, num in zip(chosen_red, red_nums):
        out[idx] = num
    non_red_iter = iter(non_red)
    for idx in range(n):
        if idx not in red_set:
            out[idx] = next(non_red_iter)
    return out


def _assign_terrains_no_adj_gold(
    coords: Sequence[Tuple[int, int]],
    terrains: Sequence[str],
    rng: random.Random,
    max_attempts: int = 200,
) -> List[str]:
    """Shuffle terrains onto coords ensuring no two gold tiles are adjacent."""
    pool = list(terrains)
    for _ in range(max_attempts):
        rng.shuffle(pool)
        gold_cs = [coords[i] for i, t in enumerate(pool) if t == "gold"]
        if len(gold_cs) <= 1:
            return list(pool)
        if all(
            not _are_axial_neighbors(gold_cs[a], gold_cs[b])
            for a in range(len(gold_cs))
            for b in range(a + 1, len(gold_cs))
        ):
            return list(pool)
    raise RuntimeError("Failed to place non-adjacent gold tiles")


def _select_non_overlapping_perimeter_edges(
    perimeter_edges: List[Edge],
    count: int,
) -> List[Edge]:
    """Pick `count` evenly spaced edges from an ordered perimeter cycle such that
    no two selected edges share a vertex."""
    m = len(perimeter_edges)
    if count <= 0:
        return []
    if m < count * 2:
        raise RuntimeError(f"Perimeter too short ({m} edges) for {count} non-overlapping ports")

    step = m / count
    for offset in range(m):
        picked: List[Edge] = []
        used_verts: Set[int] = set()
        valid = True
        for k in range(count):
            idx = int(round(offset + k * step)) % m
            edge = perimeter_edges[idx]
            if edge.vertex_ids[0] in used_verts or edge.vertex_ids[1] in used_verts:
                valid = False
                break
            picked.append(edge)
            used_verts.update(edge.vertex_ids)
        if valid and len(picked) == count:
            return picked

    picked = []
    used_verts = set()
    for edge in perimeter_edges:
        if edge.vertex_ids[0] not in used_verts and edge.vertex_ids[1] not in used_verts:
            picked.append(edge)
            used_verts.update(edge.vertex_ids)
            if len(picked) == count:
                return picked
    raise RuntimeError(f"Unable to place {count} non-overlapping ports on {m} perimeter edges")


def _order_perimeter_edges_cyclic(
    edges: List[Edge],
) -> List[Edge]:
    """Order a single island's perimeter edges in cyclic adjacency order."""
    if not edges:
        return []
    v_to_edges: Dict[int, List[Edge]] = {}
    for e in edges:
        v_to_edges.setdefault(e.vertex_ids[0], []).append(e)
        v_to_edges.setdefault(e.vertex_ids[1], []).append(e)

    ordered: List[Edge] = [edges[0]]
    visited = {edges[0].id}
    curr_v = edges[0].vertex_ids[1]
    while len(ordered) < len(edges):
        nxt = None
        for cand in v_to_edges.get(curr_v, ()):
            if cand.id not in visited:
                nxt = cand
                break
        if nxt is None:
            cx = sum(e.x for e in edges) / len(edges)
            cy = sum(e.y for e in edges) / len(edges)
            return sorted(edges, key=lambda e: math.atan2(e.y - cy, e.x - cx))
        ordered.append(nxt)
        visited.add(nxt.id)
        curr_v = nxt.vertex_ids[1] if nxt.vertex_ids[0] == curr_v else nxt.vertex_ids[0]
    return ordered




PIRATES_MAIN_COORDS: Tuple[Tuple[int, int], ...] = (
    (4, -2), (5, -2), (6, -2),
    (3, -1), (4, -1), (5, -1), (6, -1),
    (3, 0), (4, 0), (5, 0),
    (3, 1), (4, 1),
    (2, 2), (3, 2),
)

PIRATES_WEST_COORDS: Tuple[Tuple[int, int], ...] = (
    (0, 0), (1, 0), (-1, 1), (0, 1),
)

PIRATE_TRACK_COORDS: Tuple[Tuple[int, int], ...] = (
    (-1, 0), (0, -1), (1, -1), (2, -1), (2, 0),
    (1, 1), (0, 2), (-1, 2), (-2, 2), (-2, 1),
)

PIRATES_MAIN_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest",
    "pasture", "pasture", "pasture",
    "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains",
)

PIRATES_MAIN_NUMBERS: Tuple[int, ...] = (2, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11)

WONDERS_MAIN_COORDS: Tuple[Tuple[int, int], ...] = (
    (1, -2), (2, -2), (3, -2),
    (0, -1), (1, -1), (2, -1), (3, -1),
    (0, 0), (1, 0), (2, 0), (3, 0),
    (-1, 1), (0, 1), (1, 1), (2, 1),
    (-1, 2), (0, 2), (1, 2),
)

WONDERS_WASTELAND_COORDS: Tuple[Tuple[int, int], ...] = ((-1, 1), (-1, 2))
WONDERS_OUTER1_COORDS: Tuple[Tuple[int, int], ...] = ((5, -2), (6, -2), (5, -1))
WONDERS_OUTER2_COORDS: Tuple[Tuple[int, int], ...] = ((4, 1), (5, 1), (4, 2))

WONDERS_MAIN_TERRAINS: Tuple[str, ...] = (
    "forest", "forest", "forest", "forest",
    "pasture", "pasture", "pasture",
    "fields", "fields", "fields",
    "hills", "hills", "hills",
    "mountains", "mountains", "mountains",
)

WONDERS_MAIN_NUMBERS: Tuple[int, ...] = (2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 11, 12)
WONDERS_OUTER_NUMBERS: Tuple[int, ...] = (4, 5, 6, 8, 9, 10)

class Board:
    """Hexagonal Catan board graph supporting standard and Seafarers scenarios."""

    def __init__(
        self,
        tiles: List[Tile],
        vertices: List[Vertex],
        edges: List[Edge],
        ports: List[Port],
        default_robber_tile_id: Optional[int] = -1,
        default_pirate_tile_id: Optional[int] = None,
        tribe_gifts: Optional[Dict[int, Dict[str, Any]]] = None,
        villages: Optional[Dict[int, Dict[str, Any]]] = None,
        pirate_track: Optional[List[int]] = None,
        pirate_fortresses: Optional[Dict[int, Dict[str, Any]]] = None,
        strait_vertices: Optional[List[int]] = None,
        wasteland_vertices: Optional[List[int]] = None,
    ) -> None:
        self.tiles: List[Tile] = tiles
        self.vertices: List[Vertex] = vertices
        self.edges: List[Edge] = edges
        self.ports: List[Port] = ports
        self.edge_lookup: Dict[Tuple[int, int], int] = {}
        for edge in self.edges:
            a, b = edge.vertex_ids
            self.edge_lookup[(a, b)] = edge.id
            self.edge_lookup[(b, a)] = edge.id

        if default_robber_tile_id == -1:
            found_desert: Optional[int] = None
            for tile in self.tiles:
                if tile.terrain == "desert":
                    found_desert = tile.id
                    break
            self.default_robber_tile_id: Optional[int] = found_desert
        else:
            self.default_robber_tile_id = default_robber_tile_id
        self.default_pirate_tile_id: Optional[int] = default_pirate_tile_id
        self.tribe_gifts: Dict[int, Dict[str, Any]] = dict(tribe_gifts) if tribe_gifts else {}
        self.villages: Dict[int, Dict[str, Any]] = dict(villages) if villages else {}
        self.pirate_track: List[int] = list(pirate_track) if pirate_track else []
        self.pirate_fortresses: Dict[int, Dict[str, Any]] = dict(pirate_fortresses) if pirate_fortresses else {}
        self.strait_vertices: List[int] = list(strait_vertices) if strait_vertices else []
        self.wasteland_vertices: List[int] = list(wasteland_vertices) if wasteland_vertices else []

    @property
    def desert_tile_id(self) -> int:
        for tile in self.tiles:
            if tile.terrain == "desert":
                return tile.id
        raise ValueError("Board has no desert tile")

    @property
    def bounds(self) -> Dict[str, float]:
        xs = [v.x for v in self.vertices] + [p.x if hasattr(p, "x") else p["x"] for p in self.ports]
        ys = [v.y for v in self.vertices] + [p.y if hasattr(p, "y") else p["y"] for p in self.ports]
        if not xs or not ys:
            return {"min_x": 0.0, "max_x": 0.0, "min_y": 0.0, "max_y": 0.0}
        return {
            "min_x": round(min(xs), 4),
            "max_x": round(max(xs), 4),
            "min_y": round(min(ys), 4),
            "max_y": round(max(ys), 4),
        }

    def get_edge_between(self, v1: int, v2: int) -> Optional[int]:
        return self.edge_lookup.get((v1, v2))

    def edge_kind(self, edge_id: int) -> str:
        """Dynamically classify an edge into 'land', 'land_fog', 'coastal', or 'sea'."""
        edge = self.edges[edge_id]
        sides: List[str] = []
        for tid in edge.tile_ids:
            tile = self.tiles[tid]
            if tile.is_fog or tile.terrain == "fog":
                sides.append("fog")
            elif tile.terrain == "sea":
                sides.append("sea")
            else:
                sides.append("land")
        if len(sides) == 1:
            sides.append("sea")  # Outside board frame is open ocean

        land_cnt = sides.count("land")
        fog_cnt = sides.count("fog")
        if land_cnt == 2:
            return "land"
        if land_cnt == 1 and fog_cnt == 1:
            return "land_fog"
        if land_cnt == 1:
            return "coastal"
        return "sea"

    def is_land_vertex(self, vertex_id: int) -> bool:
        """Return True if vertex_id touches at least one revealed land tile."""
        for tid in self.vertices[vertex_id].tile_ids:
            tile = self.tiles[tid]
            if not tile.is_fog and tile.terrain not in ("sea", "fog"):
                return True
        return False

    def is_buildable_land_vertex(self, vertex_id: int) -> bool:
        """Return True if vertex_id touches at least one buildable revealed land tile and is not a native village."""
        if vertex_id in self.villages:
            return False
        for tid in self.vertices[vertex_id].tile_ids:
            tile = self.tiles[tid]
            if not tile.is_fog and tile.terrain not in ("sea", "fog") and tile.buildable:
                return True
        return False

    def has_adjacent_red_numbers(self) -> bool:
        """Return True if any two neighboring tiles both have numbers in {6, 8}."""
        for tile in self.tiles:
            if tile.number in (6, 8):
                for nid in tile.neighbor_tile_ids:
                    if self.tiles[nid].number in (6, 8):
                        return True
        return False

    def to_dict(self) -> dict:
        return {
            "bounds": self.bounds,
            "tiles": [t.to_dict() for t in self.tiles],
            "vertices": [v.to_dict() for v in self.vertices],
            "edges": [e.to_dict(edge_kind=self.edge_kind(e.id)) for e in self.edges],
            "ports": [p.to_dict() if hasattr(p, "to_dict") else dict(p) for p in self.ports],
            "tribe_gifts": {str(eid): dict(info) for eid, info in self.tribe_gifts.items()},
            "villages": {str(vid): dict(info) for vid, info in self.villages.items()},
            "pirate_track": list(self.pirate_track),
            "pirate_fortresses": {str(vid): dict(info) for vid, info in self.pirate_fortresses.items()},
            "strait_vertices": list(self.strait_vertices),
            "wasteland_vertices": list(self.wasteland_vertices),
        }

    def to_save_dict(self) -> dict:
        """Lossless full-board snapshot (preserves hidden fog tile terrain/numbers)."""
        return {
            "tiles": [
                {
                    "id": t.id,
                    "q": t.q,
                    "r": t.r,
                    "x": t.x,
                    "y": t.y,
                    "terrain": t.terrain,
                    "number": t.number,
                    "vertex_ids": list(t.vertex_ids),
                    "edge_ids": list(t.edge_ids),
                    "neighbor_tile_ids": list(t.neighbor_tile_ids),
                    "island_id": t.island_id,
                    "is_fog": t.is_fog,
                    "buildable": t.buildable,
                    "is_wasteland": t.is_wasteland,
                }
                for t in self.tiles
            ],
            "vertices": [
                {
                    "id": v.id,
                    "x": v.x,
                    "y": v.y,
                    "tile_ids": list(v.tile_ids),
                    "edge_ids": list(v.edge_ids),
                    "neighbor_vertex_ids": list(v.neighbor_vertex_ids),
                    "port_type": v.port_type,
                }
                for v in self.vertices
            ],
            "edges": [
                {
                    "id": e.id,
                    "vertex_ids": list(e.vertex_ids),
                    "tile_ids": list(e.tile_ids),
                    "x": e.x,
                    "y": e.y,
                }
                for e in self.edges
            ],
            "ports": [
                p.to_dict() if hasattr(p, "to_dict") else dict(p)
                for p in self.ports
            ],
            "default_robber_tile_id": self.default_robber_tile_id,
            "default_pirate_tile_id": self.default_pirate_tile_id,
            "tribe_gifts": {str(eid): dict(info) for eid, info in self.tribe_gifts.items()},
            "villages": {str(vid): dict(info) for vid, info in self.villages.items()},
            "pirate_track": list(self.pirate_track),
            "pirate_fortresses": {str(vid): dict(info) for vid, info in self.pirate_fortresses.items()},
            "strait_vertices": list(self.strait_vertices),
            "wasteland_vertices": list(self.wasteland_vertices),
        }

    @classmethod
    def from_save_dict(cls, data: dict) -> "Board":
        tiles = [
            Tile(
                id=int(t["id"]),
                q=int(t["q"]),
                r=int(t["r"]),
                x=float(t["x"]),
                y=float(t["y"]),
                terrain=str(t["terrain"]),
                number=int(t["number"]) if t.get("number") is not None else None,
                vertex_ids=[int(x) for x in t.get("vertex_ids", [])],
                edge_ids=[int(x) for x in t.get("edge_ids", [])],
                neighbor_tile_ids=[int(x) for x in t.get("neighbor_tile_ids", [])],
                island_id=int(t["island_id"]) if t.get("island_id") is not None else None,
                is_fog=bool(t.get("is_fog", False)),
                buildable=bool(t.get("buildable", True)),
                is_wasteland=bool(t.get("is_wasteland", False)),
            )
            for t in data["tiles"]
        ]
        vertices = [
            Vertex(
                id=int(v["id"]),
                x=float(v["x"]),
                y=float(v["y"]),
                tile_ids=[int(x) for x in v.get("tile_ids", [])],
                edge_ids=[int(x) for x in v.get("edge_ids", [])],
                neighbor_vertex_ids=[int(x) for x in v.get("neighbor_vertex_ids", [])],
                port_type=v.get("port_type"),
            )
            for v in data["vertices"]
        ]
        edges = [
            Edge(
                id=int(e["id"]),
                vertex_ids=(int(e["vertex_ids"][0]), int(e["vertex_ids"][1])),
                tile_ids=[int(x) for x in e.get("tile_ids", [])],
                x=float(e.get("x", 0.0)),
                y=float(e.get("y", 0.0)),
            )
            for e in data["edges"]
        ]
        ports = [
            Port(
                id=int(p.get("id", idx)),
                port_type=str(p["port_type"]),
                edge_id=int(p["edge_id"]),
                vertex_ids=(int(p["vertex_ids"][0]), int(p["vertex_ids"][1])),
                x=float(p["x"]),
                y=float(p["y"]),
            )
            for idx, p in enumerate(data.get("ports", []))
        ]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=data.get("default_robber_tile_id"),
            default_pirate_tile_id=data.get("default_pirate_tile_id"),
            tribe_gifts={int(k): dict(v) for k, v in data.get("tribe_gifts", {}).items()},
            villages={int(k): dict(v) for k, v in data.get("villages", {}).items()},
            pirate_track=[int(x) for x in data.get("pirate_track", [])],
            pirate_fortresses={int(k): dict(v) for k, v in data.get("pirate_fortresses", {}).items()},
            strait_vertices=[int(x) for x in data.get("strait_vertices", [])],
            wasteland_vertices=[int(x) for x in data.get("wasteland_vertices", [])],
        )

    @classmethod
    def _build_graph_from_specs(
        cls,
        tile_specs: Sequence[Tuple[int, int, str, Optional[int], Optional[int], bool]],
    ) -> Tuple[List[Tile], List[Vertex], List[Edge], Dict[Tuple[int, int], int]]:
        """Build tiles, vertices, edges, and adjacency from (q, r, terrain, number, island_id, is_fog)."""
        coord_to_tid: Dict[Tuple[int, int], int] = {
            (q, r): idx for idx, (q, r, *_rest) in enumerate(tile_specs)
        }
        tiles: List[Tile] = []
        vertex_key_to_id: Dict[Tuple[int, int], int] = {}
        vertices: List[Vertex] = []
        edge_key_to_id: Dict[Tuple[int, int], int] = {}
        edges: List[Edge] = []

        for tid, (q, r, terrain, number, island_id, is_fog) in enumerate(tile_specs):
            cx, cy = _axial_to_pixel(q, r, size=1.0)
            tile = Tile(
                id=tid,
                q=q,
                r=r,
                x=cx,
                y=cy,
                terrain=terrain,
                number=number,
                island_id=island_id,
                is_fog=is_fog,
            )
            corners = _hex_corners(cx, cy, size=1.0)
            tile_vids: List[int] = []
            for vx, vy in corners:
                vkey = (round(vx * 1000), round(vy * 1000))
                vid = vertex_key_to_id.get(vkey)
                if vid is None:
                    vid = len(vertices)
                    vertex_key_to_id[vkey] = vid
                    vertices.append(Vertex(id=vid, x=vx, y=vy))
                tile_vids.append(vid)
                if tid not in vertices[vid].tile_ids:
                    vertices[vid].tile_ids.append(tid)
            tile.vertex_ids = tile_vids

            tile_eids: List[int] = []
            for i in range(6):
                va = tile_vids[i]
                vb = tile_vids[(i + 1) % 6]
                ekey = (va, vb) if va < vb else (vb, va)
                eid = edge_key_to_id.get(ekey)
                if eid is None:
                    eid = len(edges)
                    edge_key_to_id[ekey] = eid
                    mx = (vertices[va].x + vertices[vb].x) / 2.0
                    my = (vertices[va].y + vertices[vb].y) / 2.0
                    edges.append(Edge(id=eid, vertex_ids=ekey, x=mx, y=my))
                    vertices[va].edge_ids.append(eid)
                    vertices[vb].edge_ids.append(eid)
                    vertices[va].neighbor_vertex_ids.append(vb)
                    vertices[vb].neighbor_vertex_ids.append(va)
                tile_eids.append(eid)
                if tid not in edges[eid].tile_ids:
                    edges[eid].tile_ids.append(tid)
            tile.edge_ids = tile_eids
            tiles.append(tile)

        for tile in tiles:
            for dq, dr in AXIAL_DIRECTIONS:
                nid = coord_to_tid.get((tile.q + dq, tile.r + dr))
                if nid is not None:
                    tile.neighbor_tile_ids.append(nid)

        return tiles, vertices, edges, coord_to_tid

    @classmethod
    def _attach_island_ports(
        cls,
        tiles: List[Tile],
        vertices: List[Vertex],
        edges: List[Edge],
        island_tile_id_groups: Sequence[Set[int]],
        port_counts_per_group: Sequence[int],
        port_types: Sequence[str],
    ) -> List[Port]:
        """Attach non-overlapping ports along the coastal perimeter of each specified land group."""
        ports: List[Port] = []
        ptype_iter = iter(port_types)
        pid = 0
        for group_tids, pcount in zip(island_tile_id_groups, port_counts_per_group):
            perimeter: List[Edge] = []
            for e in edges:
                in_group = [tid for tid in e.tile_ids if tid in group_tids]
                if len(in_group) != 1:
                    continue
                other_tids = [tid for tid in e.tile_ids if tid not in group_tids]
                # Must border open ocean or a revealed sea tile (never fog or another land tile)
                if other_tids:
                    other_tile = tiles[other_tids[0]]
                    if other_tile.terrain != "sea" or other_tile.is_fog:
                        continue
                perimeter.append(e)

            ordered = _order_perimeter_edges_cyclic(perimeter)
            chosen_edges = _select_non_overlapping_perimeter_edges(ordered, pcount)
            for edge in chosen_edges:
                ptype = next(ptype_iter)
                land_tid = next(tid for tid in edge.tile_ids if tid in group_tids)
                lt = tiles[land_tid]
                dx = edge.x - lt.x
                dy = edge.y - lt.y
                norm = math.hypot(dx, dy) or 1.0
                px = edge.x + (dx / norm) * 0.65
                py = edge.y + (dy / norm) * 0.65
                port = Port(
                    id=pid,
                    port_type=ptype,
                    edge_id=edge.id,
                    vertex_ids=edge.vertex_ids,
                    x=px,
                    y=py,
                )
                ports.append(port)
                for vid in edge.vertex_ids:
                    vertices[vid].port_type = ptype
                pid += 1
        return ports

    @classmethod
    def _build_topology(
        cls,
        terrains: Sequence[str],
        numbers: Sequence[Optional[int]],
        port_types: Sequence[str],
    ) -> "Board":
        coords = _canonical_axial_coords()
        if len(coords) != 19 or len(terrains) != 19 or len(numbers) != 19:
            raise ValueError("Standard Catan board requires exactly 19 tiles")
        if len(port_types) != 9:
            raise ValueError("Standard Catan board requires exactly 9 ports")

        specs = [
            (q, r, terrains[idx], numbers[idx], 0, False)
            for idx, (q, r) in enumerate(coords)
        ]
        tiles, vertices, edges, _coord_to_tid = cls._build_graph_from_specs(specs)

        # Identify the 30 coastal edges and sort them around the island perimeter
        coastal_edges = [e for e in edges if e.is_coastal]
        coastal_edges.sort(key=lambda e: math.atan2(e.y, e.x))
        if len(coastal_edges) != 30:
            raise RuntimeError(f"Expected 30 coastal edges, got {len(coastal_edges)}")

        ports: List[Port] = []
        for pid, (edge_idx, ptype) in enumerate(zip(COASTAL_PORT_EDGE_INDICES, port_types)):
            edge = coastal_edges[edge_idx]
            norm = math.hypot(edge.x, edge.y) or 1.0
            px = edge.x + (edge.x / norm) * 0.65
            py = edge.y + (edge.y / norm) * 0.65
            port = Port(
                id=pid,
                port_type=ptype,
                edge_id=edge.id,
                vertex_ids=edge.vertex_ids,
                x=px,
                y=py,
            )
            ports.append(port)
            for vid in edge.vertex_ids:
                vertices[vid].port_type = ptype

        return cls(tiles=tiles, vertices=vertices, edges=edges, ports=ports)

    @classmethod
    def generate_beginner(cls) -> "Board":
        """Create the fixed balanced beginner board."""
        terrains = [t for t, _ in BEGINNER_LAYOUT]
        numbers = [n for _, n in BEGINNER_LAYOUT]
        return cls._build_topology(terrains, numbers, STANDARD_PORT_TYPES)

    @classmethod
    def generate_random(cls, rng: Optional[random.Random] = None) -> "Board":
        """Create a random fair board using official A–R spiral number distribution (6/8 never adjacent)."""
        rng = rng or random.Random()
        canonical_coords = _canonical_axial_coords()
        coord_to_tid = {c: idx for idx, c in enumerate(canonical_coords)}

        base_terrains: List[str] = []
        for terrain, count in STANDARD_TERRAIN_COUNTS.items():
            base_terrains.extend([terrain] * count)

        for _ in range(100):
            terrains = list(base_terrains)
            rng.shuffle(terrains)
            port_types = list(STANDARD_PORT_TYPES)
            rng.shuffle(port_types)

            spiral = _spiral_axial_coords(rng)
            numbers: List[Optional[int]] = [None] * 19
            ni = 0
            for coord in spiral:
                tid = coord_to_tid[coord]
                if terrains[tid] == "desert":
                    numbers[tid] = None
                else:
                    numbers[tid] = SPIRAL_NUMBER_ORDER[ni]
                    ni += 1

            board = cls._build_topology(terrains, numbers, port_types)
            if not board.has_adjacent_red_numbers():
                return board

        raise RuntimeError("Failed to generate spiral board without adjacent 6/8")

    @classmethod
    def generate_seafarers_shores(
        cls,
        player_count: int = 4,
        rng: Optional[random.Random] = None,
    ) -> "Board":
        """Generate Heading for New Shores board (4P: 42 tiles; 3P/2P: 35 tiles)."""
        rng = rng or random.Random()

        if player_count >= 4:
            # 4P standard 42-tile map
            main_coords = _canonical_axial_coords()
            main_coord_to_idx = {c: i for i, c in enumerate(main_coords)}
            base_main_terrains: List[str] = []
            for t, cnt in STANDARD_TERRAIN_COUNTS.items():
                base_main_terrains.extend([t] * cnt)

            main_terrains: List[str] = []
            main_numbers: List[Optional[int]] = []
            for _ in range(100):
                cand_t = list(base_main_terrains)
                rng.shuffle(cand_t)
                spiral = _spiral_axial_coords(rng)
                cand_n: List[Optional[int]] = [None] * 19
                ni = 0
                for coord in spiral:
                    idx = main_coord_to_idx[coord]
                    if cand_t[idx] == "desert":
                        cand_n[idx] = None
                    else:
                        cand_n[idx] = SPIRAL_NUMBER_ORDER[ni]
                        ni += 1
                ok = True
                for i, (q, r) in enumerate(main_coords):
                    if cand_n[i] in (6, 8):
                        for dq, dr in AXIAL_DIRECTIONS:
                            j = main_coord_to_idx.get((q + dq, r + dr))
                            if j is not None and cand_n[j] in (6, 8):
                                ok = False
                                break
                    if not ok:
                        break
                if ok:
                    main_terrains = cand_t
                    main_numbers = cand_n
                    break
            if not main_terrains:
                raise RuntimeError("Failed to generate 4P New Shores main island")

            outer_coords_flat: List[Tuple[int, int]] = []
            outer_island_ids: List[int] = []
            for iid, island_coords in enumerate(SHORES_4P_OUTER_ISLANDS, start=1):
                for c in island_coords:
                    outer_coords_flat.append(c)
                    outer_island_ids.append(iid)

            outer_terrains = _assign_terrains_no_adj_gold(
                outer_coords_flat, SHORES_4P_OUTER_TERRAINS, rng
            )
            gold_coords = {
                outer_coords_flat[i] for i, t in enumerate(outer_terrains) if t == "gold"
            }
            outer_numbers = _assign_numbers_no_adj_red(
                outer_coords_flat, SHORES_4P_OUTER_NUMBERS, rng, gold_coords=gold_coords
            )

            specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
            for i, (q, r) in enumerate(main_coords):
                specs_unsorted.append((q, r, main_terrains[i], main_numbers[i], 0, False))
            for i, (q, r) in enumerate(outer_coords_flat):
                specs_unsorted.append(
                    (q, r, outer_terrains[i], outer_numbers[i], outer_island_ids[i], False)
                )
            for q, r in SHORES_4P_SEA_COORDS:
                specs_unsorted.append((q, r, "sea", None, None, False))

            specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
            tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

            main_tids = {coord_to_tid[c] for c in main_coords}
            port_types = list(STANDARD_PORT_TYPES)
            rng.shuffle(port_types)
            ports = cls._attach_island_ports(
                tiles, vertices, edges, [main_tids], [9], port_types
            )
            robber_tid = next(t.id for t in tiles if t.terrain == "desert")
            pirate_tid = coord_to_tid[(3, 0)]
            return cls(
                tiles=tiles,
                vertices=vertices,
                edges=edges,
                ports=ports,
                default_robber_tile_id=robber_tid,
                default_pirate_tile_id=pirate_tid,
            )

        # 3P / 2P compact 35-tile map
        main_coords = list(SHORES_3P_MAIN_COORDS)
        main_terrains = list(SHORES_3P_MAIN_TERRAINS)
        rng.shuffle(main_terrains)
        main_numbers_int = _assign_numbers_no_adj_red(
            main_coords, SHORES_3P_MAIN_NUMBERS, rng
        )

        outer_coords_flat = []
        outer_island_ids = []
        for iid, island_coords in enumerate(SHORES_3P_OUTER_ISLANDS, start=1):
            for c in island_coords:
                outer_coords_flat.append(c)
                outer_island_ids.append(iid)

        outer_terrains = _assign_terrains_no_adj_gold(
            outer_coords_flat, SHORES_3P_OUTER_TERRAINS, rng
        )
        gold_coords = {
            outer_coords_flat[i] for i, t in enumerate(outer_terrains) if t == "gold"
        }
        outer_numbers = _assign_numbers_no_adj_red(
            outer_coords_flat, SHORES_3P_OUTER_NUMBERS, rng, gold_coords=gold_coords
        )

        specs_unsorted = []
        for i, (q, r) in enumerate(main_coords):
            specs_unsorted.append((q, r, main_terrains[i], main_numbers_int[i], 0, False))
        for i, (q, r) in enumerate(outer_coords_flat):
            specs_unsorted.append(
                (q, r, outer_terrains[i], outer_numbers[i], outer_island_ids[i], False)
            )
        for q, r in SHORES_3P_SEA_COORDS:
            specs_unsorted.append((q, r, "sea", None, None, False))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        main_tids = {coord_to_tid[c] for c in main_coords}
        port_types = list(COMPACT_PORT_TYPES)
        rng.shuffle(port_types)
        ports = cls._attach_island_ports(
            tiles, vertices, edges, [main_tids], [8], port_types
        )
        pirate_tid = coord_to_tid[(3, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=None,
            default_pirate_tile_id=pirate_tid,
        )

    @classmethod
    def generate_seafarers_fog(
        cls,
        rng: Optional[random.Random] = None,
    ) -> Tuple["Board", List[str], List[int]]:
        """Generate The Fog Islands 42-tile board and private shuffled fog decks."""
        rng = rng or random.Random()
        start_coords = list(FOG_NW_ISLAND_COORDS) + list(FOG_SE_ISLAND_COORDS)
        start_terrains = list(FOG_START_TERRAINS)
        rng.shuffle(start_terrains)
        start_numbers = _assign_numbers_no_adj_red(start_coords, FOG_START_NUMBERS, rng)

        specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for i, (q, r) in enumerate(start_coords):
            specs_unsorted.append((q, r, start_terrains[i], start_numbers[i], 0, False))
        for q, r in FOG_SEA_COORDS:
            specs_unsorted.append((q, r, "sea", None, None, False))
        for q, r in FOG_HIDDEN_COORDS:
            specs_unsorted.append((q, r, "fog", None, None, True))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        nw_tids = {coord_to_tid[c] for c in FOG_NW_ISLAND_COORDS}
        se_tids = {coord_to_tid[c] for c in FOG_SE_ISLAND_COORDS}
        port_types = list(COMPACT_PORT_TYPES)
        rng.shuffle(port_types)
        ports = cls._attach_island_ports(
            tiles, vertices, edges, [nw_tids, se_tids], [4, 4], port_types
        )

        fog_terrain_deck = list(FOG_TERRAIN_DECK)
        rng.shuffle(fog_terrain_deck)
        fog_number_deck = list(FOG_NUMBER_DECK)
        rng.shuffle(fog_number_deck)

        pirate_tid = coord_to_tid[(1, 0)]
        board = cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=None,
            default_pirate_tile_id=pirate_tid,
        )
        return board, fog_terrain_deck, fog_number_deck

    @classmethod
    def generate_seafarers_four_islands(
        cls,
        rng: Optional[random.Random] = None,
    ) -> "Board":
        """Generate The Four Islands 42-tile board (4 disconnected islands, 9 ports, no desert)."""
        rng = rng or random.Random()
        island_coords_list = [list(group) for group in FOUR_ISLANDS_GROUPS]
        land_coords = [c for group in island_coords_list for c in group]
        land_set = set(land_coords)
        sea_coords = [c for c in SEAFARERS_FRAME_42 if c not in land_set]

        # Shuffle terrains ensuring each island has at least 3 distinct resource types
        terrains_by_island: List[List[str]] = []
        pool_t = list(FOUR_ISLANDS_TERRAINS)
        for _ in range(300):
            rng.shuffle(pool_t)
            chunks: List[List[str]] = []
            offset = 0
            ok = True
            for group in island_coords_list:
                chunk = pool_t[offset : offset + len(group)]
                offset += len(group)
                if len(set(chunk)) < 3:
                    ok = False
                    break
                chunks.append(chunk)
            if ok:
                terrains_by_island = chunks
                break
        if not terrains_by_island:
            raise RuntimeError("Failed to distribute Four Islands terrains with >=3 types per island")

        # Assign numbers: exactly 1 red number (6 or 8) per island -> guaranteed no adjacent reds
        red_nums = [n for n in FOUR_ISLANDS_NUMBERS if n in (6, 8)]
        non_red_nums = [n for n in FOUR_ISLANDS_NUMBERS if n not in (6, 8)]
        rng.shuffle(red_nums)
        rng.shuffle(non_red_nums)
        non_red_iter = iter(non_red_nums)

        specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for iid, (group, chunk_t) in enumerate(zip(island_coords_list, terrains_by_island)):
            red_pos = rng.randrange(len(group))
            for idx, (q, r) in enumerate(group):
                num = red_nums[iid] if idx == red_pos else next(non_red_iter)
                specs_unsorted.append((q, r, chunk_t[idx], num, iid, False))
        for q, r in sea_coords:
            specs_unsorted.append((q, r, "sea", None, None, False))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        island_tid_groups = [{coord_to_tid[c] for c in group} for group in island_coords_list]
        port_types = list(STANDARD_PORT_TYPES)
        rng.shuffle(port_types)
        # 9 ports distributed evenly across 4 islands (3 on island 0 or 3, 2 on the rest)
        port_counts = [3, 2, 2, 2] if rng.random() < 0.5 else [2, 2, 2, 3]
        ports = cls._attach_island_ports(
            tiles, vertices, edges, island_tid_groups, port_counts, port_types
        )
        pirate_tid = coord_to_tid[(2, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=None,
            default_pirate_tile_id=pirate_tid,
        )

    @classmethod
    def generate_seafarers_desert(
        cls,
        rng: Optional[random.Random] = None,
    ) -> "Board":
        """Generate Through the Desert 42-tile board (main continent + 3-hex desert barrier + 3 outer zones)."""
        rng = rng or random.Random()
        main_coords = list(DESERT_MAIN_COORDS)
        barrier_coords = list(DESERT_BARRIER_COORDS)
        outer_groups = [list(group) for group in DESERT_OUTER_GROUPS]

        main_terrains = list(DESERT_MAIN_TERRAINS)
        rng.shuffle(main_terrains)
        main_numbers = _assign_numbers_no_adj_red(main_coords, DESERT_MAIN_NUMBERS, rng)

        # Outer 9 tiles: 1 gold on island 1, 1 gold on island 2, remaining 7 shuffled across remaining slots
        non_gold_pool = list(DESERT_OUTER_NON_GOLD_TERRAINS)
        rng.shuffle(non_gold_pool)
        non_gold_iter = iter(non_gold_pool)

        outer_coords_flat: List[Tuple[int, int]] = []
        outer_island_ids: List[int] = []
        outer_terrains: List[str] = []
        gold_coords: Set[Tuple[int, int]] = set()
        for iid, group in enumerate(outer_groups, start=1):
            gold_idx = rng.randrange(len(group)) if iid in (1, 2) else -1
            for idx, c in enumerate(group):
                outer_coords_flat.append(c)
                outer_island_ids.append(iid)
                if idx == gold_idx:
                    outer_terrains.append("gold")
                    gold_coords.add(c)
                else:
                    outer_terrains.append(next(non_gold_iter))

        outer_numbers = _assign_numbers_no_adj_red(
            outer_coords_flat, DESERT_OUTER_NUMBERS, rng, gold_coords=gold_coords
        )

        land_set = set(main_coords) | set(barrier_coords) | set(outer_coords_flat)
        sea_coords = [c for c in SEAFARERS_FRAME_42 if c not in land_set]

        specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for i, (q, r) in enumerate(main_coords):
            specs_unsorted.append((q, r, main_terrains[i], main_numbers[i], 0, False))
        for q, r in barrier_coords:
            specs_unsorted.append((q, r, "desert", None, 0, False))
        for i, (q, r) in enumerate(outer_coords_flat):
            specs_unsorted.append(
                (q, r, outer_terrains[i], outer_numbers[i], outer_island_ids[i], False)
            )
        for q, r in sea_coords:
            specs_unsorted.append((q, r, "sea", None, None, False))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        # Attach 9 non-overlapping ports along main continent (island_id == 0) sea-facing perimeter
        main_continent_tids = {coord_to_tid[c] for c in main_coords + barrier_coords}
        port_types = list(STANDARD_PORT_TYPES)
        rng.shuffle(port_types)
        ports = cls._attach_island_ports(
            tiles, vertices, edges, [main_continent_tids], [9], port_types
        )
        robber_tid = coord_to_tid[(0, -1)]
        pirate_tid = coord_to_tid[(4, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=robber_tid,
            default_pirate_tile_id=pirate_tid,
        )

    @classmethod
    def generate_seafarers_tribe(
        cls,
        rng: Optional[random.Random] = None,
    ) -> "Board":
        """Generate The Forgotten Tribe 48-tile board (15-hex portless main island + 6 tribe islands + 18 gifts)."""
        rng = rng or random.Random()
        main_coords = list(TRIBE_MAIN_COORDS)
        main_terrains = list(TRIBE_MAIN_TERRAINS)
        rng.shuffle(main_terrains)

        prod_coords = [c for c, t in zip(main_coords, main_terrains) if t != "desert"]
        prod_numbers = _assign_numbers_no_adj_red(prod_coords, TRIBE_MAIN_NUMBERS, rng)
        prod_num_iter = iter(prod_numbers)

        land_set = set(main_coords) | set(TRIBE_ISLAND_COORDS)
        sea_coords = [c for c in SEAFARERS_FRAME_48 if c not in land_set]

        specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for c, t in zip(main_coords, main_terrains):
            num = None if t == "desert" else next(prod_num_iter)
            specs_unsorted.append((c[0], c[1], t, num, 0, False))
        for idx, (q, r) in enumerate(TRIBE_ISLAND_COORDS, start=1):
            specs_unsorted.append((q, r, "pasture", None, idx, False))
        for q, r in sea_coords:
            specs_unsorted.append((q, r, "sea", None, None, False))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        # Mark the 6 tribe small islands as non-buildable
        tribe_tids: List[int] = []
        for c in TRIBE_ISLAND_COORDS:
            tid = coord_to_tid[c]
            tiles[tid].buildable = False
            tribe_tids.append(tid)

        # Build 18 tribe gift payloads: 8 VP (+1), 4 dev_card, 6 harbors (5 specific + 1 3:1)
        gift_pool: List[Dict[str, Any]] = []
        for _ in range(8):
            gift_pool.append({"kind": "vp", "vp": 1, "claimed_by": None})
        for _ in range(4):
            gift_pool.append({"kind": "dev_card", "claimed_by": None})
        for pt in TRIBE_HARBOR_TYPES:
            gift_pool.append({"kind": "harbor", "port_type": pt, "claimed_by": None})
        rng.shuffle(gift_pool)

        # Pick 3 alternating edges on each tribe island, preferring parity with more in-frame sea neighbors
        gift_edges: List[int] = []
        for tid in tribe_tids:
            eids = tiles[tid].edge_ids
            even_eids = [eids[0], eids[2], eids[4]]
            odd_eids = [eids[1], eids[3], eids[5]]
            even_in_sea = sum(1 for eid in even_eids if len(edges[eid].tile_ids) == 2)
            odd_in_sea = sum(1 for eid in odd_eids if len(edges[eid].tile_ids) == 2)
            chosen = even_eids if even_in_sea >= odd_in_sea else odd_eids
            gift_edges.extend(chosen)

        tribe_gifts: Dict[int, Dict[str, Any]] = {}
        for eid, payload in zip(gift_edges, gift_pool):
            tribe_gifts[eid] = dict(payload)

        robber_tid = next(t.id for t in tiles if t.terrain == "desert")
        pirate_tid = coord_to_tid[(0, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=[],
            default_robber_tile_id=robber_tid,
            default_pirate_tile_id=pirate_tid,
            tribe_gifts=tribe_gifts,
        )

    @classmethod
    def generate_seafarers_cloth(
        cls,
        rng: Optional[random.Random] = None,
    ) -> "Board":
        """Generate Cloth for Catan 48-tile board (West 9 + East 9 main islands, 8 ports, 4 native islands, 8 villages)."""
        rng = rng or random.Random()
        west_coords = list(CLOTH_WEST_COORDS)
        east_coords = list(CLOTH_EAST_COORDS)
        main_coords = west_coords + east_coords
        main_terrains = list(CLOTH_MAIN_TERRAINS)
        rng.shuffle(main_terrains)
        main_numbers = _assign_numbers_no_adj_red(main_coords, CLOTH_MAIN_NUMBERS, rng)

        land_set = set(main_coords) | set(CLOTH_NATIVE_COORDS)
        sea_coords = [c for c in SEAFARERS_FRAME_48 if c not in land_set]

        specs_unsorted: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for i, (q, r) in enumerate(main_coords):
            specs_unsorted.append((q, r, main_terrains[i], main_numbers[i], 0, False))
        for idx, (q, r) in enumerate(CLOTH_NATIVE_COORDS, start=1):
            specs_unsorted.append((q, r, "pasture", None, idx, False))
        for q, r in sea_coords:
            specs_unsorted.append((q, r, "sea", None, None, False))

        specs = sorted(specs_unsorted, key=lambda s: (s[1], s[0]))
        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(specs)

        # Mark 4 native small islands as non-buildable
        native_tids: List[int] = []
        for c in CLOTH_NATIVE_COORDS:
            tid = coord_to_tid[c]
            tiles[tid].buildable = False
            native_tids.append(tid)

        # Attach 8 non-overlapping ports (4 on West main island, 4 on East main island)
        west_tids = {coord_to_tid[c] for c in west_coords}
        east_tids = {coord_to_tid[c] for c in east_coords}
        port_types = list(COMPACT_PORT_TYPES)
        rng.shuffle(port_types)
        ports = cls._attach_island_ports(
            tiles, vertices, edges, [west_tids, east_tids], [4, 4], port_types
        )

        # Create 8 native villages: 2 opposite coastal vertices per native island
        v_nums = list(CLOTH_VILLAGE_NUMBERS)
        rng.shuffle(v_nums)
        v_num_iter = iter(v_nums)
        villages: Dict[int, Dict[str, Any]] = {}
        for tid in native_tids:
            vids = tiles[tid].vertex_ids
            # Choose opposite pair (k, k+3) with maximal in-frame sea adjacency
            best_pair = (vids[0], vids[3])
            best_score = -1
            for k in range(3):
                va, vb = vids[k], vids[k + 3]
                sc = sum(
                    1
                    for vid in (va, vb)
                    for ntid in vertices[vid].tile_ids
                    if tiles[ntid].terrain == "sea"
                )
                if sc > best_score:
                    best_score = sc
                    best_pair = (va, vb)
            for vid in best_pair:
                villages[vid] = {
                    "vertex_id": vid,
                    "tile_id": tid,
                    "number": next(v_num_iter),
                    "cloth_left": 5,
                    "connected_players": [],
                }

        pirate_tid = coord_to_tid[(3, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=None,
            default_pirate_tile_id=pirate_tid,
            villages=villages,
        )

    @classmethod
    def generate_seafarers_pirates(
        cls,
        rng: Optional[random.Random] = None,
        player_specs: Optional[Sequence[Tuple[str, str]]] = None,
    ) -> "Board":
        """Generate The Pirate Islands 48-tile board (14 East main + 4 West pirate island + 10-hex track + 20 other sea)."""
        r = rng or random.Random()
        main_coords = list(PIRATES_MAIN_COORDS)
        main_terrains = list(PIRATES_MAIN_TERRAINS)
        r.shuffle(main_terrains)
        main_nums = _assign_numbers_no_adj_red(main_coords, PIRATES_MAIN_NUMBERS, r)
        main_map = {
            c: (t, n) for c, t, n in zip(main_coords, main_terrains, main_nums)
        }
        west_map: Dict[Tuple[int, int], Tuple[str, Optional[int]]] = {
            (0, 0): ("desert", None),
            (-1, 1): ("desert", None),
            (1, 0): ("gold", 6),
            (0, 1): ("mountains", 8),
        }

        tile_specs: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for q, rr in SEAFARERS_FRAME_48:
            c = (q, rr)
            if c in main_map:
                terrain, num = main_map[c]
                tile_specs.append((q, rr, terrain, num, 0, False))
            elif c in west_map:
                terrain, num = west_map[c]
                tile_specs.append((q, rr, terrain, num, 1, False))
            else:
                tile_specs.append((q, rr, "sea", None, None, False))

        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(tile_specs)
        pirate_track = [coord_to_tid[c] for c in PIRATE_TRACK_COORDS]
        track_set = set(pirate_track)

        main_tids = {coord_to_tid[c] for c in main_coords}
        ptypes = list(COMPACT_PORT_TYPES)
        r.shuffle(ptypes)
        ports = cls._attach_island_ports(tiles, vertices, edges, [main_tids], [len(ptypes)], ptypes)

        priority_tids = {coord_to_tid[(1, 0)], coord_to_tid[(0, 1)]}
        west_tids = {coord_to_tid[c] for c in PIRATES_WEST_COORDS}
        cand_verts: List[int] = []
        for v in vertices:
            if any(tid in priority_tids for tid in v.tile_ids) and any(tid in track_set for tid in v.tile_ids):
                cand_verts.append(v.id)
        fallback_verts = [
            v.id for v in vertices
            if v.id not in cand_verts
            and any(tid in west_tids for tid in v.tile_ids)
            and any(tid in track_set for tid in v.tile_ids)
        ]
        all_cands = sorted(cand_verts, key=lambda vid: (vertices[vid].y, -vertices[vid].x)) + sorted(
            fallback_verts, key=lambda vid: (vertices[vid].y, -vertices[vid].x)
        )

        selected_forts: List[int] = []

        def _bt_forts(idx: int) -> bool:
            if len(selected_forts) == 4:
                return True
            if idx >= len(all_cands) or len(selected_forts) + (len(all_cands) - idx) < 4:
                return False
            vid = all_cands[idx]
            if all(vid not in vertices[prev].neighbor_vertex_ids for prev in selected_forts):
                selected_forts.append(vid)
                if _bt_forts(idx + 1):
                    return True
                selected_forts.pop()
            return _bt_forts(idx + 1)

        if not _bt_forts(0):
            raise RuntimeError("Could not find 4 pairwise non-adjacent pirate fortress vertices")

        specs = list(player_specs) if player_specs else []
        pirate_fortresses: Dict[int, Dict[str, Any]] = {}
        for idx, (pid, color) in enumerate(specs):
            if idx >= len(selected_forts):
                break
            vid = selected_forts[idx]
            pirate_fortresses[vid] = {
                "vertex_id": vid,
                "owner_id": pid,
                "color": color,
                "layers": 3,
                "conquered": False,
            }

        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=None,
            default_pirate_tile_id=pirate_track[0],
            pirate_track=pirate_track,
            pirate_fortresses=pirate_fortresses,
        )

    @classmethod
    def generate_seafarers_wonders(cls, rng: Optional[random.Random] = None) -> "Board":
        """Generate Wonders of Catan 48-tile board (18 main with 2 wastelands + 2x3 outer islands + 24 sea)."""
        r = rng or random.Random()
        wasteland_set = set(WONDERS_WASTELAND_COORDS)
        prod_main_coords = [c for c in WONDERS_MAIN_COORDS if c not in wasteland_set]
        main_terrains = list(WONDERS_MAIN_TERRAINS)
        r.shuffle(main_terrains)
        main_nums = _assign_numbers_no_adj_red(prod_main_coords, WONDERS_MAIN_NUMBERS, r)
        main_map = {
            c: (t, n) for c, t, n in zip(prod_main_coords, main_terrains, main_nums)
        }

        o1_terrains = ["gold", "mountains", "hills"]
        o2_terrains = ["gold", "forest", "fields"]
        r.shuffle(o1_terrains)
        r.shuffle(o2_terrains)
        outer_coords = list(WONDERS_OUTER1_COORDS) + list(WONDERS_OUTER2_COORDS)
        outer_terrains = o1_terrains + o2_terrains
        gold_coords = {c for c, t in zip(outer_coords, outer_terrains) if t == "gold"}
        outer_nums = _assign_numbers_no_adj_red(outer_coords, WONDERS_OUTER_NUMBERS, r, gold_coords=gold_coords)
        outer_map = {
            c: (t, n, 1 if c in WONDERS_OUTER1_COORDS else 2)
            for c, t, n in zip(outer_coords, outer_terrains, outer_nums)
        }

        tile_specs: List[Tuple[int, int, str, Optional[int], Optional[int], bool]] = []
        for q, rr in SEAFARERS_FRAME_48:
            c = (q, rr)
            if c in wasteland_set:
                tile_specs.append((q, rr, "desert", None, 0, False))
            elif c in main_map:
                terrain, num = main_map[c]
                tile_specs.append((q, rr, terrain, num, 0, False))
            elif c in outer_map:
                terrain, num, iid = outer_map[c]
                tile_specs.append((q, rr, terrain, num, iid, False))
            else:
                tile_specs.append((q, rr, "sea", None, None, False))

        tiles, vertices, edges, coord_to_tid = cls._build_graph_from_specs(tile_specs)
        for wc in WONDERS_WASTELAND_COORDS:
            tiles[coord_to_tid[wc]].is_wasteland = True

        waste_tids = {coord_to_tid[wc] for wc in WONDERS_WASTELAND_COORDS}
        wasteland_vertices = sorted(
            v.id for v in vertices if any(tid in waste_tids for tid in v.tile_ids)
        )

        strait_land_tids = {coord_to_tid[c] for c in ((3, -2), (3, -1), (5, -2), (5, -1))}
        strait_sea_tids = {coord_to_tid[c] for c in ((4, -2), (4, -1))}
        strait_vertices = sorted(
            v.id for v in vertices
            if any(tid in strait_land_tids for tid in v.tile_ids)
            and any(tid in strait_sea_tids for tid in v.tile_ids)
        )

        main_tids = {coord_to_tid[c] for c in WONDERS_MAIN_COORDS}
        ptypes = list(COMPACT_PORT_TYPES)
        r.shuffle(ptypes)
        ports = cls._attach_island_ports(tiles, vertices, edges, [main_tids], [len(ptypes)], ptypes)

        robber_tid = coord_to_tid[(-1, 1)]
        pirate_tid = coord_to_tid[(4, 0)]
        return cls(
            tiles=tiles,
            vertices=vertices,
            edges=edges,
            ports=ports,
            default_robber_tile_id=robber_tid,
            default_pirate_tile_id=pirate_tid,
            strait_vertices=strait_vertices,
            wasteland_vertices=wasteland_vertices,
        )

