"""Longest Road (Longest Trail) calculation and dynamic holder resolution.

Official Catan rules define Longest Road as the longest edge-simple path
(trail) of a player's continuous roads:
- No road edge may be traversed more than once.
- Vertices WITHOUT an opponent's settlement/city may be revisited (loops + tails).
- A path may start or end at an opponent's settlement/city, but may NOT pass
  through it to another road edge.
- Tie-retention rule: if the current holder's road is split by an opponent's
  settlement, the original holder retains the card if they still have >= 5
  roads AND remain tied for the longest. Otherwise, if a single player is
  strictly longest (>= 5), that player takes it; if multiple non-holders tie
  (or nobody has >= 5), the card returns to the public supply.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set, Tuple

from .board import Board


def compute_longest_road_length(
    board: Board,
    roads_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_id: str,
) -> int:
    """Compute the longest continuous road length (Longest Trail) for player_id."""
    player_edges: Set[int] = {
        eid for eid, owner in roads_by_edge.items() if owner == player_id
    }
    if not player_edges:
        return 0

    # Build adjacency list limited to this player's road edges: vertex -> list of (edge_id, other_vertex)
    adj: Dict[int, List[Tuple[int, int]]] = {}
    for eid in player_edges:
        v1, v2 = board.edges[eid].vertex_ids
        adj.setdefault(v1, []).append((eid, v2))
        adj.setdefault(v2, []).append((eid, v1))

    blocked_vertices: Set[int] = {
        vid
        for vid, (owner, _btype) in buildings_by_vertex.items()
        if owner != player_id
    }

    best = 0
    visited_edges: Set[int] = set()

    def dfs(vertex: int, length: int) -> None:
        nonlocal best
        if length > best:
            best = length
        # If we arrived at an enemy settlement/city (length > 0), cannot continue through it
        if length > 0 and vertex in blocked_vertices:
            return
        for eid, nxt in adj.get(vertex, ()):
            if eid not in visited_edges:
                visited_edges.add(eid)
                dfs(nxt, length + 1)
                visited_edges.remove(eid)

    for start_vertex in adj:
        dfs(start_vertex, 0)

    return best


def update_longest_road_holder(
    board: Board,
    roads_by_edge: Dict[int, str],
    buildings_by_vertex: Dict[int, Tuple[str, str]],
    player_ids: Iterable[str],
    current_holder: Optional[str],
) -> Tuple[Optional[str], int, Dict[str, int]]:
    """Recalculate all players' road lengths and resolve Longest Road card ownership.

    Returns (new_holder, new_holder_length, lengths_by_player).
    """
    lengths: Dict[str, int] = {
        pid: compute_longest_road_length(board, roads_by_edge, buildings_by_vertex, pid)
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

    # Multiple players tied at max_len >= 5:
    # Original holder retains the card if they are among the tied leaders.
    if current_holder in leaders:
        return current_holder, max_len, lengths

    # Otherwise (e.g., original holder fell behind and 2+ others tie), card returns to supply.
    return None, 0, lengths
