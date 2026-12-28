"""Unit tests for CATAN: Seafarers (PR 1: Cases 1-16, 19 from docs/SEAFARERS_SPEC.md)."""

from collections import deque
import json
import random
import unittest

from catan.board import Board, RESOURCES
from catan.longest_road import (
    compute_longest_route_length,
    is_ship_closed,
    update_longest_road_holder,
)
from catan.projection import project_game_state
from catan.rules import BUILD_COSTS, CatanGame, GameConfig, GameError, Phase


def _finish_setup(game: CatanGame) -> None:
    """Finish snake setup cleanly for any standard or Seafarers game."""
    while game.phase in (
        Phase.SETUP_ROUND_1_SETTLEMENT,
        Phase.SETUP_ROUND_1_ROAD,
        Phase.SETUP_ROUND_2_SETTLEMENT,
        Phase.SETUP_ROUND_2_ROAD,
    ):
        pid = game.current_player_id
        if game.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
            v = game.legal_settlement_vertices(pid, setup=True)[0]
            game.place_setup_settlement(pid, v)
        else:
            roads = game.legal_road_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)
            if roads:
                game.place_setup_road(pid, roads[0])
            else:
                ships = game.legal_ship_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)
                game.place_setup_ship(pid, ships[0])


def _find_edge_chain(board: Board, start_vid: int, length: int, allowed_kinds) -> list:
    """Find a simple chain of `length` edges starting at start_vid whose edge_kind is in allowed_kinds."""
    path_edges = []
    visited_verts = {start_vid}

    def dfs(curr_v: int) -> bool:
        if len(path_edges) == length:
            return True
        for eid in board.vertices[curr_v].edge_ids:
            if board.edge_kind(eid) not in allowed_kinds:
                continue
            u, v = board.edges[eid].vertex_ids
            nxt = v if u == curr_v else u
            if nxt in visited_verts:
                continue
            path_edges.append(eid)
            visited_verts.add(nxt)
            if dfs(nxt):
                return True
            visited_verts.remove(nxt)
            path_edges.pop()
        return False

    if dfs(start_vid):
        return path_edges
    return []


class TestSeafarersPR1(unittest.TestCase):
    # ------------------------------------------------------------------
    # Case 2: Map topology validation (Shores 4P / 3P / 2P & Fog 42-tile)
    # ------------------------------------------------------------------
    def test_02_map_topology_shores_and_fog(self):
        # 4P Shores: 42 tiles, 9 ports, 3 outer islands, no adj red, reachable by sea
        for seed in range(20):
            b4 = Board.generate_seafarers_shores(4, random.Random(seed))
            self.assertEqual(len(b4.tiles), 42)
            self.assertEqual(len(b4.ports), 9)
            self.assertFalse(b4.has_adjacent_red_numbers(), f"Shores 4P adj red seed {seed}")
            self.assertIsNotNone(b4.default_robber_tile_id)
            self.assertIsNotNone(b4.default_pirate_tile_id)
            self.assertEqual(b4.tiles[b4.default_pirate_tile_id].terrain, "sea")
            # Non-overlapping ports
            pverts = [vid for p in b4.ports for vid in p.vertex_ids]
            self.assertEqual(len(pverts), len(set(pverts)))
            # Island IDs: 0 (19 tiles), 1, 2, 3 (9 tiles total)
            main_tiles = [t for t in b4.tiles if t.island_id == 0]
            outer_tiles = [t for t in b4.tiles if t.island_id is not None and t.island_id >= 1]
            self.assertEqual(len(main_tiles), 19)
            self.assertEqual(len(outer_tiles), 9)
            self.assertEqual({t.island_id for t in outer_tiles}, {1, 2, 3})
            # At most 1 gold tile has a red number
            gold_reds = [t for t in outer_tiles if t.terrain == "gold" and t.number in (6, 8)]
            self.assertLessEqual(len(gold_reds), 1)
            # Bounds present and sensible
            self.assertLess(b4.bounds["min_x"], b4.bounds["max_x"])
            self.assertLess(b4.bounds["min_y"], b4.bounds["max_y"])
            self._assert_outer_reachable_by_sea(b4, target_predicate=lambda t: (t.island_id or 0) >= 1)

        # 3P / 2P Shores: 35 tiles, 8 ports, no desert (robber off-board)
        for seed in range(20):
            b3 = Board.generate_seafarers_shores(3, random.Random(seed))
            self.assertEqual(len(b3.tiles), 35)
            self.assertEqual(len(b3.ports), 8)
            self.assertFalse(b3.has_adjacent_red_numbers(), f"Shores 3P adj red seed {seed}")
            self.assertIsNone(b3.default_robber_tile_id)
            self.assertIsNotNone(b3.default_pirate_tile_id)
            pverts = [vid for p in b3.ports for vid in p.vertex_ids]
            self.assertEqual(len(pverts), len(set(pverts)))
            self.assertEqual(len([t for t in b3.tiles if t.island_id == 0]), 14)
            self.assertEqual(len([t for t in b3.tiles if (t.island_id or 0) >= 1]), 8)
            self._assert_outer_reachable_by_sea(b3, target_predicate=lambda t: (t.island_id or 0) >= 1)

        # Fog Islands: 42 tiles, 8 ports, 12 fog tiles, ZERO initial land_fog edges
        for seed in range(20):
            bf, tdeck, ndeck = Board.generate_seafarers_fog(random.Random(seed))
            self.assertEqual(len(bf.tiles), 42)
            self.assertEqual(len(bf.ports), 8)
            self.assertEqual(len(tdeck), 12)
            self.assertEqual(len(ndeck), 8)
            self.assertFalse(bf.has_adjacent_red_numbers(), f"Fog adj red seed {seed}")
            self.assertIsNone(bf.default_robber_tile_id)
            self.assertIsNotNone(bf.default_pirate_tile_id)
            self.assertEqual(len([t for t in bf.tiles if t.is_fog]), 12)
            # Zero initial land_fog edges
            land_fog_edges = [e.id for e in bf.edges if bf.edge_kind(e.id) == "land_fog"]
            self.assertEqual(land_fog_edges, [])
            pverts = [vid for p in bf.ports for vid in p.vertex_ids]
            self.assertEqual(len(pverts), len(set(pverts)))
            self._assert_outer_reachable_by_sea(bf, target_predicate=lambda t: t.is_fog)

    def _assert_outer_reachable_by_sea(self, board: Board, target_predicate):
        """BFS over sea/coastal edges from all main-island coastal vertices to confirm reachability."""
        start_verts = {
            v.id
            for v in board.vertices
            if any(board.tiles[tid].island_id == 0 for tid in v.tile_ids)
            and any(board.edge_kind(eid) in ("sea", "coastal") for eid in v.edge_ids)
        }
        visited = set(start_verts)
        q = deque(start_verts)
        while q:
            u = q.popleft()
            for eid in board.vertices[u].edge_ids:
                if board.edge_kind(eid) not in ("sea", "coastal"):
                    continue
                a, b = board.edges[eid].vertex_ids
                nxt = b if a == u else a
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        for t in board.tiles:
            if target_predicate(t):
                self.assertTrue(
                    any(vid in visited for vid in t.vertex_ids),
                    f"Tile {t.id} ({t.q},{t.r}) unreachable by sea",
                )

    # ------------------------------------------------------------------
    # Case 3: Ship & settlement edge/vertex legality
    # ------------------------------------------------------------------
    def test_03_ship_and_settlement_legality(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C"), ("p4", "D")], cfg, seed=10)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()

        # Find a coastal vertex on main island that has both land, coastal, and sea edges nearby
        coastal_v = next(
            v.id
            for v in game.board.vertices
            if any(game.board.edge_kind(e) == "land" for e in v.edge_ids)
            and any(game.board.edge_kind(e) == "coastal" for e in v.edge_ids)
        )
        land_e = next(e for e in game.board.vertices[coastal_v].edge_ids if game.board.edge_kind(e) == "land")
        coastal_e = next(e for e in game.board.vertices[coastal_v].edge_ids if game.board.edge_kind(e) == "coastal")

        # 1) Road ends at coastal_v (no own building there) -> CANNOT build ship from road endpoint!
        game.roads[land_e] = "p1"
        self.assertNotIn(coastal_e, game.legal_ship_edges("p1"))

        # 2) Place own settlement at coastal_v -> now coastal_e is legal for ship, land_e is NOT
        game.buildings[coastal_v] = ("p1", "settlement")
        self.assertIn(coastal_e, game.legal_ship_edges("p1"))
        self.assertNotIn(land_e, game.legal_ship_edges("p1"))

        # 3) Coastal edge mutual exclusion: build ship on coastal_e -> cannot build road on coastal_e
        game.players["p1"].resources = {"wood": 5, "brick": 5, "sheep": 5, "wheat": 5, "ore": 0}
        game.build_ship("p1", coastal_e)
        self.assertNotIn(coastal_e, game.legal_road_edges("p1"))

        # 4) Sea edge: forbid road, forbid settlement on pure-sea vertex
        sea_edge = next(
            e.id
            for e in game.board.edges
            if game.board.edge_kind(e.id) == "sea"
            and e.id not in game.board.tiles[game.pirate_tile_id].edge_ids
            and any(not game.board.is_land_vertex(vid) for vid in e.vertex_ids)
        )
        u, v = game.board.edges[sea_edge].vertex_ids
        game.ships[sea_edge] = "p1"
        for adj_e in game.board.vertices[u].edge_ids:
            if game.board.edge_kind(adj_e) == "sea":
                self.assertNotIn(adj_e, game.legal_road_edges("p1"))
        pure_sea_v = next(
            vid
            for vid in (u, v)
            if not game.board.is_land_vertex(vid)
        )
        self.assertNotIn(pure_sea_v, game.legal_settlement_vertices("p1", setup=False))

        # 5) Own ship reaching a land vertex on an outer island -> can build settlement there!
        outer_tile = next(t for t in game.board.tiles if t.island_id == 1)
        outer_v = outer_tile.vertex_ids[0]
        outer_coastal_e = next(
            e for e in game.board.vertices[outer_v].edge_ids if game.board.edge_kind(e) in ("sea", "coastal")
        )
        game.ships[outer_coastal_e] = "p1"
        self.assertIn(outer_v, game.legal_settlement_vertices("p1", setup=False))

    # ------------------------------------------------------------------
    # Case 4: land_fog edge allows road ONLY, forbids ship
    # ------------------------------------------------------------------
    def test_04_land_fog_forbids_ship_allows_road(self):
        cfg = GameConfig.for_mode("seafarers_fog")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=11)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()

        # Reveal one fog tile as land adjacent to another still-fog tile
        fog_tiles = [t for t in game.board.tiles if t.is_fog]
        revealed_t = fog_tiles[0]
        adj_fog_t = next(
            game.board.tiles[nid] for nid in revealed_t.neighbor_tile_ids if game.board.tiles[nid].is_fog
        )
        revealed_t.terrain = "forest"
        revealed_t.is_fog = False
        revealed_t.number = 5

        shared_edge = next(
            eid for eid in revealed_t.edge_ids if eid in adj_fog_t.edge_ids
        )
        self.assertEqual(game.board.edge_kind(shared_edge), "land_fog")

        v_start = game.board.edges[shared_edge].vertex_ids[0]
        game.buildings[v_start] = ("p1", "settlement")
        # Road allowed, ship FORBIDDEN on land_fog
        self.assertIn(shared_edge, game.legal_road_edges("p1"))
        self.assertNotIn(shared_edge, game.legal_ship_edges("p1"))

        # Even if building the road reveals sea on adj_fog_t, the road remains legal (coastal)
        game._fog_terrain_deck.append("sea")
        game.players["p1"].resources = {"wood": 2, "brick": 2, "sheep": 2, "wheat": 0, "ore": 0}
        game.build_road("p1", shared_edge)
        self.assertEqual(game.roads[shared_edge], "p1")
        self.assertFalse(adj_fog_t.is_fog)
        self.assertEqual(game.board.edge_kind(shared_edge), "coastal")

    # ------------------------------------------------------------------
    # Case 5: Setup coastal ship + no setup on outer islands / fog
    # ------------------------------------------------------------------
    def test_05_setup_coastal_ship_and_island_restriction(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=12)
        legal_v = game.legal_settlement_vertices("p1", setup=True)
        for vid in legal_v:
            self.assertTrue(
                any(game.board.tiles[tid].island_id == 0 for tid in game.board.vertices[vid].tile_ids)
            )
        # Outer island vertex must be rejected in setup
        outer_v = next(
            v.id
            for v in game.board.vertices
            if all(game.board.tiles[tid].island_id != 0 for tid in v.tile_ids)
            and game.board.is_land_vertex(v.id)
        )
        with self.assertRaises(GameError):
            game.place_setup_settlement("p1", outer_v)

        # Pick a coastal main-island vertex and place a setup ship
        coastal_v = next(
            vid
            for vid in legal_v
            if any(game.board.edge_kind(e) in ("sea", "coastal") for e in game.board.vertices[vid].edge_ids)
        )
        game.place_setup_settlement("p1", coastal_v)
        ship_edges = game.legal_ship_edges("p1", must_connect_vertex=coastal_v)
        self.assertTrue(len(ship_edges) >= 1)
        game.place_setup_ship("p1", ship_edges[0])
        self.assertEqual(game.ships[ship_edges[0]], "p1")
        self.assertEqual(game.players["p1"].ships_left, 14)

    # ------------------------------------------------------------------
    # Case 6: All 5 Move Ship restrictions & residual graph check
    # ------------------------------------------------------------------
    def test_06_move_ship_five_restrictions(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=13)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Build a 3-ship open chain from a coastal settlement whose open end touches a sea tile
        coastal_v = None
        chain = []
        for v in game.board.vertices:
            if not game.board.is_land_vertex(v.id):
                continue
            cand = _find_edge_chain(game.board, v.id, 3, {"sea", "coastal"})
            if len(cand) == 3 and any(
                game.board.tiles[tid].terrain == "sea" for tid in game.board.edges[cand[2]].tile_ids
            ):
                coastal_v = v.id
                chain = cand
                break
        self.assertIsNotNone(coastal_v)
        self.assertEqual(len(chain), 3)
        game.buildings[coastal_v] = ("p1", "settlement")
        for eid in chain:
            game.ships[eid] = "p1"

        # 1) Non-open-end ships (e0, e1) cannot move; only e2 (open end) can move
        movable = game.legal_movable_ships("p1")
        self.assertNotIn(str(chain[0]), movable)
        self.assertNotIn(str(chain[1]), movable)
        self.assertIn(str(chain[2]), movable)
        # Target must NOT include chain[2] itself
        self.assertNotIn(chain[2], movable[str(chain[2])])

        # 2) Same-turn newly built ship cannot move
        game.ships_built_this_turn.add(chain[2])
        self.assertNotIn(str(chain[2]), game.legal_movable_ships("p1"))
        game.ships_built_this_turn.clear()

        # 3) Pirate blocking: place pirate on a sea tile touching chain[2] -> cannot move chain[2]
        pirate_sea = next(
            tid for tid in game.board.edges[chain[2]].tile_ids if game.board.tiles[tid].terrain == "sea"
        )
        game.pirate_tile_id = pirate_sea
        self.assertNotIn(str(chain[2]), game.legal_movable_ships("p1"))
        game.pirate_tile_id = None

        # 4) Enemy settlement at v2 blocks residual target edges extending past v2
        u2, v2_cand = game.board.edges[chain[1]].vertex_ids
        u3, v3_cand = game.board.edges[chain[2]].vertex_ids
        shared_v2 = next(x for x in (u2, v2_cand) if x in (u3, v3_cand))
        game.buildings[shared_v2] = ("p2", "settlement")
        movable_blocked = game.legal_movable_ships("p1")
        # Any target edge touching shared_v2 must NOT be reachable through shared_v2
        if str(chain[2]) in movable_blocked:
            for tid_e in movable_blocked[str(chain[2])]:
                eu, ev = game.board.edges[tid_e].vertex_ids
                if shared_v2 in (eu, ev):
                    other_end = ev if eu == shared_v2 else eu
                    # Only legal if other_end itself connects to own ship/building
                    self.assertTrue(
                        game.buildings.get(other_end, (None,))[0] == "p1"
                        or any(
                            game.ships.get(ae) == "p1" and ae != chain[2]
                            for ae in game.board.vertices[other_end].edge_ids
                        )
                    )
        del game.buildings[shared_v2]

        # 5) Perform move_ship once -> second move in same turn is forbidden
        dest = game.legal_movable_ships("p1")[str(chain[2])][0]
        game.move_ship("p1", chain[2], dest)
        self.assertTrue(game.ship_moved_this_turn)
        self.assertEqual(game.legal_movable_ships("p1"), {})
        with self.assertRaises(GameError):
            game.move_ship("p1", dest, chain[2])

    # ------------------------------------------------------------------
    # Case 7: Closed shipping route + enemy settlement interruption FAQ
    # ------------------------------------------------------------------
    def test_07_closed_shipping_route_enemy_interruption_and_branch(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=14)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Find a 3-ship chain connecting two own settlements where verts[2] has a sea/coastal branch
        coastal_v = None
        chain = []
        verts = []
        for v in game.board.vertices:
            if not game.board.is_land_vertex(v.id):
                continue
            cand = _find_edge_chain(game.board, v.id, 3, {"sea", "coastal"})
            if len(cand) != 3:
                continue
            vs = [v.id]
            for eid in cand:
                eu, ev = game.board.edges[eid].vertex_ids
                vs.append(ev if eu == vs[-1] else eu)
            has_branch = any(
                eid not in cand and game.board.edge_kind(eid) in ("sea", "coastal")
                for eid in game.board.vertices[vs[2]].edge_ids
            )
            if has_branch:
                coastal_v = v.id
                chain = cand
                verts = vs
                break
        self.assertIsNotNone(coastal_v)

        game.buildings[verts[0]] = ("p1", "settlement")
        game.buildings[verts[3]] = ("p1", "settlement")
        for eid in chain:
            game.ships[eid] = "p1"

        # All 3 edges are closed
        for eid in chain:
            self.assertTrue(is_ship_closed(game.board, game.ships, game.buildings, "p1", eid))

        # Enemy builds settlement at middle vertex verts[1]: official FAQ -> STILL CLOSED!
        game.buildings[verts[1]] = ("p2", "settlement")
        for eid in chain:
            self.assertTrue(is_ship_closed(game.board, game.ships, game.buildings, "p1", eid))

        # Add an open branch off verts[2]: branch edge MUST NOT be closed and CAN move!
        branch_e = next(
            eid
            for eid in game.board.vertices[verts[2]].edge_ids
            if eid not in chain and game.board.edge_kind(eid) in ("sea", "coastal")
        )
        game.ships[branch_e] = "p1"
        self.assertFalse(is_ship_closed(game.board, game.ships, game.buildings, "p1", branch_e))
        self.assertIn(str(branch_e), game.legal_movable_ships("p1"))

    # ------------------------------------------------------------------
    # Case 8: Mixed Longest Route + no false drop during move_ship
    # ------------------------------------------------------------------
    def test_08_mixed_longest_route_and_move_ship_retention(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=15)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Find a coastal vertex with a 2-road chain and a 3-ship chain meeting at coastal_v
        found = None
        for v in game.board.vertices:
            if not game.board.is_land_vertex(v.id):
                continue
            r_chain = _find_edge_chain(game.board, v.id, 2, {"land"})
            s_chain = _find_edge_chain(game.board, v.id, 3, {"sea", "coastal"})
            if r_chain and s_chain and set(r_chain).isdisjoint(s_chain):
                found = (v.id, r_chain, s_chain)
                break
        self.assertIsNotNone(found)
        cv, r_chain, s_chain = found

        for eid in r_chain:
            game.roads[eid] = "p1"
        for eid in s_chain:
            game.ships[eid] = "p1"

        # 1) Empty vertex cv -> road(2) and ship(3) do NOT merge: max = 3
        self.assertEqual(
            compute_longest_route_length(game.board, game.roads, game.ships, game.buildings, "p1"),
            3,
        )
        # 2) Enemy settlement at cv -> still do NOT merge: max = 3
        game.buildings[cv] = ("p2", "settlement")
        self.assertEqual(
            compute_longest_route_length(game.board, game.roads, game.ships, game.buildings, "p1"),
            3,
        )
        # 3) Own settlement at cv -> road(2) + ship(3) merge = 5!
        game.buildings[cv] = ("p1", "settlement")
        self.assertEqual(
            compute_longest_route_length(game.board, game.roads, game.ships, game.buildings, "p1"),
            5,
        )

        # Give p2 a 5-road chain so p1 (5) and p2 (5) tie, with p1 currently holding Longest Route
        game.longest_road_holder = "p1"
        game.longest_road_length = 5
        other_v = next(
            v.id for v in game.board.vertices if v.id != cv and game.board.is_land_vertex(v.id)
        )
        p2_roads = _find_edge_chain(game.board, other_v, 5, {"land", "coastal"})
        p2_roads = [e for e in p2_roads if e not in game.roads and e not in game.ships]
        if len(p2_roads) >= 5:
            for e in p2_roads[:5]:
                game.roads[e] = "p2"
            # Move p1's open ship s_chain[2] to another adjacent sea edge that keeps length == 5
            targets = game.legal_movable_ships("p1").get(str(s_chain[2]), [])
            u2, v2 = game.board.edges[s_chain[1]].vertex_ids
            u3, v3 = game.board.edges[s_chain[2]].vertex_ids
            tip_v = u2 if u2 in (u3, v3) else v2
            keep5_dest = next((t for t in targets if tip_v in game.board.edges[t].vertex_ids), None)
            if keep5_dest is not None:
                game.move_ship("p1", s_chain[2], keep5_dest)
                # p1 MUST retain Longest Route (not dropped mid-move!)
                self.assertEqual(game.longest_road_holder, "p1")
                self.assertEqual(game.longest_road_length, 5)

    # ------------------------------------------------------------------
    # Case 9: Road Building mixed placement (2 ships, 1 road + 1 ship, 0 roads left)
    # ------------------------------------------------------------------
    def test_09_road_building_mixed_road_and_ship(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=16)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()

        cv = next(
            v.id
            for v in game.board.vertices
            if any(game.board.edge_kind(e) == "land" for e in v.edge_ids)
            and any(game.board.edge_kind(e) in ("sea", "coastal") for e in v.edge_ids)
        )
        game.buildings[cv] = ("p1", "settlement")
        game.players["p1"].dev_cards.append("road_building")

        # Even with 0 roads_left, having ships_left > 0 allows playing Road Building
        game.players["p1"].roads_left = 0
        snap = project_game_state(game, "p1")
        self.assertIn("road_building", snap["legal_actions"]["playable_dev_cards"])

        # Restore roads_left and play 1 road + 1 ship
        game.players["p1"].roads_left = 5
        game.play_dev_card("p1", "road_building")
        self.assertEqual(game.phase, Phase.ROAD_BUILDING)
        self.assertEqual(game.road_building_remaining, 2)

        # Cannot build settlement between the 2 segments
        game.players["p1"].resources = {"wood": 2, "brick": 2, "sheep": 2, "wheat": 2, "ore": 0}
        with self.assertRaises(GameError):
            game.build_settlement("p1", cv)

        road_e = game.legal_road_edges("p1")[0]
        game.place_road_building_road("p1", road_e)
        self.assertEqual(game.phase, Phase.ROAD_BUILDING)
        self.assertEqual(game.road_building_remaining, 1)

        ship_e = game.legal_ship_edges("p1")[0]
        game.place_road_building_ship("p1", ship_e)
        self.assertEqual(game.phase, Phase.MAIN)
        self.assertEqual(game.road_building_remaining, 0)
        self.assertIn(road_e, game.roads)
        self.assertIn(ship_e, game.ships)

    # ------------------------------------------------------------------
    # Case 10: PRE_ROLL Road Building reveals fog gold -> preserves return phase & victory priority
    # ------------------------------------------------------------------
    def test_10_pre_roll_road_building_fog_gold_and_victory_priority(self):
        cfg = GameConfig.for_mode("seafarers_fog", victory_points=12)
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=17)
        _finish_setup(game)
        self.assertEqual(game.phase, Phase.PRE_ROLL)
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Find a sea edge (sea_e1) that touches a fog tile at one endpoint (v_fog)
        # and does NOT touch any fog tile at the other endpoint (v_out), plus an anchor_e at v_out.
        sea_e1 = None
        anchor_e = None
        for e in game.board.edges:
            if game.board.edge_kind(e.id) != "sea":
                continue
            u, v = e.vertex_ids
            u_fog = any(game.board.tiles[tid].is_fog for tid in game.board.vertices[u].tile_ids)
            v_fog = any(game.board.tiles[tid].is_fog for tid in game.board.vertices[v].tile_ids)
            if u_fog == v_fog:
                continue
            v_out = v if u_fog else u
            for cand_a in game.board.vertices[v_out].edge_ids:
                if cand_a == e.id or game.board.edge_kind(cand_a) not in ("sea", "coastal"):
                    continue
                au, av = game.board.edges[cand_a].vertex_ids
                if not any(
                    game.board.tiles[tid].is_fog
                    for xv in (au, av)
                    for tid in game.board.vertices[xv].tile_ids
                ):
                    sea_e1 = e.id
                    anchor_e = cand_a
                    break
            if anchor_e is not None:
                break
        self.assertIsNotNone(sea_e1)
        self.assertIsNotNone(anchor_e)
        game.ships[anchor_e] = "p1"
        game.players["p1"].dev_cards.append("road_building")

        # Stack _fog_terrain_deck so every popped fog tile is "gold"
        game._fog_terrain_deck = ["gold"] * 12
        game._fog_number_deck = [3, 4, 5, 6, 8, 9, 10, 11]

        game.play_dev_card("p1", "road_building")
        self.assertEqual(game.phase, Phase.ROAD_BUILDING)
        self.assertEqual(game.road_building_return_phase, Phase.PRE_ROLL)

        # Segment 1 reveals fog gold -> enters GOLD_PICK, then returns to ROAD_BUILDING!
        game.place_road_building_ship("p1", sea_e1)
        self.assertEqual(game.phase, Phase.GOLD_PICK)
        need1 = game.pending_gold_picks["p1"]
        game.pick_gold_resources("p1", {"wheat": need1})
        self.assertEqual(game.phase, Phase.ROAD_BUILDING)
        self.assertEqual(game.road_building_remaining, 1)

        # Segment 2 reveals another fog gold -> enters GOLD_PICK, then returns to PRE_ROLL (never skips dice!)
        sea_e2 = next(
            eid
            for eid in game.legal_ship_edges("p1")
            if any(
                game.board.tiles[tid].is_fog
                for vid in game.board.edges[eid].vertex_ids
                for tid in game.board.vertices[vid].tile_ids
            )
        )
        game.place_road_building_ship("p1", sea_e2)
        self.assertEqual(game.phase, Phase.GOLD_PICK)
        need2 = game.pending_gold_picks["p1"]
        game.pick_gold_resources("p1", {"ore": need2})
        self.assertEqual(game.phase, Phase.PRE_ROLL)

        # Victory priority over GOLD_PICK: if placing a ship triggers Longest Route -> victory, GAME_OVER immediately
        game2 = CatanGame([("p1", "A"), ("p2", "B")], GameConfig.for_mode("seafarers_fog", victory_points=2), seed=18)
        _finish_setup(game2)
        game2.roll_dice("p1", forced_dice=(2, 3))
        game2.buildings.clear()
        game2.roads.clear()
        game2.ships.clear()
        game2.pirate_tile_id = None
        game2._fog_terrain_deck = ["gold"] * 12
        # Give p1 4 ships leading up to a fog tile (excluding fe itself), so 5th ship grants Longest Route (+2 VP == target 2 VP)
        fe = None
        chain4 = []
        for e in game2.board.edges:
            if game2.board.edge_kind(e.id) != "sea":
                continue
            u, v = e.vertex_ids
            u_fog = any(game2.board.tiles[tid].is_fog for tid in game2.board.vertices[u].tile_ids)
            v_fog = any(game2.board.tiles[tid].is_fog for tid in game2.board.vertices[v].tile_ids)
            if u_fog == v_fog:
                continue
            v_out = v if u_fog else u
            cand = _find_edge_chain(game2.board, v_out, 4, {"sea", "coastal"})
            if len(cand) == 4 and e.id not in cand:
                fe = e.id
                chain4 = cand
                break
        self.assertIsNotNone(fe)
        for e in chain4:
            game2.ships[e] = "p1"
        game2.players["p1"].resources = {"wood": 1, "sheep": 1, "brick": 0, "wheat": 0, "ore": 0}
        game2.build_ship("p1", fe)
        self.assertEqual(game2.phase, Phase.GAME_OVER)
        self.assertEqual(game2.winner_id, "p1")

    # ------------------------------------------------------------------
    # Case 11: Single move touching 2 fog tiles simultaneously
    # ------------------------------------------------------------------
    def test_11_single_move_reveals_two_fog_tiles(self):
        cfg = GameConfig.for_mode("seafarers_fog")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=19)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Find a sea edge whose endpoints touch at least 2 distinct fog tiles
        dual_edge = next(
            e.id
            for e in game.board.edges
            if game.board.edge_kind(e.id) == "sea"
            and len(
                {
                    tid
                    for vid in e.vertex_ids
                    for tid in game.board.vertices[vid].tile_ids
                    if game.board.tiles[tid].is_fog
                }
            )
            >= 2
        )
        u = game.board.edges[dual_edge].vertex_ids[0]
        anchor = next(
            eid
            for eid in game.board.vertices[u].edge_ids
            if eid != dual_edge and game.board.edge_kind(eid) in ("sea", "coastal")
        )
        game.ships[anchor] = "p1"
        game.players["p1"].resources = {"wood": 1, "sheep": 1, "brick": 0, "wheat": 0, "ore": 0}
        # Top 2 of deck are both "gold" -> pending_gold_picks must accumulate to >= 2!
        game._fog_terrain_deck.extend(["gold", "gold", "gold"])
        game.build_ship("p1", dual_edge)
        self.assertEqual(game.phase, Phase.GOLD_PICK)
        self.assertGreaterEqual(game.pending_gold_picks["p1"], 2)

    # ------------------------------------------------------------------
    # Case 12: Parallel Gold Pick + finite bank dynamic trim (zero deadlock)
    # ------------------------------------------------------------------
    def test_12_parallel_gold_pick_and_finite_bank_deadlock_prevention(self):
        cfg = GameConfig.for_mode("seafarers_shores", infinite_bank=False)
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], cfg, seed=20)
        _finish_setup(game)
        game.buildings.clear()

        gold_tile = next(t for t in game.board.tiles if t.terrain == "gold")
        num = gold_tile.number
        # Place p1 city (owed 2) and p2 settlement (owed 1) on gold_tile
        game.buildings[gold_tile.vertex_ids[0]] = ("p1", "city")
        game.buildings[gold_tile.vertex_ids[2]] = ("p2", "settlement")
        # Set bank total to ONLY 2 cards (1 wood, 1 ore) -> total demand 3 > bank total 2
        game.bank = {"wood": 1, "brick": 0, "sheep": 0, "wheat": 0, "ore": 1}

        d1 = min(6, max(1, num - 1))
        d2 = num - d1
        game.roll_dice("p1", forced_dice=(d1, d2))
        self.assertEqual(game.phase, Phase.GOLD_PICK)
        self.assertEqual(game.pending_gold_picks, {"p1": 2, "p2": 1})

        # Non-active player p2 sees must_pick_gold_count == 1 in projection!
        snap_p2 = project_game_state(game, "p2")
        self.assertEqual(snap_p2["legal_actions"]["must_pick_gold_count"], 1)

        # Requesting resource with 0 stock must fail
        with self.assertRaises(GameError):
            game.pick_gold_resources("p1", {"brick": 2})

        # p1 takes the last 2 cards in bank -> bank becomes 0 -> p2 auto-trimmed & phase advances to MAIN!
        game.pick_gold_resources("p1", {"wood": 1, "ore": 1})
        self.assertEqual(game.pending_gold_picks, {})
        self.assertEqual(game.phase, Phase.MAIN)
        self.assertTrue(any(e["type"] == "gold_skipped_empty_bank" and e["player_id"] == "p2" for e in game.event_log))

    # ------------------------------------------------------------------
    # Case 13: Desertless map + Friendly Robber fallback / skip
    # ------------------------------------------------------------------
    def test_13_desertless_friendly_robber_fallback(self):
        cfg = GameConfig.for_mode("seafarers_shores", friendly_robber=True)
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=21)
        self.assertIsNone(game.robber_tile_id)
        _finish_setup(game)
        # Keep p2 public_vp == 2 by monkeypatching public_vp for this deadlock edge test
        orig_vp = game.public_vp
        game.public_vp = lambda pid: 2 if pid == "p2" else orig_vp(pid)  # type: ignore
        for t in game.board.tiles:
            if t.terrain not in ("sea", "fog"):
                game.buildings[t.vertex_ids[0]] = ("p2", "settlement")
        # All land tiles protected -> legal_robber_tiles is empty, but legal_pirate_tiles is non-empty!
        self.assertEqual(game.legal_robber_tiles("p1"), [])
        self.assertTrue(len(game.legal_pirate_tiles("p1")) > 0)
        game.roll_dice("p1", forced_dice=(3, 4))
        self.assertEqual(game.phase, Phase.ROBBER_MOVE)

        # Now also block all sea tiles -> both empty -> skips cleanly to MAIN without raising ValueError!
        game.legal_pirate_tiles = lambda _pid: []  # type: ignore
        game._enter_robber_move(Phase.MAIN)
        self.assertEqual(game.phase, Phase.MAIN)
        self.assertTrue(any(e["type"] == "robber_skipped" for e in game.event_log))

    # ------------------------------------------------------------------
    # Case 14: Pirate rules (7 / Knight, max 1 card steal, doesn't block ports, Friendly Robber)
    # ------------------------------------------------------------------
    def test_14_pirate_rules_and_ports_unblocked(self):
        cfg = GameConfig.for_mode("seafarers_shores", friendly_robber=True)
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], cfg, seed=22)
        _finish_setup(game)
        game.buildings.clear()
        game.ships.clear()

        # Give p2 >= 3 VP (not protected) and p3 == 2 VP (protected by friendly robber)
        game.players["p2"].bonus_vp = 4
        game.players["p2"].resources = {"wood": 3, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p3"].bonus_vp = 2
        game.players["p3"].resources = {"ore": 3, "brick": 0, "sheep": 0, "wheat": 0, "wood": 0}

        sea_t = next(t for t in game.board.tiles if t.terrain == "sea" and t.id != game.pirate_tile_id)
        # Put 2 ships of p2 on sea_t -> should steal at most 1 card!
        game.ships[sea_t.edge_ids[0]] = "p2"
        game.ships[sea_t.edge_ids[1]] = "p2"

        # Put p3 ship on another sea tile -> friendly robber blocks moving pirate there
        sea_t_p3 = next(t for t in game.board.tiles if t.terrain == "sea" and t.id not in (game.pirate_tile_id, sea_t.id))
        game.ships[sea_t_p3.edge_ids[0]] = "p3"
        self.assertNotIn(sea_t_p3.id, game.legal_pirate_tiles("p1"))

        game.roll_dice("p1", forced_dice=(3, 4))
        self.assertEqual(game.phase, Phase.ROBBER_MOVE)
        p2_before = game.players["p2"].hand_size
        stolen = game.move_pirate("p1", sea_t.id)
        self.assertEqual(stolen, "wood")
        self.assertEqual(game.players["p2"].hand_size, p2_before - 1)
        self.assertEqual(game.phase, Phase.MAIN)

        # Pirate does NOT block port trading even if adjacent to a port
        port = game.board.ports[0]
        game.buildings[port.vertex_ids[0]] = ("p1", "settlement")
        adj_sea = next(
            (tid for tid in game.board.edges[port.edge_id].tile_ids if game.board.tiles[tid].terrain == "sea"),
            None,
        )
        if adj_sea is not None:
            game.pirate_tile_id = adj_sea
        expected_rate = 3 if port.port_type == "3:1" else 2
        trade_res = "wood" if port.port_type == "3:1" else port.port_type
        self.assertEqual(game.best_bank_rate("p1", trade_res), expected_rate)

    # ------------------------------------------------------------------
    # Case 15: Outer island +2 VP, score_breakdown includes bonus_vp, 14 VP win
    # ------------------------------------------------------------------
    def test_15_outer_island_bonus_vp_and_score_breakdown(self):
        cfg = GameConfig.for_mode("seafarers_shores", victory_points=14)
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C"), ("p4", "D")], cfg, seed=23)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()

        outer1_tiles = [t for t in game.board.tiles if t.island_id == 1]
        v_a = outer1_tiles[0].vertex_ids[0]
        # Find a second vertex on island 1 that respects distance rule from v_a
        v_b = next(
            vid
            for t in outer1_tiles
            for vid in t.vertex_ids
            if vid != v_a and vid not in game.board.vertices[v_a].neighbor_vertex_ids
        )
        # Find a third vertex on island 1 for p2
        v_c = next(
            vid
            for t in outer1_tiles
            for vid in t.vertex_ids
            if vid not in (v_a, v_b)
            and vid not in game.board.vertices[v_a].neighbor_vertex_ids
            and vid not in game.board.vertices[v_b].neighbor_vertex_ids
        )

        # Connect ships for p1 to v_a and v_b
        game.ships[game.board.vertices[v_a].edge_ids[0]] = "p1"
        game.ships[game.board.vertices[v_b].edge_ids[0]] = "p1"
        game.players["p1"].resources = {"wood": 4, "brick": 4, "sheep": 4, "wheat": 4, "ore": 0}

        # First settlement on island 1 -> +2 bonus VP
        game.build_settlement("p1", v_a)
        self.assertEqual(game.players["p1"].bonus_vp, 2)
        self.assertIn(1, game.players["p1"].island_bonus_ids)
        self.assertEqual(game.public_vp("p1"), 3)  # 1 settlement + 2 bonus

        # Second settlement by p1 on SAME island 1 -> NO extra bonus VP
        game.build_settlement("p1", v_b)
        self.assertEqual(game.players["p1"].bonus_vp, 2)
        self.assertEqual(game.public_vp("p1"), 4)

        # p2's first settlement on SAME island 1 -> p2 ALSO earns +2 bonus VP
        game.end_turn("p1")
        game.roll_dice("p2", forced_dice=(2, 3))
        game.ships[game.board.vertices[v_c].edge_ids[0]] = "p2"
        game.players["p2"].resources = {"wood": 2, "brick": 2, "sheep": 2, "wheat": 2, "ore": 0}
        game.build_settlement("p2", v_c)
        self.assertEqual(game.players["p2"].bonus_vp, 2)

        # Verify score_breakdown includes bonus_vp and total_vp
        rows = {r["player_id"]: r for r in game.score_breakdown()}
        self.assertEqual(rows["p1"]["bonus_vp"], 2)
        self.assertEqual(rows["p1"]["total_vp"], 4)
        self.assertEqual(rows["p2"]["bonus_vp"], 2)
        self.assertEqual(rows["p2"]["total_vp"], 3)

        # Reaching 14 VP wins immediately
        game.players["p2"].bonus_vp = 12  # +1 settlement = 13
        game.players["p2"].dev_cards.append("victory_point")  # total = 14
        game._check_active_victory()
        self.assertEqual(game.phase, Phase.GAME_OVER)
        self.assertEqual(game.winner_id, "p2")

    # ------------------------------------------------------------------
    # Case 16: Fog Islands anti-cheat projection & reveal rewards
    # ------------------------------------------------------------------
    def test_16_fog_anti_cheat_and_discovery_rewards(self):
        cfg = GameConfig.for_mode("seafarers_fog")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=24)
        snap = project_game_state(game, "p1")
        # Anti-cheat: no fog deck leaked, every fog tile has terrain=="fog" and number is None
        self.assertNotIn("_fog_terrain_deck", snap)
        self.assertNotIn("_fog_number_deck", snap)
        fog_tiles_snap = [t for t in snap["board"]["tiles"] if t["is_fog"]]
        self.assertEqual(len(fog_tiles_snap), 12)
        for ft in fog_tiles_snap:
            self.assertEqual(ft["terrain"], "fog")
            self.assertIsNone(ft["number"])
            self.assertIsNone(ft["resource"])

        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        # Reveal a fog tile as forest -> free +1 wood
        ft1 = next(t for t in game.board.tiles if t.is_fog)
        # Pick a sea edge touching ONLY ft1 (1 fog tile)
        edge1 = next(
            eid
            for eid in ft1.edge_ids
            if game.board.edge_kind(eid) == "sea"
            and len(
                {
                    tid
                    for vid in game.board.edges[eid].vertex_ids
                    for tid in game.board.vertices[vid].tile_ids
                    if game.board.tiles[tid].is_fog
                }
            )
            == 1
        )
        u = game.board.edges[edge1].vertex_ids[0]
        anchor = next(
            eid
            for eid in game.board.vertices[u].edge_ids
            if eid != edge1 and game.board.edge_kind(eid) in ("sea", "coastal")
        )
        game.ships[anchor] = "p1"
        game._fog_terrain_deck.append("forest")
        game.players["p1"].resources = {"wood": 1, "sheep": 1, "brick": 0, "wheat": 0, "ore": 0}
        game.build_ship("p1", edge1)
        self.assertFalse(ft1.is_fog)
        self.assertEqual(ft1.terrain, "forest")
        self.assertIsNotNone(ft1.number)
        # Paid 1 wood for ship, got +1 free wood back -> net 1 wood
        self.assertEqual(game.players["p1"].resources["wood"], 1)

    # ------------------------------------------------------------------
    # Case 19: JSON serialization key type consistency for movable_ship_edges
    # ------------------------------------------------------------------
    def test_19_movable_ship_edges_json_roundtrip_string_keys(self):
        cfg = GameConfig.for_mode("seafarers_shores")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=25)
        _finish_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.buildings.clear()
        game.roads.clear()
        game.ships.clear()
        game.pirate_tile_id = None

        cv = next(
            v.id
            for v in game.board.vertices
            if game.board.is_land_vertex(v.id)
            and any(game.board.edge_kind(e) in ("sea", "coastal") for e in v.edge_ids)
        )
        chain = _find_edge_chain(game.board, cv, 2, {"sea", "coastal"})
        game.buildings[cv] = ("p1", "settlement")
        for eid in chain:
            game.ships[eid] = "p1"

        snap = project_game_state(game, "p1")
        raw = json.dumps(snap)
        parsed = json.loads(raw)
        mse = parsed["legal_actions"]["movable_ship_edges"]
        self.assertTrue(len(mse) >= 1)
        for k, targets in mse.items():
            self.assertIsInstance(k, str)
            self.assertTrue(all(isinstance(t, int) for t in targets))
            # Passing int(k) to move_ship must succeed cleanly
            game.move_ship("p1", int(k), targets[0])
            break


class TestSeafarersPR2(unittest.TestCase):
    """PR 2 tests: Room action dispatch, autopilot anti-deadlock, rematch reset, AI & smoke games."""

    # ------------------------------------------------------------------
    # Case 17: Autopilot anti-deadlock across all 4 Seafarers branches
    # ------------------------------------------------------------------
    def test_17_autopilot_seafarers_anti_deadlock_all_branches(self):
        from catan.room import RoomManager

        # 17a. GOLD_PICK autopilot with scarce bank stock
        mgr = RoomManager()
        room, host = mgr.create_room("Alice", {"mode": "seafarers_shores"})
        p2, _ = room.join(name="Bob")
        self.assertEqual(room.max_players, 4)
        room.start_game(host.player_id, seed=101)
        g = room.game
        _finish_setup(g)

        g.phase = Phase.GOLD_PICK
        g.gold_pick_return_phase = Phase.MAIN
        g.bank = {"wood": 2, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
        g.pending_gold_picks = {host.player_id: 2, p2.player_id: 2}
        room.set_autopilot(host.player_id, host.player_id, True)
        room.set_autopilot(host.player_id, p2.player_id, True)

        self.assertTrue(room.tick(now=100.0))
        self.assertEqual(g.pending_gold_picks, {})
        self.assertEqual(g.phase, Phase.MAIN)
        for r, cnt in g.bank.items():
            self.assertGreaterEqual(cnt, 0)

        # 17b. ROBBER_MOVE autopilot fallback to move_pirate when legal_robber_tiles is empty
        active_id = g.current_player_id
        other_id = p2.player_id if active_id == host.player_id else host.player_id
        g.config.friendly_robber = True
        g.buildings.clear()
        g.roads.clear()
        g.ships.clear()
        for t in g.board.tiles:
            if t.terrain != "sea" and not t.is_fog:
                g.buildings[t.vertex_ids[0]] = (other_id, "settlement")
        g.players[other_id].bonus_vp = 0
        orig_legal_robber = g.legal_robber_tiles
        g.legal_robber_tiles = lambda pid: []
        g.phase = Phase.ROBBER_MOVE
        g.robber_return_phase = Phase.MAIN
        old_pirate = g.pirate_tile_id
        self.assertTrue(room.tick(now=101.0))
        g.legal_robber_tiles = orig_legal_robber
        self.assertNotEqual(g.pirate_tile_id, old_pirate)
        self.assertIn(g.active_raider, (None, "pirate"))
        self.assertIn(g.phase, (Phase.MAIN, Phase.ROBBER_STEAL))

        # 17c. ROBBER_STEAL autopilot with pirate active_raider
        sea_tid = g.pirate_tile_id
        sea_edge = g.board.tiles[sea_tid].edge_ids[0]
        g.ships[sea_edge] = other_id
        g.players[other_id].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        g.phase = Phase.ROBBER_STEAL
        g.robber_return_phase = Phase.MAIN
        g.active_raider = "pirate"
        other_before = g.players[other_id].hand_size
        self.assertTrue(room.tick(now=102.0))
        self.assertEqual(g.phase, Phase.MAIN)
        self.assertEqual(g.players[other_id].hand_size, other_before - 1)

        # 17d. ROAD_BUILDING autopilot fallback to place_road_building_ship when no legal road edges
        g.buildings.clear()
        g.roads.clear()
        g.ships.clear()
        g.pirate_tile_id = None
        cv = next(
            v.id
            for v in g.board.vertices
            if g.board.is_land_vertex(v.id)
            and any(g.board.edge_kind(e) in ("sea", "coastal") for e in v.edge_ids)
        )
        g.buildings[cv] = (active_id, "settlement")
        g.players[active_id].roads_left = 0
        g.players[active_id].ships_left = 10
        g.phase = Phase.ROAD_BUILDING
        g.road_building_remaining = 1
        g.road_building_return_phase = Phase.MAIN
        self.assertEqual(g.legal_road_edges(active_id), [])
        self.assertTrue(len(g.legal_ship_edges(active_id)) >= 1)
        self.assertTrue(room.tick(now=103.0))
        self.assertEqual(g.phase, Phase.MAIN)
        self.assertEqual(g.players[active_id].ships_left, 9)
        self.assertEqual(len(g.ships), 1)

    # ------------------------------------------------------------------
    # Case 18: Rematch full reset in Seafarers (Fog Islands + config switch)
    # ------------------------------------------------------------------
    def test_18_rematch_full_reset_seafarers(self):
        from catan.room import RoomManager

        mgr = RoomManager()
        room, host = mgr.create_room("Alice", {"mode": "standard"})
        p2, _ = room.join(name="Bob")
        p3, _ = room.join(name="Cara")
        # Switch mode in lobby to seafarers_fog
        room.update_config(host.player_id, {"mode": "seafarers_fog"})
        self.assertEqual(room.config.mode, "seafarers_fog")
        self.assertEqual(room.config.victory_points, 12)
        self.assertEqual(room.max_players, 4)

        room.start_game(host.player_id, seed=202)
        self.assertEqual(room.game_seq, 1)
        g1 = room.game
        _finish_setup(g1)

        # Mutate Seafarers state heavily
        g1.players[host.player_id].bonus_vp = 2
        g1.players[host.player_id].island_bonus_ids.add(1)
        g1.players[host.player_id].ships_left = 10
        sea_edge = next(e.id for e in g1.board.edges if g1.board.edge_kind(e.id) == "sea")
        g1.ships[sea_edge] = host.player_id
        # Reveal a fog tile
        ft = next(t for t in g1.board.tiles if t.is_fog)
        ft.is_fog = False
        ft.terrain = "forest"
        ft.number = 6
        g1._fog_terrain_deck.pop()
        g1._fog_number_deck.pop()
        # End game
        g1.phase = Phase.GAME_OVER
        g1.winner_id = host.player_id
        room.status = "finished"

        # Rematch must cleanly reset all Seafarers state
        room.rematch(host.player_id, seed=303)
        self.assertEqual(room.game_seq, 2)
        self.assertEqual(room.status, "playing")
        g2 = room.game
        self.assertIsNot(g2, g1)
        self.assertEqual(g2.phase, Phase.SETUP_ROUND_1_SETTLEMENT)
        self.assertEqual(g2.ships, {})
        self.assertIsNotNone(g2.pirate_tile_id)
        for pid, p in g2.players.items():
            self.assertEqual(p.ships_left, 15)
            self.assertEqual(p.bonus_vp, 0)
            self.assertEqual(p.island_bonus_ids, set())
        fog_tiles = [t for t in g2.board.tiles if t.is_fog]
        self.assertEqual(len(fog_tiles), 12)
        for t in fog_tiles:
            self.assertEqual(t.terrain, "fog")
            self.assertIsNone(t.number)
        self.assertEqual(len(g2._fog_terrain_deck), 12)
        self.assertEqual(len(g2._fog_number_deck), 8)

    # ------------------------------------------------------------------
    # Case 18b: Room handle_action dispatch for all 7 actions + 2.5s AI pause
    # ------------------------------------------------------------------
    def test_18b_room_action_dispatch_and_ai_pause(self):
        from catan.room import AI_POST_EVENT_PAUSE_SEC, RoomManager

        mgr = RoomManager()
        room, host = mgr.create_room("Alice", {"mode": "seafarers_shores", "ai_count": 2})
        ai_seats = [s for s in room.seats if s.is_ai]
        ai_seat = ai_seats[0]
        ai_seat2 = ai_seats[1]
        room.set_first_player(host.player_id, host.player_id)
        room.start_game(host.player_id, seed=404)
        g = room.game

        # 1. place_setup_ship via handle_action
        coastal_v = next(
            v
            for v in g.legal_settlement_vertices(host.player_id, setup=True)
            if any(g.board.edge_kind(e) in ("sea", "coastal") for e in g.board.vertices[v].edge_ids)
        )
        room.handle_action(host.player_id, "place_setup_settlement", {"vertex_id": coastal_v}, now=10.0)
        ship_e = g.legal_ship_edges(host.player_id, must_connect_vertex=coastal_v)[0]
        room.handle_action(host.player_id, "place_setup_ship", {"edge_id": ship_e}, now=11.0)
        self.assertEqual(g.ships.get(ship_e), host.player_id)

        # Finish remaining setup
        _finish_setup(g)
        g.current_player_index = g.player_order.index(host.player_id)
        g.phase = Phase.MAIN
        g.pirate_tile_id = None

        # 2. build_ship & 3. move_ship via handle_action
        g.players[host.player_id].resources = {"wood": 4, "sheep": 4, "brick": 4, "wheat": 4, "ore": 4}
        next_ship_e = g.legal_ship_edges(host.player_id)[0]
        room.handle_action(host.player_id, "build_ship", {"edge_id": next_ship_e}, now=12.0)
        self.assertEqual(g.ships.get(next_ship_e), host.player_id)

        # Allow moving the earlier setup ship (not built this turn)
        movable = g.legal_movable_ships(host.player_id)
        if movable:
            from_k = next(iter(movable.keys()))
            to_e = movable[from_k][0]
            room.handle_action(
                host.player_id,
                "move_ship",
                {"from_edge_id": int(from_k), "to_edge_id": to_e},
                now=13.0,
            )
            self.assertNotIn(int(from_k), g.ships)
            self.assertEqual(g.ships.get(to_e), host.player_id)

        # 4. place_road_building_ship via handle_action
        g.phase = Phase.ROAD_BUILDING
        g.road_building_remaining = 1
        g.road_building_return_phase = Phase.MAIN
        rb_ship_e = g.legal_ship_edges(host.player_id)[0]
        room.handle_action(host.player_id, "place_road_building_ship", {"edge_id": rb_ship_e}, now=14.0)
        self.assertEqual(g.ships.get(rb_ship_e), host.player_id)
        self.assertEqual(g.phase, Phase.MAIN)

        # 5. move_pirate & 6. steal_resource via handle_action (2 targets -> enters ROBBER_STEAL)
        target_sea_tile = next(
            t
            for t in g.board.tiles
            if t.terrain == "sea"
            and len([eid for eid in t.edge_ids if eid not in g.ships]) >= 2
        )
        free_sea_edges = [eid for eid in target_sea_tile.edge_ids if eid not in g.ships]
        g.ships[free_sea_edges[0]] = ai_seat.player_id
        g.ships[free_sea_edges[1]] = ai_seat2.player_id
        g.players[ai_seat.player_id].resources["wood"] = 2
        g.players[ai_seat2.player_id].resources["brick"] = 2
        g.phase = Phase.ROBBER_MOVE
        g.robber_return_phase = Phase.MAIN
        room.handle_action(host.player_id, "move_pirate", {"tile_id": target_sea_tile.id}, now=15.0)
        self.assertEqual(g.phase, Phase.ROBBER_STEAL)
        room.handle_action(host.player_id, "steal_resource", {"target_id": ai_seat.player_id}, now=16.0)
        self.assertEqual(g.phase, Phase.MAIN)

        # 7. pick_gold_resources via handle_action
        g.phase = Phase.GOLD_PICK
        g.gold_pick_return_phase = Phase.MAIN
        g.pending_gold_picks = {host.player_id: 2}
        room.handle_action(host.player_id, "pick_gold_resources", {"cards": {"wheat": 1, "ore": 1}}, now=17.0)
        self.assertEqual(g.phase, Phase.MAIN)

        # 8. Verify AI_POST_EVENT_PAUSE_SEC (2.5s) on pirate_moved
        g.current_player_index = g.player_order.index(ai_seat.player_id)
        g.phase = Phase.ROBBER_MOVE
        g.robber_return_phase = Phase.MAIN
        orig_lr = g.legal_robber_tiles
        g.legal_robber_tiles = lambda pid: []
        room._next_ai_step_at = 0.0
        now_t = 500.0
        self.assertTrue(room.tick(now=now_t))
        g.legal_robber_tiles = orig_lr
        self.assertAlmostEqual(room._next_ai_step_at, now_t + AI_POST_EVENT_PAUSE_SEC, places=3)

    # ------------------------------------------------------------------
    # Case 20: AI + Human full-game smoke tests (Shores 2/3/4P & Fog 3P)
    # ------------------------------------------------------------------
    def _run_smoke_game(self, mode: str, ai_count: int, seed: int, max_steps: int = 350):
        from catan.room import RoomManager

        mgr = RoomManager()
        room, host = mgr.create_room("Human", {"mode": mode, "ai_count": ai_count})
        self.assertEqual(len(room.seats), 1 + ai_count)
        room.start_game(host.player_id, seed=seed)

        now = 1000.0
        steps = 0
        while steps < max_steps and room.status == "playing":
            steps += 1
            g = room.game
            if g.phase == Phase.GAME_OVER:
                break

            # Handle parallel phases for human if needed
            if g.phase == Phase.DISCARD and host.player_id in g.pending_discards:
                need = g.pending_discards[host.player_id]
                p = g.players[host.player_id]
                pool = [r for r, c in p.resources.items() for _ in range(c)]
                chosen = pool[:need]
                bundle = {}
                for r in chosen:
                    bundle[r] = bundle.get(r, 0) + 1
                room.handle_action(host.player_id, "discard_resources", {"cards": bundle}, now=now)
                continue

            if g.phase == Phase.GOLD_PICK and host.player_id in g.pending_gold_picks:
                need = g.pending_gold_picks[host.player_id]
                bundle = {}
                rem = dict(g.bank)
                for _ in range(need):
                    r = max(RESOURCES, key=lambda x: rem[x])
                    bundle[r] = bundle.get(r, 0) + 1
                    rem[r] -= 1
                room.handle_action(host.player_id, "pick_gold_resources", {"cards": bundle}, now=now)
                continue

            cur = g.current_player_id
            seat = room._find_seat_by_id(cur)
            if seat.is_ai or (g.phase in (Phase.DISCARD, Phase.GOLD_PICK)):
                now += 5.0
                changed = room.tick(now=now)
                self.assertTrue(changed, f"AI stalled in {mode} (ai={ai_count}) at phase={g.phase}")
                # AI must never build more than 2 ships in a single turn
                self.assertLessEqual(len(g.ships_built_this_turn), 2)
            else:
                if g.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
                    v = g.legal_settlement_vertices(cur, setup=True)[0]
                    room.handle_action(cur, "place_setup_settlement", {"vertex_id": v}, now=now)
                elif g.phase in (Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD):
                    re = g.legal_road_edges(cur, must_connect_vertex=g.setup_last_settlement_vertex)
                    if re:
                        room.handle_action(cur, "place_setup_road", {"edge_id": re[0]}, now=now)
                    else:
                        se = g.legal_ship_edges(cur, must_connect_vertex=g.setup_last_settlement_vertex)
                        room.handle_action(cur, "place_setup_ship", {"edge_id": se[0]}, now=now)
                elif g.phase == Phase.PRE_ROLL:
                    room.handle_action(cur, "roll_dice", {}, now=now)
                elif g.phase == Phase.ROBBER_MOVE:
                    rt = g.legal_robber_tiles(cur)
                    if rt:
                        room.handle_action(cur, "move_robber", {"tile_id": rt[0]}, now=now)
                    else:
                        pt = g.legal_pirate_tiles(cur)
                        room.handle_action(cur, "move_pirate", {"tile_id": pt[0]}, now=now)
                elif g.phase == Phase.ROBBER_STEAL:
                    tgts = g.legal_steal_targets(cur)
                    room.handle_action(cur, "steal_resource", {"target_id": tgts[0]}, now=now)
                elif g.phase == Phase.ROAD_BUILDING:
                    re = g.legal_road_edges(cur)
                    if re:
                        room.handle_action(cur, "place_road_building_road", {"edge_id": re[0]}, now=now)
                    else:
                        se = g.legal_ship_edges(cur)
                        room.handle_action(cur, "place_road_building_ship", {"edge_id": se[0]}, now=now)
                elif g.phase == Phase.MAIN:
                    room.handle_action(cur, "end_turn", {}, now=now)

            # Invariant check: bank never negative
            for cnt in g.bank.values():
                self.assertGreaterEqual(cnt, 0)

        # Projection must be cleanly JSON-serializable at end of run
        snap = room.project_for(host.player_id, now=now)
        json.dumps(snap)
        self.assertGreaterEqual(room.game.turn_number, 10)

    def test_20_seafarers_ai_and_human_smoke_games(self):
        self._run_smoke_game("seafarers_shores", ai_count=1, seed=501)
        self._run_smoke_game("seafarers_shores", ai_count=2, seed=502)
        self._run_smoke_game("seafarers_shores", ai_count=3, seed=503)
        self._run_smoke_game("seafarers_fog", ai_count=2, seed=504)


if __name__ == "__main__":
    unittest.main()
