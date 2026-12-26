/**
 * Main Catan frontend application controller.
 * Connects lobby, waiting room, heraldic desktop/mobile HUD, SVG board, confirm bar, and modals.
 */

import { api, clearSession, loadSession, RealtimeClient, saveSession } from "./api.js";
import { BoardView } from "./board_svg.js";
import { HUD_SVG, renderDieSvg } from "./icons.js";
import { ModalManager } from "./modals.js";
import { BUILD_COSTS, PLAYER_COLORS, RESOURCE_META, RESOURCES, formatBundleHtml } from "./theme.js";

const $ = (id) => document.getElementById(id);

const appState = {
  session: null,      // { room_code, player_id, token }
  room: null,         // latest projected room snapshot
  buildMode: null,    // "road" | "settlement" | "city" | null
  pendingConfirm: null, // { action, payload, targetId, label, cost }
  lastDiceKey: null,
  finalShown: false,
};

let toastTimer = null;
function showToast(msg) {
  const el = $("game-toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function showLobbyError(id, msg) {
  const el = $(id);
  if (!msg) { el.classList.add("hidden"); return; }
  el.textContent = msg;
  el.classList.remove("hidden");
}

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderCostIcons(costObj) {
  let html = "";
  for (const r of RESOURCES) {
    const n = costObj[r] || 0;
    for (let i = 0; i < n; i++) {
      html += RESOURCE_META[r].svg;
    }
  }
  return html;
}

async function sendAction(action, payload = {}) {
  if (!appState.session) return false;
  try {
    const res = await api.sendAction(appState.session.room_code, appState.session.token, action, payload);
    if (res.state) onRoomState(res.state);
    return true;
  } catch (err) {
    showToast(err.message);
    return false;
  }
}

function returnToLobby() {
  realtime.disconnect();
  clearSession();
  appState.session = null;
  appState.room = null;
  appState.buildMode = null;
  appState.pendingConfirm = null;
  appState.finalShown = false;
  showScreen("lobby");
}

const modals = new ModalManager(
  $("modal-backdrop"),
  $("modal-box"),
  $("btn-resume-modal"),
  { sendAction, showToast, returnToLobby }
);

const boardView = new BoardView($("catan-svg"), $("board-viewport"), {
  onSelectVertex: (vid) => handleBoardPick("vertex", vid),
  onSelectEdge: (eid) => handleBoardPick("edge", eid),
  onSelectTile: (tid) => handleBoardPick("tile", tid),
});

const realtime = new RealtimeClient(
  (snap) => onRoomState(snap),
  (errMsg) => showToast(errMsg)
);

function showScreen(name) {
  $("lobby-screen").classList.toggle("hidden", name !== "lobby");
  $("waiting-screen").classList.toggle("hidden", name !== "waiting");
  $("game-screen").classList.toggle("hidden", name !== "game");
}

// ==================== BOARD PICK & FIG-5 CONFIRM BAR ====================
function handleBoardPick(kind, id) {
  const g = appState.room?.game;
  if (!g) return;

  if (kind === "vertex") {
    if (g.phase === "SETUP_ROUND_1_SETTLEMENT" || g.phase === "SETUP_ROUND_2_SETTLEMENT") {
      appState.pendingConfirm = { action: "place_setup_settlement", payload: { vertex_id: id }, targetId: id, label: "在此放置初始村庄？", cost: null };
    } else if (appState.buildMode === "settlement") {
      appState.pendingConfirm = { action: "build_settlement", payload: { vertex_id: id }, targetId: id, label: "在此建造村庄？", cost: BUILD_COSTS.settlement };
    } else if (appState.buildMode === "city") {
      appState.pendingConfirm = { action: "upgrade_city", payload: { vertex_id: id }, targetId: id, label: "升级为城市？", cost: BUILD_COSTS.city };
    }
  } else if (kind === "edge") {
    if (g.phase === "SETUP_ROUND_1_ROAD" || g.phase === "SETUP_ROUND_2_ROAD") {
      appState.pendingConfirm = { action: "place_setup_road", payload: { edge_id: id }, targetId: id, label: "在此放置初始道路？", cost: null };
    } else if (g.phase === "ROAD_BUILDING") {
      appState.pendingConfirm = { action: "place_road_building_road", payload: { edge_id: id }, targetId: id, label: "修建免费道路？", cost: null };
    } else if (appState.buildMode === "road") {
      appState.pendingConfirm = { action: "build_road", payload: { edge_id: id }, targetId: id, label: "在此修建道路？", cost: BUILD_COSTS.road };
    }
  } else if (kind === "tile" && g.phase === "ROBBER_MOVE") {
    appState.pendingConfirm = { action: "move_robber", payload: { tile_id: id }, targetId: id, label: "将强盗移至该地块？", cost: null };
  }
  renderGame();
}

$("btn-confirm-no").onclick = () => {
  appState.pendingConfirm = null;
  renderGame();
};

$("btn-confirm-yes").onclick = async () => {
  if (!appState.pendingConfirm) return;
  const { action, payload } = appState.pendingConfirm;
  appState.pendingConfirm = null;
  appState.buildMode = null;
  await sendAction(action, payload);
};

// ==================== STATE UPDATES ====================
function onRoomState(snap) {
  appState.room = snap;
  if (snap.status === "lobby") {
    showScreen("waiting");
    renderWaitingRoom(snap);
  } else {
    showScreen("game");
    renderGame();
  }
}

function renderWaitingRoom(snap) {
  $("wait-room-code").textContent = snap.room_code;
  const c = snap.config;
  $("wait-config-summary").textContent =
    `模式：${c.mode === "1v1_fast" ? "1v1 极速局" : "标准局"} · 目标 ${c.victory_points} 分 · ${c.board_type === "beginner" ? "新手平衡图" : "随机公平图"}` +
    (c.balanced_dice ? " · 平衡骰子" : "") +
    (c.friendly_robber ? " · 友善强盗" : "") +
    (c.infinite_bank ? " · 无限银行" : "");

  $("wait-seat-count").textContent = snap.seats.length;
  $("wait-max-players").textContent = snap.max_players;
  $("wait-seats-list").innerHTML = snap.seats.map((s) => `
    <div class="seat-row">
      <div><span class="seat-dot ${s.connected ? "on" : "off"}"></span>${esc(s.name)}${s.player_id === snap.host_player_id ? " [房主]" : ""}</div>
      <span style="font-size:12px;color:#6c5b43;">${s.player_id === snap.viewer_id ? "（你）" : ""}</span>
    </div>
  `).join("");

  const isHost = snap.viewer_id === snap.host_player_id;
  const canStart = isHost && snap.seats.length >= 2;
  $("btn-start-game").classList.toggle("hidden", !isHost);
  $("btn-start-game").disabled = !canStart;
  $("wait-nonhost-tip").classList.toggle("hidden", isHost);
}

function getActiveBoardTargets(game) {
  const la = game.legal_actions || {};
  if (!la.is_active) return { type: null, ids: [] };
  if (game.phase === "SETUP_ROUND_1_SETTLEMENT" || game.phase === "SETUP_ROUND_2_SETTLEMENT") {
    return { type: "vertex", ids: la.settlement_vertices || [] };
  }
  if (game.phase === "SETUP_ROUND_1_ROAD" || game.phase === "SETUP_ROUND_2_ROAD" || game.phase === "ROAD_BUILDING") {
    return { type: "edge", ids: la.road_edges || [] };
  }
  if (game.phase === "ROBBER_MOVE") {
    return { type: "tile", ids: la.robber_tiles || [] };
  }
  if (game.phase === "MAIN") {
    if (appState.buildMode === "road") return { type: "edge", ids: la.road_edges || [] };
    if (appState.buildMode === "settlement") return { type: "vertex", ids: la.settlement_vertices || [] };
    if (appState.buildMode === "city") return { type: "vertex", ids: la.city_vertices || [] };
  }
  return { type: null, ids: [] };
}

function phaseStatusText(snap) {
  const g = snap.game;
  const active = g.players.find((p) => p.player_id === g.current_player_id);
  const name = active ? active.name : "";
  const isMe = g.current_player_id === snap.viewer_id;
  const map = {
    SETUP_ROUND_1_SETTLEMENT: isMe ? "开局第 1 轮：请选择你的第 1 座村庄" : `等待 ${name} 放置第 1 座村庄…`,
    SETUP_ROUND_1_ROAD:       isMe ? "开局第 1 轮：请连接第 1 条道路" : `等待 ${name} 放置第 1 条道路…`,
    SETUP_ROUND_2_SETTLEMENT: isMe ? "开局第 2 轮：请选择第 2 座村庄（领初始资源）" : `等待 ${name} 放置第 2 座村庄…`,
    SETUP_ROUND_2_ROAD:       isMe ? "开局第 2 轮：请连接第 2 条道路" : `等待 ${name} 放置第 2 条道路…`,
    PRE_ROLL:                 isMe ? "你的回合：请掷骰子（或先打 1 张发展卡）" : `轮到 ${name} 掷骰子…`,
    DISCARD:                  "掷出了 7！等待手牌超限玩家并行弃牌…",
    ROBBER_MOVE:              isMe ? "请点击地块移动强盗" : `等待 ${name} 移动强盗…`,
    ROBBER_STEAL:             isMe ? "请选择要抢劫的相邻对手" : `等待 ${name} 选择抢劫对象…`,
    ROAD_BUILDING:            isMe ? `道路建设卡：还可免费修 ${g.road_building_remaining} 条路` : `${name} 正在使用道路建设卡…`,
    MAIN:                     isMe ? "你的主行动阶段：可自由交易、建造或结束回合" : `${name} 正在行动中…`,
    GAME_OVER:                `对局结束！胜者：${g.players.find((p) => p.player_id === g.winner_id)?.name || ""}`,
  };
  return map[g.phase] || g.phase;
}

function renderRobberFloatCard(g) {
  const card = $("robber-float-card");
  if (g.phase !== "DISCARD" && g.phase !== "ROBBER_MOVE" && g.phase !== "ROBBER_STEAL") {
    card.classList.add("hidden");
    return;
  }
  const active = g.players.find((p) => p.player_id === g.current_player_id);
  let desc = "";
  if (g.phase === "DISCARD") {
    const names = Object.entries(g.pending_discards || {})
      .filter(([, cnt]) => cnt > 0)
      .map(([pid, cnt]) => {
        const p = g.players.find((x) => x.player_id === pid);
        return `${esc(p?.name)}（需弃 ${cnt} 张）`;
      });
    desc = `手牌超过上限的玩家需弃掉一半资源：<br/>${names.join("、") || "处理中…"}`;
  } else if (g.phase === "ROBBER_MOVE") {
    desc = `等待 <strong>${esc(active?.name)}</strong> 将强盗移至新地块，封锁该地块的资源产出。`;
  } else {
    desc = `等待 <strong>${esc(active?.name)}</strong> 从强盗相邻的对手手中随机抽取 1 张资源。`;
  }

  card.innerHTML = `
    <div>${HUD_SVG.robber}</div>
    <div class="robber-float-title">强盗 · Robber</div>
    <div class="ornament-divider">◆</div>
    <div class="robber-float-desc">${desc}</div>
  `;
  card.classList.remove("hidden");
}

function renderGame() {
  const snap = appState.room;
  if (!snap || !snap.game) return;
  const g = snap.game;
  const me = g.players.find((p) => p.player_id === snap.viewer_id);
  const la = g.legal_actions || {};
  const isHost = snap.viewer_id === snap.host_player_id;

  const targets = getActiveBoardTargets(g);
  if (appState.pendingConfirm && !targets.ids.includes(appState.pendingConfirm.targetId)) {
    appState.pendingConfirm = null;
  }

  // 1. Status banner & tactile SVG dice
  $("status-banner").textContent = phaseStatusText(snap);
  if (g.last_roll) {
    const key = `${g.turn_number}-${g.last_roll[0]}-${g.last_roll[1]}`;
    $("die-1").innerHTML = renderDieSvg(g.last_roll[0], "red");
    $("die-2").innerHTML = renderDieSvg(g.last_roll[1], "yellow");
    if (key !== appState.lastDiceKey) {
      appState.lastDiceKey = key;
      $("die-1").classList.remove("rolling");
      $("die-2").classList.remove("rolling");
      void $("die-1").offsetWidth;
      $("die-1").classList.add("rolling");
      $("die-2").classList.add("rolling");
    }
  } else {
    $("die-1").innerHTML = renderDieSvg("?", "red");
    $("die-2").innerHTML = renderDieSvg("?", "yellow");
  }

  // 2. Desktop Left Heraldic Players HUD (Fig 1 & 2) + Mobile Top Bar
  const seatMap = Object.fromEntries(snap.seats.map((s) => [s.player_id, s]));
  $("desktop-players-list").innerHTML = g.players.map((p) => {
    const isAct = p.player_id === g.current_player_id;
    const isDiscarding = g.phase === "DISCARD" && g.pending_discards[p.player_id];
    const seat = seatMap[p.player_id] || {};
    const vpDisplay = p.player_id === snap.viewer_id ? p.total_vp : p.public_vp;
    const pColor = PLAYER_COLORS[p.color] || "#555";
    const initial = (p.name || "?").trim().slice(0, 1).toUpperCase();
    return `
      <div class="player-herald ${isAct ? "active-turn" : ""}">
        <div class="hex-avatar-wrap">
          <div class="hex-avatar" style="background:${pColor};">${esc(initial)}</div>
          <div class="vp-diamond-badge" title="胜利分"><span>${vpDisplay}</span></div>
        </div>
        <div class="player-ribbon-col">
          <div class="name-swallowtail" style="background:${pColor};">
            ${esc(p.name)}${p.player_id === snap.viewer_id ? " (你)" : ""}${!seat.connected ? " [离线]" : ""}
          </div>
          <div class="pennant-row">
            <div class="mini-pennant" title="资源手牌数">${HUD_SVG.bag}<b>${p.hand_size}</b></div>
            <div class="mini-pennant" title="未打发展卡">${HUD_SVG.dev}<b>${p.unplayed_dev_cards}</b></div>
            <div class="mini-pennant" title="已打骑士数">${HUD_SVG.knight}<b>${p.knights_played}</b></div>
            <div class="mini-pennant" title="最长道路">${HUD_SVG.road}<b>${p.longest_road_length}</b></div>
          </div>
          ${isHost && !seat.connected ? `
            <div class="autopilot-chip">
              <span>极简托管</span>
              <button class="btn btn-sm ${seat.autopilot ? "btn-gold" : "btn-ghost"}" data-auto-pid="${p.player_id}" data-auto-val="${!seat.autopilot}">
                ${seat.autopilot ? "已开启" : "开启"}
              </button>
            </div>` : ""}
        </div>
        ${isDiscarding ? `<div class="acting-bubble">…</div>` : ""}
      </div>
    `;
  }).join("");

  $("desktop-players-list").querySelectorAll("[data-auto-pid]").forEach((btn) => {
    btn.onclick = () => api.setAutopilot(
      appState.session.room_code,
      appState.session.token,
      btn.dataset.autoPid,
      btn.dataset.autoVal === "true"
    ).then((r) => r.state && onRoomState(r.state)).catch((e) => showToast(e.message));
  });

  $("mobile-players-bar").innerHTML = g.players.map((p) => {
    const isAct = p.player_id === g.current_player_id;
    const vpDisplay = p.player_id === snap.viewer_id ? p.total_vp : p.public_vp;
    return `
      <div class="m-player-chip ${isAct ? "active-turn" : ""}">
        <div class="m-player-top">
          <span class="m-dot" style="background:${PLAYER_COLORS[p.color]};"></span>
          <span class="m-name">${esc(p.name)}</span>
          <span>${vpDisplay}分</span>
        </div>
        <div class="m-sub">
          <span>${HUD_SVG.bag}${p.hand_size}</span>
          <span>${HUD_SVG.knight}${p.knights_played}</span>
          <span>${HUD_SVG.road}${p.longest_road_length}</span>
        </div>
      </div>
    `;
  }).join("");

  // Awards banners (Fig 1 & 4 — tint claimed banner with holder's color)
  const armyHolder = g.players.find((p) => p.player_id === g.largest_army.holder);
  const roadHolder = g.players.find((p) => p.player_id === g.longest_road.holder);
  const armyEl = $("award-army");
  const roadEl = $("award-road");
  armyEl.querySelector(".award-holder").textContent = armyHolder ? `${armyHolder.name} (${g.largest_army.size})` : "无人 (≥3)";
  roadEl.querySelector(".award-holder").textContent = roadHolder ? `${roadHolder.name} (${g.longest_road.length})` : "无人 (≥5)";
  armyEl.classList.toggle("claimed", Boolean(armyHolder));
  roadEl.classList.toggle("claimed", Boolean(roadHolder));
  armyEl.style.background = armyHolder ? PLAYER_COLORS[armyHolder.color] : "";
  roadEl.style.background = roadHolder ? PLAYER_COLORS[roadHolder.color] : "";

  // Fig 2 Floating Robber Event Card
  renderRobberFloatCard(g);

  // 3. Bottom personal resources bar with custom mini-hex SVGs & LIVE COST DELTA PREVIEW
  const previewCost = appState.pendingConfirm?.cost || (appState.buildMode ? BUILD_COSTS[appState.buildMode] : null);
  if (me && me.resources) {
    $("my-resources-bar").innerHTML = RESOURCES.map((r) => {
      const cur = me.resources[r] || 0;
      const cost = previewCost ? (previewCost[r] || 0) : 0;
      const countHtml = cost > 0
        ? `${cur}<span class="delta-down">→${Math.max(0, cur - cost)}</span>`
        : `${cur}`;
      const rate = me.bank_rates ? `${me.bank_rates[r]}:1` : "";
      return `
        <div class="res-chip">
          ${RESOURCE_META[r].svg}
          <span class="res-count">${countHtml}</span>
          <span class="res-rate">${rate}</span>
        </div>
      `;
    }).join("");

    $("left-roads").textContent = me.roads_left;
    $("left-settlements").textContent = me.settlements_left;
    $("left-cities").textContent = me.cities_left;
    $("left-devdeck").textContent = g.dev_deck_remaining;
    $("my-dev-count").textContent = me.unplayed_dev_cards;
  }

  // 4. Action buttons state
  const isMain = la.is_active && g.phase === "MAIN";
  $("btn-mode-road").disabled = !(isMain && (la.road_edges || []).length > 0);
  $("btn-mode-settlement").disabled = !(isMain && (la.settlement_vertices || []).length > 0);
  $("btn-mode-city").disabled = !(isMain && (la.city_vertices || []).length > 0);
  $("btn-buy-dev").disabled = !(isMain && la.can_buy_dev_card);

  ["road", "settlement", "city"].forEach((m) => {
    $(`btn-mode-${m}`).classList.toggle("selected", appState.buildMode === m);
  });

  $("btn-roll-dice").classList.toggle("hidden", !la.can_roll);
  $("btn-end-turn").classList.toggle("hidden", !la.can_end_turn);

  // 5. Action Confirm Bar (Fig 5)
  if (appState.pendingConfirm) {
    $("confirm-text").textContent = appState.pendingConfirm.label;
    $("confirm-bar").classList.remove("hidden");
  } else {
    $("confirm-bar").classList.add("hidden");
  }

  // 6. Incoming trade alert
  renderIncomingTradeAlert(snap);

  // 7. Event log panel
  if (!$("side-panel").classList.contains("hidden")) {
    renderEventLog(g);
  }

  // 8. Render SVG Board
  boardView.render(g, {
    activeTargets: targets,
    pendingConfirm: appState.pendingConfirm,
  });

  // 9. Auto-triggered modals & live refresh
  if (g.phase === "GAME_OVER" && !appState.finalShown) {
    appState.finalShown = true;
    modals.openFinalScores(snap);
  } else if (g.phase === "DISCARD" && (la.must_discard_count || 0) > 0) {
    modals.openDiscard(snap);
  } else if (g.phase === "ROBBER_STEAL" && la.is_active) {
    modals.openSteal(snap);
  } else if (modals.isOpen("trade") && !modals.peeking) {
    modals.renderTrade(snap);
  } else if (modals.isOpen("dev") && !modals.peeking) {
    modals.renderDevCards(snap);
  } else if (modals.isOpen("discard") && (la.must_discard_count || 0) === 0) {
    modals.close();
  }
}

function renderIncomingTradeAlert(snap) {
  const g = snap.game;
  const box = $("incoming-trade-box");
  const myId = snap.viewer_id;
  const pendingForMe = (g.trade_offers || []).filter(
    (o) => o.status === "open" && o.initiator_id !== myId && o.responses[myId] === "pending"
  );
  if (!pendingForMe.length || modals.isOpen()) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = pendingForMe.map((o) => {
    const init = g.players.find((p) => p.player_id === o.initiator_id);
    return `
      <div class="trade-alert-card">
        <div><strong>${esc(init?.name)}</strong> 发起交易 (${o.expires_in_sec}s)</div>
        <div style="margin:6px 0;display:flex;flex-wrap:wrap;align-items:center;gap:4px;">
          <span>给你：</span>${formatBundleHtml(o.give)}
          <span style="margin:0 4px;">｜</span>
          <span>索要：</span>${formatBundleHtml(o.want)}
        </div>
        <div style="display:flex;gap:6px;">
          <button class="btn btn-teal btn-sm" data-quick-resp="${o.offer_id}" data-r="accept">接受</button>
          <button class="btn btn-crimson btn-sm" data-quick-resp="${o.offer_id}" data-r="reject">拒绝</button>
          <button class="btn btn-ghost btn-sm" data-quick-mute="1">本回合免打扰</button>
        </div>
      </div>
    `;
  }).join("");

  box.querySelectorAll("[data-quick-resp]").forEach((b) => {
    b.onclick = () => sendAction("respond_trade", { offer_id: b.dataset.quickResp, response: b.dataset.r });
  });
  box.querySelectorAll("[data-quick-mute]").forEach((b) => {
    b.onclick = () => sendAction("toggle_trade_mute", { muted: true });
  });
}

function renderEventLog(g) {
  const nameOf = (pid) => esc(g.players.find((p) => p.player_id === pid)?.name || pid);
  const lines = [...(g.event_log || [])].reverse().map((ev) => {
    switch (ev.type) {
      case "dice_rolled": return `${nameOf(ev.player_id)} 掷出 ${ev.dice[0]}+${ev.dice[1]} = <strong>${ev.total}</strong>`;
      case "built_road": return `${nameOf(ev.player_id)} 修建了 1 条道路`;
      case "built_settlement": return `${nameOf(ev.player_id)} 建造了 1 座村庄`;
      case "upgraded_city": return `${nameOf(ev.player_id)} 升级了 1 座城市`;
      case "bought_dev_card": return `${nameOf(ev.player_id)} 购买了 1 张发展卡`;
      case "played_dev_card": return `${nameOf(ev.player_id)} 打出了 ${esc(ev.card)}`;
      case "bank_trade": return `${nameOf(ev.player_id)} 港口/银行兑换 (${ev.rate}:1)`;
      case "trade_completed": return `${nameOf(ev.initiator_id)} 与 ${nameOf(ev.counterparty_id)} 达成交易`;
      case "robber_moved": return `${nameOf(ev.player_id)} 移动了强盗`;
      case "robber_stole": return `${nameOf(ev.thief_id)} 抢走了 ${nameOf(ev.victim_id)} 1 张资源`;
      case "longest_road_changed": return `最长道路转移给 ${ev.new_holder ? nameOf(ev.new_holder) : "公共区"}`;
      case "largest_army_changed": return `最大军队转移给 ${nameOf(ev.new_holder)}`;
      case "game_over": return `${nameOf(ev.winner_id)} 达到 ${ev.total_vp} 分获胜！`;
      default: return `• ${esc(ev.type)}`;
    }
  });
  $("side-panel-body").innerHTML = lines.map((l) => `<div class="log-entry">${l}</div>`).join("") || "<div class='muted-tip'>暂无记录</div>";
}

// ==================== WIRE UP UI CONTROLS ====================
$("tab-create").onclick = () => {
  $("tab-create").classList.add("active");
  $("tab-join").classList.remove("active");
  $("panel-create").classList.remove("hidden");
  $("panel-join").classList.add("hidden");
};
$("tab-join").onclick = () => {
  $("tab-join").classList.add("active");
  $("tab-create").classList.remove("active");
  $("panel-join").classList.remove("hidden");
  $("panel-create").classList.add("hidden");
};

$("cfg-mode").onchange = () => {
  const is1v1 = $("cfg-mode").value === "1v1_fast";
  $("cfg-vp").value = is1v1 ? "15" : "10";
  $("cfg-balanced-dice").checked = is1v1;
  $("cfg-friendly-robber").checked = is1v1;
};

$("btn-create-room").onclick = async () => {
  showLobbyError("lobby-error", "");
  const name = $("create-name").value.trim() || "Host";
  const config = {
    mode: $("cfg-mode").value,
    victory_points: Number($("cfg-vp").value),
    board_type: $("cfg-board").value,
    balanced_dice: $("cfg-balanced-dice").checked,
    friendly_robber: $("cfg-friendly-robber").checked,
    infinite_bank: $("cfg-infinite-bank").checked,
    turn_timeout_sec: $("cfg-timeout").value ? Number($("cfg-timeout").value) : null,
  };
  try {
    const res = await api.createRoom(name, config);
    enterRoom(res.room_code, res.player_id, res.token, res.state);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  }
};

$("btn-join-room").onclick = async () => {
  showLobbyError("lobby-error", "");
  const code = $("join-code").value.trim();
  const name = $("join-name").value.trim() || "Player";
  if (!code) { showLobbyError("lobby-error", "请输入 4 位房间号"); return; }
  try {
    const res = await api.joinRoom(code, name);
    enterRoom(res.room_code, res.player_id, res.token, res.state);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  }
};

function enterRoom(room_code, player_id, token, initialState) {
  appState.session = { room_code, player_id, token };
  saveSession(appState.session);
  onRoomState(initialState);
  realtime.connect(room_code, token);
}

$("btn-copy-invite").onclick = async () => {
  const code = appState.session?.room_code;
  if (!code) return;
  const link = `${window.location.origin}/?room=${code}`;
  try {
    await navigator.clipboard.writeText(link);
    $("btn-copy-invite").textContent = "已复制链接 ✓";
    setTimeout(() => { $("btn-copy-invite").textContent = "复制邀请链接"; }, 1800);
  } catch (_) {
    prompt("复制邀请链接发给好友：", link);
  }
};

$("btn-start-game").onclick = async () => {
  showLobbyError("waiting-error", "");
  try {
    const res = await api.startGame(appState.session.room_code, appState.session.token);
    if (res.state) onRoomState(res.state);
  } catch (err) {
    showLobbyError("waiting-error", err.message);
  }
};

$("btn-leave-waiting").onclick = async () => {
  if (appState.session) {
    api.leaveRoom(appState.session.room_code, appState.session.token).catch(() => {});
  }
  returnToLobby();
};

["road", "settlement", "city"].forEach((mode) => {
  $(`btn-mode-${mode}`).onclick = () => {
    appState.buildMode = appState.buildMode === mode ? null : mode;
    appState.pendingConfirm = null;
    renderGame();
  };
});
$("btn-buy-dev").onclick = () => sendAction("buy_dev_card");
$("btn-roll-dice").onclick = () => sendAction("roll_dice");
$("btn-end-turn").onclick = () => {
  appState.buildMode = null;
  appState.pendingConfirm = null;
  sendAction("end_turn");
};
$("btn-open-trade").onclick = () => appState.room && modals.openTrade(appState.room, "players");
$("btn-open-dev").onclick = () => appState.room && modals.openDevCards(appState.room);

$("btn-zoom-in").onclick = () => boardView.zoomIn();
$("btn-zoom-out").onclick = () => boardView.zoomOut();
$("btn-zoom-reset").onclick = () => boardView.resetView();
$("btn-toggle-log").onclick = () => {
  const panel = $("side-panel");
  panel.classList.toggle("hidden");
  if (!panel.classList.contains("hidden") && appState.room?.game) renderEventLog(appState.room.game);
};
$("btn-close-side").onclick = () => $("side-panel").classList.add("hidden");

// ==================== STARTUP: STATIC SVG INIT + URL ?room=XXXX + RECONNECT ====================
(function init() {
  // Populate static custom SVG icons (zero OS emoji fallback)
  $("award-army-icon").innerHTML = HUD_SVG.knight;
  $("award-road-icon").innerHTML = HUD_SVG.road;
  $("cost-road").innerHTML = renderCostIcons(BUILD_COSTS.road);
  $("cost-settlement").innerHTML = renderCostIcons(BUILD_COSTS.settlement);
  $("cost-city").innerHTML = renderCostIcons(BUILD_COSTS.city);
  $("cost-dev").innerHTML = renderCostIcons(BUILD_COSTS.dev_card);
  $("die-1").innerHTML = renderDieSvg("?", "red");
  $("die-2").innerHTML = renderDieSvg("?", "yellow");

  const params = new URLSearchParams(window.location.search);
  const urlRoom = params.get("room");
  if (urlRoom) {
    $("join-code").value = urlRoom.slice(0, 4);
    $("tab-join").click();
  }

  const saved = loadSession();
  if (saved && saved.room_code && saved.token) {
    $("reconnect-code").textContent = saved.room_code;
    $("reconnect-banner").classList.remove("hidden");
    $("btn-reconnect").onclick = async () => {
      try {
        const res = await api.joinRoom(saved.room_code, null, saved.token);
        enterRoom(res.room_code, res.player_id, res.token, res.state);
      } catch (err) {
        clearSession();
        $("reconnect-banner").classList.add("hidden");
        showLobbyError("lobby-error", `重连失败：${err.message}`);
      }
    };
    $("btn-clear-session").onclick = () => {
      clearSession();
      $("reconnect-banner").classList.add("hidden");
    };
  }
})();
