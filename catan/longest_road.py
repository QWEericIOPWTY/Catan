"""Longest Road / Longest Trade Route calculation and closed shipping route detection.

Official Catan + Seafarers rules:
- Longest Route is the longest edge-simple trail of a player's continuous roads
  and/or ships.
- Road edges and ship edges may ONLY transition to one another at a vertex
  occupied by the player's own settlement or city.
- A path may start or end at an opponent's settlement/city, but may NOT pass
  through it to another edge.
- Closed shipping route (official FAQ): any ship belonging to a simple ship path
  between two distinct own buildings is permanently closed and may not be moved,
  even if an opponent later builds a settlement along that shipping route.
"""

from __future__ import annotations

from collections import deque
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .board import Board


def compute_longest_route_length(
    board: Board,
    roads_by_edge: Dict[int, str],
    ships_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_id: str,
) -> int:
    """Compute the longest continuous trade route (roads + ships) for player_id."""
    adj: Dict[int, List[Tuple[int, int, str]]] = {}
    all_edges: Set[int] = set()

    for eid, owner in roads_by_edge.items():
        if owner == player_id:
            v1, v2 = board.edges[eid].vertex_ids
            adj.setdefault(v1, []).append((eid, v2, "road"))
            adj.setdefault(v2, []).append((eid, v1, "road"))
            all_edges.add(eid)

    for eid, owner in ships_by_edge.items():
        if owner == player_id:
            v1, v2 = board.edges[eid].vertex_ids
            adj.setdefault(v1, []).append((eid, v2, "ship"))
            adj.setdefault(v2, []).append((eid, v1, "ship"))
            all_edges.add(eid)

    if not all_edges:
        return 0

    own_vertices: Set[int] = set()
    blocked_vertices: Set[int] = set()
    for vid, (owner, _btype) in buildings_by_vertex.items():
        if owner == player_id:
            own_vertices.add(vid)
        else:
            blocked_vertices.add(vid)

    # Decompose into connected components for upper-bound pruning
    seen_verts: Set[int] = set()
    components: List[Tuple[int, List[int]]] = []
    for start_v in adj:
        if start_v in seen_verts:
            continue
        comp_verts: List[int] = []
        comp_edges: Set[int] = set()
        queue = deque([start_v])
        seen_verts.add(start_v)
        while queue:
            u = queue.popleft()
            comp_verts.append(u)
            for eid, nxt, _kind in adj.get(u, ()):
                comp_edges.add(eid)
                if nxt not in seen_verts:
                    seen_verts.add(nxt)
                    queue.append(nxt)
        components.append((len(comp_edges), comp_verts))

    components.sort(key=lambda item: item[0], reverse=True)

    best = 0
    visited_edges: Set[int] = set()

    def dfs(vertex: int, prev_kind: Optional[str], length: int) -> None:
        nonlocal best
        if length > best:
            best = length
        if length > 0 and vertex in blocked_vertices:
            return
        for eid, nxt, kind in adj.get(vertex, ()):
            if eid in visited_edges:
                continue
            if prev_kind is not None and kind != prev_kind and vertex not in own_vertices:
                continue
            visited_edges.add(eid)
            dfs(nxt, kind, length + 1)
            visited_edges.remove(eid)

    for comp_edge_count, comp_verts in components:
        if comp_edge_count <= best:
            break
        for start_vertex in comp_verts:
            dfs(start_vertex, None, 0)

    return best


def compute_longest_road_length(
    board: Board,
    roads_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_id: str,
) -> int:
    """Backward-compatible wrapper for base-game road-only Longest Trail."""
    return compute_longest_route_length(board, roads_by_edge, {}, buildings_by_vertex, player_id)


def update_longest_road_holder(
    board: Board,
    roads_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_ids: Iterable[str],
    current_holder: Optional[str],
    ships_by_edge: Optional[Dict[int, str]] = None,
) -> Tuple[Optional[str], int, Dict[str, int]]:
    """Recalculate all players' route lengths and resolve Longest Road/Route ownership.

    Returns (new_holder, new_holder_length, lengths_by_player).
    """
    ships = ships_by_edge or {}
    lengths: Dict[str, int] = {
        pid: compute_longest_route_length(board, roads_by_edge, ships, buildings_by_vertex, pid)
        for pid in player_ids
    }
    if not lengths:
        return None, 0, lengths

    max_len = max(lengths.values())
    if max_len < 5:
        return None, 0, lengths

    leaders = [pid for pid, length in lengths.items() if length == max_len]
    if len(leaders) == 1:
        return leaders[0], max_len, lengths

    if current_holder in leaders:
        return current_holder, max_len, lengths

    return None, 0, lengths


def is_ship_closed(
    board: Board,
    ships_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_id: str,
    edge_id: int,
) -> bool:
    """Return True if player_id's ship on edge_id lies on any simple ship path
    connecting two distinct own buildings (enemy settlements do NOT open a closed route)."""
    if ships_by_edge.get(edge_id) != player_id:
        return False

    # Build ship-only undirected graph for player_id (do NOT filter out enemy buildings)
    adj: Dict[int, List[Tuple[int, int]]] = {}
    for eid, owner in ships_by_edge.items():
        if owner == player_id:
            a, b = board.edges[eid].vertex_ids
            adj.setdefault(a, []).append((eid, b))
            adj.setdefault(b, []).append((eid, a))

    u, v = board.edges[edge_id].vertex_ids

    # Find connected component C containing edge_id
    comp_verts: Set[int] = set()
    q = deque([u])
    comp_verts.add(u)
    while q:
        curr = q.popleft()
        for _eid, nxt in adj.get(curr, ()):
            if nxt not in comp_verts:
                comp_verts.add(nxt)
                q.append(nxt)

    own_buildings: Set[int] = {
        vid
        for vid in comp_verts
        if buildings_by_vertex.get(vid, (None,))[0] == player_id
    }
    if len(own_buildings) < 2:
        return False
    if u in own_buildings and v in own_buildings:
        return True

    def can_reach_target(
        start: int,
        targets: Set[int],
        blocked: Set[int],
    ) -> bool:
        if start in blocked:
            return False
        if start in targets:
            return True
        visited = set(blocked)
        visited.add(start)
        bfs = deque([start])
        while bfs:
            curr = bfs.popleft()
            for eid, nxt in adj.get(curr, ()):
                if eid == edge_id or nxt in visited:
                    continue
                if nxt in targets:
                    return True
                visited.add(nxt)
                bfs.append(nxt)
        return False

    if u in own_buildings:
        return can_reach_target(v, own_buildings - {u}, {u})
    if v in own_buildings:
        return can_reach_target(u, own_buildings - {v}, {v})

    # Neither u nor v has an own building:
    # Backtrack simple paths from u to any b1 in own_buildings (avoiding edge_id and v),
    # then BFS from v to any b2 in own_buildings - {b1} avoiding path vertices.
    path_verts: Set[int] = {u}

    def dfs_from_u(curr: int) -> bool:
        if curr in own_buildings:
            if can_reach_target(v, own_buildings - {curr}, path_verts):
                return True
        for eid, nxt in adj.get(curr, ()):
            if eid == edge_id or nxt == v or nxt in path_verts:
                continue
            path_verts.add(nxt)
            if dfs_from_u(nxt):
                return True
            path_verts.remove(nxt)
        return False

    return dfs_from_u(u)
