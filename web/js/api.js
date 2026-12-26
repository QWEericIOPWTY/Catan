/**
 * HTTP API client, localStorage session manager, SSE + fallback polling,
 * visibilitychange foreground resync, and Render Free keep-alive heartbeat.
 */

const SESSION_KEY = "catan_session_v1";

export function saveSession(session) {
  try {
    localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  } catch (_) {}
}

export function loadSession() {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_) {
    return null;
  }
}

export function clearSession() {
  try {
    localStorage.removeItem(SESSION_KEY);
  } catch (_) {}
}

async function apiJson(method, path, body = null, token = null) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["X-Player-Token"] = token;
  const res = await fetch(path, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `请求失败 (${res.status})`);
  }
  return data;
}

export const api = {
  createRoom: (name, config) => apiJson("POST", "/api/rooms", { name, config }),
  joinRoom: (code, name, token = null) =>
    apiJson("POST", `/api/rooms/${encodeURIComponent(code)}/join`, token ? { token } : { name }),
  updateConfig: (code, token, config) =>
    apiJson("POST", `/api/rooms/${encodeURIComponent(code)}/config`, { config }, token),
  startGame: (code, token) =>
    apiJson("POST", `/api/rooms/${encodeURIComponent(code)}/start`, {}, token),
  setAutopilot: (code, token, targetPlayerId, enabled) =>
    apiJson(
      "POST",
      `/api/rooms/${encodeURIComponent(code)}/autopilot`,
      { target_player_id: targetPlayerId, enabled },
      token
    ),
  leaveRoom: (code, token) =>
    apiJson("POST", `/api/rooms/${encodeURIComponent(code)}/leave`, {}, token),
  sendAction: (code, token, action, payload = {}) =>
    apiJson("POST", `/api/rooms/${encodeURIComponent(code)}/action`, { action, ...payload }, token),
  fetchState: (code, token) =>
    apiJson("GET", `/api/rooms/${encodeURIComponent(code)}/state?token=${encodeURIComponent(token)}`),
};

export class RealtimeClient {
  constructor(onState, onError) {
    this.onState = onState;
    this.onError = onError;
    this.code = null;
    this.token = null;
    this.es = null;
    this.pollTimer = null;
    this.heartbeatTimer = null;
    this.boundVis = () => this._onVisibilityChange();
  }

  connect(code, token) {
    this.disconnect();
    this.code = code;
    this.token = token;
    this._openSSE();
    document.addEventListener("visibilitychange", this.boundVis);
    // Render Free keep-alive heartbeat every 45s while active tab is open
    this.heartbeatTimer = setInterval(() => {
      if (document.visibilityState === "visible") {
        fetch("/healthz", { cache: "no-store" }).catch(() => {});
      }
    }, 45000);
  }

  disconnect() {
    if (this.es) {
      this.es.close();
      this.es = null;
    }
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
    document.removeEventListener("visibilitychange", this.boundVis);
    this.code = null;
    this.token = null;
  }

  _openSSE() {
    if (!this.code || !this.token) return;
    const url = `/api/rooms/${encodeURIComponent(this.code)}/events?token=${encodeURIComponent(this.token)}`;
    const es = new EventSource(url);
    this.es = es;

    es.addEventListener("state", (ev) => {
      try {
        const snap = JSON.parse(ev.data);
        this._stopFallbackPoll();
        this.onState(snap);
      } catch (_) {}
    });

    es.onerror = () => {
      // Start lightweight polling fallback while EventSource reconnects
      this._startFallbackPoll();
    };
  }

  _startFallbackPoll() {
    if (this.pollTimer || !this.code || !this.token) return;
    this.pollTimer = setInterval(() => this.resyncNow(), 3000);
  }

  _stopFallbackPoll() {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  async resyncNow() {
    if (!this.code || !this.token) return;
    try {
      const res = await api.fetchState(this.code, this.token);
      if (res.state) this.onState(res.state);
    } catch (err) {
      if (this.onError) this.onError(err.message);
    }
  }

  _onVisibilityChange() {
    if (document.visibilityState === "visible" && this.code && this.token) {
      this.resyncNow();
      if (!this.es || this.es.readyState === EventSource.CLOSED) {
        this._openSSE();
      }
    }
  }
}
