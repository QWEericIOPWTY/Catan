"""Zero-dependency Python stdlib HTTP + SSE server for online multiplayer Catan (Render Free ready)."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import traceback
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from catan.room import RoomError, RoomManager
from catan.rules import GameError

WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_GLOBAL_SSE = 200


class CatanHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        room_manager: Optional[RoomManager] = None,
        dev_mode: bool = False,
    ) -> None:
        super().__init__(server_address, CatanRequestHandler)
        self.room_manager = room_manager or RoomManager(dev_mode=dev_mode)
        self.dev_mode: bool = self.room_manager.dev_mode
        self._sse_lock = threading.Lock()
        self._active_sse: int = 0
        self._stop_event = threading.Event()
        self._watchdog = threading.Thread(target=self._run_watchdog, daemon=True)
        self._watchdog.start()

    def _try_acquire_sse(self) -> bool:
        with self._sse_lock:
            if self._active_sse >= MAX_GLOBAL_SSE:
                return False
            self._active_sse += 1
            return True

    def _release_sse(self) -> None:
        with self._sse_lock:
            self._active_sse = max(0, self._active_sse - 1)

    def _run_watchdog(self) -> None:
        while not self._stop_event.wait(0.5):
            try:
                self.room_manager.tick_all()
            except Exception:
                traceback.print_exc(file=sys.stderr)

    def server_close(self) -> None:
        self._stop_event.set()
        self.room_manager.close_all_streams()
        super().server_close()


class CatanRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30.0

    def log_message(self, format: str, *args: Any) -> None:
        if os.environ.get("CATAN_QUIET_LOGS") == "1":
            return
        safe_args = tuple(
            re.sub(r"([?&]token=)[^&\s]+", r"\1[REDACTED]", str(a)) if isinstance(a, str) else a
            for a in args
        )
        super().log_message(format, *safe_args)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _read_json_body(self) -> Dict[str, Any]:
        """Always drain the full POST body so HTTP/1.1 Keep-Alive stays clean."""
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return {}
        try:
            length = int(raw_len)
        except ValueError:
            raise RoomError("Invalid Content-Length")
        if length <= 0:
            return {}
        if length > 1024 * 1024:
            raise RoomError("Request body too large")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise RoomError(f"Invalid JSON payload: {exc}") from exc
        if not isinstance(data, dict):
            raise RoomError("JSON payload must be an object")
        return data

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _extract_token(self, query: Dict[str, list], body: Optional[Dict[str, Any]] = None) -> Optional[str]:
        header_tok = self.headers.get("X-Player-Token")
        if header_tok:
            return header_tok.strip()
        if body and body.get("token"):
            return str(body["token"]).strip()
        qtok = query.get("token")
        if qtok:
            return qtok[0].strip()
        return None

    @property
    def room_manager(self) -> RoomManager:
        return self.server.room_manager  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # GET routes
    # ------------------------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            if path == "/healthz":
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "rooms": self.room_manager.room_count()},
                )
                return

            parts = [p for p in path.split("/") if p]
            if parts == ["api", "rooms"]:
                self._send_json(HTTPStatus.OK, {"ok": True, "rooms": self.room_manager.list_open_rooms()})
                return
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "rooms":
                code, sub = parts[2], parts[3]
                if sub == "state":
                    self._handle_get_state(code, query)
                    return
                if sub == "events":
                    self._handle_sse(code, query)
                    return
                if sub == "save":
                    room = self.room_manager.get_room(code)
                    token = self._extract_token(query)
                    seat = room.authenticate(token)
                    save_payload = room.export_save(seat.player_id)
                    mode = save_payload["meta"]["mode"]
                    turn = save_payload["meta"]["turn_number"]
                    stamp = time.strftime("%Y%m%d-%H%M", time.localtime())
                    filename = f"catan-save-{mode}-T{turn}-{stamp}.json"
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "filename": filename, "save": save_payload},
                    )
                    return

            self._serve_static(path)
        except PermissionError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
        except (RoomError, GameError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _handle_get_state(self, code: str, query: Dict[str, list]) -> None:
        room = self.room_manager.get_room(code)
        token = self._extract_token(query)
        principal_id, is_spec, _name, _color = room.authenticate_any(token)

        # Optional long-poll support: wait briefly if client already has current version
        since_raw = query.get("since_version")
        wait_raw = query.get("wait")
        if since_raw and wait_raw:
            try:
                since_ver = int(since_raw[0])
                wait_sec = min(20.0, max(0.0, float(wait_raw[0])))
            except ValueError:
                since_ver, wait_sec = -1, 0.0
            if room.version <= since_ver and wait_sec > 0:
                q = room.subscribe(principal_id, track_presence=False)
                try:
                    if room.version <= since_ver:
                        try:
                            q.get(timeout=wait_sec)
                        except queue.Empty:
                            pass
                finally:
                    room.unsubscribe(principal_id, q, track_presence=False)

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "state": room.project_for(principal_id, is_spectator=is_spec)},
        )

    def _handle_sse(self, code: str, query: Dict[str, list]) -> None:
        room = self.room_manager.get_room(code)
        token = self._extract_token(query)
        principal_id, is_spec, _name, _color = room.authenticate_any(token)

        srv: CatanHTTPServer = self.server  # type: ignore[assignment]
        if not srv._try_acquire_sse():
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "Too many active streams"})
            return

        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            self.connection.settimeout(10.0)
        except OSError:
            pass

        q = room.subscribe(principal_id)
        try:
            # Push initial snapshot immediately upon connect
            last_sent = -1
            while not srv._stop_event.is_set():
                if room.version != last_sent:
                    snapshot = room.project_for(principal_id, is_spectator=is_spec)
                    last_sent = snapshot["version"]
                    msg = f"event: state\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                try:
                    item = q.get(timeout=15.0)
                    if item is None:
                        break
                except queue.Empty:
                    if srv._stop_event.is_set():
                        break
                    # Heartbeat comment keeps Render/proxy connections alive
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            pass
        finally:
            room.unsubscribe(principal_id, q)
            srv._release_sse()

    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden path"})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        data = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype and target.suffix.lower() == ".webp":
            ctype = "image/webp"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        if rel.startswith("assets/"):
            self.send_header("Cache-Control", "public, max-age=604800, immutable")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------
    # POST routes
    # ------------------------------------------------------------------
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            body = self._read_json_body()
            parts = [p for p in path.split("/") if p]

            # POST /api/rooms -> create room
            if parts == ["api", "rooms"]:
                name = str(body.get("name") or "Host")
                room, seat = self.room_manager.create_room(name, body.get("config"))
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "ok": True,
                        "room_code": room.room_code,
                        "player_id": seat.player_id,
                        "token": seat.token,
                        "state": room.project_for(seat.player_id),
                    },
                )
                return

            # POST /api/rooms/import -> create room directly from a saved JSON snapshot
            if parts == ["api", "rooms", "import"]:
                name = str(body.get("name") or "")
                save_obj = body.get("save")
                room, seat = self.room_manager.create_room_from_save(name, save_obj)
                self._send_json(
                    HTTPStatus.CREATED,
                    {
                        "ok": True,
                        "room_code": room.room_code,
                        "player_id": seat.player_id,
                        "token": seat.token,
                        "state": room.project_for(seat.player_id),
                    },
                )
                return

            if len(parts) == 4 and parts[0] == "api" and parts[1] == "rooms":
                code, sub = parts[2], parts[3]
                room = self.room_manager.get_room(code)

                if sub == "join":
                    token = self._extract_token(query, body)
                    seat, reconnected = room.join(name=body.get("name"), token=token)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "room_code": room.room_code,
                            "player_id": seat.player_id,
                            "token": seat.token,
                            "is_spectator": False,
                            "reconnected": reconnected,
                            "state": room.project_for(seat.player_id, is_spectator=False),
                        },
                    )
                    return

                if sub == "spectate":
                    token = self._extract_token(query, body)
                    spec, reconnected = room.join_spectator(name=body.get("name"), token=token)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "room_code": room.room_code,
                            "player_id": spec.spectator_id,
                            "token": spec.token,
                            "is_spectator": True,
                            "reconnected": reconnected,
                            "state": room.project_for(spec.spectator_id, is_spectator=True),
                        },
                    )
                    return

                token = self._extract_token(query, body)
                if sub in ("chat", "emote", "leave"):
                    principal_id, is_spec, _name, _color = room.authenticate_any(token)
                    if sub == "chat":
                        room.push_chat(principal_id, is_spec, str(body.get("text") or ""))
                    elif sub == "emote":
                        room.push_emote(principal_id, is_spec, str(body.get("emote") or ""))
                    elif sub == "leave":
                        room.leave(principal_id)
                        state_out = room.project_for(principal_id, is_spectator=is_spec)
                        self.room_manager.remove_if_empty_lobby(room.room_code)
                        self._send_json(HTTPStatus.OK, {"ok": True, "state": state_out})
                        return
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "state": room.project_for(principal_id, is_spectator=is_spec)},
                    )
                    return

                seat = room.authenticate(token)

                if sub == "config":
                    room.update_config(seat.player_id, body.get("config", body))
                elif sub == "color":
                    room.pick_color(seat.player_id, str(body.get("color") or ""))
                elif sub == "first_player":
                    room.set_first_player(seat.player_id, body.get("player_id"))
                elif sub == "start":
                    room.start_game(seat.player_id, seed=body.get("seed"))
                elif sub == "rematch":
                    room.rematch(seat.player_id, seed=body.get("seed"))
                elif sub == "add_ai":
                    room.add_ai(seat.player_id, name=body.get("name"))
                elif sub == "remove_ai":
                    room.remove_ai(seat.player_id, str(body["target_player_id"]))
                elif sub == "autopilot":
                    room.set_autopilot(
                        seat.player_id,
                        str(body["target_player_id"]),
                        bool(body["enabled"]),
                    )
                elif sub == "action":
                    action = str(body.get("action") or "")
                    room.handle_action(seat.player_id, action, body)
                elif sub == "load":
                    room.load_save(seat.player_id, body.get("save"))
                elif sub == "dev":
                    room.handle_dev_action(seat.player_id, str(body.get("kind") or ""))
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown room endpoint"})
                    return

                self._send_json(HTTPStatus.OK, {"ok": True, "state": room.project_for(seat.player_id)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Endpoint not found"})
        except PermissionError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
        except (RoomError, GameError, KeyError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser(description="Catan multiplayer HTTP + SSE server")
    parser.add_argument("--host", default=None, help="Bind host (default: 0.0.0.0 in --cloud, else 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: $PORT or 8000)")
    parser.add_argument("--cloud", action="store_true", help="Bind 0.0.0.0 and respect $PORT for Render")
    parser.add_argument("--dev", action="store_true", help="Enable local dev endpoints (disabled in --cloud)")
    args = parser.parse_args()

    host = args.host or ("0.0.0.0" if args.cloud else "127.0.0.1")
    port = args.port or int(os.environ.get("PORT", "8000"))
    dev_mode = False if args.cloud else bool(args.dev or os.environ.get("CATAN_DEV_MODE") == "1")

    server = CatanHTTPServer((host, port), dev_mode=dev_mode)
    print(f"Catan server listening on http://{host}:{port} (cloud={args.cloud}, dev_mode={dev_mode})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
