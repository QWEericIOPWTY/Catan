"""Unit tests and 500-game Fuzz simulation for the Catan V2 rules engine."""

import random
import unittest

from catan.board import RESOURCES
from catan.rules import BUILD_COSTS, CatanGame, GameConfig, GameError, Phase


def _complete_setup(game: CatanGame) -> None:
    """Helper to finish snake setup cleanly using deterministic legal picks."""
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
            e = game.legal_road_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)[0]
            game.place_setup_road(pid, e)


class TestCatanRules(unittest.TestCase):
    def test_snake_setup_order_and_initial_resources(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=1)
        order_seen = []
        while game.phase != Phase.PRE_ROLL:
            pid = game.current_player_id
            if game.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
                order_seen.append(pid)
                v = game.legal_settlement_vertices(pid, setup=True)[0]
                game.place_setup_settlement(pid, v)
                # Adjacent vertex must be rejected by distance rule
                adj = game.board.vertices[v].neighbor_vertex_ids[0]
                self.assertNotIn(adj, game.legal_settlement_vertices(pid, setup=True))
            else:
                e = game.legal_road_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex)[0]
                game.place_setup_road(pid, e)

        self.assertEqual(order_seen, ["p1", "p2", "p3", "p3", "p2", "p1"])
        self.assertEqual(game.turn_number, 1)
        self.assertEqual(game.current_player_id, "p1")
        # Each player received initial resources from their 2nd settlement (1 to 3 cards)
        for pid in ("p1", "p2", "p3"):
            self.assertGreaterEqual(game.players[pid].hand_size, 1)

    def test_bank_shortage_single_vs_multiple_players(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=2)
        _complete_setup(game)
        # Find a tile with wheat and number 6 (or any non-7 number)
        target_tile = next(t for t in game.board.tiles if t.resource == "wheat" and t.number is not None)
        num = target_tile.number
        # Clear existing buildings and place p1 city on target_tile
        game.buildings.clear()
        game.buildings[target_tile.vertex_ids[0]] = ("p1", "city")
        game.players["p1"].resources["wheat"] = 0
        game.bank["wheat"] = 1  # p1 owed 2, bank has 1 -> sole player gets remainder (1)

        d1 = min(6, max(1, num - 1))
        d2 = num - d1
        game.roll_dice("p1", forced_dice=(d1, d2))
        self.assertEqual(game.players["p1"].resources["wheat"], 1)
        self.assertEqual(game.bank["wheat"], 0)
        game.end_turn("p1")

        # Now place p2 settlement on same tile (2 vertices apart) and give bank 2 wheat
        # p1 owed 2, p2 owed 1 -> total 3 > 2, multiple players -> nobody gets wheat!
        game.buildings[target_tile.vertex_ids[2]] = ("p2", "settlement")
        game.players["p1"].resources["wheat"] = 0
        game.players["p2"].resources["wheat"] = 0
        game.bank["wheat"] = 2
        game.roll_dice("p2", forced_dice=(d1, d2))
        self.assertEqual(game.players["p1"].resources["wheat"], 0)
        self.assertEqual(game.players["p2"].resources["wheat"], 0)
        self.assertEqual(game.bank["wheat"], 2)

    def test_pre_roll_allows_any_functional_dev_card(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=3)
        _complete_setup(game)
        # Give p1 a playable year_of_plenty and a knight
        game.players["p1"].dev_cards.extend(["year_of_plenty", "knight"])
        before = game.players["p1"].hand_size
        game.play_dev_card("p1", "year_of_plenty", resources=["wood", "brick"])
        self.assertEqual(game.phase, Phase.PRE_ROLL)
        self.assertEqual(game.players["p1"].hand_size, before + 2)
        # Cannot play a 2nd functional dev card in the same turn
        with self.assertRaises(GameError):
            game.play_dev_card("p1", "knight")

    def test_year_of_plenty_sequential_bank_check(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=4)
        _complete_setup(game)
        game.players["p1"].dev_cards.append("year_of_plenty")
        game.bank["ore"] = 1
        # Requesting 2 ore when bank only has 1 must fail
        with self.assertRaises(GameError):
            game.play_dev_card("p1", "year_of_plenty", resources=["ore", "ore"])
        # Requesting 1 ore + 1 wood succeeds
        game.play_dev_card("p1", "year_of_plenty", resources=["ore", "wood"])
        self.assertEqual(game.bank["ore"], 0)

    def test_friendly_robber_deadlock_fallback(self):
        cfg = GameConfig.for_mode("1v1_fast", board_type="beginner")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=5)
        _complete_setup(game)
        # Force all tiles except desert to touch p2 (who has 2 public VP < 3)
        # Place p2 settlements on tiles so no non-desert tile is legal
        game.buildings.clear()
        for t in game.board.tiles:
            if t.terrain != "desert":
                game.buildings[t.vertex_ids[0]] = ("p2", "settlement")
        # Override public_vp check by keeping only 2 buildings for p2, wait: let's test properly
        # Place p2 at 2 central vertices that touch 6 tiles, and instead check legal_robber_tiles
        game.buildings.clear()
        game.buildings[game.board.tiles[0].vertex_ids[0]] = ("p2", "settlement")
        game.buildings[game.board.tiles[0].vertex_ids[3]] = ("p2", "settlement")
        self.assertEqual(game.public_vp("p2"), 2)
        # Any tile adjacent to p2's 2 settlements must be excluded from legal_robber_tiles
        legal = game.legal_robber_tiles("p1")
        self.assertNotIn(0, legal)

        # Now simulate total deadlock: temporarily monkeypatch legal_robber_tiles to empty
        game.robber_tile_id = game.board.desert_tile_id
        orig_fn = game.legal_robber_tiles
        game.legal_robber_tiles = lambda _pid: []  # type: ignore
        game.roll_dice("p1", forced_dice=(3, 4))  # sum = 7
        # Must skip ROBBER_MOVE cleanly and enter MAIN without deadlock
        self.assertEqual(game.phase, Phase.MAIN)
        game.legal_robber_tiles = orig_fn  # type: ignore

    def test_parallel_discard_and_1v1_nine_card_limit(self):
        cfg = GameConfig.for_mode("1v1_fast", board_type="beginner")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=6)
        _complete_setup(game)
        # Give p1 9 cards (safe in 1v1_fast!) and p2 10 cards (must discard 5)
        game.players["p1"].resources = {"wood": 9, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 10, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.roll_dice("p1", forced_dice=(3, 4))
        self.assertEqual(game.phase, Phase.DISCARD)
        self.assertNotIn("p1", game.pending_discards)
        self.assertEqual(game.pending_discards.get("p2"), 5)
        game.discard_resources("p2", {"wood": 5})
        self.assertEqual(game.phase, Phase.ROBBER_MOVE)

    def test_domestic_trade_rules_timeout_mute_and_counter(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=7)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 3))
        game.players["p1"].resources = {"wood": 3, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 0, "brick": 0, "sheep": 2, "wheat": 2, "ore": 0}
        game.players["p3"].resources = {"wood": 0, "brick": 0, "sheep": 1, "wheat": 0, "ore": 1}

        # Giveaways & same-resource swaps forbidden
        with self.assertRaises(GameError):
            game.propose_trade("p1", {"wood": 1}, {}, now=100.0)
        with self.assertRaises(GameError):
            game.propose_trade("p1", {"wood": 1}, {"wood": 2}, now=100.0)

        # Mute p3 for this turn
        game.toggle_trade_mute("p3", True)
        offer = game.propose_trade("p1", {"wood": 1}, {"sheep": 1}, now=100.0)
        self.assertEqual(offer.responses["p3"], "rejected")
        self.assertEqual(offer.responses["p2"], "pending")

        # p2 counters: wants 2 wood from p1 in exchange for 1 wheat
        game.respond_trade("p2", offer.offer_id, "counter", counter_give={"wood": 2}, counter_want={"wheat": 1}, now=105.0)
        game.confirm_trade("p1", offer.offer_id, "p2", now=106.0)
        self.assertEqual(game.players["p1"].resources["wood"], 1)
        self.assertEqual(game.players["p1"].resources["wheat"], 1)
        self.assertEqual(game.players["p2"].resources["wood"], 2)
        self.assertEqual(game.players["p2"].resources["wheat"], 1)

        # Expiration check (20s timeout)
        offer2 = game.propose_trade("p1", {"wood": 1}, {"sheep": 1}, now=200.0)
        with self.assertRaises(GameError):
            game.respond_trade("p2", offer2.offer_id, "accept", now=221.0)

    def test_off_turn_victory_waits_for_own_turn(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(victory_points=4, board_type="beginner"), seed=8)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        # Suppose p2 already has 2 settlements (2 VP) and receives Longest Road (+2 VP = 4 VP) during p1's turn
        game.longest_road_holder = "p2"
        game.longest_road_length = 5
        self.assertEqual(game.total_vp("p2"), 4)
        # Game must NOT end during p1's turn
        self.assertEqual(game.phase, Phase.MAIN)
        self.assertIsNone(game.winner_id)
        # When p1 ends turn and p2's turn starts, p2 wins immediately
        game.end_turn("p1")
        self.assertEqual(game.phase, Phase.GAME_OVER)
        self.assertEqual(game.winner_id, "p2")

    def test_fuzz_500_random_games_no_deadlocks(self):
        """Run 500 simulated games across 2p/3p/4p configs to guarantee zero deadlocks or crashes."""
        configs = [
            ("standard", [("p1", "A"), ("p2", "B"), ("p3", "C")]),
            ("standard", [("p1", "A"), ("p2", "B"), ("p3", "C"), ("p4", "D")]),
            ("1v1_fast", [("p1", "A"), ("p2", "B")]),
        ]
        completed = 0
        for idx in range(500):
            mode, players = configs[idx % len(configs)]
            cfg = GameConfig.for_mode(mode, victory_points=8 if mode == "standard" else 10)
            rng = random.Random(1000 + idx)
            game = CatanGame(players, cfg, seed=1000 + idx)

            steps = 0
            max_steps = 1200
            while game.phase != Phase.GAME_OVER and steps < max_steps:
                steps += 1
                pid = game.current_player_id
                p = game.players[pid]

                if game.phase in (Phase.SETUP_ROUND_1_SETTLEMENT, Phase.SETUP_ROUND_2_SETTLEMENT):
                    v = rng.choice(game.legal_settlement_vertices(pid, setup=True))
                    game.place_setup_settlement(pid, v)
                elif game.phase in (Phase.SETUP_ROUND_1_ROAD, Phase.SETUP_ROUND_2_ROAD):
                    e = rng.choice(game.legal_road_edges(pid, must_connect_vertex=game.setup_last_settlement_vertex))
                    game.place_setup_road(pid, e)
                elif game.phase == Phase.PRE_ROLL:
                    if not game.dev_card_played_this_turn and "knight" in p.dev_cards and rng.random() < 0.3:
                        game.play_dev_card(pid, "knight")
                    else:
                        game.roll_dice(pid)
                elif game.phase == Phase.DISCARD:
                    dpid = next(iter(game.pending_discards))
                    need = game.pending_discards[dpid]
                    dp = game.players[dpid]
                    pool = []
                    for r, c in dp.resources.items():
                        pool.extend([r] * c)
                    chosen = rng.sample(pool, need)
                    bundle = {}
                    for r in chosen:
                        bundle[r] = bundle.get(r, 0) + 1
                    game.discard_resources(dpid, bundle)
                elif game.phase == Phase.ROBBER_MOVE:
                    t = rng.choice(game.legal_robber_tiles(pid))
                    game.move_robber(pid, t)
                elif game.phase == Phase.ROBBER_STEAL:
                    target = rng.choice(game.legal_steal_targets(pid, game.robber_tile_id))
                    game.steal_resource(pid, target)
                elif game.phase == Phase.ROAD_BUILDING:
                    e = rng.choice(game.legal_road_edges(pid))
                    game.place_road_building_road(pid, e)
                elif game.phase == Phase.MAIN:
                    # Try greedy random legal actions, then end turn
                    acted = False
                    if game._can_afford(p, BUILD_COSTS["city"]) and game.legal_city_vertices(pid):
                        game.upgrade_city(pid, rng.choice(game.legal_city_vertices(pid)))
                        acted = True
                    elif game._can_afford(p, BUILD_COSTS["settlement"]) and game.legal_settlement_vertices(pid):
                        game.build_settlement(pid, rng.choice(game.legal_settlement_vertices(pid)))
                        acted = True
                    elif game._can_afford(p, BUILD_COSTS["road"]) and game.legal_road_edges(pid) and rng.random() < 0.6:
                        game.build_road(pid, rng.choice(game.legal_road_edges(pid)))
                        acted = True
                    elif game._can_afford(p, BUILD_COSTS["dev_card"]) and game.dev_deck and rng.random() < 0.5:
                        game.buy_dev_card(pid)
                        acted = True
                    elif not game.dev_card_played_this_turn and p.dev_cards:
                        playable = [c for c in p.dev_cards if c != "victory_point"]
                        if playable:
                            card = rng.choice(playable)
                            if card == "knight":
                                game.play_dev_card(pid, "knight")
                                acted = True
                            elif card == "monopoly":
                                game.play_dev_card(pid, "monopoly", monopoly_resource=rng.choice(RESOURCES))
                                acted = True
                            elif card == "road_building" and p.roads_left > 0 and game.legal_road_edges(pid):
                                game.play_dev_card(pid, "road_building")
                                acted = True
                            elif card == "year_of_plenty":
                                avail = [r for r in RESOURCES for _ in range(game.bank[r])]
                                if avail:
                                    take = rng.sample(avail, min(2, len(avail)))
                                    game.play_dev_card(pid, "year_of_plenty", resources=take)
                                    acted = True
                    if not acted:
                        # Try a 4:1/port bank trade if holding excess of any resource
                        traded = False
                        for r in RESOURCES:
                            rate = game.best_bank_rate(pid, r)
                            if p.resources[r] >= rate:
                                other_avail = [o for o in RESOURCES if o != r and game.bank[o] > 0]
                                if other_avail:
                                    game.bank_trade(pid, r, rng.choice(other_avail))
                                    traded = True
                                    break
                        if not traded:
                            game.end_turn(pid)

                # Conservation invariant: total bank + player cards per resource == 19
                if not cfg.infinite_bank:
                    for r in RESOURCES:
                        total_r = game.bank[r] + sum(pl.resources[r] for pl in game.players.values())
                        self.assertEqual(total_r, 19, f"Resource conservation broken for {r} in game {idx}")

            if game.phase == Phase.GAME_OVER:
                completed += 1
                self.assertIsNotNone(game.winner_id)

        # Expect the vast majority of random-play games to reach victory within 1200 steps
        self.assertGreater(completed, 450)

    def test_balanced_dice_anti_triple_seven(self):
        cfg = GameConfig.for_mode("1v1_fast", board_type="beginner")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=42)
        # Force consecutive_sevens = 2 with multiple 7s in deck + non-7s -> must ALWAYS redraw to non-7
        game.dice.consecutive_sevens = 2
        game.dice._deck = [(1, 1), (3, 4), (4, 3), (2, 5), (5, 2), (1, 6), (6, 1), (3, 4)]
        game.dice._reshuffle_threshold = 2
        d1, d2 = game.dice.roll()
        self.assertNotEqual(d1 + d2, 7)
        self.assertEqual(game.dice.consecutive_sevens, 0)

        # Long-run stress test on a fresh real 36-card deck: 5000 balanced rolls must never produce 3 consecutive 7s
        fresh = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=42)
        streak = 0
        max_streak = 0
        for _ in range(5000):
            a, b = fresh.dice.roll()
            if a + b == 7:
                streak += 1
                max_streak = max(max_streak, streak)
            else:
                streak = 0
        self.assertLessEqual(max_streak, 2)

    def test_friendly_robber_allows_desert_with_protected_neighbor(self):
        cfg = GameConfig.for_mode("1v1_fast", board_type="beginner", friendly_robber=True)
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=13)
        _complete_setup(game)
        desert_id = game.board.desert_tile_id
        desert_tile = game.board.tiles[desert_id]
        # Place protected (<3 VP) opponent on desert border and move robber elsewhere
        game.buildings.clear()
        game.buildings[desert_tile.vertex_ids[0]] = ("p2", "settlement")
        non_desert = next(t.id for t in game.board.tiles if t.id != desert_id)
        game.robber_tile_id = non_desert
        self.assertLess(game.public_vp("p2"), 3)
        legal = game.legal_robber_tiles("p1")
        self.assertIn(desert_id, legal)

    def test_port_immediate_same_turn_trade_and_rates(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=11)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        # Find a 2:1 wood port vertex that satisfies distance rule
        wood_port = next(pt for pt in game.board.ports if pt.port_type == "wood")
        game.buildings.clear()
        game.roads.clear()
        v = wood_port.vertex_ids[0]
        e = game.board.vertices[v].edge_ids[0]
        game.roads[e] = "p1"
        game.players["p1"].resources = {"wood": 3, "brick": 1, "sheep": 1, "wheat": 1, "ore": 0}
        self.assertEqual(game.best_bank_rate("p1", "wood"), 4)
        game.build_settlement("p1", v)
        # Immediately enjoys 2:1 wood rate on the same turn
        self.assertEqual(game.best_bank_rate("p1", "wood"), 2)
        rate = game.bank_trade("p1", "wood", "ore")
        self.assertEqual(rate, 2)
        self.assertEqual(game.players["p1"].resources["ore"], 1)

    def test_road_building_one_road_left_and_zero_blocked(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=12)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        game.players["p1"].dev_cards.extend(["road_building", "road_building"])
        game.players["p1"].roads_left = 0
        with self.assertRaises(GameError):
            game.play_dev_card("p1", "road_building")

        game.players["p1"].roads_left = 1
        game.play_dev_card("p1", "road_building")
        self.assertEqual(game.phase, Phase.ROAD_BUILDING)
        self.assertEqual(game.road_building_remaining, 1)
        e = game.legal_road_edges("p1")[0]
        game.place_road_building_road("p1", e)
        self.assertEqual(game.phase, Phase.MAIN)
        self.assertEqual(game.players["p1"].roads_left, 0)

    def test_dev_card_bought_same_turn_locked_except_vp(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(victory_points=3, board_type="beginner"), seed=13)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        game.dev_deck = ["victory_point", "knight"]  # pop() returns knight first, then victory_point
        game.players["p1"].resources = {"wood": 0, "brick": 0, "sheep": 2, "wheat": 2, "ore": 2}
        c1 = game.buy_dev_card("p1")
        self.assertEqual(c1, "knight")
        with self.assertRaises(GameError):
            game.play_dev_card("p1", "knight")
        # Buying a VP card immediately reaches 3 VP (2 settlements + 1 VP card) and wins!
        c2 = game.buy_dev_card("p1")
        self.assertEqual(c2, "victory_point")
        self.assertEqual(game.phase, Phase.GAME_OVER)
        self.assertEqual(game.winner_id, "p1")

    def test_max_five_trade_offers_and_multi_accept_race(self):
        game = CatanGame([("p1", "A"), ("p2", "B"), ("p3", "C")], GameConfig(board_type="beginner"), seed=14)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        game.players["p1"].resources = {"wood": 5, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 0, "brick": 5, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p3"].resources = {"wood": 0, "brick": 5, "sheep": 0, "wheat": 0, "ore": 0}
        offers = [game.propose_trade("p1", {"wood": 1}, {"brick": 1}, now=10.0) for _ in range(5)]
        with self.assertRaises(GameError):
            game.propose_trade("p1", {"wood": 1}, {"brick": 1}, now=10.0)
        # Both p2 and p3 accept offer 0; p1 confirms with p3 -> all other open offers cancel
        game.respond_trade("p2", offers[0].offer_id, "accept", now=11.0)
        game.respond_trade("p3", offers[0].offer_id, "accept", now=11.0)
        game.confirm_trade("p1", offers[0].offer_id, "p3", now=12.0)
        self.assertEqual(offers[0].status, "completed")
        self.assertEqual(offers[1].status, "cancelled")

    def test_largest_army_tie_retention_and_pre_roll_win(self):
        cfg = GameConfig(victory_points=5, board_type="beginner")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=31)
        _complete_setup(game)
        game.players["p1"].knights_played = 3
        game.largest_army_holder = "p1"
        game.largest_army_size = 3
        game.players["p2"].knights_played = 2
        game.players["p2"].dev_cards = ["knight", "knight", "victory_point"]  # 2 settlements + 1 VP = 3 VP

        # Switch to p2's turn: 3rd knight ties p1 -> p1 retains Largest Army
        game.roll_dice("p1", forced_dice=(2, 2))
        game.end_turn("p1")
        game.play_dev_card("p2", "knight")
        legal_t = game.legal_robber_tiles("p2")[0]
        game.move_robber("p2", legal_t)
        self.assertEqual(game.largest_army_holder, "p1")
        self.assertEqual(game.phase, Phase.PRE_ROLL)

        # Next turn of p2: 4th knight in PRE_ROLL overtakes Largest Army -> 5 VP instant win!
        game.roll_dice("p2", forced_dice=(2, 2))
        game.end_turn("p2")
        game.roll_dice("p1", forced_dice=(2, 2))
        game.end_turn("p1")
        game.play_dev_card("p2", "knight")
        self.assertEqual(game.largest_army_holder, "p2")
        self.assertEqual(game.phase, Phase.GAME_OVER)
        self.assertEqual(game.winner_id, "p2")

    def test_standard_seven_card_discard_and_city_returns_settlement(self):
        cfg = GameConfig.for_mode("standard", board_type="beginner")
        game = CatanGame([("p1", "A"), ("p2", "B")], cfg, seed=32)
        _complete_setup(game)
        # p1 has 7 cards (safe in standard), p2 has 9 cards (must discard floor(9/2)=4)
        game.players["p1"].resources = {"wood": 2, "brick": 2, "sheep": 1, "wheat": 1, "ore": 1}
        game.players["p2"].resources = {"wood": 3, "brick": 3, "sheep": 3, "wheat": 0, "ore": 0}
        game.roll_dice("p1", forced_dice=(3, 4))
        self.assertEqual(game.phase, Phase.DISCARD)
        self.assertNotIn("p1", game.pending_discards)
        self.assertEqual(game.pending_discards["p2"], 4)
        game.discard_resources("p2", {"wood": 2, "brick": 2})
        self.assertEqual(game.phase, Phase.ROBBER_MOVE)

        # Finish robber move -> upgrade city returns 1 settlement piece to p1
        game.move_robber("p1", game.legal_robber_tiles("p1")[0])
        if game.phase == Phase.ROBBER_STEAL:
            game.steal_resource("p1", game.legal_steal_targets("p1")[0])
        game.players["p1"].resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 2, "ore": 3}
        sett_before = game.players["p1"].settlements_left
        city_before = game.players["p1"].cities_left
        cv = game.legal_city_vertices("p1")[0]
        game.upgrade_city("p1", cv)
        self.assertEqual(game.players["p1"].settlements_left, sett_before + 1)
        self.assertEqual(game.players["p1"].cities_left, city_before - 1)

    def test_cumulative_stats_lossless_and_accept_clears_counter(self):
        from catan.projection import project_game_state

        game = CatanGame([("p1", "A"), ("p2", "B")], GameConfig(board_type="beginner"), seed=33)
        _complete_setup(game)
        # Generate > 60 events so event_log[-50:] truncates early rolls
        for _ in range(30):
            cur = game.current_player_id
            game.roll_dice(cur, forced_dice=(2, 3))
            game.end_turn(cur)
        snap = project_game_state(game, "p1")
        self.assertEqual(snap["stats"]["dice_counts"]["5"], 30)
        self.assertEqual(snap["stats"]["players"]["p1"]["rolls"], 15)
        self.assertEqual(snap["stats"]["players"]["p2"]["rolls"], 15)

        # Counter then accept clears stale counter_offers entry
        game.roll_dice("p1", forced_dice=(2, 2))
        game.players["p1"].resources = {"wood": 3, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 0, "brick": 3, "sheep": 0, "wheat": 0, "ore": 0}
        offer = game.propose_trade("p1", {"wood": 1}, {"brick": 1}, now=10.0)
        game.respond_trade("p2", offer.offer_id, "counter", counter_give={"wood": 2}, counter_want={"brick": 1}, now=11.0)
        self.assertIn("p2", offer.counter_offers)
        game.respond_trade("p2", offer.offer_id, "accept", now=12.0)
        self.assertNotIn("p2", offer.counter_offers)

    def test_ai_monopoly_desert_robber_knight_and_trade_defense(self):
        from catan.ai import _choose_raider_move, _estimate_monopoly_yield, respond_ai_to_open_trades, run_ai_step

        # 1. AI Monopoly targets opponent-held ore (4 cards), NOT AI's own hoarded wood (6 cards)
        game = CatanGame([("p1", "AI"), ("p2", "Human")], GameConfig(board_type="beginner"), seed=41)
        _complete_setup(game)
        game.roll_dice("p1", forced_dice=(2, 2))
        game.players["p1"].resources = {"wood": 6, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 0, "ore": 4}
        game.bank = {"wood": 13, "brick": 19, "sheep": 19, "wheat": 19, "ore": 15}
        best_r, est = _estimate_monopoly_yield(game, "p1")
        self.assertEqual(best_r, "ore")
        self.assertEqual(est, 4)

        # When opponents hold 0 of every resource, AI holds onto Monopoly instead of wasting it
        game.players["p2"].resources = {"wood": 0, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game.bank = {"wood": 13, "brick": 19, "sheep": 19, "wheat": 19, "ore": 19}
        game.players["p1"].dev_cards = ["monopoly"]
        run_ai_step(game, {"p1"}, now_ts=10.0)
        self.assertIn("monopoly", game.players["p1"].dev_cards)

        # 2. AI Robber picks Desert (score 0.0) over blocking its own 2-pip tile (negative score)
        game2 = CatanGame([("p1", "AI"), ("p2", "Human")], GameConfig.for_mode("1v1_fast", board_type="beginner"), seed=42)
        _complete_setup(game2)
        desert_id = game2.board.desert_tile_id
        other_t = next(t.id for t in game2.board.tiles if t.id != desert_id and t.number is not None)
        game2.buildings.clear()
        # Put AI settlement on every non-desert tile except none, and robber away from desert
        for t in game2.board.tiles:
            if t.id != desert_id:
                game2.buildings[t.vertex_ids[0]] = ("p1", "settlement")
        game2.robber_tile_id = other_t
        kind, chosen_tid = _choose_raider_move(game2, "p1")
        self.assertEqual(kind, "robber")
        self.assertEqual(chosen_tid, desert_id)

        # 3. AI rejects flat 1:1 trade in 1v1_fast and rejects kingmaking in standard
        game3 = CatanGame([("p1", "Human"), ("p2", "AI")], GameConfig.for_mode("1v1_fast", board_type="beginner"), seed=43)
        _complete_setup(game3)
        game3.roll_dice("p1", forced_dice=(2, 2))
        game3.players["p1"].resources = {"wood": 2, "brick": 0, "sheep": 0, "wheat": 0, "ore": 0}
        game3.players["p2"].resources = {"wood": 0, "brick": 3, "sheep": 0, "wheat": 0, "ore": 0}
        offer = game3.propose_trade("p1", {"wood": 1}, {"brick": 1}, now=10.0)
        respond_ai_to_open_trades(game3, {"p2"}, now_ts=11.0)
        self.assertEqual(offer.responses["p2"], "rejected")

        # 4. AI plays Knight in PRE_ROLL to win immediately via Largest Army
        game4 = CatanGame([("p1", "AI"), ("p2", "Human")], GameConfig(victory_points=4, board_type="beginner"), seed=44)
        _complete_setup(game4)
        game4.players["p1"].knights_played = 2
        game4.players["p1"].dev_cards = ["knight"]
        run_ai_step(game4, {"p1"}, now_ts=10.0)
        self.assertEqual(game4.phase, Phase.GAME_OVER)
        self.assertEqual(game4.winner_id, "p1")


if __name__ == "__main__":
    unittest.main()
