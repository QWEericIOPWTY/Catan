"""Unit and live HTTP/SSE integration tests for Milestone 2 (projection, rooms, reconnect, autopilot)."""

import http.client
import json
import os
import threading
import time
import unittest

from catan.projection import project_game_state
from catan.room import RoomError, RoomManager
from catan.rules import CatanGame, GameConfig, Phase
from server import CatanHTTPServer


def _http_json(port: int, method: str, path: str, body=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Player-Token"] = token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read().decode("utf-8")
    status = resp.status
    conn.close()
    return status, json.loads(raw)


class TestProjectionAndRoom(unittest.TestCase):
    def test_projection_isolates_private_hands_and_dev_cards(self):
        game = CatanGame([("p1", "Alice"), ("p2", "Bob"), ("p3", "Cara")], GameConfig(board_type="beginner"), seed=10)
        game.players["p1"].resources = {"wood": 2, "brick": 1, "sheep": 0, "wheat": 0, "ore": 0}
        game.players["p2"].resources = {"wood": 0, "brick": 0, "sheep": 3, "wheat": 1, "ore": 0}
        game.players["p2"].dev_cards.append("victory_point")

        snap_p1 = project_game_state(game, viewer_id="p1")
        by_id = {p["player_id"]: p for p in snap_p1["players"]}

        # p1 sees own private fields
        self.assertIn("resources", by_id["p1"])
        self.assertEqual(by_id["p1"]["resources"]["wood"], 2)
        self.assertIn("dev_cards", by_id["p1"])
        self.assertIn("total_vp", by_id["p1"])

        # p1 must NOT see p2's private resources, dev_cards, or hidden VP
        self.assertNotIn("resources", by_id["p2"])
        self.assertNotIn("dev_cards", by_id["p2"])
        self.assertNotIn("new_dev_cards", by_id["p2"])
        self.assertNotIn("hidden_vp_cards", by_id["p2"])
        self.assertNotIn("total_vp", by_id["p2"])
        # Public counts ARE visible
        self.assertEqual(by_id["p2"]["hand_size"], 4)
        self.assertEqual(by_id["p2"]["unplayed_dev_cards"], 1)
        self.assertIsNone(snap_p1["final_scores"])

        # On GAME_OVER, hidden VP and final_scores are revealed
        game.phase = Phase.GAME_OVER
        game.winner_id = "p2"
        snap_over = project_game_state(game, viewer_id="p1")
        by_id_over = {p["player_id"]: p for p in snap_over["players"]}
        self.assertEqual(by_id_over["p2"]["hidden_vp_cards"], 1)
        self.assertIsNotNone(snap_over["final_scores"])

    def test_room_reconnect_and_host_controls(self):
        mgr = RoomManager()
        room, host = mgr.create_room("Alice", {"mode": "standard", "victory_points": 10})
        self.assertEqual(len(room.room_code), 4)
        p2, rec2 = room.join(name="Bob")
        p3, rec3 = room.join(name="Cara")
        self.assertFalse(rec2)
        self.assertFalse(rec3)

        # Non-host cannot update config or start
        with self.assertRaises(RoomError):
            room.update_config(p2.player_id, {"victory_points": 8})
        with self.assertRaises(RoomError):
            room.start_game(p2.player_id)

        room.update_config(host.player_id, {"board_type": "beginner", "friendly_robber": True})
        room.start_game(host.player_id, seed=42)
        self.assertEqual(room.status, "playing")
        self.assertTrue(len(room.opening_rolls) >= 1)

        # Simulate p2 disconnect & seamless reconnect via saved token mid-game
        room.mark_disconnected(p2.player_id)
        self.assertFalse(next(s for s in room.seats if s.player_id == p2.player_id).connected)

        rejoined_seat, is_rec = room.join(token=p2.token)
        self.assertTrue(is_rec)
        self.assertEqual(rejoined_seat.player_id, p2.player_id)
        self.assertTrue(rejoined_seat.connected)

        # New player without token cannot join mid-game
        with self.assertRaises(RoomError):
            room.join(name="Intruder")

    def test_minimal_autopilot_does_not_spend_resources_and_expires_trades(self):
        mgr = RoomManager()
        room, host = mgr.create_room("Alice", {"mode": "1v1_fast", "board_type": "beginner"})
        p2, _ = room.join(name="Bob")
        room.start_game(host.player_id, seed=7)

        # Enable minimal autopilot for both seats to complete setup automatically
        room.set_autopilot(host.player_id, host.player_id, True)
        room.set_autopilot(host.player_id, p2.player_id, True)
        for _ in range(10):
            room.tick(now=100.0)
        self.assertEqual(room.game.phase, Phase.PRE_ROLL)

        # Give active player plenty of resources to build a city, then step autopilot through the turn
        active_id = room.game.current_player_id
        room.game.players[active_id].resources = {"wood": 4, "brick": 4, "sheep": 4, "wheat": 4, "ore": 4}
        room.game.roll_dice(active_id, forced_dice=(2, 2))
        self.assertEqual(room.game.phase, Phase.MAIN)

        # Create a trade offer at t=200 and verify tick expires it at t=225
        room.set_autopilot(host.player_id, active_id, False)
        room.handle_action(active_id, "propose_trade", {"give": {"wood": 1}, "want": {"ore": 1}}, now=200.0)
        self.assertTrue(any(o.status == "open" for o in room.game.trade_offers.values()))
        changed = room.tick(now=225.0)
        self.assertTrue(changed)
        self.assertTrue(all(o.status == "expired" for o in room.game.trade_offers.values()))

        # Turn on autopilot for active player -> must immediately end turn without spending resources
        before_hand = dict(room.game.players[active_id].resources)
        room.set_autopilot(host.player_id, active_id, True)
        room.tick(now=226.0)
        self.assertEqual(room.game.players[active_id].resources, before_hand)
        self.assertNotEqual(room.game.current_player_id, active_id)


class TestLiveHTTPAndSSE(unittest.TestCase):
    def setUp(self):
        os.environ["CATAN_QUIET_LOGS"] = "1"
        self.server = CatanHTTPServer(("127.0.0.1", 0))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_end_to_end_http_api_long_poll_and_sse(self):
        # 1. Healthz check
        status, data = _http_json(self.port, "GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])

        # 2. Create room + join 2nd player + start 1v1_fast game
        status, r1 = _http_json(
            self.port,
            "POST",
            "/api/rooms",
            {"name": "Alice", "config": {"mode": "1v1_fast", "board_type": "beginner"}},
        )
        self.assertEqual(status, 201)
        code = r1["room_code"]
        t1 = r1["token"]

        status, r2 = _http_json(self.port, "POST", f"/api/rooms/{code}/join", {"name": "Bob"})
        self.assertEqual(status, 200)
        t2 = r2["token"]

        status, started = _http_json(
            self.port, "POST", f"/api/rooms/{code}/start", {"seed": 99}, token=t1
        )
        self.assertEqual(status, 200)
        self.assertEqual(started["state"]["status"], "playing")

        # 3. Open live SSE stream for p2 in background and verify initial + live pushed event
        received_versions = []
        sse_ready = threading.Event()

        def read_sse():
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.request("GET", f"/api/rooms/{code}/events?token={t2}")
            resp = conn.getresponse()
            sse_ready.set()
            while len(received_versions) < 2:
                line = resp.readline().decode("utf-8", errors="replace")
                if not line:
                    break
                if line.startswith("data: "):
                    payload = json.loads(line[6:])
                    received_versions.append(payload["version"])
            conn.close()

        sse_thread = threading.Thread(target=read_sse, daemon=True)
        sse_thread.start()
        self.assertTrue(sse_ready.wait(timeout=3.0))
        time.sleep(0.15)

        # Active player places 1st setup settlement -> triggers live SSE push to p2
        active_id = started["state"]["game"]["current_player_id"]
        active_tok = t1 if active_id == r1["player_id"] else t2
        status, st = _http_json(self.port, "GET", f"/api/rooms/{code}/state", token=active_tok)
        self.assertEqual(status, 200)
        legal_v = st["state"]["game"]["legal_actions"]["settlement_vertices"][0]

        status, acted = _http_json(
            self.port,
            "POST",
            f"/api/rooms/{code}/action",
            {"action": "place_setup_settlement", "vertex_id": legal_v},
            token=active_tok,
        )
        self.assertEqual(status, 200)
        self.assertEqual(acted["state"]["game"]["phase"], "SETUP_ROUND_1_ROAD")

        sse_thread.join(timeout=3.0)
        self.assertGreaterEqual(len(received_versions), 2)
        self.assertGreater(received_versions[-1], received_versions[0])


if __name__ == "__main__":
    unittest.main()
