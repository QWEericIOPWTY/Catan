"""Hexagonal Catan board topology, coordinate geometry, and fair map generation.

Models the standard 19-tile pointy-top hex island:
- 19 hex tiles (axial coordinates q, r with |q|<=2, |r|<=2, |q+r|<=2)
- 54 unique vertices (building spots)
- 72 unique edges (road spots)
- 9 coastal ports (4 generic 3:1 + 5 resource-specific 2:1)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
from typing import Dict, List, Optional, Sequence, Tuple

RESOURCES: Tuple[str, ...] = ("wood", "brick", "sheep", "wheat", "ore")

TERRAIN_TO_RESOURCE: Dict[str, Optional[str]] = {
    "forest": "wood",
    "hills": "brick",
    "pasture": "sheep",
    "fields": "wheat",
    "mountains": "ore",
    "desert": None,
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

# 9 ports: 4 generic 3:1 and 5 specific 2:1
STANDARD_PORT_TYPES: Tuple[str, ...] = (
    "3:1", "3:1", "3:1", "3:1",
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
            "terrain": self.terrain,
            "resource": self.resource,
            "number": self.number,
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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vertex_ids": list(self.vertex_ids),
            "tile_ids": list(self.tile_ids),
            "is_coastal": self.is_coastal,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
        }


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


def _canonical_axial_coords() -> List[Tuple[int, int]]:
    """Return the 19 axial coordinates sorted by row (r asc) then column (q asc)."""
    coords: List[Tuple[int, int]] = []
    for r in range(-2, 3):
        for q in range(-2, 3):
            if abs(q + r) <= 2:
                coords.append((q, r))
    return coords


class Board:
    """Immutable-topology Catan island graph."""

    def __init__(
        self,
        tiles: List[Tile],
        vertices: List[Vertex],
        edges: List[Edge],
        ports: List[Port],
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

    @property
    def desert_tile_id(self) -> int:
        for tile in self.tiles:
            if tile.terrain == "desert":
                return tile.id
        raise ValueError("Board has no desert tile")

    def get_edge_between(self, v1: int, v2: int) -> Optional[int]:
        return self.edge_lookup.get((v1, v2))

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
            "tiles": [t.to_dict() for t in self.tiles],
            "vertices": [v.to_dict() for v in self.vertices],
            "edges": [e.to_dict() for e in self.edges],
            "ports": [p.to_dict() for p in self.ports],
        }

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

        coord_to_tid: Dict[Tuple[int, int], int] = {c: idx for idx, c in enumerate(coords)}

        tiles: List[Tile] = []
        vertex_key_to_id: Dict[Tuple[int, int], int] = {}
        vertices: List[Vertex] = []
        edge_key_to_id: Dict[Tuple[int, int], int] = {}
        edges: List[Edge] = []

        for tid, (q, r) in enumerate(coords):
            cx, cy = _axial_to_pixel(q, r, size=1.0)
            tile = Tile(
                id=tid,
                q=q,
                r=r,
                x=cx,
                y=cy,
                terrain=terrains[tid],
                number=numbers[tid],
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

        # Populate tile-to-tile adjacency
        for tile in tiles:
            for dq, dr in AXIAL_DIRECTIONS:
                nid = coord_to_tid.get((tile.q + dq, tile.r + dr))
                if nid is not None:
                    tile.neighbor_tile_ids.append(nid)

        # Identify the 30 coastal edges and sort them around the island perimeter
        coastal_edges = [e for e in edges if e.is_coastal]
        coastal_edges.sort(key=lambda e: math.atan2(e.y, e.x))
        if len(coastal_edges) != 30:
            raise RuntimeError(f"Expected 30 coastal edges, got {len(coastal_edges)}")

        ports: List[Port] = []
        for pid, (edge_idx, ptype) in enumerate(zip(COASTAL_PORT_EDGE_INDICES, port_types)):
            edge = coastal_edges[edge_idx]
            # Place port badge slightly outward from island center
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
        """Create a random fair board satisfying the non-adjacent 6/8 constraint."""
        rng = rng or random.Random()

        terrains: List[str] = []
        for terrain, count in STANDARD_TERRAIN_COUNTS.items():
            terrains.extend([terrain] * count)
        rng.shuffle(terrains)

        port_types = list(STANDARD_PORT_TYPES)
        rng.shuffle(port_types)

        # Build adjacency structure once to validate number placement cleanly
        coords = _canonical_axial_coords()
        coord_to_tid = {c: idx for idx, c in enumerate(coords)}
        neighbors: Dict[int, List[int]] = {i: [] for i in range(19)}
        for tid, (q, r) in enumerate(coords):
            for dq, dr in AXIAL_DIRECTIONS:
                nid = coord_to_tid.get((q + dq, r + dr))
                if nid is not None:
                    neighbors[tid].append(nid)

        non_desert_tids = [i for i, t in enumerate(terrains) if t != "desert"]
        numbers: List[Optional[int]] = [None] * 19

        # Fast randomized placement: place the four red tokens (6, 6, 8, 8) first on an independent set
        placed = False
        for _ in range(500):
            red_candidates = list(non_desert_tids)
            rng.shuffle(red_candidates)
            chosen_red: List[int] = []
            for tid in red_candidates:
                if all(nid not in chosen_red for nid in neighbors[tid]):
                    chosen_red.append(tid)
                    if len(chosen_red) == 4:
                        break
            if len(chosen_red) == 4:
                red_tokens = [6, 6, 8, 8]
                rng.shuffle(red_tokens)
                other_tokens = [n for n in STANDARD_NUMBER_TOKENS if n not in (6, 8)]
                rng.shuffle(other_tokens)

                numbers = [None] * 19
                for tid, tok in zip(chosen_red, red_tokens):
                    numbers[tid] = tok
                remaining_tids = [tid for tid in non_desert_tids if tid not in chosen_red]
                for tid, tok in zip(remaining_tids, other_tokens):
                    numbers[tid] = tok
                placed = True
                break

        if not placed:
            raise RuntimeError("Failed to place non-adjacent red numbers")

        board = cls._build_topology(terrains, numbers, port_types)
        if board.has_adjacent_red_numbers():
            raise RuntimeError("Generated board violated non-adjacent 6/8 invariant")
        return board
