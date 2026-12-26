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

    def test_color_first_player_roll_reminder_spectator_chat_emotes_and_dev(self):
        # 1. Create room & verify open rooms list
        status, r1 = _http_json(self.port, "POST", "/api/rooms", {"name": "Alice"})
        self.assertEqual(status, 201)
        code, t1 = r1["room_code"], r1["token"]

        status, rooms_res = _http_json(self.port, "GET", "/api/rooms")
        self.assertEqual(status, 200)
        self.assertTrue(any(r["room_code"] == code for r in rooms_res["rooms"]))

        # 2. Bob joins, picks purple, host sets Bob as first player
        status, r2 = _http_json(self.port, "POST", f"/api/rooms/{code}/join", {"name": "Bob"})
        self.assertEqual(status, 200)
        t2, p2 = r2["token"], r2["player_id"]

        status, picked = _http_json(self.port, "POST", f"/api/rooms/{code}/color", {"color": "purple"}, token=t2)
        self.assertEqual(status, 200)
        p2_seat = next(s for s in picked["state"]["seats"] if s["player_id"] == p2)
        self.assertEqual(p2_seat["color"], "purple")

        status, fp = _http_json(self.port, "POST", f"/api/rooms/{code}/first_player", {"player_id": p2}, token=t1)
        self.assertEqual(status, 200)
        self.assertEqual(fp["state"]["first_player_id"], p2)

        # 3. Spectator joins, sends chat & floating emote
        status, sp = _http_json(self.port, "POST", f"/api/rooms/{code}/spectate", {"name": "Watcher"})
        self.assertEqual(status, 200)
        self.assertTrue(sp["is_spectator"])
        tspec = sp["token"]

        status, ch = _http_json(self.port, "POST", f"/api/rooms/{code}/chat", {"text": "加油！"}, token=tspec)
        self.assertEqual(status, 200)
        self.assertEqual(ch["state"]["chat"][-1]["text"], "加油！")
        self.assertTrue(ch["state"]["chat"][-1]["is_spectator"])

        status, em = _http_json(self.port, "POST", f"/api/rooms/{code}/emote", {"emote": "🔥"}, token=tspec)
        self.assertEqual(status, 200)
        self.assertEqual(em["state"]["recent_emotes"][-1]["emote"], "🔥")

        # 4. Start game -> Bob goes first with purple color; spectator sees zero private resources
        status, started = _http_json(self.port, "POST", f"/api/rooms/{code}/start", {"seed": 42}, token=t1)
        self.assertEqual(status, 200)
        self.assertEqual(started["state"]["game"]["current_player_id"], p2)
        p2_game = next(p for p in started["state"]["game"]["players"] if p["player_id"] == p2)
        self.assertEqual(p2_game["color"], "purple")

        status, spec_st = _http_json(self.port, "GET", f"/api/rooms/{code}/state", token=tspec)
        self.assertEqual(status, 200)
        self.assertTrue(spec_st["state"]["is_spectator"])
        for p in spec_st["state"]["game"]["players"]:
            self.assertNotIn("resources", p)
            self.assertNotIn("dev_cards", p)

        # 5. Dev quick_start + fill_resources + monotonic event seq + 30s roll reminder
        status, qs = _http_json(self.port, "POST", f"/api/rooms/{code}/dev", {"kind": "quick_start"}, token=t1)
        self.assertEqual(status, 200)
        self.assertEqual(qs["state"]["game"]["phase"], "PRE_ROLL")
        self.assertGreater(qs["state"]["game"]["event_seq"], 0)
        seqs = [e["seq"] for e in qs["state"]["game"]["event_log"]]
        self.assertEqual(seqs, sorted(seqs))

        status, filled = _http_json(self.port, "POST", f"/api/rooms/{code}/dev", {"kind": "fill_resources"}, token=t1)
        self.assertEqual(status, 200)

        # Verify 30s roll reminder fires once per turn and is not reset by chat
        room = self.server.room_manager.get_room(code)
        room.tick(now=1000.0)
        self.assertIsNone(room.roll_reminder)
        room.push_chat(p2, False, "thinking...")
        room.tick(now=1025.0)
        self.assertIsNone(room.roll_reminder)
        self.assertTrue(room.tick(now=1031.0))
        self.assertIsNotNone(room.roll_reminder)
        self.assertEqual(room.roll_reminder["player_id"], p2)
        # Should not fire a second time in same turn
        self.assertFalse(room.tick(now=1065.0))

    def test_ai_room_creation_and_heuristic_gameplay(self):
        # 1. Create room with 1 AI pre-added, then add & remove another AI in lobby
        status, r1 = _http_json(
            self.port, "POST", "/api/rooms", {"name": "Human", "config": {"ai_count": 1}}
        )
        self.assertEqual(status, 201)
        code, t1 = r1["room_code"], r1["token"]
        self.assertEqual(len(r1["state"]["seats"]), 2)
        self.assertTrue(r1["state"]["seats"][1]["is_ai"])

        status, added = _http_json(self.port, "POST", f"/api/rooms/{code}/add_ai", {}, token=t1)
        self.assertEqual(status, 200)
        self.assertEqual(len(added["state"]["seats"]), 3)
        ai2_id = added["state"]["seats"][2]["player_id"]

        status, removed = _http_json(
            self.port, "POST", f"/api/rooms/{code}/remove_ai", {"target_player_id": ai2_id}, token=t1
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(removed["state"]["seats"]), 2)

        # 2. Start game and verify heuristic AI advances its setup & turns via tick()
        room = self.server.room_manager.get_room(code)
        room.start_game(r1["player_id"], seed=7)
        now = 2000.0
        # Complete human + AI setup
        for _ in range(12):
            g = room.game
            if g.phase.value == "PRE_ROLL":
                break
            cur = g.current_player_id
            seat = room._find_seat_by_id(cur)
            if seat.is_ai:
                now += 1.0
                self.assertTrue(room.tick(now=now))
            else:
                if "SETTLEMENT" in g.phase.value:
                    v = g.legal_settlement_vertices(cur, setup=True)[0]
                    room.handle_action(cur, "place_setup_settlement", {"vertex_id": v}, now=now)
                else:
                    e = g.legal_road_edges(cur, must_connect_vertex=g.setup_last_settlement_vertex)[0]
                    room.handle_action(cur, "place_setup_road", {"edge_id": e}, now=now)
        self.assertEqual(room.game.phase.value, "PRE_ROLL")
        self.assertEqual(room.game.turn_number, 1)


if __name__ == "__main__":
    unittest.main()
