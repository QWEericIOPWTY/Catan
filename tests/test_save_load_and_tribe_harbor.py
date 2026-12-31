import json
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from catan.board import Port
from catan.projection import project_game_state
from catan.room import RoomManager
from catan.rules import CatanGame, GameConfig, Phase
from server import CatanHTTPServer


def _finish_setup(game: CatanGame) -> None:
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
            sv = game.setup_last_settlement_vertex
            roads = game.legal_road_edges(pid, sv)
            if roads:
                game.place_setup_road(pid, roads[0])
            else:
                ships = game.legal_ship_edges(pid, sv)
                game.place_setup_ship(pid, ships[0])


class TestTribeHarborAndSaveLoad(unittest.TestCase):
    def test_forgotten_tribe_place_harbor_uses_port_dataclass_and_projects_cleanly(self) -> None:
        cfg = GameConfig.for_mode("seafarers_tribe")
        game = CatanGame([("p1", "Host"), ("p2", "AI")], config=cfg, seed=42)
        _finish_setup(game)
        game.phase = Phase.PLACE_HARBOR
        game.pending_harbor_type = "brick"
        game._phase_after_harbor = Phase.MAIN
        pid = game.current_player_id

        legal_edges = game.legal_harbor_placement_edges(pid)
        self.assertTrue(legal_edges, "Expected at least one legal coastal edge for harbor placement")
        edge_id = legal_edges[0]

        game.place_tribe_harbor(pid, edge_id)

        # Must be a real Port dataclass (not a raw dict), so board.bounds & project_game_state succeed
        self.assertEqual(len(game.board.ports), 1)
        self.assertIsInstance(game.board.ports[0], Port)
        self.assertEqual(game.board.ports[0].port_type, "brick")
        self.assertEqual(game.board.ports[0].edge_id, edge_id)

        bounds = game.board.bounds
        self.assertIn("min_x", bounds)
        board_dict = game.board.to_dict()
        self.assertEqual(len(board_dict["ports"]), 1)
        proj = project_game_state(game, pid)
        self.assertEqual(proj["phase"], Phase.MAIN.value)
        self.assertEqual(len(proj["board"]["ports"]), 1)

    def test_save_load_roundtrip_preserves_state_across_modes(self) -> None:
        modes = [
            "standard",
            "seafarers_fog",
            "seafarers_tribe",
            "seafarers_cloth",
            "seafarers_pirates",
            "seafarers_wonders",
        ]
        for mode in modes:
            with self.subTest(mode=mode):
                cfg = GameConfig.for_mode(mode)
                game = CatanGame([("p1", "Alice"), ("p2", "Bob"), ("p3", "Carol")], config=cfg, seed=101)
                _finish_setup(game)

                # Mutate mode-specific state before saving
                if mode == "seafarers_tribe":
                    game.phase = Phase.PLACE_HARBOR
                    game.pending_harbor_type = "wheat"
                    legal = game.legal_harbor_placement_edges(game.current_player_id)
                    if legal:
                        game.place_tribe_harbor(game.current_player_id, legal[0])
                elif mode == "seafarers_cloth":
                    game.players["p1"].cloth = 3
                elif mode == "seafarers_wonders":
                    game.wonders["cathedral"] = {"owner_id": "p1", "level": 2}
                    game.players["p1"].wonder_id = "cathedral"
                    game.players["p1"].wonder_level = 2

                raw_json = json.dumps(game.to_save_dict(), ensure_ascii=False)
                restored = CatanGame.from_save_dict(json.loads(raw_json))

                self.assertEqual(restored.config.mode, mode)
                self.assertEqual(restored.phase, game.phase)
                self.assertEqual(restored.player_order, game.player_order)
                self.assertEqual(restored.buildings, game.buildings)
                self.assertEqual(restored.roads, game.roads)
                self.assertEqual(restored.ships, game.ships)
                self.assertEqual(len(restored.board.ports), len(game.board.ports))
                for p in restored.board.ports:
                    self.assertIsInstance(p, Port)

                if mode == "seafarers_fog":
                    self.assertEqual(restored._fog_terrain_deck, game._fog_terrain_deck)
                    self.assertEqual(restored._fog_number_deck, game._fog_number_deck)
                    orig_fog = [(t.id, t.terrain, t.number, t.is_fog) for t in game.board.tiles]
                    rest_fog = [(t.id, t.terrain, t.number, t.is_fog) for t in restored.board.tiles]
                    self.assertEqual(rest_fog, orig_fog)
                elif mode == "seafarers_cloth":
                    self.assertEqual(restored.players["p1"].cloth, 3)
                elif mode == "seafarers_wonders":
                    self.assertEqual(restored.wonders["cathedral"]["level"], 2)

                # Must project without error
                proj = project_game_state(restored, "p1")
                self.assertEqual(proj["config"]["mode"], mode)

    def test_http_save_load_and_lobby_import_with_multiplayer_claim(self) -> None:
        mgr = RoomManager()
        server = CatanHTTPServer(("127.0.0.1", 0), room_manager=mgr)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"

        def req(method: str, path: str, body=None, token=None):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-Player-Token"] = token
            r = Request(base + path, data=data, headers=headers, method=method)
            with urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))

        try:
            # 1. Create room with 1 human host + 1 human friend + 1 AI
            status, created = req("POST", "/api/rooms", {"name": "Host", "config": {"mode": "seafarers_tribe", "ai_count": 1}})
            self.assertEqual(status, 201)
            code = created["room_code"]
            host_tok = created["token"]

            status, joined = req("POST", f"/api/rooms/{code}/join", {"name": "Friend"})
            self.assertEqual(status, 200)
            friend_tok = joined["token"]

            status, _ = req("POST", f"/api/rooms/{code}/start", {"seed": 77}, token=host_tok)
            self.assertEqual(status, 200)

            # Non-host cannot export save
            with self.assertRaises(HTTPError) as ctx:
                req("GET", f"/api/rooms/{code}/save", token=friend_tok)
            self.assertEqual(ctx.exception.code, 403)

            # Host exports save
            status, saved = req("GET", f"/api/rooms/{code}/save", token=host_tok)
            self.assertEqual(status, 200)
            self.assertTrue(saved["filename"].endswith(".json"))
            save_obj = saved["save"]
            self.assertEqual(save_obj["format"], "catan_save_v1")

            # Advance game in original room, then load save back into same room
            room = mgr.get_room(code)
            orig_phase = room.game.phase
            room.game.turn_number = 99
            status, loaded = req("POST", f"/api/rooms/{code}/load", {"save": save_obj}, token=host_tok)
            self.assertEqual(status, 200)
            self.assertEqual(room.game.turn_number, 0)
            self.assertEqual(room.game.phase, orig_phase)

            # Import save from lobby into a brand new room
            status, imported = req("POST", "/api/rooms/import", {"name": "Host", "save": save_obj})
            self.assertEqual(status, 201)
            new_code = imported["room_code"]
            self.assertNotEqual(new_code, code)
            self.assertEqual(imported["state"]["status"], "playing")

            # Friend can join the newly imported room by code and claim their human seat
            status, claimed = req("POST", f"/api/rooms/{new_code}/join", {"name": "Friend"})
            self.assertEqual(status, 200)
            self.assertEqual(claimed["player_id"], joined["player_id"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
