"""Hexagonal Catan board topology, coordinate geometry, and fair map generation.

Supports:
- Standard 19-tile pointy-top hex island (54 vertices, 72 edges, 9 ports)
- Seafarers: Heading for New Shores (4P 42-tile & 3P/2P 35-tile)
- Seafarers: The Fog Islands (42-tile with private server-side fog decks)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
import random
from typing import Dict, List, Optional, Sequence, Set, Tuple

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

    @property
    def desert_tile_id(self) -> int:
        for tile in self.tiles:
            if tile.terrain == "desert":
                return tile.id
        raise ValueError("Board has no desert tile")

    @property
    def bounds(self) -> Dict[str, float]:
        xs = [v.x for v in self.vertices] + [p.x for p in self.ports]
        ys = [v.y for v in self.vertices] + [p.y for p in self.ports]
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
            "ports": [p.to_dict() for p in self.ports],
        }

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
