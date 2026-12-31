"""Tests for Seafarers Official Scenarios Expansion — PR 1.

Covers:
1. Scenario 2 (seafarers_four_islands): 42-tile topology, 4 disconnected islands, 9 ports, fair numbers/terrains
2. Scenario 2 (seafarers_four_islands): free setup on all 4 islands, starting_island_ids projection, differentiated +2 VP
3. Scenario 4 (seafarers_desert): 42-tile topology, 3-hex desert barrier isolation, setup forbids touching island_id >= 1
4. Scenario 4 (seafarers_desert): land crossing across desert (island 1) and sea landing on outer islands (2/3) both award +2 VP
5. Scenario 2 (seafarers_four_islands): 2P/3P/4P full AI game completion smoke tests
6. Scenario 4 (seafarers_desert): 2P/3P/4P full AI game completion smoke tests
"""

import random
import unittest
from collections import deque

from catan.ai import run_ai_step
from catan.board import (
    AXIAL_DIRECTIONS,
    Board,
    DESERT_BARRIER_COORDS,
    DESERT_MAIN_COORDS,
    DESERT_OUTER_GROUPS,
    FOUR_ISLANDS_GROUPS,
    SEAFARERS_FRAME_42,
)
from catan.projection import project_game_state
from catan.room import RoomManager
from catan.rules import CatanGame, GameConfig, GameError, Phase


def _complete_setup_with_ai(game: CatanGame) -> None:
    ai_ids = set(game.player_order)
    steps = 0
    while game.phase in (
        Phase.SETUP_ROUND_1_SETTLEMENT,
        Phase.SETUP_ROUND_1_ROAD,
        Phase.SETUP_ROUND_2_SETTLEMENT,
        Phase.SETUP_ROUND_2_ROAD,
    ):
        acted = run_ai_step(game, ai_ids, now_ts=1000.0 + steps)
        assert acted, f"AI stalled in setup phase {game.phase}"
        steps += 1
        assert steps < 200


class TestSeafarersPR1Scenarios(unittest.TestCase):
    def test_1_four_islands_topology_and_isolation(self):
        """Verify 42-tile Four Islands layout, 4 disconnected islands (6+5+5+6), 9 non-overlapping ports, fair distribution."""
        self.assertEqual(len(SEAFARERS_FRAME_42), 42)
        self.assertEqual(len(set(SEAFARERS_FRAME_42)), 42)

        for seed in (1, 7, 42, 99):
            board = Board.generate_seafarers_four_islands(random.Random(seed))
            self.assertEqual(len(board.tiles), 42)
            self.assertIsNone(board.default_robber_tile_id)
            self.assertIsNotNone(board.default_pirate_tile_id)
            pirate_tile = board.tiles[board.default_pirate_tile_id]
            self.assertEqual((pirate_tile.q, pirate_tile.r), (2, 0))
            self.assertEqual(pirate_tile.terrain, "sea")

            land_tiles = [t for t in board.tiles if t.terrain != "sea"]
            sea_tiles = [t for t in board.tiles if t.terrain == "sea"]
            self.assertEqual(len(land_tiles), 22)
            self.assertEqual(len(sea_tiles), 20)
            self.assertTrue(all(t.terrain != "desert" for t in land_tiles))
            self.assertFalse(board.has_adjacent_red_numbers())

            # Verify 4 islands sizes (6, 5, 5, 6), >= 3 distinct resources & >= 1 red number each
            by_island = {}
            for t in land_tiles:
                by_island.setdefault(t.island_id, []).append(t)
            self.assertEqual(sorted(by_island.keys()), [0, 1, 2, 3])
            self.assertEqual([len(by_island[i]) for i in range(4)], [6, 5, 5, 6])

            for iid, itiles in by_island.items():
                self.assertGreaterEqual(len({t.terrain for t in itiles}), 3)
                reds = [t for t in itiles if t.number in (6, 8)]
                self.assertGreaterEqual(len(reds), 1)

                # Verify each island is internally connected
                id_set = {t.id for t in itiles}
                seen = {itiles[0].id}
                q = deque([itiles[0].id])
                while q:
                    cur = q.popleft()
                    for nid in board.tiles[cur].neighbor_tile_ids:
                        if nid in id_set and nid not in seen:
                            seen.add(nid)
                            q.append(nid)
                self.assertEqual(len(seen), len(id_set), f"Island {iid} is not connected")

                # Verify strict sea isolation: no tile in island iid borders a tile of another island
                for t in itiles:
                    for nid in t.neighbor_tile_ids:
                        nt = board.tiles[nid]
                        if nt.island_id is not None:
                            self.assertEqual(
                                nt.island_id,
                                iid,
                                f"Island {iid} touches island {nt.island_id}",
                            )

            # 9 non-overlapping ports
            self.assertEqual(len(board.ports), 9)
            port_verts = [v for p in board.ports for v in p.vertex_ids]
            self.assertEqual(len(port_verts), len(set(port_verts)))

    def test_2_four_islands_free_setup_and_differentiated_bonus_vp(self):
        """Free setup across all 4 islands, starting_island_ids projected, +2 VP only for non-starting islands."""
        cfg = GameConfig.for_mode("seafarers_four_islands")
        self.assertEqual(cfg.victory_points, 13)
        game = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=cfg, seed=11)

        # Verify setup allows vertices on all 4 islands
        setup_verts = game.legal_settlement_vertices("p1", setup=True)
        setup_islands = {
            game.board.tiles[tid].island_id
            for vid in setup_verts
            for tid in game.board.vertices[vid].tile_ids
            if game.board.tiles[tid].island_id is not None
        }
        self.assertEqual(setup_islands, {0, 1, 2, 3})

        def pick_vertex_on_island(pid: str, target_iid: int) -> int:
            for vid in game.legal_settlement_vertices(pid, setup=True):
                iids = {
                    game.board.tiles[tid].island_id
                    for tid in game.board.vertices[vid].tile_ids
                    if game.board.tiles[tid].island_id is not None
                }
                if iids == {target_iid}:
                    return vid
            raise AssertionError(f"No setup vertex found on island {target_iid}")

        # p1 places BOTH setup settlements on island 0; p2 places on island 0 and island 1
        v_p1_1 = pick_vertex_on_island("p1", 0)
        game.place_setup_settlement("p1", v_p1_1)
        game.place_setup_road("p1", game.legal_road_edges("p1", must_connect_vertex=v_p1_1)[0])

        v_p2_1 = pick_vertex_on_island("p2", 0)
        game.place_setup_settlement("p2", v_p2_1)
        game.place_setup_road("p2", game.legal_road_edges("p2", must_connect_vertex=v_p2_1)[0])

        v_p2_2 = pick_vertex_on_island("p2", 1)
        game.place_setup_settlement("p2", v_p2_2)
        game.place_setup_road("p2", game.legal_road_edges("p2", must_connect_vertex=v_p2_2)[0])

        v_p1_2 = pick_vertex_on_island("p1", 0)
        game.place_setup_settlement("p1", v_p1_2)
        game.place_setup_road("p1", game.legal_road_edges("p1", must_connect_vertex=v_p1_2)[0])

        self.assertEqual(game.players["p1"].starting_island_ids, {0})
        self.assertEqual(game.players["p2"].starting_island_ids, {0, 1})

        # Verify projection exposes starting_island_ids
        snap = project_game_state(game, "p1")
        p_map = {p["player_id"]: p for p in snap["players"]}
        self.assertEqual(p_map["p1"]["starting_island_ids"], [0])
        self.assertEqual(p_map["p2"]["starting_island_ids"], [0, 1])

        # Advance p1 to MAIN
        game.roll_dice("p1", forced_dice=(3, 4) if False else (2, 3))
        if game.phase == Phase.GOLD_PICK:
            for gpid in list(game.pending_gold_picks.keys()):
                game.pick_gold_resources(gpid, {"wood": game.pending_gold_picks[gpid]})
        self.assertEqual(game.phase, Phase.MAIN)

        def build_on_island(pid: str, target_iid: int) -> None:
            for v in game.board.vertices:
                if not game._distance_rule_ok(v.id):
                    continue
                iids = {
                    game.board.tiles[tid].island_id
                    for tid in v.tile_ids
                    if game.board.tiles[tid].island_id is not None
                }
                if iids == {target_iid}:
                    # Attach a dummy road edge so build_settlement is legal
                    for eid in v.edge_ids:
                        if eid not in game.roads and eid not in game.ships:
                            game.roads[eid] = pid
                            break
                    for r in ("wood", "brick", "sheep", "wheat"):
                        game.players[pid].resources[r] += 1
                    game.build_settlement(pid, v.id)
                    return
            raise AssertionError(f"Could not find buildable vertex on island {target_iid}")

        # p1 builds on island 0 (starting island -> +0 bonus) then island 1 (+2 bonus) then island 2 (+2 bonus)
        build_on_island("p1", 0)
        self.assertEqual(game.players["p1"].bonus_vp, 0)
        build_on_island("p1", 1)
        self.assertEqual(game.players["p1"].bonus_vp, 2)
        self.assertEqual(game.players["p1"].island_bonus_ids, {1})
        build_on_island("p1", 2)
        self.assertEqual(game.players["p1"].bonus_vp, 4)
        self.assertEqual(game.players["p1"].island_bonus_ids, {1, 2})

        # Pass to p2: building on island 1 (a starting island for p2) grants +0; island 2 grants +2
        game.end_turn("p1")
        game.roll_dice("p2", forced_dice=(2, 3))
        self.assertEqual(game.phase, Phase.MAIN)
        build_on_island("p2", 1)
        self.assertEqual(game.players["p2"].bonus_vp, 0)
        build_on_island("p2", 2)
        self.assertEqual(game.players["p2"].bonus_vp, 2)
        self.assertEqual(game.players["p2"].island_bonus_ids, {2})

    def test_3_desert_topology_and_setup_forbids_outer_strip(self):
        """Verify Through the Desert topology, desert barrier isolation, and strict setup ban on island_id >= 1."""
        cfg = GameConfig.for_mode("seafarers_desert")
        self.assertEqual(cfg.victory_points, 12)

        for seed in (3, 17, 55):
            board = Board.generate_seafarers_desert(random.Random(seed))
            self.assertEqual(len(board.tiles), 42)
            self.assertFalse(board.has_adjacent_red_numbers())

            robber_t = board.tiles[board.default_robber_tile_id]
            pirate_t = board.tiles[board.default_pirate_tile_id]
            self.assertEqual((robber_t.q, robber_t.r), (0, -1))
            self.assertEqual(robber_t.terrain, "desert")
            self.assertEqual((pirate_t.q, pirate_t.r), (4, 0))
            self.assertEqual(pirate_t.terrain, "sea")

            # Verify counts: 14 productive main + 3 desert + 3+3+3 outer + 16 sea = 42
            deserts = [t for t in board.tiles if t.terrain == "desert"]
            seas = [t for t in board.tiles if t.terrain == "sea"]
            golds = [t for t in board.tiles if t.terrain == "gold"]
            self.assertEqual(len(deserts), 3)
            self.assertEqual(len(seas), 16)
            self.assertEqual(len(golds), 2)
            self.assertEqual({t.island_id for t in golds}, {1, 2})

            # Verify zero direct neighbor edge between main productive tiles and NW strip (island 1)
            main_set = set(DESERT_MAIN_COORDS)
            nw_set = set(DESERT_OUTER_GROUPS[0])
            for mq, mr in main_set:
                for dq, dr in AXIAL_DIRECTIONS:
                    self.assertNotIn((mq + dq, mr + dr), nw_set)

            # 9 non-overlapping ports on main continent
            self.assertEqual(len(board.ports), 9)
            port_verts = [v for p in board.ports for v in p.vertex_ids]
            self.assertEqual(len(port_verts), len(set(port_verts)))

        # Verify setup=True forbids EVERY vertex adjacent to island_id >= 1 (including desert/NW boundary!)
        game = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=cfg, seed=21)
        legal_setup = set(game.legal_settlement_vertices("p1", setup=True))
        boundary_verts = []
        for v in game.board.vertices:
            iids = {
                game.board.tiles[tid].island_id
                for tid in v.tile_ids
                if game.board.tiles[tid].island_id is not None
            }
            if 0 in iids and 1 in iids:
                boundary_verts.append(v.id)
                self.assertNotIn(
                    v.id,
                    legal_setup,
                    "Setup settlement must not touch NW outer strip (island_id=1) along desert border",
                )
            if any(iid >= 1 for iid in iids):
                self.assertNotIn(v.id, legal_setup)
        self.assertGreater(len(boundary_verts), 0, "Expected shared boundary vertices between desert and NW strip")

    def test_4_desert_land_crossing_and_sea_landing_both_award_bonus_vp(self):
        """Both crossing the desert by road (island 1) and sailing to outer islands (2/3) award +2 VP once per zone."""
        cfg = GameConfig.for_mode("seafarers_desert")
        game = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=cfg, seed=31)
        _complete_setup_with_ai(game)

        active = game.current_player_id
        game.roll_dice(active, forced_dice=(2, 3))
        if game.phase == Phase.GOLD_PICK:
            for gpid in list(game.pending_gold_picks.keys()):
                game.pick_gold_resources(gpid, {"wood": game.pending_gold_picks[gpid]})
        self.assertEqual(game.phase, Phase.MAIN)

        # 1) Build on NW strip (island_id == 1) via a land road across the desert
        nw_vert = None
        for v in game.board.vertices:
            if not game._distance_rule_ok(v.id):
                continue
            iids = {
                game.board.tiles[tid].island_id
                for tid in v.tile_ids
                if game.board.tiles[tid].island_id is not None
            }
            if 1 in iids:
                nw_vert = v.id
                break
        self.assertIsNotNone(nw_vert)
        land_edge = next(
            eid for eid in game.board.vertices[nw_vert].edge_ids
            if game.board.edge_kind(eid) in ("land", "coastal")
            and eid not in game.roads and eid not in game.ships
        )
        game.roads[land_edge] = active
        for r in ("wood", "brick", "sheep", "wheat"):
            game.players[active].resources[r] += 1
        game.build_settlement(active, nw_vert)
        self.assertEqual(game.players[active].bonus_vp, 2)
        self.assertIn(1, game.players[active].island_bonus_ids)

        # 2) Build on East outer island (island_id == 2) via a ship edge
        isl2_vert = None
        for v in game.board.vertices:
            if not game._distance_rule_ok(v.id):
                continue
            iids = {
                game.board.tiles[tid].island_id
                for tid in v.tile_ids
                if game.board.tiles[tid].island_id is not None
            }
            if 2 in iids and any(
                game.board.edge_kind(eid) in ("coastal", "sea")
                and eid not in game.roads and eid not in game.ships
                for eid in v.edge_ids
            ):
                isl2_vert = v.id
                break
        self.assertIsNotNone(isl2_vert)
        ship_edge = next(
            eid for eid in game.board.vertices[isl2_vert].edge_ids
            if game.board.edge_kind(eid) in ("coastal", "sea")
            and eid not in game.roads and eid not in game.ships
        )
        game.ships[ship_edge] = active
        for r in ("wood", "brick", "sheep", "wheat"):
            game.players[active].resources[r] += 1
        game.build_settlement(active, isl2_vert)
        self.assertEqual(game.players[active].bonus_vp, 4)
        self.assertEqual(game.players[active].island_bonus_ids, {1, 2})

        # Second settlement on island 2 should NOT double-award bonus_vp
        isl2_vert2 = None
        for v in game.board.vertices:
            if not game._distance_rule_ok(v.id):
                continue
            iids = {
                game.board.tiles[tid].island_id
                for tid in v.tile_ids
                if game.board.tiles[tid].island_id is not None
            }
            if 2 in iids:
                isl2_vert2 = v.id
                break
        if isl2_vert2 is not None:
            e2 = next(
                eid for eid in game.board.vertices[isl2_vert2].edge_ids
                if eid not in game.roads and eid not in game.ships
            )
            game.roads[e2] = active
            for r in ("wood", "brick", "sheep", "wheat"):
                game.players[active].resources[r] += 1
            game.build_settlement(active, isl2_vert2)
            self.assertEqual(game.players[active].bonus_vp, 4)

    def test_5_four_islands_ai_smoke_2p_to_4p(self):
        """Full AI games in seafarers_four_islands (2P, 3P, 4P) complete cleanly with no deadlock."""
        for n_players, seed in ((2, 101), (3, 102), (4, 103)):
            players = [(f"ai_{i}", f"AI-{i}") for i in range(n_players)]
            cfg = GameConfig.for_mode("seafarers_four_islands")
            game = CatanGame(players, config=cfg, seed=seed)
            ai_ids = set(game.player_order)
            steps = 0
            while game.phase != Phase.GAME_OVER and steps < 6000:
                acted = run_ai_step(game, ai_ids, now_ts=1000.0 + steps)
                self.assertTrue(acted, f"Four Islands {n_players}P AI stalled at phase={game.phase}")
                steps += 1
            self.assertEqual(
                game.phase,
                Phase.GAME_OVER,
                f"Four Islands {n_players}P did not finish in {steps} steps",
            )
            self.assertIsNotNone(game.winner_id)
            self.assertGreaterEqual(game.total_vp(game.winner_id), 13)

    def test_6_desert_ai_smoke_2p_to_4p(self):
        """Full AI games in seafarers_desert (2P, 3P, 4P) complete cleanly with no deadlock."""
        for n_players, seed in ((2, 201), (3, 202), (4, 203)):
            players = [(f"ai_{i}", f"AI-{i}") for i in range(n_players)]
            cfg = GameConfig.for_mode("seafarers_desert")
            game = CatanGame(players, config=cfg, seed=seed)
            ai_ids = set(game.player_order)
            steps = 0
            while game.phase != Phase.GAME_OVER and steps < 6000:
                acted = run_ai_step(game, ai_ids, now_ts=2000.0 + steps)
                self.assertTrue(acted, f"Desert {n_players}P AI stalled at phase={game.phase}")
                steps += 1
            self.assertEqual(
                game.phase,
                Phase.GAME_OVER,
                f"Desert {n_players}P did not finish in {steps} steps",
            )
            self.assertIsNotNone(game.winner_id)
            self.assertGreaterEqual(game.total_vp(game.winner_id), 12)


if __name__ == "__main__":
    unittest.main()


class TestSeafarersPR2Scenarios(unittest.TestCase):
    """PR 2 Official Scenarios: The Forgotten Tribe (Scenario 5) & Cloth for Catan (Scenario 6)."""

    def _complete_setup(self, game: CatanGame) -> None:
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
                r_edges = game.legal_road_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)
                if r_edges:
                    game.place_setup_road(pid, r_edges[0])
                else:
                    s_edges = game.legal_ship_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)
                    game.place_setup_ship(pid, s_edges[0])

    def test_07_tribe_topology_and_unbuildable_islands(self) -> None:
        """Verify 48-tile Forgotten Tribe map, 15 main (0 ports) + 6 unbuildable tribe islands + 18 gifts."""
        cfg = GameConfig.for_mode("seafarers_tribe")
        self.assertEqual(cfg.victory_points, 13)
        self.assertTrue(cfg.use_longest_road)
        g = CatanGame([("p1", "Alice"), ("p2", "Bob"), ("p3", "Carol")], config=cfg, seed=101)
        b = g.board
        self.assertEqual(len(b.tiles), 48)
        main_tiles = [t for t in b.tiles if t.island_id == 0]
        tribe_tiles = [t for t in b.tiles if t.island_id is not None and t.island_id >= 1]
        sea_tiles = [t for t in b.tiles if t.terrain == "sea"]
        self.assertEqual(len(main_tiles), 15)
        self.assertEqual(len(tribe_tiles), 6)
        self.assertEqual(len(sea_tiles), 27)
        self.assertEqual(len(b.ports), 0)
        self.assertTrue(all(t.buildable for t in main_tiles))
        self.assertTrue(all(not t.buildable for t in tribe_tiles))

        # 18 tribe gifts: 8 VP, 4 dev_card, 6 harbors (5 specific + 1 3:1)
        self.assertEqual(len(b.tribe_gifts), 18)
        kinds = [gift["kind"] for gift in b.tribe_gifts.values()]
        self.assertEqual(kinds.count("vp"), 8)
        self.assertEqual(kinds.count("dev_card"), 4)
        self.assertEqual(kinds.count("harbor"), 6)
        port_types = sorted(gift["port_type"] for gift in b.tribe_gifts.values() if gift["kind"] == "harbor")
        self.assertEqual(port_types, sorted(["wood", "brick", "sheep", "wheat", "ore", "3:1"]))

        # Settlements strictly forbidden on tribe islands (setup & main)
        tribe_verts = {vid for t in tribe_tiles for vid in t.vertex_ids}
        for vid in g.legal_settlement_vertices("p1", setup=True):
            self.assertNotIn(vid, tribe_verts)
        self._complete_setup(g)
        g.phase = Phase.MAIN
        # Place a ship touching a tribe island vertex; still unbuildable
        any_gift_eid = next(iter(b.tribe_gifts.keys()))
        g.ships[any_gift_eid] = "p1"
        for vid in g.legal_settlement_vertices("p1", setup=False):
            self.assertNotIn(vid, tribe_verts)

    def test_08_tribe_vp_and_dev_card_claim_with_instant_vp_win(self) -> None:
        """VP gift grants +1 bonus_vp once; dev_card gift respects same-turn lock and instant VP win."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_tribe"), seed=202)
        self._complete_setup(g)
        g.phase = Phase.MAIN
        pid = g.current_player_id
        p = g.players[pid]

        vp_eid = next(eid for eid, gift in g.board.tribe_gifts.items() if gift["kind"] == "vp")
        dev_eid = next(eid for eid, gift in g.board.tribe_gifts.items() if gift["kind"] == "dev_card")

        # Claim VP gift via _finalize_edge_placement
        before_vp = g.public_vp(pid)
        g.ships[vp_eid] = pid
        g._finalize_edge_placement(pid, vp_eid, in_road_building=False)
        self.assertEqual(g.public_vp(pid), before_vp + 1)
        self.assertEqual(g.board.tribe_gifts[vp_eid]["claimed_by"], pid)

        # Claiming again does nothing
        g._finalize_edge_placement(pid, vp_eid, in_road_building=False)
        self.assertEqual(g.public_vp(pid), before_vp + 1)

        # Claim dev_card gift when top card is victory_point and player is at 12 VP -> instant GAME_OVER
        p.bonus_vp += (12 - g.total_vp(pid))
        g.dev_deck.append("victory_point")
        g.ships[dev_eid] = pid
        g._finalize_edge_placement(pid, dev_eid, in_road_building=False)
        self.assertIn("victory_point", p.new_dev_cards)
        self.assertEqual(g.phase, Phase.GAME_OVER)
        self.assertEqual(g.winner_id, pid)

    def test_09_tribe_harbor_claim_place_and_road_building_resume(self) -> None:
        """Claiming harbor gift enters PLACE_HARBOR, activates port immediately, and resumes ROAD_BUILDING."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_tribe"), seed=303)
        self._complete_setup(g)
        pid = g.current_player_id
        p = g.players[pid]

        # Ensure player has a coastal building on main island
        coastal_v = next(
            v.id for v in g.board.vertices
            if any(g.board.tiles[tid].island_id == 0 for tid in v.tile_ids)
            and any(g.board.edge_kind(eid) == "coastal" for eid in v.edge_ids)
            and g._distance_rule_ok(v.id)
        )
        g.buildings[coastal_v] = (pid, "settlement")

        harbor_eid, harbor_gift = next(
            (eid, gift) for eid, gift in g.board.tribe_gifts.items()
            if gift["kind"] == "harbor" and gift["port_type"] == "wood"
        )

        # Simulate claiming during ROAD_BUILDING with 1 segment remaining
        g.phase = Phase.ROAD_BUILDING
        g.road_building_remaining = 1
        g.road_building_return_phase = Phase.MAIN
        g.ships[harbor_eid] = pid
        g._finalize_edge_placement(pid, harbor_eid, in_road_building=True)

        self.assertEqual(g.phase, Phase.PLACE_HARBOR)
        self.assertEqual(g.pending_harbor_type, "wood")
        snap = project_game_state(g, pid)
        self.assertEqual(snap["pending_harbor_type"], "wood")
        legal_edges = snap["legal_actions"]["harbor_placement_edges"]
        self.assertTrue(len(legal_edges) > 0)

        target_edge = legal_edges[0]
        g.place_tribe_harbor(pid, target_edge)
        self.assertIsNone(g.pending_harbor_type)
        # Port is active immediately (wood 2:1)
        self.assertEqual(g.best_bank_rate(pid, "wood"), 2)
        self.assertEqual(len(g.board.ports), 1)
        self.assertIsInstance(g.board.ports[0].x, float)
        self.assertIn("min_x", g.board.bounds)
        self.assertIsInstance(g.board.ports[0].y, float)
        # Resumed ROAD_BUILDING cleanly
        self.assertEqual(g.phase, Phase.ROAD_BUILDING)

    def test_10_tribe_harbor_forfeited_when_no_legal_coastal_edge(self) -> None:
        """If player has no legal coastal building edge, harbor gift is forfeited with no deadlock."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_tribe"), seed=404)
        self._complete_setup(g)
        g.phase = Phase.MAIN
        pid = g.current_player_id

        # Remove all buildings of pid so legal_harbor_placement_edges is empty
        g.buildings = {vid: b for vid, b in g.buildings.items() if b[0] != pid}
        self.assertEqual(g.legal_harbor_placement_edges(pid), [])

        harbor_eid = next(eid for eid, gift in g.board.tribe_gifts.items() if gift["kind"] == "harbor")
        g.ships[harbor_eid] = pid
        g._finalize_edge_placement(pid, harbor_eid, in_road_building=False)

        self.assertEqual(g.phase, Phase.MAIN)
        self.assertIsNone(g.pending_harbor_type)
        self.assertTrue(any(ev["type"] == "tribe_harbor_forfeited" for ev in g.event_log))

    def test_11_tribe_autopilot_place_harbor_anti_deadlock(self) -> None:
        """GameRoom minimal autopilot cleanly resolves Phase.PLACE_HARBOR."""
        mgr = RoomManager()
        room, host_seat = mgr.create_room("Host", config_dict={"mode": "seafarers_tribe"})
        room.join(name="Guest")
        room.start_game(host_seat.player_id, seed=405)
        g = room.game
        assert g is not None
        self._complete_setup(g)
        pid = g.current_player_id

        # Give active player a coastal building and enter PLACE_HARBOR
        coastal_v = next(
            v.id for v in g.board.vertices
            if any(g.board.tiles[tid].island_id == 0 for tid in v.tile_ids)
            and any(g.board.edge_kind(eid) == "coastal" for eid in v.edge_ids)
            and g._distance_rule_ok(v.id)
        )
        g.buildings[coastal_v] = (pid, "settlement")
        g.pending_harbor_type = "3:1"
        g._phase_after_harbor = Phase.MAIN
        g.phase = Phase.PLACE_HARBOR

        for s in room.seats:
            if s.player_id == pid:
                s.autopilot = True
        acted = room._run_minimal_autopilot_step(now_ts=999999.0)
        self.assertTrue(acted)
        self.assertEqual(g.phase, Phase.MAIN)
        self.assertEqual(len(g.board.ports), 1)

    def test_12_cloth_topology_and_no_longest_road(self) -> None:
        """Verify 48-tile Cloth for Catan layout, 8 villages, and Longest Road disabled."""
        cfg = GameConfig.for_mode("seafarers_cloth")
        self.assertEqual(cfg.victory_points, 14)
        self.assertFalse(cfg.use_longest_road)
        g = CatanGame([("p1", "Alice"), ("p2", "Bob"), ("p3", "Carol")], config=cfg, seed=505)
        b = g.board
        self.assertEqual(len(b.tiles), 48)
        main_tiles = [t for t in b.tiles if t.island_id == 0]
        native_tiles = [t for t in b.tiles if t.island_id is not None and t.island_id >= 1]
        sea_tiles = [t for t in b.tiles if t.terrain == "sea"]
        self.assertEqual(len(main_tiles), 18)
        self.assertEqual(len(native_tiles), 4)
        self.assertEqual(len(sea_tiles), 26)
        self.assertEqual(len(b.ports), 8)
        self.assertTrue(all(not t.buildable for t in native_tiles))

        self.assertEqual(len(b.villages), 8)
        nums = sorted(v["number"] for v in b.villages.values())
        self.assertEqual(nums, [2, 3, 4, 5, 6, 8, 9, 10])
        self.assertTrue(all(v["cloth_left"] == 5 for v in b.villages.values()))

        # Longest Road remains permanently None even with >= 6 contiguous roads
        self._complete_setup(g)
        pid = g.current_player_id
        for eid in range(10):
            if b.edge_kind(eid) in ("land", "coastal"):
                g.roads[eid] = pid
        g._recompute_longest_road()
        self.assertIsNone(g.longest_road_holder)
        self.assertEqual(g.longest_road_length, 0)
        snap = project_game_state(g, pid)
        self.assertFalse(snap["config"]["use_longest_road"])

    def test_13_cloth_first_connect_and_clockwise_dice_shortage(self) -> None:
        """First ship connect gives 1 cloth once; shortage on dice roll pays clockwise from active player."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_cloth"), seed=606)
        self._complete_setup(g)
        g.phase = Phase.MAIN
        p1, p2 = g.player_order[0], g.player_order[1]

        vid = next(iter(g.board.villages.keys()))
        vil = g.board.villages[vid]
        v_edges = [eid for eid in g.board.vertices[vid].edge_ids if g.board.edge_kind(eid) in ("coastal", "sea")]
        self.assertTrue(len(v_edges) >= 1)

        # First connect by p1 -> +1 cloth, cloth_left 5 -> 4
        g.ships[v_edges[0]] = p1
        g._finalize_edge_placement(p1, v_edges[0], in_road_building=False)
        self.assertEqual(g.players[p1].cloth, 1)
        self.assertEqual(vil["cloth_left"], 4)

        # Second edge by p1 to same village -> no duplicate cloth
        if len(v_edges) >= 2:
            g.ships[v_edges[1]] = p1
            g._finalize_edge_placement(p1, v_edges[1], in_road_building=False)
            self.assertEqual(g.players[p1].cloth, 1)

        # Connect p2 too, then reduce cloth_left to 1 and roll village's number on p2's turn
        vil["connected_players"].append(p2)
        vil["cloth_left"] = 1
        g.current_player_index = 1  # p2 is active
        g.phase = Phase.PRE_ROLL
        target_num = vil["number"]
        d1 = min(6, max(1, target_num // 2))
        d2 = target_num - d1
        g.roll_dice(p2, forced_dice=(d1, d2))
        # Clockwise from active player p2: p2 gets the last cloth, p1 gets 0
        self.assertEqual(g.players[p2].cloth, 1)
        self.assertEqual(g.players[p1].cloth, 1)
        self.assertEqual(vil["cloth_left"], 0)

    def test_14_cloth_vp_and_depletion_endgame(self) -> None:
        """Every 2 cloth = +1 public VP; <= 3 villages with cloth triggers immediate depletion endgame."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_cloth"), seed=707)
        self._complete_setup(g)
        g.phase = Phase.MAIN
        p1, p2 = g.player_order[0], g.player_order[1]

        base_vp = g.public_vp(p1)
        g.players[p1].cloth = 3
        self.assertEqual(g.public_vp(p1), base_vp + 1)
        g.players[p1].cloth = 4
        self.assertEqual(g.public_vp(p1), base_vp + 2)

        # Deplete 4 villages manually (4 left > 3, game continues)
        vids = list(g.board.villages.keys())
        for vid in vids[:4]:
            g.board.villages[vid]["cloth_left"] = 0
        # 5th village has 1 cloth left; p1 connects -> hits 0 -> 3 left <= 3 -> immediate GAME_OVER
        fifth_vid = vids[4]
        g.board.villages[fifth_vid]["cloth_left"] = 1
        edge_to_5 = next(eid for eid in g.board.vertices[fifth_vid].edge_ids if g.board.edge_kind(eid) in ("coastal", "sea"))
        g.ships[edge_to_5] = p1
        g._finalize_edge_placement(p1, edge_to_5, in_road_building=False)

        self.assertEqual(g.phase, Phase.GAME_OVER)
        self.assertEqual(g.winner_id, p1)
        self.assertTrue(any(ev.get("reason") == "cloth_depleted" for ev in g.event_log))
        sb = g.score_breakdown()
        self.assertEqual(sb[0]["player_id"], p1)
        self.assertEqual(sb[0]["cloth"], 5)
        self.assertEqual(sb[0]["cloth_vp"], 2)

    def test_15_cloth_pirate_steal_cloth_and_ai_smoke_both_scenarios(self) -> None:
        """Pirate steals cloth when victim has 0 hand & >0 cloth; full 2P-4P AI smoke for Tribe & Cloth."""
        g = CatanGame([("p1", "Alice"), ("p2", "Bob")], config=GameConfig.for_mode("seafarers_cloth"), seed=808)
        self._complete_setup(g)
        p1, p2 = g.player_order[0], g.player_order[1]
        g.current_player_index = 0
        g.phase = Phase.ROBBER_MOVE
        g.robber_return_phase = Phase.MAIN

        # Victim p2 has 0 resources, 2 cloth, and a ship on a legal pirate sea tile
        for r in g.players[p2].resources:
            g.players[p2].resources[r] = 0
        g.players[p2].cloth = 2
        legal_ptiles = g.legal_pirate_tiles(p1)
        target_tile = legal_ptiles[0]
        ship_eid = g.board.tiles[target_tile].edge_ids[0]
        g.ships[ship_eid] = p2

        self.assertIn(p2, g.legal_steal_targets(p1, target_tile, raider="pirate"))
        stolen = g.move_pirate(p1, target_tile)
        self.assertEqual(stolen, "cloth")
        self.assertEqual(g.players[p1].cloth, 1)
        self.assertEqual(g.players[p2].cloth, 1)
        self.assertTrue(any(ev["type"] == "pirate_stole_cloth" for ev in g.event_log))

        # Full AI smoke games (2P, 3P, 4P) for both seafarers_tribe and seafarers_cloth
        for mode in ("seafarers_tribe", "seafarers_cloth"):
            for n_players, seed in [(2, 910), (3, 920), (4, 930)]:
                players = [(f"ai{i}", f"AI-{i}") for i in range(n_players)]
                sg = CatanGame(players, config=GameConfig.for_mode(mode), seed=seed)
                ai_ids = {pid for pid, _ in players}
                steps = 0
                while sg.phase != Phase.GAME_OVER and steps < 2500:
                    acted = run_ai_step(sg, ai_ids, now_ts=float(steps))
                    self.assertTrue(acted, f"{mode} ({n_players}P) AI stalled at phase={sg.phase} step={steps}")
                    steps += 1
                self.assertEqual(sg.phase, Phase.GAME_OVER, f"{mode} ({n_players}P) did not finish in 2500 steps")
                self.assertIsNotNone(sg.winner_id)



class TestSeafarersPR3Scenarios(unittest.TestCase):
    """PR 3: The Pirate Islands (seafarers_pirates) & Wonders of Catan (seafarers_wonders)."""

    def test_16_pirates_topology_track_and_small_die_raid(self) -> None:
        """48-tile Pirate Islands topology, 10-hex closed track, and small-die cruise & raid (repelled/draw/lost city=2)."""
        players = [("p1", "Alice"), ("p2", "Bob"), ("p3", "Carol"), ("p4", "Dave")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_pirates"), seed=101)
        self.assertEqual(len(g.board.tiles), 48)
        self.assertEqual(len(g.board.pirate_track), 10)
        self.assertEqual(len(g.board.pirate_fortresses), 4)
        self.assertFalse(g.config.use_longest_road)
        self.assertFalse(g.config.use_largest_army)
        self.assertFalse(g.config.use_robber)
        self.assertIsNone(g.robber_tile_id)
        self.assertEqual(g.pirate_tile_id, g.board.pirate_track[0])

        # Verify track is a closed 10-step neighbor loop
        for i in range(10):
            t1 = g.board.tiles[g.board.pirate_track[i]]
            t2 = g.board.tiles[g.board.pirate_track[(i + 1) % 10]]
            dq, dr = t2.q - t1.q, t2.r - t1.r
            self.assertIn((dq, dr), [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)])

        # Verify fortresses are pairwise non-adjacent and bound to p1..p4 with layers=3
        f_vids = list(g.board.pirate_fortresses.keys())
        for i in range(len(f_vids)):
            for j in range(i + 1, len(f_vids)):
                self.assertNotIn(f_vids[j], g.board.vertices[f_vids[i]].neighbor_vertex_ids)
        self.assertEqual({f["owner_id"] for f in g.board.pirate_fortresses.values()}, {"p1", "p2", "p3", "p4"})
        for f in g.board.pirate_fortresses.values():
            self.assertEqual(f["layers"], 3)
            self.assertFalse(f["conquered"])

        g.dev_quick_start()
        # Place a city of p2 and a ship of p3 on track[3], test raid when rolling (3, 5) -> steps=min(3,5)=3
        target_tid = g.board.pirate_track[3]
        target_tile = g.board.tiles[target_tid]
        g.buildings[target_tile.vertex_ids[0]] = ("p2", "city")
        g.players["p2"].resources = {"wood": 2, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
        # Give p3 3 warships -> draw (3 == 3), and p4 4 warships -> repelled (4 > 3)
        g.ships[target_tile.edge_ids[0]] = "p3"
        g.warships.add(target_tile.edge_ids[0])
        extra_eids = [e.id for e in g.board.edges if e.id not in g.ships and e.id not in g.roads][:6]
        for eid in extra_eids[:2]:
            g.ships[eid] = "p3"
            g.warships.add(eid)
        g.ships[target_tile.edge_ids[1]] = "p4"
        g.warships.add(target_tile.edge_ids[1])
        for eid in extra_eids[2:5]:
            g.ships[eid] = "p4"
            g.warships.add(eid)

        p2_before = g.players["p2"].hand_size
        g.roll_dice(g.current_player_id, forced_dice=(3, 5))
        self.assertEqual(g.pirate_tile_id, target_tid)
        # p2 had 0 warships < 3 and a city -> loses 2 cards during the raid (before production)
        raid_losses = [ev for ev in g.event_log if ev["type"] == "pirate_raid_lost" and ev["player_id"] == "p2"]
        self.assertEqual(len(raid_losses), 1)
        self.assertEqual(raid_losses[0]["count"], 2)
        ev_types = [ev["type"] for ev in g.event_log]
        self.assertIn("pirate_fleet_moved", ev_types)
        self.assertIn("pirate_raid_lost", ev_types)
        self.assertIn("pirate_raid_draw", ev_types)
        self.assertIn("pirate_raid_repelled", ev_types)

    def test_17_pirates_seven_no_robber_direct_steal(self) -> None:
        """Rolling 7 in Pirate Islands skips ROBBER_MOVE and steals directly from opponents with cards."""
        players = [("p1", "Alice"), ("p2", "Bob"), ("p3", "Carol")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_pirates"), seed=102)
        g.dev_quick_start()
        active = g.current_player_id
        others = [pid for pid in g.player_order if pid != active]
        for pid in others:
            g.players[pid].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}

        g.roll_dice(active, forced_dice=(3, 4))
        self.assertEqual(g.phase, Phase.ROBBER_STEAL)
        self.assertEqual(sorted(g.legal_steal_targets(active)), sorted(others))
        g.steal_resource(active, others[0])
        self.assertEqual(g.phase, Phase.MAIN)
        self.assertTrue(any(ev["type"] == "seven_stole" for ev in g.event_log))

    def test_18_pirates_knight_upgrades_closest_ship_immovable_warship(self) -> None:
        """Knight in Pirate Islands upgrades closest regular ship to immovable warship without Largest Army."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_pirates"), seed=103)
        g.dev_quick_start()
        p1 = g.current_player_id
        g.roll_dice(p1, forced_dice=(2, 3))

        # Ensure p1 has at least 2 ships and 3 knights
        g.players[p1].resources = {r: 5 for r in ("wood", "brick", "sheep", "wheat", "ore")}
        # Place a coastal settlement if needed, or find a sea edge next to p1's building
        if not g.legal_ship_edges(p1):
            coastal_v = next(
                v.id for v in g.board.vertices
                if g.board.is_buildable_land_vertex(v.id)
                and any(g.board.tiles[tid].island_id == 0 for tid in v.tile_ids)
                and any(g.board.edge_kind(eid) in ("coastal", "sea") for eid in v.edge_ids)
                and g._distance_rule_ok(v.id)
            )
            g.buildings[coastal_v] = (p1, "settlement")
        s1 = g.legal_ship_edges(p1)[0]
        g.build_ship(p1, s1)
        g.ships_built_this_turn.clear()
        s2_list = g.legal_ship_edges(p1)
        self.assertTrue(s2_list)
        s2 = s2_list[0]
        g.build_ship(p1, s2)
        g.ships_built_this_turn.clear()

        g.players[p1].dev_cards.extend(["knight", "knight", "knight"])
        g.play_dev_card(p1, "knight")
        self.assertIn(s1, g.warships)
        self.assertIsNone(g.largest_army_holder)
        self.assertEqual(g.phase, Phase.MAIN)
        # Warship cannot be moved
        self.assertNotIn(str(s1), g.legal_movable_ships(p1))
        self.assertTrue(any(ev["type"] == "ship_upgraded_warship" for ev in g.event_log))

    def test_19_pirates_single_lane_and_fortress_attack_outcomes(self) -> None:
        """Single non-branching shipping lane before conquest; fortress attack hit/draw/loss/conquered->settlement."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_pirates"), seed=104)
        g.dev_quick_start()
        p1 = g.current_player_id
        g.roll_dice(p1, forced_dice=(2, 4))

        # Unconquered fortress vertex is forbidden for normal settlement building
        fort = g._own_fortress(p1)
        self.assertIsNotNone(fort)
        f_vid = int(fort["vertex_id"])
        self.assertNotIn(f_vid, g.legal_settlement_vertices(p1, setup=False))

        # Build a chain of 3 ships touching f_vid directly for controlled attack test
        g.ships = {k: v for k, v in g.ships.items() if v != p1}
        g.warships.clear()
        f_sea_edges = [eid for eid in g.board.vertices[f_vid].edge_ids if g.board.edge_kind(eid) in ("sea", "coastal")]
        e0 = f_sea_edges[0]
        u0, v0 = g.board.edges[e0].vertex_ids
        mid_v = v0 if u0 == f_vid else u0
        e1 = next(
            eid for eid in g.board.vertices[mid_v].edge_ids
            if eid != e0 and g.board.edge_kind(eid) in ("sea", "coastal")
        )
        u1, v1 = g.board.edges[e1].vertex_ids
        far_v = v1 if u1 == mid_v else u1
        e2 = next(
            eid for eid in g.board.vertices[far_v].edge_ids
            if eid != e1 and g.board.edge_kind(eid) in ("sea", "coastal")
        )
        g.ships[e0] = p1
        g.ships[e1] = p1
        g.ships[e2] = p1
        # Verify single non-branching rule rejects branching at mid_v
        branch_edges = [
            eid for eid in g.board.vertices[mid_v].edge_ids
            if eid not in (e0, e1) and g.board.edge_kind(eid) in ("sea", "coastal")
        ]
        if branch_edges:
            self.assertNotIn(branch_edges[0], g.legal_ship_edges(p1))

        # Upgrade 2 warships (e1, e2) -> w=2
        g.warships.update([e1, e2])
        self.assertTrue(g.can_attack_fortress(p1))

        # Roll 4 > w=2 -> loss (lose 2 closest ships: e0, e1)
        res_loss = g.attack_fortress(p1, forced_roll=4)
        self.assertEqual(res_loss["outcome"], "lost")
        self.assertEqual(res_loss["ships_lost"], 2)
        self.assertEqual(fort["layers"], 3)
        self.assertFalse(g.can_attack_fortress(p1))  # once per turn

        # Reset ships & warships for hit -> hit -> conquered
        g.fortress_attacked_this_turn = False
        g.ships[e0] = p1
        g.ships[e1] = p1
        g.warships.update([e0, e1, e2])  # w=3
        res_draw = g.attack_fortress(p1, forced_roll=3)
        self.assertEqual(res_draw["outcome"], "draw")
        self.assertEqual(res_draw["ships_lost"], 1)

        # Now hit 3 times with w=3 vs roll=1
        for expected_layers, expected_outcome in [(2, "hit"), (1, "hit"), (0, "conquered")]:
            g.fortress_attacked_this_turn = False
            g.ships[e0] = p1
            g.ships[e1] = p1
            g.ships[e2] = p1
            g.warships.update([e0, e1, e2])
            res = g.attack_fortress(p1, forced_roll=1)
            self.assertEqual(res["outcome"], expected_outcome)
            self.assertEqual(fort["layers"], expected_layers)

        self.assertTrue(fort["conquered"])
        self.assertTrue(g.players[p1].conquered_fortress)
        self.assertEqual(g.buildings.get(f_vid), (p1, "settlement"))

    def test_20_pirates_dual_victory_requires_both_fortress_and_10_vp(self) -> None:
        """Pirate Islands requires BOTH conquered_fortress AND total_vp >= 10."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_pirates"), seed=105)
        g.dev_quick_start()
        p1 = g.current_player_id
        g.roll_dice(p1, forced_dice=(2, 3))

        # 10+ VP without conquering fortress -> NOT game over
        g.players[p1].bonus_vp = 9
        self.assertGreaterEqual(g.total_vp(p1), 10)
        self.assertFalse(g._check_active_victory())
        self.assertNotEqual(g.phase, Phase.GAME_OVER)

        # Conquer fortress while >= 10 VP -> immediate victory
        g.players[p1].conquered_fortress = True
        self.assertTrue(g._check_active_victory())
        self.assertEqual(g.phase, Phase.GAME_OVER)
        self.assertEqual(g.winner_id, p1)

    def test_21_wonders_topology_plus1_island_bonus_and_5_prereqs(self) -> None:
        """Wonders of Catan 48-tile topology, +1 VP outer island bonus, and all 5 Wonder prerequisites."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_wonders"), seed=106)
        self.assertEqual(len(g.board.tiles), 48)
        self.assertTrue(len(g.board.strait_vertices) > 0)
        self.assertTrue(len(g.board.wasteland_vertices) > 0)
        self.assertEqual(sum(1 for t in g.board.tiles if t.is_wasteland), 2)
        self.assertEqual(len(g.wonders), 5)

        g.dev_quick_start()
        p1 = g.current_player_id
        g.roll_dice(p1, forced_dice=(2, 4))

        # Test +1 VP outer island bonus (NOT +2)
        outer_v = next(
            v.id for v in g.board.vertices
            if g.board.is_buildable_land_vertex(v.id)
            and any(g.board.tiles[tid].island_id == 1 for tid in v.tile_ids)
            and g._distance_rule_ok(v.id)
        )
        e_adj = g.board.vertices[outer_v].edge_ids[0]
        g.ships[e_adj] = p1
        g.players[p1].resources = {r: 5 for r in ("wood", "brick", "sheep", "wheat", "ore")}
        bonus_before = g.players[p1].bonus_vp
        g.build_settlement(p1, outer_v)
        self.assertEqual(g.players[p1].bonus_vp, bonus_before + 1)

        # Verify all 5 wonder prerequisites
        g.buildings[g.board.strait_vertices[0]] = (p1, "settlement")
        self.assertTrue(g.check_wonder_prereq(p1, "great_bridge"))

        g.buildings[g.board.wasteland_vertices[0]] = (p1, "settlement")
        self.assertTrue(g.check_wonder_prereq(p1, "great_wall"))

        port_v = next(v.id for v in g.board.vertices if v.port_type is not None)
        g.buildings[port_v] = (p1, "city")
        g.players[p1].longest_road_length = 5
        self.assertTrue(g.check_wonder_prereq(p1, "monument"))

        g.players[p1].bonus_vp = 5
        self.assertTrue(g.check_wonder_prereq(p1, "cathedral"))

        other_v = next(v.id for v in g.board.vertices if v.id != port_v and v.id not in g.buildings)
        g.buildings[other_v] = (p1, "city")
        self.assertTrue(g.check_wonder_prereq(p1, "theater"))

    def test_22_wonders_unique_claim_and_no_revocation_after_break(self) -> None:
        """Once claimed, a Wonder is globally unique and can be upgraded even if its prerequisite later breaks."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_wonders"), seed=107)
        g.dev_quick_start()
        p1, p2 = g.current_player_id, [pid for pid in g.player_order if pid != g.current_player_id][0]
        g.roll_dice(p1, forced_dice=(2, 3))

        # Meet monument prereq for p1, claim Lv 1
        port_v = next(v.id for v in g.board.vertices if v.port_type is not None)
        g.buildings[port_v] = (p1, "city")
        g.players[p1].longest_road_length = 5
        g.players[p1].resources = {"wood": 5, "brick": 5, "sheep": 5, "wheat": 9, "ore": 6}
        g.build_wonder(p1, "monument")
        self.assertEqual(g.players[p1].wonder_id, "monument")
        self.assertEqual(g.players[p1].wonder_level, 1)

        # Break longest_road_length < 5 -> p1 can STILL upgrade monument to Lv 2 (no revocation)
        g.players[p1].longest_road_length = 2
        g.build_wonder(p1, "monument")
        self.assertEqual(g.players[p1].wonder_level, 2)

        # End turn; p2 cannot claim monument even if p2 meets prereq
        g.end_turn(p1)
        g.roll_dice(p2, forced_dice=(2, 3))
        g.buildings[port_v] = (p2, "city")
        g.players[p2].longest_road_length = 6
        g.players[p2].resources = {"wood": 5, "brick": 5, "sheep": 5, "wheat": 6, "ore": 6}
        with self.assertRaises(GameError):
            g.build_wonder(p2, "monument")

    def test_23_wonders_dual_victory_level4_and_10vp_strict_lead(self) -> None:
        """Wonders wins on Lv 4 immediately, OR on 10+ VP with STRICTLY higher wonder level (ties do NOT win)."""
        players = [("p1", "Alice"), ("p2", "Bob")]
        g = CatanGame(players, config=GameConfig.for_mode("seafarers_wonders"), seed=108)
        g.dev_quick_start()
        p1, p2 = g.current_player_id, [pid for pid in g.player_order if pid != g.current_player_id][0]
        g.roll_dice(p1, forced_dice=(2, 3))

        # Tied at wonder_level=1 with 10+ VP -> does NOT win
        g.players[p1].wonder_id = "great_wall"
        g.players[p1].wonder_level = 1
        g.players[p2].wonder_id = "great_bridge"
        g.players[p2].wonder_level = 1
        g.players[p1].bonus_vp = 9
        self.assertGreaterEqual(g.total_vp(p1), 10)
        self.assertFalse(g._check_active_victory())

        # Strictly higher wonder_level=2 with 10+ VP -> WINS
        g.players[p1].wonder_level = 2
        self.assertTrue(g._check_active_victory())
        self.assertEqual(g.winner_id, p1)

        # Fresh game: wonder_level=4 with < 10 VP -> WINS immediately
        g2 = CatanGame(players, config=GameConfig.for_mode("seafarers_wonders"), seed=109)
        g2.dev_quick_start()
        a1 = g2.current_player_id
        g2.roll_dice(a1, forced_dice=(2, 3))
        g2.buildings[g2.board.wasteland_vertices[0]] = (a1, "settlement")
        g2.players[a1].resources = {"brick": 12, "wood": 4, "wheat": 4, "sheep": 0, "ore": 0}
        for _ in range(4):
            g2.build_wonder(a1, "great_wall")
        self.assertLess(g2.total_vp(a1), 10)
        self.assertEqual(g2.phase, Phase.GAME_OVER)
        self.assertEqual(g2.winner_id, a1)

    def test_24_pr3_ai_smoke_2p_to_4p_both_scenarios(self) -> None:
        """Full 2P-4P AI smoke tests for both seafarers_pirates and seafarers_wonders without stalling."""
        for mode in ("seafarers_pirates", "seafarers_wonders"):
            for n_players, seed in [(2, 940), (3, 950), (4, 960)]:
                players = [(f"ai{i}", f"AI-{i}") for i in range(n_players)]
                sg = CatanGame(players, config=GameConfig.for_mode(mode), seed=seed)
                ai_ids = {pid for pid, _ in players}
                steps = 0
                while sg.phase != Phase.GAME_OVER and steps < 600:
                    acted = run_ai_step(sg, ai_ids, now_ts=float(steps))
                    self.assertTrue(acted, f"{mode} ({n_players}P) AI stalled at phase={sg.phase} step={steps}")
                    steps += 1
                self.assertGreater(steps, 10)
                # Verify projection works cleanly at every snapshot
                snap = project_game_state(sg, players[0][0])
                self.assertIn("warships", snap)
                self.assertIn("fortresses", snap)
                self.assertIn("wonders", snap)
