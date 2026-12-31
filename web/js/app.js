/**
 * Main Catan frontend application controller.
 * Connects lobby, waiting room, heraldic desktop/mobile HUD, SVG board, confirm bar, and modals.
 * Supports Classic (standard / 1v1_fast) and Seafarers (shores / fog / four_islands / desert).
 */

import { DEV_MODE, api, clearSession, loadSession, RealtimeClient, saveSession } from "./api.js";
import { BoardView } from "./board_svg.js";
import { DEV_CARD_IMG, HUD_SVG, RESOURCE_CARD_IMG, renderDieSvg } from "./icons.js";
import { ModalManager } from "./modals.js";
import { soundFx } from "./sound.js";
import { BUILD_COSTS, DEV_CARD_META, NUMBER_PIPS, PLAYER_COLORS, RESOURCE_META, RESOURCES, formatBundle, formatBundleHtml } from "./theme.js";

const $ = (id) => document.getElementById(id);

const SHIP_COST = { wood: 1, sheep: 1 };
const ALL_BUILD_COSTS = { ...BUILD_COSTS, ship: SHIP_COST };

const TERRAIN_LABELS = {
  forest: "森林（木材）",
  hills: "丘陵（砖块）",
  pasture: "草原（羊毛）",
  fields: "农田（小麦）",
  mountains: "矿山（矿石）",
  desert: "沙漠",
  gold: "金河（自选资源）",
  sea: "海洋",
};

const MODE_LABELS = {
  standard: "标准局",
  "1v1_fast": "1v1 极速局",
  seafarers_shores: "航海家：新海岸",
  seafarers_fog: "航海家：迷雾岛",
  seafarers_four_islands: "航海家：四岛群岛",
  seafarers_desert: "航海家：穿越沙漠",
  seafarers_tribe: "航海家：遗忘的部族",
  seafarers_cloth: "航海家：卡坦岛的布匹",
  seafarers_pirates: "航海家：海盗群岛",
  seafarers_wonders: "航海家：卡坦岛的奇观",
};

const appState = {
  session: null,      // { room_code, player_id, token, is_spectator }
  room: null,         // latest projected room snapshot
  buildMode: null,    // "road" | "ship" | "move_ship" | "settlement" | "city" | null
  moveShipFrom: null, // number | null (two-step ship move source edge)
  coastalChoice: "road", // "road" | "ship" (segmented toggle for coastal edges in SETUP_ROAD / ROAD_BUILDING)
  pendingConfirm: null, // { action, payload, targetId, label, cost, isCoastal?, isMoveShip? }
  lastDiceKey: null,
  prevResources: null, // { brick, wood, sheep, wheat, ore } for +1/-1 change popups
  recentResDeltas: {}, // { res: { delta, expiresAt } }
  prevPlayerHands: null, // { pid: hand_size } for left/mobile player hand delta highlight
  recentPlayerHandDeltas: {}, // { pid: { delta, expiresAt } }
  lastSeenEventSeq: null,
  lastRollReminderId: 0,
  seenEmoteIds: new Set(),
  emotesInitialized: false,
  lastChatId: 0,
  chatInitialized: false,
  unreadChat: 0,
  sideTab: "log",     // "log" | "stats" | "chat"
  finalShown: false,
  buildBtnMeta: {},   // { road, ship, move_ship, settlement, city, dev_card: { enabled, title, cost, reason } }
  gameSeq: 0,
  lastActivePlayerId: null,
  seenIncomingOfferIds: new Set(),
  turnTimer: null,    // { totalSec, remAtSync, syncedAtMs }
  waitGuideRoomCode: null,
  waitGuideExpanded: true,
  desktopGoalExpanded: false,
  briefingShownKey: null,
};

let toastTimer = null;
function showToast(msg) {
  const el = $("game-toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

let buildHintTimer = null;
function hideBuildHint() {
  clearTimeout(buildHintTimer);
  const pop = $("build-hint-popover");
  if (pop) pop.classList.add("hidden");
}

function showBuildHint(key) {
  const meta = appState.buildBtnMeta[key];
  const pop = $("build-hint-popover");
  if (!meta || !pop) return;
  const res = appState.room?.game?.players?.find((p) => p.player_id === appState.room.viewer_id)?.resources || null;
  const costObj = meta.cost || {};
  const chipsHtml = RESOURCES.filter((r) => (costObj[r] || 0) > 0).map((r) => {
    const need = costObj[r];
    const have = res ? (res[r] || 0) : null;
    const lack = have !== null ? Math.max(0, need - have) : 0;
    const stateCls = have === null ? "" : (lack > 0 ? "lack" : "ok");
    const lackHtml = lack > 0 ? `<span class="build-hint-lack-tag">缺${lack}</span>` : "";
    return `<span class="build-hint-chip ${stateCls}">${RESOURCE_META[r].svg}<span>${RESOURCE_META[r].label}×${need}</span>${lackHtml}</span>`;
  }).join("");

  pop.innerHTML = `
    <div class="build-hint-head">
      <span class="build-hint-title">${esc(meta.title)}</span>
      <span class="build-hint-close">轻触关闭</span>
    </div>
    ${chipsHtml ? `<div class="build-hint-costs">${chipsHtml}</div>` : ""}
    <div class="build-hint-reason">${esc(meta.reason)}</div>
  `;
  pop.classList.remove("hidden");
  clearTimeout(buildHintTimer);
  buildHintTimer = setTimeout(hideBuildHint, 3600);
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
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderCostIcons(costObj) {
  let html = "";
  for (const r of RESOURCES) {
    const n = costObj[r] || 0;
    for (let i = 0; i < n; i++) {
      html += `<span class="cost-pip res-${r}" title="${RESOURCE_META[r].label}">${RESOURCE_META[r].svg}</span>`;
    }
  }
  return html;
}

let actionInFlight = false;

async function sendAction(action, payload = {}) {
  if (!appState.session || actionInFlight) return false;
  const reqCode = appState.session.room_code;
  const reqToken = appState.session.token;
  actionInFlight = true;
  try {
    const res = await api.sendAction(reqCode, reqToken, action, payload);
    if (!appState.session || appState.session.room_code !== reqCode) return false;
    if (res.state) onRoomState(res.state);
    return true;
  } catch (err) {
    if (appState.session && appState.session.room_code === reqCode) {
      showToast(err.message);
    }
    return false;
  } finally {
    actionInFlight = false;
  }
}

function resetTransientUI() {
  $("reconnect-banner")?.classList.add("hidden");
  clearTimeout(chatPopupTimer);
  $("chat-popup")?.classList.add("hidden");
  devPopupQueue.length = 0;
  clearTimeout(devPopupTimer);
  devPopupActive = false;
  $("dev-popup-backdrop")?.classList.add("hidden");
  spotlightQueue.length = 0;
  clearTimeout(spotlightTimer);
  spotlightActive = false;
  $("spotlight-banner")?.classList.add("hidden");
  $("side-panel")?.classList.add("hidden");
  $("emote-tray")?.classList.add("hidden");
  $("btn-emote-toggle")?.classList.remove("open");
}

async function handleRematch() {
  if (!appState.session) return false;
  try {
    const res = await api.rematch(appState.session.room_code, appState.session.token);
    modals.close();
    if (res.state) onRoomState(res.state);
    showToast("已开新局，祝你好运！");
    return true;
  } catch (err) {
    showToast(err.message);
    return false;
  }
}

function returnToLobby() {
  realtime.disconnect();
  stopTurnTimer();
  clearSession();
  modals.close();
  boardView.reset();
  resetTransientUI();
  appState.session = null;
  appState.room = null;
  appState.buildMode = null;
  appState.moveShipFrom = null;
  appState.coastalChoice = "road";
  appState.pendingConfirm = null;
  appState.lastDiceKey = null;
  appState.pendingDiceRoll = null;
  appState.prevResources = null;
  appState.recentResDeltas = {};
  appState.prevPlayerHands = null;
  appState.recentPlayerHandDeltas = {};
  appState.lastSeenEventSeq = null;
  appState.lastRollReminderId = 0;
  appState.seenEmoteIds.clear();
  appState.emotesInitialized = false;
  appState.lastChatId = 0;
  appState.chatInitialized = false;
  appState.unreadChat = 0;
  appState.finalShown = false;
  appState.gameSeq = 0;
  appState.lastActivePlayerId = null;
  appState.seenIncomingOfferIds.clear();
  appState.waitGuideRoomCode = null;
  appState.waitGuideExpanded = true;
  appState.desktopGoalExpanded = false;
  appState.briefingShownKey = null;
  updateChatBadges();
  showScreen("lobby");
  refreshOpenRooms();
}

const modals = new ModalManager(
  $("modal-backdrop"),
  $("modal-box"),
  $("btn-resume-modal"),
  { sendAction, showToast, returnToLobby, rematch: handleRematch }
);

const boardView = new BoardView($("catan-svg"), $("board-viewport"), {
  onSelectVertex: (vid) => handleBoardPick("vertex", vid),
  onSelectEdge: (eid) => handleBoardPick("edge", eid),
  onSelectTile: (tid, raiderKind) => handleBoardPick("tile", tid, raiderKind),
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
function describeVertexYield(board, vid) {
  if (!board) return "";
  const v = board.vertices?.[vid] || (board.vertices || []).find((x) => x.id === vid);
  if (!v) return "";
  let totalPips = 0;
  const tilesDesc = [];
  for (const tid of (v.tile_ids || [])) {
    const t = board.tiles?.[tid] || (board.tiles || []).find((x) => x.id === tid);
    if (!t) continue;
    if (t.terrain === "gold") {
      const pips = NUMBER_PIPS[t.number] || 0;
      totalPips += pips;
      tilesDesc.push(`金${t.number || ""}`);
      continue;
    }
    if (!t.resource) continue;
    const pips = NUMBER_PIPS[t.number] || 0;
    totalPips += pips;
    const rShort = RESOURCE_META[t.resource]?.label?.[0] || t.resource;
    tilesDesc.push(`${rShort}${t.number || ""}`);
  }
  const parts = [];
  if (totalPips > 0) parts.push(`${totalPips}点`);
  if (tilesDesc.length) parts.push(tilesDesc.join("·"));
  if (v.port_type) {
    const pLabel = v.port_type === "3:1" ? "3:1港" : `${RESOURCE_META[v.port_type]?.label?.[0] || v.port_type}2:1港`;
    parts.push(pLabel);
  }
  return parts.length ? `（${parts.join(" ｜ ")}）` : "";
}

function buildEdgeConfirmForPhase(phase, edgeId, useShip, isCoastal) {
  if (phase === "SETUP_ROUND_1_ROAD" || phase === "SETUP_ROUND_2_ROAD") {
    return useShip
      ? { action: "place_setup_ship", payload: { edge_id: edgeId }, targetId: edgeId, label: "在此放置初始船只？", cost: null, isCoastal }
      : { action: "place_setup_road", payload: { edge_id: edgeId }, targetId: edgeId, label: "在此放置初始道路？", cost: null, isCoastal };
  }
  return useShip
    ? { action: "place_road_building_ship", payload: { edge_id: edgeId }, targetId: edgeId, label: "建造免费船只？", cost: null, isCoastal }
    : { action: "place_road_building_road", payload: { edge_id: edgeId }, targetId: edgeId, label: "修建免费道路？", cost: null, isCoastal };
}

function handleBoardPick(kind, id, extra = null) {
  const g = appState.room?.game;
  if (!g) return;
  const la = g.legal_actions || {};

  if (kind === "vertex") {
    const yieldTip = describeVertexYield(g.board, id);
    if (g.phase === "SETUP_ROUND_1_SETTLEMENT" || g.phase === "SETUP_ROUND_2_SETTLEMENT") {
      appState.pendingConfirm = { action: "place_setup_settlement", payload: { vertex_id: id }, targetId: id, label: `放置初始村庄${yieldTip}`, cost: null };
    } else if (appState.buildMode === "settlement") {
      appState.pendingConfirm = { action: "build_settlement", payload: { vertex_id: id }, targetId: id, label: `建造村庄${yieldTip}`, cost: BUILD_COSTS.settlement };
    } else if (appState.buildMode === "city") {
      appState.pendingConfirm = { action: "upgrade_city", payload: { vertex_id: id }, targetId: id, label: `升级城市${yieldTip}`, cost: BUILD_COSTS.city };
    }
  } else if (kind === "edge") {
    if (g.phase === "PLACE_HARBOR") {
      const pt = g.pending_harbor_type || "3:1";
      const ptLbl = pt === "3:1" ? "3:1 通用港" : `${RESOURCE_META[pt]?.label || pt} 2:1 专港`;
      appState.pendingConfirm = { action: "place_tribe_harbor", payload: { edge_id: id }, targetId: id, label: `将「${ptLbl}」放置在此海岸边？`, cost: null };
    } else if (g.phase === "SETUP_ROUND_1_ROAD" || g.phase === "SETUP_ROUND_2_ROAD" || g.phase === "ROAD_BUILDING") {
      const roadEdges = la.road_edges || [];
      const shipEdges = la.ship_edges || [];
      const inRoad = roadEdges.includes(id);
      const inShip = shipEdges.includes(id);
      const isCoastal = inRoad && inShip;
      let useShip = false;
      if (isCoastal) {
        useShip = appState.coastalChoice === "ship";
      } else if (inShip && !inRoad) {
        useShip = true;
      }
      appState.pendingConfirm = buildEdgeConfirmForPhase(g.phase, id, useShip, isCoastal);
    } else if (appState.buildMode === "road") {
      appState.pendingConfirm = { action: "build_road", payload: { edge_id: id }, targetId: id, label: "在此修建道路？", cost: BUILD_COSTS.road };
    } else if (appState.buildMode === "ship") {
      appState.pendingConfirm = { action: "build_ship", payload: { edge_id: id }, targetId: id, label: "在此建造船只？", cost: SHIP_COST };
    } else if (appState.buildMode === "move_ship") {
      if (appState.moveShipFrom === null) {
        appState.moveShipFrom = id;
        appState.pendingConfirm = null;
        showToast("已选中源船，请点击金色高亮的目标航线");
      } else {
        appState.pendingConfirm = {
          action: "move_ship",
          payload: { from_edge_id: appState.moveShipFrom, to_edge_id: id },
          targetId: id,
          label: "确认将该船只移至此航线？",
          cost: null,
          isMoveShip: true,
        };
      }
    }
  } else if (kind === "tile" && g.phase === "ROBBER_MOVE") {
    const isPirate = extra === "pirate" || (la.pirate_tiles || []).includes(id);
    if (isPirate) {
      appState.pendingConfirm = { action: "move_pirate", payload: { tile_id: id }, targetId: id, label: "将海盗船移至该海域？", cost: null };
    } else {
      appState.pendingConfirm = { action: "move_robber", payload: { tile_id: id }, targetId: id, label: "将强盗移至该地块？", cost: null };
    }
  }
  renderGame();
}

function setCoastalChoice(choice) {
  appState.coastalChoice = choice;
  const g = appState.room?.game;
  if (g && appState.pendingConfirm && appState.pendingConfirm.isCoastal) {
    appState.pendingConfirm = buildEdgeConfirmForPhase(
      g.phase,
      appState.pendingConfirm.targetId,
      choice === "ship",
      true
    );
  }
  renderGame();
}

$("btn-coastal-road").onclick = () => setCoastalChoice("road");
$("btn-coastal-ship").onclick = () => setCoastalChoice("ship");

$("btn-confirm-alt").onclick = () => {
  appState.moveShipFrom = null;
  appState.pendingConfirm = null;
  renderGame();
};

$("btn-confirm-no").onclick = () => {
  if (appState.pendingConfirm) {
    appState.pendingConfirm = null;
  } else if (appState.buildMode === "move_ship" && appState.moveShipFrom !== null) {
    appState.moveShipFrom = null;
  }
  renderGame();
};

$("btn-confirm-yes").onclick = async () => {
  if (!appState.pendingConfirm) return;
  const { action, payload } = appState.pendingConfirm;
  appState.pendingConfirm = null;
  appState.buildMode = null;
  appState.moveShipFrom = null;
  await sendAction(action, payload);
};

// ==================== CHAT, FLOATING EMOTES & EVENT SEQ (MONOPOLY PATTERN) ====================
function updateChatBadges() {
  const show = appState.unreadChat > 0;
  const label = appState.unreadChat > 9 ? "9+" : String(appState.unreadChat || "");
  for (const id of ["chat-badge-btn", "chat-badge-tab"]) {
    const node = $(id);
    if (!node) continue;
    node.textContent = label;
    node.classList.toggle("hidden", !show);
  }
}

function syncSideToolButtons() {
  const open = !$("side-panel").classList.contains("hidden");
  $("btn-toggle-log")?.classList.toggle("is-active", open && appState.sideTab === "log");
  $("btn-toggle-stats")?.classList.toggle("is-active", open && appState.sideTab === "stats");
  $("btn-toggle-chat")?.classList.toggle("is-active", open && appState.sideTab === "chat");
}

function setSideTab(tab) {
  appState.sideTab = tab;
  $("tab-side-log").classList.toggle("active", tab === "log");
  $("tab-side-stats")?.classList.toggle("active", tab === "stats");
  $("tab-side-chat").classList.toggle("active", tab === "chat");
  $("pane-log").classList.toggle("hidden", tab !== "log");
  $("pane-stats")?.classList.toggle("hidden", tab !== "stats");
  $("pane-chat").classList.toggle("hidden", tab !== "chat");
  syncSideToolButtons();
  if (tab === "chat") {
    appState.unreadChat = 0;
    updateChatBadges();
    renderChat(appState.room);
  } else if (tab === "stats" && appState.room?.game) {
    renderStats(appState.room.game);
  } else if (appState.room?.game) {
    renderEventLog(appState.room.game);
  }
}

let chatPopupTimer = null;
function showChatPopup(msg) {
  const box = $("chat-popup");
  if (!box) return;
  const color = PLAYER_COLORS[msg.color] || "#5a6b7c";
  box.innerHTML = `<span class="chat-pop-name" style="background:${color};">${esc(msg.name)}${msg.is_spectator ? "·观" : ""}</span> ${esc(msg.text)}`;
  box.classList.remove("hidden");
  clearTimeout(chatPopupTimer);
  chatPopupTimer = setTimeout(() => box.classList.add("hidden"), 4200);
}

function renderChat(snap) {
  const list = $("chat-list");
  if (!list || !snap) return;
  const msgs = snap.chat || [];
  if (!msgs.length) {
    list.innerHTML = `<div class="muted-tip">还没有聊天消息，打个招呼吧！</div>`;
    return;
  }
  list.innerHTML = msgs.map((m) => {
    const mine = m.sender_id === snap.viewer_id;
    const color = PLAYER_COLORS[m.color] || "#5a6b7c";
    return `
      <div class="chat-msg ${mine ? "mine" : ""}">
        <div class="chat-msg-head">
          <span class="chat-dot" style="background:${color};"></span>
          <span class="chat-msg-name">${esc(m.name)}${m.is_spectator ? " [观战]" : ""}</span>
        </div>
        <div class="chat-msg-text">${esc(m.text)}</div>
      </div>
    `;
  }).join("");
  list.scrollTop = list.scrollHeight;
}

function syncChatAndEmotes(snap) {
  const msgs = snap.chat || [];
  if (!appState.chatInitialized) {
    appState.chatInitialized = true;
    appState.lastChatId = msgs.length ? msgs[msgs.length - 1].id : 0;
  } else {
    const panelOpenOnChat = !$("side-panel").classList.contains("hidden") && appState.sideTab === "chat";
    let added = false;
    for (const m of msgs) {
      if (m.id > appState.lastChatId) {
        appState.lastChatId = m.id;
        added = true;
        if (!panelOpenOnChat && m.sender_id !== snap.viewer_id) {
          appState.unreadChat += 1;
          showChatPopup(m);
        }
      }
    }
    if (added) updateChatBadges();
  }
  if (!$("side-panel").classList.contains("hidden") && appState.sideTab === "chat") {
    renderChat(snap);
  }

  const emotes = snap.recent_emotes || [];
  if (!appState.emotesInitialized) {
    appState.emotesInitialized = true;
    for (const em of emotes) appState.seenEmoteIds.add(em.id);
  } else {
    for (const em of emotes) {
      if (appState.seenEmoteIds.has(em.id)) continue;
      appState.seenEmoteIds.add(em.id);
      if (appState.seenEmoteIds.size > 40) {
        const first = appState.seenEmoteIds.values().next().value;
        appState.seenEmoteIds.delete(first);
      }
      spawnFloatingEmote(em);
    }
  }
}

function spawnFloatingEmote(item) {
  const layer = $("emote-layer");
  if (!layer || !item || !item.emote) return;
  const leftPct = 18 + Math.random() * 64;
  const bubble = document.createElement("div");
  bubble.className = "emote-float";
  bubble.style.left = `${leftPct.toFixed(1)}%`;
  const bg = PLAYER_COLORS[item.color] || "#475569";
  bubble.innerHTML = `<span class="emote-float-emoji">${esc(item.emote)}</span><span class="emote-float-name" style="background:${bg};">${esc(item.name || "")}</span>`;
  layer.appendChild(bubble);
  setTimeout(() => bubble.remove(), 2500);
}

// ==================== MONOPOLY-STYLE DEV CARD POPUP (DESKTOP & MOBILE) ====================
const devPopupQueue = [];
let devPopupActive = false;
let devPopupTimer = null;

function dismissDevPopup() {
  clearTimeout(devPopupTimer);
  const backdrop = $("dev-popup-backdrop");
  if (backdrop) backdrop.classList.add("hidden");
  devPopupActive = false;
  if (devPopupQueue.length) {
    setTimeout(showNextDevPopup, 160);
  }
}

function showNextDevPopup() {
  if (devPopupActive || !devPopupQueue.length) return;
  const item = devPopupQueue.shift();
  const backdrop = $("dev-popup-backdrop");
  const card = $("dev-popup-card");
  if (!backdrop || !card) return;
  devPopupActive = true;

  const duration = item.duration || 3600;
  card.className = `dev-popup-card theme-${item.theme || "knight"}`;
  card.innerHTML = `
    <div class="dev-popup-player" style="background:${item.color || "#0f6e62"};">${esc(item.playerName)} 打出了发展卡</div>
    <div class="dev-popup-art-wrap">
      <img src="${item.img}" class="dev-popup-art" alt="${esc(item.title)}" decoding="async" />
    </div>
    <div class="dev-popup-title">${esc(item.title)}</div>
    <div class="dev-popup-effect-pill">${esc(item.effectPill)}</div>
    <div class="dev-popup-desc">${esc(item.desc)}</div>
    <div class="dev-popup-auto-bar"><div class="dev-popup-auto-fill" style="animation-duration:${duration}ms;"></div></div>
    <button type="button" id="btn-dev-popup-ok" class="btn btn-teal btn-sm dev-popup-ok">知道了</button>
  `;
  backdrop.classList.remove("hidden");
  card.querySelector("#btn-dev-popup-ok").onclick = (ev) => {
    ev.stopPropagation();
    dismissDevPopup();
  };
  clearTimeout(devPopupTimer);
  devPopupTimer = setTimeout(dismissDevPopup, duration);
}

function enqueueDevPopup(item) {
  if (devPopupQueue.length >= 3) devPopupQueue.shift();
  devPopupQueue.push(item);
  showNextDevPopup();
}

// ==================== SPOTLIGHT BANNER (ACHIEVEMENTS) ====================
const spotlightQueue = [];
let spotlightActive = false;
let spotlightTimer = null;

function dismissSpotlight() {
  clearTimeout(spotlightTimer);
  const el = $("spotlight-banner");
  if (el) el.classList.add("hidden");
  spotlightActive = false;
  if (spotlightQueue.length) {
    setTimeout(showNextSpotlight, 180);
  }
}

function showNextSpotlight() {
  if (spotlightActive || !spotlightQueue.length) return;
  const item = spotlightQueue.shift();
  const el = $("spotlight-banner");
  if (!el) return;
  spotlightActive = true;
  const accent = item.color || "#c89d42";
  el.style.borderColor = accent;
  el.innerHTML = `
    <div class="spotlight-accent" style="background:${accent};"></div>
    ${item.img ? `<img src="${item.img}" class="spotlight-img ${item.cardArt ? "is-card" : ""}" alt="" decoding="async" />` : ""}
    <div class="spotlight-body">
      <div class="spotlight-title">${esc(item.title)}</div>
      <div class="spotlight-sub">${esc(item.sub)}</div>
    </div>
  `;
  el.classList.remove("hidden");
  el.classList.remove("spotlight-pop");
  void el.offsetWidth;
  el.classList.add("spotlight-pop");
  clearTimeout(spotlightTimer);
  spotlightTimer = setTimeout(dismissSpotlight, item.duration || 3200);
}

function enqueueSpotlight(item) {
  if (spotlightQueue.length >= 4) spotlightQueue.shift();
  spotlightQueue.push(item);
  showNextSpotlight();
}

let staticGameIconsPopulated = false;
function ensureGameStaticIcons() {
  if (staticGameIconsPopulated) return;
  staticGameIconsPopulated = true;
  $("award-army-icon").innerHTML = HUD_SVG.knight;
  $("award-road-icon").innerHTML = HUD_SVG.road;
  $("cost-road").innerHTML = renderCostIcons(BUILD_COSTS.road);
  if ($("cost-ship")) $("cost-ship").innerHTML = renderCostIcons(SHIP_COST);
  if ($("cost-move-ship")) $("cost-move-ship").innerHTML = `<span class="move-ship-tag">1次/回合</span>`;
  $("cost-settlement").innerHTML = renderCostIcons(BUILD_COSTS.settlement);
  $("cost-city").innerHTML = renderCostIcons(BUILD_COSTS.city);
  $("cost-dev").innerHTML = renderCostIcons(BUILD_COSTS.dev_card);
}

function consumeNewEvents(snap) {
  const g = snap.game;
  if (!g) return;
  const log = g.event_log || [];
  if (appState.lastSeenEventSeq === null) {
    appState.lastSeenEventSeq = g.event_seq || 0;
    return;
  }
  const playerOf = (pid) => g.players.find((p) => p.player_id === pid);
  const nameOf = (pid) => playerOf(pid)?.name || pid;
  const colorOf = (pid) => PLAYER_COLORS[playerOf(pid)?.color] || "#c89d42";

  for (const e of log) {
    if (!e.seq || e.seq <= appState.lastSeenEventSeq) continue;
    if (e.type === "played_dev_card") {
      const meta = DEV_CARD_META[e.card] || { label: e.card, desc: "" };
      let effectPill = "立即发动效果";
      if (e.card === "knight") {
        effectPill = g.config?.is_seafarers ? "⚔ 移动强盗或海盗船 · 抢夺 1 张资源" : "⚔ 移动强盗 · 抢夺 1 张资源";
      } else if (e.card === "road_building") {
        effectPill = g.config?.is_seafarers ? "🛤 免费修建最多 2 条道路或船只" : "🛤 免费修建最多 2 条道路";
      } else if (e.card === "monopoly" && e.resource) {
        const rLabel = RESOURCE_META[e.resource]?.label || e.resource;
        effectPill = `💰 收缴全场 ${rLabel} ×${e.total_taken || 0}`;
      } else if (e.card === "year_of_plenty" && Array.isArray(e.resources)) {
        effectPill = `🌾 领取 ${e.resources.map((r) => RESOURCE_META[r]?.label || r).join(" + ")}`;
      }
      enqueueDevPopup({
        img: DEV_CARD_IMG[e.card] || "/assets/opt/dev-card.webp",
        theme: e.card,
        playerName: nameOf(e.player_id),
        title: meta.label,
        effectPill,
        desc: meta.desc,
        color: colorOf(e.player_id),
        duration: 3800,
      });
    } else if (e.type === "longest_road_changed") {
      const titleLbl = g.config?.is_seafarers ? "最长贸易路线" : "最长道路";
      if (e.new_holder) {
        enqueueSpotlight({
          img: "/assets/icons/road.webp",
          title: `🛤 ${titleLbl}易主（+2 胜利分）`,
          sub: `${nameOf(e.new_holder)} 连续路线达到 ${e.length} 段！`,
          color: colorOf(e.new_holder),
          duration: 3600,
        });
      } else {
        showToast(`🛤 「${titleLbl}」奖励暂时空置`);
      }
    } else if (e.type === "largest_army_changed" && e.new_holder) {
      enqueueSpotlight({
        img: "/assets/icons/knight.webp",
        title: "⚔ 最大军队易主（+2 胜利分）",
        sub: `${nameOf(e.new_holder)} 已出动 ${e.knights} 名骑士！`,
        color: colorOf(e.new_holder),
        duration: 3600,
      });
    } else if (e.type === "dice_rolled") {
      appState.pendingDiceRoll = { total: e.total, seq: e.seq };
      if (e.total === 7) soundFx.playRobber();
      else soundFx.playDice();
    } else if (
      e.type === "built_road" ||
      e.type === "built_road_free" ||
      e.type === "built_settlement" ||
      e.type === "built_ship" ||
      e.type === "built_ship_free" ||
      e.type === "moved_ship"
    ) {
      soundFx.playBuild();
    } else if (e.type === "pirate_moved") {
      soundFx.playRobber();
      showToast(`🏴‍☠️ ${nameOf(e.player_id)} 移动了海盗船`);
    } else if (e.type === "pirate_stole") {
      showToast(`🏴‍☠️ ${nameOf(e.thief_id)} 的海盗船劫走了 ${nameOf(e.victim_id)} 1 张资源`);
    } else if (e.type === "gold_picked") {
      const pickedStr = formatBundle(e.resources || {});
      showToast(`✨ ${nameOf(e.player_id)} 从金河领取了 ${pickedStr}`);
    } else if (e.type === "gold_skipped_empty_bank") {
      showToast(`⚠️ 银行库存已空，${nameOf(e.player_id)} 跳过金河领牌`);
    } else if (e.type === "island_bonus_earned") {
      soundFx.playTrade();
      enqueueSpotlight({
        img: "/assets/icons/trophy.webp",
        title: `🏝 远航开拓奖励（+${e.vp || 2} 胜利分）`,
        sub: `${nameOf(e.player_id)} 首次登陆外岛 #${e.island_id}！`,
        color: colorOf(e.player_id),
        duration: 3600,
      });
    } else if (e.type === "fog_revealed") {
      soundFx.playTurn();
      const tLabel = TERRAIN_LABELS[e.terrain] || e.terrain;
      const numPart = e.number ? `（数字 ${e.number}）` : "";
      const bonusPart = e.bonus_resource
        ? `，奖励 1 ${RESOURCE_META[e.bonus_resource]?.label || e.bonus_resource}`
        : (e.terrain === "gold" ? "，可自选 1 张任意资源！" : "");
      enqueueSpotlight({
        title: "🧭 迷雾散开！发现新海域",
        sub: `${nameOf(e.player_id)} 翻出${tLabel}${numPart}${bonusPart}`,
        color: colorOf(e.player_id),
        duration: 3400,
      });
    } else if (e.type === "upgraded_city") {
      soundFx.playBuild();
      enqueueSpotlight({
        img: "/assets/icons/city.webp",
        title: "🏰 城市落成（+2 胜利分）",
        sub: `${nameOf(e.player_id)} 将村庄升级为繁华城市`,
        color: colorOf(e.player_id),
        duration: 2400,
      });
    } else if (e.type === "trade_completed") {
      soundFx.playTrade();
      showToast(`🤝 ${nameOf(e.initiator_id)} 与 ${nameOf(e.counterparty_id)} 完成了交易`);
    } else if (e.type === "game_over" && e.winner_id) {
      soundFx.playWin();
      enqueueSpotlight({
        img: "/assets/icons/trophy.webp",
        title: `👑 ${nameOf(e.winner_id)} 赢得卡坦岛胜利！`,
        sub: `最终总分达到 ${e.total_vp} 分`,
        color: colorOf(e.winner_id),
        duration: 4500,
      });
    }
  }
  if ((g.event_seq || 0) > appState.lastSeenEventSeq) {
    appState.lastSeenEventSeq = g.event_seq;
  }

  // 30s gentle roll reminder (once per turn)
  if (snap.roll_reminder && snap.roll_reminder.id > appState.lastRollReminderId) {
    appState.lastRollReminderId = snap.roll_reminder.id;
    const isMe = snap.roll_reminder.player_id === snap.viewer_id;
    if (isMe) soundFx.playTurn();
    showToast(isMe ? "⏰ 轮到你掷骰子啦！" : `⏰ 提醒 ${snap.roll_reminder.name} 掷骰子`);
  }
}

async function refreshOpenRooms() {
  const list = $("open-rooms-list");
  if (!list) return;
  try {
    const res = await api.listRooms();
    const rooms = res.rooms || [];
    const cntBadge = $("open-rooms-count");
    if (cntBadge) {
      cntBadge.textContent = String(rooms.length);
      cntBadge.classList.toggle("hidden", rooms.length === 0);
    }
    if (!rooms.length) {
      list.innerHTML = `<div class="muted-tip">暂无在线房间，可直接创建一间</div>`;
      return;
    }
    list.innerHTML = rooms.map((r) => {
      const canJoin = r.status === "lobby" && r.players_count < r.max_players;
      const statusLabel = r.status === "lobby" ? "候场中" : r.status === "playing" ? "对局中" : "已结束";
      const modeLbl = MODE_LABELS[r.mode] || "";
      return `
        <div class="open-room-row">
          <div>
            <strong>#${esc(r.room_code)}</strong> · ${esc(r.host_name)}
            <div class="open-room-sub">${statusLabel}${modeLbl ? ` · ${modeLbl}` : ""} · ${r.players_count}/${r.max_players}人${r.spectators_count ? ` · ${r.spectators_count}观战` : ""} · ${r.victory_points}分</div>
          </div>
          <div class="open-room-btns">
            ${canJoin ? `<button class="btn btn-teal btn-sm" data-quick-join="${esc(r.room_code)}">加入</button>` : ""}
            <button class="btn btn-parchment btn-sm" data-quick-spec="${esc(r.room_code)}">观战</button>
          </div>
        </div>
      `;
    }).join("");
    list.querySelectorAll("[data-quick-join]").forEach((btn) => {
      btn.onclick = async () => {
        const name = $("join-name").value.trim() || "Player";
        try {
          const res = await api.joinRoom(btn.dataset.quickJoin, name);
          enterRoom(res.room_code, res.player_id, res.token, res.state, false);
        } catch (err) {
          showLobbyError("lobby-error", err.message);
        }
      };
    });
    list.querySelectorAll("[data-quick-spec]").forEach((btn) => {
      btn.onclick = async () => {
        const name = $("join-name").value.trim() || "观战者";
        try {
          const res = await api.spectateRoom(btn.dataset.quickSpec, name);
          enterRoom(res.room_code, res.player_id, res.token, res.state, true);
        } catch (err) {
          showLobbyError("lobby-error", err.message);
        }
      };
    });
  } catch (_) {
    list.innerHTML = `<div class="muted-tip">获取房间列表失败</div>`;
  }
}

// ==================== TURN TIMER (TIMED ROOMS ONLY, VISIBILITY-GATED) ====================
let turnTimerInterval = null;

function stopTurnTimer() {
  if (turnTimerInterval) {
    clearInterval(turnTimerInterval);
    turnTimerInterval = null;
  }
  appState.turnTimer = null;
  const wrap = $("turn-timer-wrap");
  if (wrap) wrap.classList.add("hidden");
}

function paintTurnTimer() {
  const wrap = $("turn-timer-wrap");
  const fill = $("turn-timer-fill");
  const txt = $("turn-timer-text");
  const t = appState.turnTimer;
  if (!wrap || !fill || !txt || !t || t.totalSec <= 0) {
    if (wrap) wrap.classList.add("hidden");
    return;
  }
  const elapsed = (Date.now() - t.syncedAtMs) / 1000;
  const rem = Math.max(0, Math.ceil(t.remAtSync - elapsed));
  const pct = Math.max(0, Math.min(100, (rem / t.totalSec) * 100));
  wrap.classList.remove("hidden");
  fill.style.width = `${pct.toFixed(1)}%`;
  fill.classList.toggle("warn", pct <= 40 && pct > 18);
  fill.classList.toggle("danger", pct <= 18);
  txt.textContent = `${rem}s`;
}

function syncTurnTimer(snap) {
  const total = snap?.turn_timeout_sec || 0;
  const rem = snap?.turn_remaining_sec;
  const active = snap?.status === "playing" && snap?.game?.phase !== "GAME_OVER" && total > 0 && rem != null;
  if (!active) {
    stopTurnTimer();
    return;
  }
  appState.turnTimer = { totalSec: total, remAtSync: rem, syncedAtMs: Date.now() };
  paintTurnTimer();
  if (!turnTimerInterval) {
    turnTimerInterval = setInterval(() => {
      if (document.visibilityState === "visible") paintTurnTimer();
    }, 1000);
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && appState.turnTimer) paintTurnTimer();
});

// ==================== STATE UPDATES ====================
function onRoomState(snap) {
  if (!snap) return;
  if (
    appState.room &&
    appState.room.room_code === snap.room_code &&
    (appState.room.game_seq || 0) === (snap.game_seq || 0) &&
    (snap.version || 0) < (appState.room.version || 0)
  ) {
    return; // Ignore stale out-of-order snapshot
  }

  const prevGameSeq = appState.gameSeq;
  if (snap.game_seq && prevGameSeq && snap.game_seq !== prevGameSeq) {
    // Host triggered a rematch: reset per-game UI state cleanly
    boardView.reset();
    modals.close();
    resetTransientUI();
    appState.buildMode = null;
    appState.moveShipFrom = null;
    appState.coastalChoice = "road";
    appState.pendingConfirm = null;
    appState.lastDiceKey = null;
    appState.pendingDiceRoll = null;
    appState.prevResources = null;
    appState.recentResDeltas = {};
    appState.prevPlayerHands = null;
    appState.recentPlayerHandDeltas = {};
    appState.lastSeenEventSeq = null;
    appState.lastRollReminderId = 0;
    appState.finalShown = false;
    appState.lastActivePlayerId = null;
    appState.seenIncomingOfferIds.clear();
    appState.briefingShownKey = null;
    appState.desktopGoalExpanded = false;
  }
  if (snap.game_seq) appState.gameSeq = snap.game_seq;

  appState.room = snap;
  modals.setRoomState(snap);
  syncChatAndEmotes(snap);
  if (snap.status === "lobby") {
    stopTurnTimer();
    showScreen("waiting");
    renderWaitingRoom(snap);
  } else {
    showScreen("game");
    ensureGameStaticIcons();
    const curPid = snap.game?.current_player_id || null;
    if (
      appState.lastActivePlayerId !== null &&
      curPid !== appState.lastActivePlayerId &&
      curPid === snap.viewer_id &&
      !snap.is_spectator &&
      snap.game?.phase !== "GAME_OVER"
    ) {
      soundFx.playTurn();
    }
    appState.lastActivePlayerId = curPid;
    consumeNewEvents(snap);
    syncTurnTimer(snap);
    renderGame();
  }
}

const COLOR_LABELS = { red: "红", blue: "蓝", green: "绿", purple: "紫" };

const MODE_SHOWCASE = {
  standard: {
    expansion: "base",
    img: "/assets/opt/hero-base.webp?v=20261230e",
    badge: "基础版 · 经典",
    stars: "推荐 ★★★",
    title: "经典标准局 · 拓荒卡坦",
    desc: "经典卡坦岛基础版对局：通过收集资源、自由贸易与建设发展，扩张道路与村庄城镇，率先夺得 10 胜利分问鼎卡坦之王。",
    win: "率先达到 10 胜利分",
    map: "19 格经典陆地岛屿 · 9 座港口",
    rules: "最长道路 +2 分 · 最大军队 +2 分",
    pills: ["3–4 人", "10 胜利分", "6/8 不相邻"],
    guide: {
      setupTip: "优先抢占红字 6/8 与多元资源交汇点",
      specials: [
        "连续修满 5 段道路可夺取「最长道路」额外 +2 分（可被超越夺走）。",
        "累计打出 3 张骑士卡可夺取「最大军队」额外 +2 分（可被超越夺走）。",
      ],
      controls: [
        "点击左侧骰子或底栏「掷骰子」产出资源，掷出 7 时超限玩家弃半并移动强盗。",
        "点击底栏道路 / 村庄 / 城市后，在棋盘高亮处点选并确认落子。",
        "点「交易」与好友互换或走港口 2:1 / 3:1 换牌，最后点「结束回合」。",
      ],
    },
  },
  "1v1_fast": {
    expansion: "base",
    img: "/assets/opt/hero-base.webp?v=20261230e",
    badge: "基础版 · 双人",
    stars: "节奏 ★★☆",
    title: "1v1 极速对决 · 双人争锋",
    desc: "专为双人优化的高节奏基础版对局：默认开启平衡骰子池、友善强盗与 9 张弃牌上限，减少卡手、直奔 15 分决胜。",
    win: "率先达到 15 胜利分",
    map: "19 格经典陆地岛屿 · 9 座港口",
    rules: "默认平衡骰 · 友善强盗 · 9 张弃牌线",
    pills: ["2 人对决", "15 胜利分", "默认平衡骰"],
    guide: {
      setupTip: "1v1 节奏快，优先兼顾木砖扩张与麦矿升城",
      specials: [
        "默认启用平衡骰子池与友善强盗（低于 3 分免劫），掷 7 弃牌上限放宽至 9 张。",
        "最长道路与最大军队仍各计 +2 分，善用高产点与港口快速冲刺目标分。",
      ],
      controls: [
        "开局轮流放置 2 座初始村庄与道路，第 2 座村庄立即领取相邻初始资源。",
        "主阶段自由建路、建村、升城与买发展卡，合理抢占 2:1 专港提速。",
        "强盗压制对方高产红字格可迅速拉开经济差。",
      ],
    },
  },
  seafarers_shores: {
    expansion: "seafarers",
    img: "/assets/opt/hero-seafarers.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 01",
    stars: "复杂度 ★☆☆",
    title: "剧本 01 · 新海岸",
    desc: "最经典的航海入门剧本：玩家从富饶主岛启航跨越海峡，探索外海孤岛与金河，率先建立繁荣的海上定居点。",
    win: "率先达到 14 胜利分",
    map: "主大陆 + 多座外海孤岛与金河",
    rules: "首次登陆外岛 +2 分 · 海盗阻断航线",
    pills: ["2–4 人", "14 胜利分", "船只 + 金河 + 海盗"],
    guide: {
      setupTip: "至少留 1 座初始村靠海，方便首轮直接放船出海",
      specials: [
        "首次在每座外海孤岛建村可获 +2 永久公开分；金河产出时可从银行自选任意资源。",
        "掷 7 或打骑士可任选移动陆地强盗（红框）或海洋海盗船（蓝框，阻断造船并劫船）。",
      ],
      controls: [
        "在沿海村庄旁点击底栏「造船」（1木+1羊），沿海洋高亮虚线铺设航线。",
        "点击「移船」可迁移未闭合航线末端的自由船只（每回合 1 次，当回合新造不可移）。",
        "开局放线遇海岸边时，可在确认栏自由切换「放道路 | 放船只」。",
      ],
    },
  },
  seafarers_four_islands: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-four-islands.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 02",
    stars: "复杂度 ★☆☆",
    title: "剧本 02 · 四岛群岛",
    desc: "地图由四座互不相连的均衡岛屿组成，开局可在任意岛屿自由落子，通过跨海航线登陆非起始岛赢取开拓分。",
    win: "率先达到 13 胜利分",
    map: "42 格四岛群岛（6+5+5+6）· 9 港口",
    rules: "四岛自由开局 · 登陆非起始岛各 +2 分",
    pills: ["2–4 人", "13 胜利分", "四岛自由开局 +2分"],
    guide: {
      setupTip: "初始两村所在岛不给开拓分，提前规划跨海跳岛路线",
      specials: [
        "开局可在全部 4 座岛屿任意落子；但只有登陆「非起始岛」首次建村才奖 +2 公开分。",
        "若初始两村都落在同一座岛上，其余 3 座岛都能拿 +2 开拓分（最高可拿 +6 分）。",
      ],
      controls: [
        "地图上标有「+2 VP」徽章的岛屿即为你尚未领奖的目标外岛。",
        "沿海建村后使用「造船」搭桥跨海，抵达目标岛岸边即可建村领奖。",
        "两端均连接己方定居点的航线会闭合锁定，未闭合末端船只可用「移船」转向。",
      ],
    },
  },
  seafarers_fog: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-fog.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 03",
    stars: "复杂度 ★★☆",
    title: "剧本 03 · 迷雾岛",
    desc: "中央海域被未知迷雾笼罩，道路或船只每触及迷雾边界即现场翻牌揭示陆地、金河或海洋，并即时奖励对应资源。",
    win: "率先达到 12 胜利分",
    map: "42 格动态迷雾海域 · 每局随机生成",
    rules: "触雾即时翻牌 · 发现陆地/金河奖资源",
    pills: ["2–4 人", "12 胜利分", "动态翻雾 + 发现奖"],
    guide: {
      setupTip: "靠向中央迷雾边缘落子，尽早翻牌白拿资源与金河",
      specials: [
        "道路或船只每触及带「？」的迷雾格即刻现场翻开地形与数字片，永不重局。",
        "翻出资源陆地立即白拿 1 张对应资源，翻出金河立即弹出自选 1 张银行资源。",
      ],
      controls: [
        "从两侧已知岛屿向中央迷雾区铺路或造船，触发自动翻雾探索。",
        "触发金河弹窗时，可先点「查看棋盘」再勾选最紧缺的银行资源。",
        "若翻出整片海洋，可利用「移船」灵活调整航线方向。",
      ],
    },
  },
  seafarers_desert: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-desert.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 04",
    stars: "复杂度 ★★☆",
    title: "剧本 04 · 穿越沙漠",
    desc: "主大陆被三格沙漠带一分为二，开拓者既可修路翻越荒漠直取西北金河外带，也可扬帆绕海登陆外海孤岛。",
    win: "率先达到 12 胜利分",
    map: "42 格沙漠隔断大陆 + 西北外带 + 2 外岛",
    rules: "越过沙漠或跨海登陆外岛各获 +2 分",
    pills: ["2–4 人", "12 胜利分", "沙漠隔离 + 海陆拓荒"],
    guide: {
      setupTip: "开局仅限主大陆落子，可提前贴近沙漠或海岸布局",
      specials: [
        "开局严禁直接落在西北金河外带或外海孤岛，必须从主大陆向外开拓。",
        "首次在西北外带或 2 座外海孤岛建村（无论修陆路穿沙漠还是造船绕海）各奖 +2 分。",
      ],
      controls: [
        "木砖充裕时可沿沙漠带修陆路直插西北金河区，省去造船羊毛消耗。",
        "木羊充裕时从海岸造船绕过沙漠直奔外岛，同时留意海盗船拦截。",
        "棋盘带「+2 VP」徽章的区域均为你的有效拓荒得分目标。",
      ],
    },
  },
  seafarers_tribe: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-tribe.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 05",
    stars: "复杂度 ★★☆",
    title: "剧本 05 · 遗忘的部族",
    desc: "中央主岛没有任何初始港口！派船只触及外海部族小岛上的 18 处海岸馈赠，赢取 +1 分、免费发展卡或可搬运港口。",
    win: "率先达到 13 胜利分",
    map: "48 格海图 · 15 格无港主岛 + 6 座部族小岛",
    rules: "18 处部族馈赠 · 夺取港口安置主岛海岸",
    pills: ["2–4 人", "13 胜利分", "部族馈赠 + 搬运港口"],
    guide: {
      setupTip: "主岛无初始港口，优先在海岸高产点建村速造船出海",
      specials: [
        "中央主岛开局 0 港口，外海 6 座部族小岛不可建村，仅能通过造船/移船领取海岸馈赠。",
        "18 处馈赠包含 +1 公开分、免费发展卡与 6 座可搬运港口（拾取后立即可安放至主岛）。",
      ],
      controls: [
        "沿海建村后点「造船」触碰地图上发光的部族馈赠徽章即可直接领取。",
        "拿到港口馈赠后进入放港阶段，点击主岛绿光高亮的己方建筑海岸边即可落港。",
        "善用「移船」调整末端船只，用更少船只串联多处馈赠。",
      ],
    },
  },
  seafarers_cloth: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-cloth.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 06",
    stars: "复杂度 ★★☆",
    title: "剧本 06 · 卡坦岛的布匹",
    desc: "从东西双主岛扬帆直航中央 8 座原住民村落收集布匹，每 2 匹布折算 +1 胜利分，村落布匹耗尽即刻结算胜负。",
    win: "率先达 14 分，或有布村落 ≤ 3 座时按分决胜",
    map: "48 格东西双主岛 + 4 座中央土著小岛",
    rules: "无最长商路 · 连通/掷骰产布 · 海盗可抢布",
    pills: ["2–4 人", "14 胜利分", "布匹贸易 · 无最长路线"],
    guide: {
      setupTip: "面向中央海峡沿海落子，抢先连上高频数字土著村落",
      specials: [
        "本剧本关闭最长路线奖；玩家每收集 2 匹布自动折算 +1 公开分，海盗船可随机劫布。",
        "中央 8 座原住民村落各备 5 匹布，全图剩余有布村落 ≤ 3 座时立即提前终局按高分决胜。",
      ],
      controls: [
        "从东西主岛沿海造船直连中央土著村落（带数字与 ×N 标记），首次连通立得 1 匹布。",
        "掷骰命中村落数字时，所有已连线玩家各获 1 匹布；多连高频数字（5/6/8/9）收益极高。",
        "随时观察玩家栏 🧶 布匹数与各村余量，防止枯竭终局被对手反超。",
      ],
    },
  },
  seafarers_pirates: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-pirates.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 07",
    stars: "复杂度 ★★★",
    title: "剧本 07 · 海盗群岛",
    desc: "海盗舰队按小骰点沿 10 格环道自动巡航劫掠；打出骑士将航船升级为战舰，攻破专属 3 层海盗要塞并达 10 分获胜。",
    win: "攻破专属海盗要塞，且总分 ≥ 10 分",
    map: "48 格环道海图 · 14 格东主岛 + 4 格西海盗岛",
    rules: "无最长路线/最大军队/陆地强盗 · 战舰攻城",
    pills: ["2–4 人", "10 分+攻破要塞", "战舰升级 · 环道海盗"],
    guide: {
      setupTip: "优先在东主岛西岸沿海落子，缩短直奔己方海盗要塞的航程",
      specials: [
        "取消最长路线、最大军队与陆地强盗；每次掷骰前海盗舰队沿 10 格环道按小骰点前进劫掠。",
        "攻破己方颜色的 3 层海盗要塞前航线不可分叉；必须攻破要塞且总分 ≥ 目标分才能获胜。",
      ],
      controls: [
        "买发展卡并打出「骑士」，会将最靠起点的普通船永久升级为红金徽标「战舰」（抵御劫掠+加攻）。",
        "沿单一航线造船直抵西侧与你同色的海盗要塞（🛡×3）。",
        "航线触及要塞后，每回合可点击底栏「⚔ 攻打海盗要塞」掷骰拼战舰数，归零即攻占为村庄。",
      ],
    },
  },
  seafarers_wonders: {
    expansion: "seafarers",
    img: "/assets/opt/hero-sf-wonders.webp?v=20261230e",
    badge: "航海家扩展 · 剧本 08",
    stars: "复杂度 ★★★",
    title: "剧本 08 · 卡坦岛的奇观",
    desc: "5 座全球唯一奇观竞速建造：满足海峡、荒地、港口或城市前置后认领并升至 4 级，率先封顶或 10 分且奇观等级领先夺冠。",
    win: "建成 4 级奇观，或 10 分且奇观等级严格领先",
    map: "48 格奇观大陆（含荒地/海峡）+ 2 座外岛",
    rules: "5 大唯一奇观 · 外岛首建 +1 分 · 认领不撤销",
    pills: ["2–4 人", "4级奇观/10分领先", "5大唯一奇观 · 外岛+1分"],
    guide: {
      setupTip: "先瞄准 1 座奇观前置（海峡/荒地/港口/双城）选点布局",
      specials: [
        "5 座奇观全局唯一、先到先得；一旦认领即便后续条件变化也不剥夺，但每人限领 1 座。",
        "首次登陆外海孤岛仅奖 +1 公开分；建成 Lv.4 奇观即刻获胜，或达目标分且奇观等级严格领先。",
      ],
      controls: [
        "随时点击底栏「🏛 奇观进度」查看 5 大奇观前置条件、每级资源造价与全员进度。",
        "满足任一未认领奇观的前置且资源足够时，在奇观弹窗内一键「认领并建造 Lv.1」。",
        "后续凑齐同款造价即可在奇观弹窗内逐级升至 Lv.4，留意对手奇观等级以防被抢先封顶。",
      ],
    },
  },
};

const GUIDE_DISMISSED_KEY = "catan_guide_dismissed_v1";

function loadDismissedGuides() {
  try {
    const raw = localStorage.getItem(GUIDE_DISMISSED_KEY);
    if (!raw) return {};
    const obj = JSON.parse(raw);
    return obj && typeof obj === "object" ? obj : {};
  } catch (_) {
    return {};
  }
}

function isScenarioGuideDismissed(mode) {
  const m = mode || "standard";
  return Boolean(loadDismissedGuides()[m]);
}

function setScenarioGuideDismissed(mode, dismissed) {
  const m = mode || "standard";
  try {
    const map = loadDismissedGuides();
    if (dismissed) map[m] = true;
    else delete map[m];
    localStorage.setItem(GUIDE_DISMISSED_KEY, JSON.stringify(map));
  } catch (_) {}
}

function formatScenarioWinGoal(mode, victoryPoints) {
  const vp = Number(victoryPoints) || 10;
  if (mode === "seafarers_pirates") {
    return `攻破专属海盗要塞，且总分 ≥ ${vp} 分`;
  }
  if (mode === "seafarers_wonders") {
    return `建成 4 级奇观，或达 ${vp} 分且奇观等级严格领先`;
  }
  if (mode === "seafarers_cloth") {
    return `率先达 ${vp} 分，或有布村落 ≤ 3 座时按分决胜`;
  }
  return `率先达到 ${vp} 胜利分`;
}

function buildScenarioGuideData(config) {
  const mode = config?.mode || "standard";
  const info = MODE_SHOWCASE[mode] || MODE_SHOWCASE.standard;
  const vp = config?.victory_points;
  const winText = vp ? formatScenarioWinGoal(mode, vp) : info.win;
  const guide = info.guide || {};
  return {
    mode,
    expansion: info.expansion || (String(mode).startsWith("seafarers_") ? "seafarers" : "base"),
    img: info.img,
    badge: info.badge,
    stars: info.stars || "",
    title: info.title,
    desc: info.desc,
    winText,
    setupTip: guide.setupTip || "",
    specials: guide.specials || [],
    controls: guide.controls || [],
  };
}

function applyWaitGuideExpandedUI() {
  const wrap = $("wait-scenario-guide");
  const btn = $("btn-wait-guide-toggle");
  const lbl = $("wait-guide-toggle-lbl");
  if (!wrap || !btn) return;
  const expanded = Boolean(appState.waitGuideExpanded);
  wrap.classList.toggle("is-collapsed", !expanded);
  btn.setAttribute("aria-expanded", String(expanded));
  if (lbl) lbl.textContent = expanded ? "收起" : "展开玩法";
}

function renderWaitingScenarioGuide(snap, isHost) {
  const wrap = $("wait-scenario-guide");
  if (!wrap || !snap?.config) return;
  const data = buildScenarioGuideData(snap.config);
  wrap.dataset.expansionTheme = data.expansion;

  if (appState.waitGuideRoomCode !== snap.room_code) {
    appState.waitGuideRoomCode = snap.room_code;
    const isMobile = window.innerWidth <= 820;
    appState.waitGuideExpanded = isMobile ? !isHost : true;
  }

  const kicker = $("wait-guide-kicker");
  const winShort = $("wait-guide-win-short");
  const body = $("wait-guide-body");
  if (kicker) kicker.textContent = `📜 ${data.title}`;
  if (winShort) winShort.textContent = `🏆 ${data.winText}`;

  if (body) {
    const specialsHtml = data.specials
      .map((s) => `<li>${esc(s)}</li>`)
      .join("");
    const controlsHtml = data.controls
      .map((c, idx) => `<li><span class="guide-step-num">${idx + 1}</span><span>${esc(c)}</span></li>`)
      .join("");
    body.innerHTML = `
      <div class="wait-guide-goal-row">
        <span class="wait-guide-goal-lbl">🏆 获胜目标</span>
        <span class="wait-guide-goal-val">${esc(data.winText)}</span>
      </div>
      <div class="wait-guide-cols">
        <div class="wait-guide-col">
          <div class="wait-guide-sub">⚙ 本局特有规则</div>
          <ul class="guide-bullets">${specialsHtml}</ul>
        </div>
        <div class="wait-guide-col">
          <div class="wait-guide-sub">🕹 基础操作指引</div>
          <ol class="guide-steps">${controlsHtml}</ol>
        </div>
      </div>
    `;
  }
  applyWaitGuideExpandedUI();
}

function applyDesktopGoalExpandedUI() {
  const card = $("desktop-goal-card");
  const btn = $("btn-desktop-goal-toggle");
  if (!card || !btn) return;
  const expanded = Boolean(appState.desktopGoalExpanded);
  card.classList.toggle("is-collapsed", !expanded);
  btn.setAttribute("aria-expanded", String(expanded));
}

function renderDesktopGoalCard(g) {
  const card = $("desktop-goal-card");
  if (!card || !g?.config) return;
  const data = buildScenarioGuideData(g.config);
  card.dataset.expansionTheme = data.expansion;
  const sumEl = $("desktop-goal-summary");
  if (sumEl) sumEl.textContent = `目标：${data.winText}`;
  const body = $("desktop-goal-body");
  if (body) {
    const specialsHtml = data.specials.map((s) => `<li>${esc(s)}</li>`).join("");
    const controlsHtml = data.controls
      .map((c, idx) => `<li><span class="guide-step-num sm">${idx + 1}</span><span>${esc(c)}</span></li>`)
      .join("");
    body.innerHTML = `
      <div class="dgoal-scenario-name">${esc(data.title)}</div>
      <div class="dgoal-sec-title">⚙ 特有规则</div>
      <ul class="dgoal-bullets">${specialsHtml}</ul>
      <div class="dgoal-sec-title">🕹 基础操作</div>
      <ol class="dgoal-steps">${controlsHtml}</ol>
      <button type="button" class="dgoal-more-btn" id="btn-dgoal-open-full">查看完整剧本简报 ›</button>
    `;
    const moreBtn = body.querySelector("#btn-dgoal-open-full");
    if (moreBtn) moreBtn.onclick = () => openCurrentScenarioGuide(false);
  }
  applyDesktopGoalExpandedUI();
}

function openCurrentScenarioGuide(isAutoBriefing = false) {
  const snap = appState.room;
  const config = snap?.game?.config || snap?.config;
  if (!config) return;
  const data = buildScenarioGuideData(config);
  modals.openScenarioGuide(snap, data, {
    isAutoBriefing,
    isDismissed: isScenarioGuideDismissed(data.mode),
    onToggleDismiss: (checked) => {
      setScenarioGuideDismissed(data.mode, checked);
      if (checked) showToast("已记住：本剧本开局不再自动弹出");
    },
  });
}

const lastModeByExpansion = {
  base: "standard",
  seafarers: "seafarers_shores",
};

function switchExpansionTab(exp, selectLastMode = true) {
  const targetExp = exp === "seafarers" ? "seafarers" : "base";
  document.querySelectorAll("#expansion-tabs .exp-tab").forEach((btn) => {
    const isAct = btn.dataset.expansion === targetExp;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", String(isAct));
  });
  $("scenario-grid-base")?.classList.toggle("hidden", targetExp !== "base");
  $("scenario-grid-seafarers")?.classList.toggle("hidden", targetExp !== "seafarers");
  if (selectLastMode) {
    const targetMode = lastModeByExpansion[targetExp] || (targetExp === "seafarers" ? "seafarers_shores" : "standard");
    applyModeSelection(targetMode);
  }
}

const loadedHeroUrls = new Set();
let heroSwapSeq = 0;

function markHeroLoaded(url) {
  if (url) loadedHeroUrls.add(url);
}

function setHeroImageWithState(imgEl, mediaWrap, url, altText) {
  if (!imgEl || !url) return;
  imgEl.alt = altText || "";
  if (imgEl.getAttribute("src") === url && imgEl.complete && imgEl.naturalWidth > 0) {
    markHeroLoaded(url);
    mediaWrap?.classList.remove("is-loading");
    return;
  }
  const seq = ++heroSwapSeq;
  if (loadedHeroUrls.has(url)) {
    imgEl.src = url;
    mediaWrap?.classList.remove("is-loading");
    return;
  }
  mediaWrap?.classList.add("is-loading");
  const tryLoad = (attempt) => {
    const loader = new Image();
    loader.decoding = "async";
    loader.onload = () => {
      markHeroLoaded(url);
      if (seq !== heroSwapSeq) return;
      imgEl.src = url;
      mediaWrap?.classList.remove("is-loading");
    };
    loader.onerror = () => {
      if (seq !== heroSwapSeq) return;
      if (attempt < 1) {
        setTimeout(() => tryLoad(attempt + 1), 600);
        return;
      }
      // Fallback: let the DOM <img> attempt direct fetch and clear loading veil
      imgEl.src = url;
      mediaWrap?.classList.remove("is-loading");
    };
    loader.src = attempt === 0 ? url : `${url}${url.includes("?") ? "&" : "?"}r=${Date.now()}`;
  };
  tryLoad(0);
}

function preloadLobbyHeroImages() {
  const uniqueUrls = [];
  const seen = new Set();
  // Prioritize Seafarers default cover first so switching expansion tabs is instant
  const orderedKeys = [
    "seafarers_shores",
    "seafarers_four_islands",
    "seafarers_fog",
    "seafarers_desert",
    "seafarers_tribe",
    "seafarers_cloth",
    "seafarers_pirates",
    "seafarers_wonders",
    "standard",
  ];
  for (const k of orderedKeys) {
    const u = MODE_SHOWCASE[k]?.img;
    if (u && !seen.has(u) && !loadedHeroUrls.has(u)) {
      seen.add(u);
      uniqueUrls.push(u);
    }
  }
  let idx = 0;
  const pump = () => {
    if (idx >= uniqueUrls.length) return;
    const u = uniqueUrls[idx++];
    const im = new Image();
    im.decoding = "async";
    im.onload = () => {
      markHeroLoaded(u);
      setTimeout(pump, 120);
    };
    im.onerror = () => setTimeout(pump, 250);
    im.src = u;
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(() => pump(), { timeout: 1500 });
  } else {
    setTimeout(pump, 400);
  }
}

function updateModeShowcase(mode) {
  const info = MODE_SHOWCASE[mode] || MODE_SHOWCASE.standard;
  const exp = info.expansion || (mode.startsWith("seafarers_") ? "seafarers" : "base");
  lastModeByExpansion[exp] = mode;

  document.querySelectorAll("#expansion-tabs .exp-tab").forEach((btn) => {
    const isAct = btn.dataset.expansion === exp;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", String(isAct));
  });
  $("scenario-grid-base")?.classList.toggle("hidden", exp !== "base");
  $("scenario-grid-seafarers")?.classList.toggle("hidden", exp !== "seafarers");

  const heroCard = $("mode-hero-card");
  if (heroCard) heroCard.dataset.expansionTheme = exp;
  const img = $("mode-hero-img");
  const mediaWrap = heroCard?.querySelector(".mode-hero-media");
  if (img) {
    setHeroImageWithState(img, mediaWrap, info.img, `${info.title}预览`);
  }
  if ($("mode-hero-badge")) $("mode-hero-badge").textContent = info.badge;
  if ($("mode-hero-stars")) $("mode-hero-stars").textContent = info.stars || "";
  if ($("mode-hero-title")) $("mode-hero-title").textContent = info.title;
  if ($("mode-hero-desc")) $("mode-hero-desc").textContent = info.desc;
  const factsHtml = `
    <div class="hero-fact-row"><span class="fact-ico">🏆</span><span class="fact-lbl">获胜条件：</span><span class="fact-val">${esc(info.win || "")}</span></div>
    <div class="hero-fact-row"><span class="fact-ico">🗺</span><span class="fact-lbl">地图格局：</span><span class="fact-val">${esc(info.map || "")}</span></div>
    <div class="hero-fact-row"><span class="fact-ico">⚙</span><span class="fact-lbl">特殊规则：</span><span class="fact-val">${esc(info.rules || "")}</span></div>
  `;
  if ($("mode-hero-facts")) $("mode-hero-facts").innerHTML = factsHtml;

  const msb = $("mobile-scenario-brief");
  if (msb) {
    msb.dataset.expansionTheme = exp;
    if ($("msb-img") && (window.innerWidth <= 820 || loadedHeroUrls.has(info.img))) {
      $("msb-img").src = info.img;
    }
    if ($("msb-badge")) $("msb-badge").textContent = info.badge;
    if ($("msb-stars")) $("msb-stars").textContent = info.stars || "";
    if ($("msb-title")) $("msb-title").textContent = info.title;
    if ($("msb-desc")) $("msb-desc").textContent = info.desc;
    if ($("msb-facts")) $("msb-facts").innerHTML = factsHtml;
  }

  // Sync visual radio cards
  document.querySelectorAll("[data-mode-card]").forEach((card) => {
    const selected = card.dataset.modeCard === mode;
    card.classList.toggle("is-selected", selected);
    const radio = card.querySelector('input[type="radio"]');
    if (radio) radio.checked = selected;
  });

  // Seafarers uses dedicated multi-island maps; disable base board selector gracefully
  const boardSel = $("cfg-board");
  if (boardSel) {
    const isSea = String(mode || "").startsWith("seafarers_");
    boardSel.disabled = isSea;
    boardSel.title = isSea ? "航海家模式使用专属多岛航图" : "";
  }
}

function renderWaitingRoom(snap) {
  $("wait-room-code").textContent = snap.room_code;
  const c = snap.config;
  const modeText = MODE_LABELS[c.mode] || "标准局";
  const modeInfo = MODE_SHOWCASE[c.mode] || MODE_SHOWCASE.standard;
  if ($("wait-mode-badge")) $("wait-mode-badge").textContent = modeText;
  if ($("wait-hero-img")) $("wait-hero-img").src = modeInfo.img;

  const isSeafarers = String(c.mode || "").startsWith("seafarers_");
  const seafarersMapLabels = {
    seafarers_fog: "42格动态迷雾海域",
    seafarers_four_islands: "42格四岛群岛海图",
    seafarers_desert: "42格沙漠海峡海图",
    seafarers_tribe: "48格遗忘部族海图",
    seafarers_cloth: "48格双岛布匹海图",
    seafarers_pirates: "48格海盗群岛环道图",
    seafarers_wonders: "48格奇观大陆群岛图",
  };
  const mapText = isSeafarers
    ? (seafarersMapLabels[c.mode] || "官方航海多岛图")
    : (c.board_type === "beginner" ? "新手平衡图" : "官方螺旋公平图");

  const rulePills = [
    `🗺 ${mapText}`,
    `🏆 目标 ${c.victory_points} 分`,
    snap.turn_timeout_sec ? `⏱ 限时 ${Math.round(snap.turn_timeout_sec)}s` : "☕ 宽松不限时",
  ];
  if (c.balanced_dice) rulePills.push("🎲 平衡骰子");
  if (c.friendly_robber) rulePills.push("🛡 友善强盗");
  if (c.infinite_bank) rulePills.push("🏦 无限银行");
  $("wait-config-summary").innerHTML = rulePills.map((t) => `<span class="cfg-pill">${esc(t)}</span>`).join("");

  $("wait-seat-count").textContent = snap.seats.length;
  $("wait-max-players").textContent = snap.max_players;
  const isHost = !snap.is_spectator && snap.viewer_id === snap.host_player_id;
  renderWaitingScenarioGuide(snap, isHost);

  const seatCards = snap.seats.map((s) => {
    const pColor = PLAYER_COLORS[s.color] || "#888";
    const isMe = s.player_id === snap.viewer_id;
    const isSeatHost = s.player_id === snap.host_player_id;
    const initial = esc((s.name || "?").slice(0, 1).toUpperCase());
    return `
      <div class="seat-row seat-card ${isMe ? "is-me" : ""}" style="--seat-accent:${pColor};">
        <div class="seat-main">
          <div class="seat-crest" style="background:${pColor};">${initial}</div>
          <div class="seat-info">
            <div class="seat-name-line">
              <span class="seat-dot ${s.connected ? "on" : "off"}" title="${s.connected ? "在线" : "离线"}"></span>
              <span class="seat-name">${esc(s.name)}</span>
              ${isMe ? `<span class="seat-tag me">你</span>` : ""}
            </div>
            <div class="seat-role-line">
              ${isSeatHost ? `<span class="seat-tag host">👑 房主</span>` : ""}
              ${s.is_ai ? `<span class="seat-tag ai">🤖 电脑 AI</span>` : (!isSeatHost ? `<span class="seat-tag">好友</span>` : "")}
            </div>
          </div>
        </div>
        ${isHost && s.is_ai ? `<button type="button" class="btn btn-ghost btn-sm" data-remove-ai="${s.player_id}">移除</button>` : ""}
      </div>
    `;
  });

  const emptyCount = Math.max(0, (snap.max_players || 4) - snap.seats.length);
  for (let i = 0; i < emptyCount; i++) {
    seatCards.push(`
      <div class="seat-row seat-card seat-empty">
        <div class="seat-main">
          <div class="seat-crest empty">?</div>
          <div class="seat-info">
            <div class="seat-name-line"><span class="seat-name">空位 · 等待加入</span></div>
            <div class="seat-role-line"><span class="seat-tag">分享房号或添加 AI</span></div>
          </div>
        </div>
      </div>
    `);
  }
  $("wait-seats-list").innerHTML = seatCards.join("");

  $("wait-seats-list").querySelectorAll("[data-remove-ai]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await api.removeAi(appState.session.room_code, appState.session.token, btn.dataset.removeAi);
        if (res.state) onRoomState(res.state);
      } catch (err) {
        showLobbyError("waiting-error", err.message);
      }
    };
  });

  const mySeat = snap.seats.find((s) => s.player_id === snap.viewer_id);
  const colorWrap = $("wait-color-wrap");
  if (mySeat && !snap.is_spectator) {
    colorWrap.classList.remove("hidden");
    const takenByOthers = new Set(snap.seats.filter((s) => s.player_id !== mySeat.player_id).map((s) => s.color));
    $("wait-color-picker").innerHTML = (snap.available_colors || ["red", "blue", "green", "purple"]).map((col) => {
      const active = mySeat.color === col;
      const taken = takenByOthers.has(col);
      return `<button type="button" class="color-swatch ${active ? "active" : ""}" data-pick-color="${col}" style="background:${PLAYER_COLORS[col]};" ${taken ? "disabled" : ""} title="${COLOR_LABELS[col] || col}${taken ? "（已占用）" : ""}">${active ? "✓" : ""}</button>`;
    }).join("");
    $("wait-color-picker").querySelectorAll("[data-pick-color]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const res = await api.pickColor(appState.session.room_code, appState.session.token, btn.dataset.pickColor);
          if (res.state) onRoomState(res.state);
        } catch (err) {
          showLobbyError("waiting-error", err.message);
        }
      };
    });
  } else {
    colorWrap.classList.add("hidden");
  }

  const fpWrap = $("wait-first-player-wrap");
  if (isHost) {
    fpWrap.classList.remove("hidden");
    const sel = $("wait-first-player");
    sel.innerHTML = `<option value="">随机掷骰排座</option>` +
      snap.seats.map((s) => `<option value="${s.player_id}" ${snap.first_player_id === s.player_id ? "selected" : ""}>指定 ${esc(s.name)} 先手</option>`).join("");
    sel.onchange = async () => {
      try {
        const res = await api.setFirstPlayer(appState.session.room_code, appState.session.token, sel.value || null);
        if (res.state) onRoomState(res.state);
      } catch (err) {
        showLobbyError("waiting-error", err.message);
      }
    };
  } else {
    fpWrap.classList.add("hidden");
  }

  const specTip = $("wait-spectators-tip");
  const specCount = (snap.spectators || []).length;
  if (specCount > 0 || snap.is_spectator) {
    specTip.textContent = snap.is_spectator
      ? `你正在观战此房间（当前 ${specCount} 位观战者），开局后将自动进入棋盘。`
      : `当前有 ${specCount} 位观战者在候场。`;
    specTip.classList.remove("hidden");
  } else {
    specTip.classList.add("hidden");
  }

  const canStart = isHost && snap.seats.length >= 2;
  const canAddAi = isHost && snap.seats.length < snap.max_players;
  $("btn-add-ai").classList.toggle("hidden", !isHost);
  $("btn-add-ai").disabled = !canAddAi;
  $("btn-start-game").classList.toggle("hidden", !isHost);
  $("btn-start-game").disabled = !canStart;
  $("wait-nonhost-tip").classList.toggle("hidden", isHost || snap.is_spectator);
}

function getActiveBoardTargets(game) {
  const la = game.legal_actions || {};
  if (!la.is_active) return { type: null, ids: [] };
  if (game.phase === "SETUP_ROUND_1_SETTLEMENT" || game.phase === "SETUP_ROUND_2_SETTLEMENT") {
    return { type: "vertex", ids: la.settlement_vertices || [] };
  }
  if (game.phase === "SETUP_ROUND_1_ROAD" || game.phase === "SETUP_ROUND_2_ROAD" || game.phase === "ROAD_BUILDING") {
    const roadEdges = la.road_edges || [];
    const shipEdges = la.ship_edges || [];
    if (roadEdges.length > 0 && shipEdges.length > 0) {
      const union = Array.from(new Set([...roadEdges, ...shipEdges]));
      return { type: "edge", ids: union, style: appState.coastalChoice === "ship" ? "ship" : "road" };
    }
    if (shipEdges.length > 0) {
      return { type: "edge", ids: shipEdges, style: "ship" };
    }
    return { type: "edge", ids: roadEdges, style: "road" };
  }
  if (game.phase === "PLACE_HARBOR") {
    return { type: "edge", ids: la.harbor_placement_edges || [], style: "harbor" };
  }
  if (game.phase === "ROBBER_MOVE") {
    const robberIds = la.robber_tiles || [];
    const pirateIds = la.pirate_tiles || [];
    return { type: "tile", ids: [...robberIds, ...pirateIds], robberIds, pirateIds };
  }
  if (game.phase === "MAIN") {
    if (appState.buildMode === "road") return { type: "edge", ids: la.road_edges || [], style: "road" };
    if (appState.buildMode === "ship") return { type: "edge", ids: la.ship_edges || [], style: "ship" };
    if (appState.buildMode === "move_ship") {
      const movable = la.movable_ship_edges || {};
      if (appState.moveShipFrom === null) {
        return { type: "edge", ids: Object.keys(movable).map(Number), style: "move_ship_source" };
      }
      return { type: "edge", ids: movable[String(appState.moveShipFrom)] || [], style: "move_ship_target" };
    }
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
  const isSea = Boolean(g.config?.is_seafarers);
  const map = {
    SETUP_ROUND_1_SETTLEMENT: isMe
      ? (() => {
          const tip = MODE_SHOWCASE[g.config?.mode]?.guide?.setupTip;
          return tip ? `开局第 1 轮：选择第 1 座村庄 · ${tip}` : "开局第 1 轮：请选择你的第 1 座村庄";
        })()
      : `等待 ${name} 放置第 1 座村庄…`,
    SETUP_ROUND_1_ROAD:       isMe ? (isSea ? "开局第 1 轮：请连接第 1 条道路或船只" : "开局第 1 轮：请连接第 1 条道路") : `等待 ${name} 放置初始路线…`,
    SETUP_ROUND_2_SETTLEMENT: isMe ? "开局第 2 轮：请选择第 2 座村庄（领初始资源）" : `等待 ${name} 放置第 2 座村庄…`,
    SETUP_ROUND_2_ROAD:       isMe ? (isSea ? "开局第 2 轮：请连接第 2 条道路或船只" : "开局第 2 轮：请连接第 2 条道路") : `等待 ${name} 放置初始路线…`,
    PRE_ROLL:                 isMe ? "你的回合：请掷骰子（或先打 1 张发展卡）" : `轮到 ${name} 掷骰子…`,
    DISCARD:                  "掷出了 7！等待手牌超限玩家并行弃牌…",
    GOLD_PICK:                "✨ 金河产出！等待相邻玩家并行自选资源…",
    PLACE_HARBOR:             isMe ? "⚓ 部族赠予港口！请点击主岛绿光高亮的海岸边放置港口" : `等待 ${name} 放置部族港口…`,
    ROBBER_MOVE:              isMe ? (isSea ? "请点击陆地移动强盗，或点击海洋移动海盗船" : "请点击地块移动强盗") : `等待 ${name} 移动${isSea ? "强盗 / 海盗船" : "强盗"}…`,
    ROBBER_STEAL:             isMe ? (g.active_raider === "pirate" ? "请选择要被海盗船掠夺的对手" : "请选择要抢劫的相邻对手") : `等待 ${name} 选择掠夺对象…`,
    ROAD_BUILDING:            isMe ? `道路建设卡：还可免费修 ${g.road_building_remaining} 段${isSea ? "（路或船）" : "道路"}` : `${name} 正在使用道路建设卡…`,
    MAIN:                     isMe ? (appState.buildMode === "move_ship" ? (appState.moveShipFrom === null ? "移船第 1 步：请点击蓝光高亮的可移动船只" : "移船第 2 步：请点击金光高亮的目标航线") : "你的主行动阶段：可自由交易、建造或结束回合") : `${name} 正在行动中…`,
    GAME_OVER:                `对局结束！胜者：${g.players.find((p) => p.player_id === g.winner_id)?.name || ""}`,
  };
  return map[g.phase] || g.phase;
}

function renderRobberFloatCard(g) {
  const card = $("robber-float-card");
  if (g.phase !== "DISCARD" && g.phase !== "ROBBER_MOVE" && g.phase !== "ROBBER_STEAL" && g.phase !== "GOLD_PICK") {
    card.classList.add("hidden");
    return;
  }
  const active = g.players.find((p) => p.player_id === g.current_player_id);
  const isSea = Boolean(g.config?.is_seafarers);
  const isPirate = g.active_raider === "pirate";

  if (g.phase === "GOLD_PICK") {
    const names = Object.entries(g.pending_gold_picks || {})
      .filter(([, cnt]) => cnt > 0)
      .map(([pid, cnt]) => {
        const p = g.players.find((x) => x.player_id === pid);
        return `${esc(p?.name)}（选 ${cnt} 张）`;
      });
    card.innerHTML = `
      <div style="font-size:22px;line-height:1;">✨</div>
      <div class="robber-float-title">金河产出 · Gold River</div>
      <div class="ornament-divider">◆</div>
      <div class="robber-float-desc">等待相邻玩家自选银行资源：<br/>${names.join("、") || "处理中…"}</div>
    `;
    card.classList.remove("hidden");
    return;
  }

  let desc = "";
  let title = isSea ? "强盗 / 海盗船" : "强盗 · Robber";
  if (g.phase === "DISCARD") {
    const names = Object.entries(g.pending_discards || {})
      .filter(([, cnt]) => cnt > 0)
      .map(([pid, cnt]) => {
        const p = g.players.find((x) => x.player_id === pid);
        return `${esc(p?.name)}（需弃 ${cnt} 张）`;
      });
    desc = `手牌超过上限的玩家需弃掉一半资源：<br/>${names.join("、") || "处理中…"}`;
  } else if (g.phase === "ROBBER_MOVE") {
    desc = isSea
      ? `等待 <strong>${esc(active?.name)}</strong> 移动强盗（红框陆地）或海盗船（蓝框海洋）。`
      : `等待 <strong>${esc(active?.name)}</strong> 将强盗移至新地块，封锁该地块的资源产出。`;
  } else {
    title = isPirate ? "🏴‍☠️ 海盗船掠夺" : "强盗 · Robber";
    desc = isPirate
      ? `等待 <strong>${esc(active?.name)}</strong> 从海盗船相邻航线的对手手中随机抽取 1 张资源。`
      : `等待 <strong>${esc(active?.name)}</strong> 从强盗相邻的对手手中随机抽取 1 张资源。`;
  }

  card.innerHTML = `
    <div>${HUD_SVG.robber}</div>
    <div class="robber-float-title">${title}</div>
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
  $("btn-open-saveload")?.classList.toggle("hidden", !isHost || Boolean(snap.is_spectator));
  const isSeafarers = Boolean(g.config?.is_seafarers);

  // Validate moveShipFrom against live legal_actions
  if (appState.moveShipFrom !== null) {
    const dests = (la.movable_ship_edges || {})[String(appState.moveShipFrom)];
    if (!dests || !dests.length || g.phase !== "MAIN" || !la.is_active) {
      appState.moveShipFrom = null;
    }
  }
  if (g.phase !== "MAIN" && appState.buildMode) {
    appState.buildMode = null;
    appState.moveShipFrom = null;
  }

  const targets = getActiveBoardTargets(g);
  if (appState.pendingConfirm && !targets.ids.includes(appState.pendingConfirm.targetId)) {
    appState.pendingConfirm = null;
  }

  // 1. Status banner & tactile SVG dice
  $("status-banner").textContent = phaseStatusText(snap);
  let rolledNewTotal = null;
  if (g.last_roll) {
    $("die-1").innerHTML = renderDieSvg(g.last_roll[0], "red");
    $("die-2").innerHTML = renderDieSvg(g.last_roll[1], "yellow");
    if (appState.pendingDiceRoll && appState.pendingDiceRoll.seq !== appState.lastDiceKey) {
      appState.lastDiceKey = appState.pendingDiceRoll.seq;
      rolledNewTotal = appState.pendingDiceRoll.total;
      appState.pendingDiceRoll = null;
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
  const diceBox = $("dice-box");
  if (diceBox) {
    diceBox.classList.toggle("can-roll", Boolean(la.can_roll));
    diceBox.title = la.can_roll ? "点击直接掷骰子" : "最近一次掷骰结果";
  }

  // 2. Desktop Left Player Cards HUD + Mobile Top Bar (with +N/-N hand delta highlights)
  const seatMap = Object.fromEntries(snap.seats.map((s) => [s.player_id, s]));
  const handNowMs = Date.now();
  const freshHandDiffs = {};
  if (appState.prevPlayerHands) {
    for (const p of g.players) {
      const prevH = appState.prevPlayerHands[p.player_id];
      if (typeof prevH === "number") {
        const diff = p.hand_size - prevH;
        if (diff !== 0) {
          freshHandDiffs[p.player_id] = diff;
          appState.recentPlayerHandDeltas[p.player_id] = { delta: diff, expiresAt: handNowMs + 2800 };
        }
      }
    }
  }
  appState.prevPlayerHands = Object.fromEntries(g.players.map((p) => [p.player_id, p.hand_size]));

  const roadLbl = isSeafarers ? "路线" : "道路";
  const useLongestRoad = g.config?.use_longest_road !== false;
  const useLargestArmy = g.config?.use_largest_army !== false;
  const isClothMode = g.config?.mode === "seafarers_cloth";
  const isPiratesMode = g.config?.mode === "seafarers_pirates";
  const isWondersMode = g.config?.mode === "seafarers_wonders";
  $("desktop-players-list").innerHTML = g.players.map((p) => {
    const isAct = p.player_id === g.current_player_id;
    const isDiscarding = g.phase === "DISCARD" && g.pending_discards[p.player_id];
    const isGoldPicking = g.phase === "GOLD_PICK" && g.pending_gold_picks?.[p.player_id];
    const seat = seatMap[p.player_id] || {};
    const vpDisplay = p.player_id === snap.viewer_id ? p.total_vp : p.public_vp;
    const hasArmy = g.largest_army?.holder === p.player_id;
    const hasRoad = g.longest_road?.holder === p.player_id;
    const pColor = PLAYER_COLORS[p.color] || "#555";
    const initial = (p.name || "?").trim().slice(0, 1).toUpperCase();
    const rec = appState.recentPlayerHandDeltas[p.player_id];
    const activeRec = rec && rec.expiresAt > handNowMs ? rec : null;
    const freshDiff = freshHandDiffs[p.player_id] || 0;
    const handFlashCls = freshDiff > 0 ? "pstat-flash-gain" : freshDiff < 0 ? "pstat-flash-loss" : "";
    const handDeltaPill = activeRec
      ? `<span class="res-delta-pill ${activeRec.delta > 0 ? "gain" : "loss"}">${activeRec.delta > 0 ? `+${activeRec.delta}` : activeRec.delta}</span>`
      : "";
    const bonusBadge = isSeafarers && (p.bonus_vp || 0) > 0
      ? `<span class="pcard-bonus-vp" title="外岛开拓奖励分">+${p.bonus_vp}🏝</span>`
      : "";
    const scenarioBadge = isWondersMode && (p.wonder_level || 0) > 0
      ? `<span class="pcard-bonus-vp" title="奇观进度">🏛Lv.${p.wonder_level}/4</span>`
      : (isPiratesMode && p.conquered_fortress
        ? `<span class="pcard-bonus-vp" title="已攻破海盗要塞">🏴‍☠️已破</span>`
        : "");
    return `
      <div class="player-card parchment-card ${isAct ? "active-turn" : ""}" style="--pcolor:${pColor};">
        <div class="pcard-head" style="background:${pColor};">
          <div class="pcard-avatar">${esc(initial)}</div>
          <div class="pcard-name" title="${esc(p.name)}">
            ${esc(p.name)}${p.player_id === snap.viewer_id ? " (你)" : ""}${seat.is_ai ? " [电脑]" : ""}${!seat.connected ? " [离线]" : ""}
          </div>
          <div class="pcard-vp" title="胜利分">${vpDisplay} 分${bonusBadge}${scenarioBadge}</div>
        </div>
        <div class="pstat-grid">
          <div class="pstat-cell ${handFlashCls}" title="资源手牌数">${HUD_SVG.bag}<span class="pstat-lbl">手牌</span><b>${p.hand_size}</b>${handDeltaPill}</div>
          <div class="pstat-cell" title="未打发展卡">${HUD_SVG.dev}<span class="pstat-lbl">发展卡</span><b>${p.unplayed_dev_cards}</b></div>
          ${useLargestArmy
            ? `<div class="pstat-cell ${hasArmy ? "pstat-award-held" : ""}" title="${hasArmy ? "持有最大军队 +2分" : "已打骑士数"}">${HUD_SVG.knight}<span class="pstat-lbl">骑士</span><b>${p.knights_played}</b>${hasArmy ? `<b class="m-award-tag">+2</b>` : ""}</div>`
            : `<div class="pstat-cell" title="已升级战舰数">⚔<span class="pstat-lbl">战舰</span><b>${(g.warships || []).filter((eid) => g.ships?.[String(eid)] === p.player_id).length}</b></div>`}
          ${useLongestRoad
            ? `<div class="pstat-cell ${hasRoad ? "pstat-award-held" : ""}" title="${hasRoad ? `持有最长${roadLbl} +2分` : `最长${roadLbl}`}">${HUD_SVG.road}<span class="pstat-lbl">${roadLbl}</span><b>${p.longest_road_length}</b>${hasRoad ? `<b class="m-award-tag">+2</b>` : ""}</div>`
            : (isClothMode ? `<div class="pstat-cell" title="已收集布匹（每 2 匹 +1 胜利分）">🧶<span class="pstat-lbl">布匹</span><b>${p.cloth || 0}</b>${(p.cloth || 0) >= 2 ? `<b class="m-award-tag">+${Math.floor((p.cloth || 0) / 2)}</b>` : ""}</div>` : "")}
        </div>
        ${isHost && !seat.connected && !seat.is_ai ? `
          <div class="autopilot-chip">
            <span>极简托管</span>
            <button class="btn btn-sm ${seat.autopilot ? "btn-gold" : "btn-ghost"}" data-auto-pid="${p.player_id}" data-auto-val="${!seat.autopilot}">
              ${seat.autopilot ? "已开启" : "开启"}
            </button>
          </div>` : ""}
        ${isDiscarding ? `<div class="acting-bubble">弃牌中…</div>` : ""}
        ${isGoldPicking ? `<div class="acting-bubble">金河选牌中…</div>` : ""}
      </div>
    `;
  }).join("");

  const bankStrip = $("desktop-bank-strip");
  if (bankStrip) {
    const isInf = Boolean(g.config?.infinite_bank);
    bankStrip.innerHTML = `
      <div class="desktop-bank-head">
        <span>🏦 银行库存</span>
        <span class="desktop-bank-link">查看统计 ›</span>
      </div>
      <div class="desktop-bank-row">
        ${RESOURCES.map((r) => {
          const qty = isInf ? "∞" : (g.bank?.[r] ?? 0);
          const low = !isInf && (g.bank?.[r] ?? 0) <= 4;
          return `<span class="desktop-bank-item ${low ? "low" : ""}" title="${RESOURCE_META[r].label}银行余量：${qty}">${RESOURCE_META[r].svg}<b>${qty}</b></span>`;
        }).join("")}
      </div>
    `;
  }

  renderDesktopGoalCard(g);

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
    const hasArmy = g.largest_army?.holder === p.player_id;
    const hasRoad = g.longest_road?.holder === p.player_id;
    const rec = appState.recentPlayerHandDeltas[p.player_id];
    const activeRec = rec && rec.expiresAt > handNowMs ? rec : null;
    const freshDiff = freshHandDiffs[p.player_id] || 0;
    const mFlashCls = freshDiff > 0 ? "pstat-flash-gain" : freshDiff < 0 ? "pstat-flash-loss" : "";
    const mDeltaHtml = activeRec
      ? `<span class="res-delta-pill ${activeRec.delta > 0 ? "gain" : "loss"}">${activeRec.delta > 0 ? `+${activeRec.delta}` : activeRec.delta}</span>`
      : "";
    return `
      <div class="m-player-chip ${isAct ? "active-turn" : ""} ${mFlashCls}">
        <div class="m-player-top">
          <span class="m-dot" style="background:${PLAYER_COLORS[p.color]};"></span>
          <span class="m-name">${esc(p.name)}</span>
          <span>${vpDisplay}分</span>
        </div>
        <div class="m-sub">
          <span>${HUD_SVG.bag}${p.hand_size}${mDeltaHtml}</span>
          ${useLargestArmy
            ? `<span class="${hasArmy ? "m-award-held" : ""}" title="${hasArmy ? "持有最大军队 +2分" : "已打骑士卡"}">${HUD_SVG.knight}${p.knights_played}${hasArmy ? `<b class="m-award-tag">+2</b>` : ""}</span>`
            : `<span title="战舰数">⚔${(g.warships || []).filter((eid) => g.ships?.[String(eid)] === p.player_id).length}</span>`}
          ${useLongestRoad
            ? `<span class="${hasRoad ? "m-award-held" : ""}" title="${hasRoad ? `持有最长${roadLbl} +2分` : `最长连续${roadLbl}`}">${HUD_SVG.road}${p.longest_road_length}${hasRoad ? `<b class="m-award-tag">+2</b>` : ""}</span>`
            : (isClothMode ? `<span title="布匹（每2匹+1分）">🧶${p.cloth || 0}${(p.cloth || 0) >= 2 ? `<b class="m-award-tag">+${Math.floor((p.cloth || 0) / 2)}</b>` : ""}</span>` : "")}
        </div>
      </div>
    `;
  }).join("");

  // Awards banners
  const armyHolder = g.players.find((p) => p.player_id === g.largest_army.holder);
  const roadHolder = g.players.find((p) => p.player_id === g.longest_road.holder);
  const armyEl = $("award-army");
  const roadEl = $("award-road");
  armyEl.classList.toggle("hidden", !useLargestArmy);
  roadEl.classList.toggle("hidden", !useLongestRoad);
  roadEl.querySelector(".award-label").textContent = isSeafarers ? "最长贸易路线" : "最长道路";
  armyEl.querySelector(".award-holder").textContent = armyHolder ? `${armyHolder.name} (${g.largest_army.size})` : "无人 (≥3)";
  roadEl.querySelector(".award-holder").textContent = roadHolder ? `${roadHolder.name} (${g.longest_road.length})` : "无人 (≥5)";
  armyEl.classList.toggle("claimed", Boolean(armyHolder));
  roadEl.classList.toggle("claimed", Boolean(roadHolder));
  armyEl.style.background = armyHolder ? PLAYER_COLORS[armyHolder.color] : "";
  roadEl.style.background = roadHolder ? PLAYER_COLORS[roadHolder.color] : "";

  // Fig 2 Floating Robber / Pirate / Gold Card
  renderRobberFloatCard(g);

  // Spectator banner & dev toolbar visibility
  $("spectator-bar").classList.toggle("hidden", !snap.is_spectator);
  document.querySelector(".bottom-dock").classList.toggle("hidden", Boolean(snap.is_spectator));
  $("dev-toolbar").classList.toggle("hidden", !(DEV_MODE && !snap.is_spectator && g.phase !== "GAME_OVER"));

  // 3. Bottom personal resources bar with +1/-1 gain/loss popups & LIVE COST DELTA PREVIEW
  const previewCost = appState.pendingConfirm?.cost || (appState.buildMode ? ALL_BUILD_COSTS[appState.buildMode] : null);
  if (me && me.resources) {
    const nowMs = Date.now();
    const newChanges = {};
    if (appState.prevResources) {
      for (const r of RESOURCES) {
        const diff = (me.resources[r] || 0) - (appState.prevResources[r] || 0);
        if (diff !== 0) {
          newChanges[r] = diff;
          appState.recentResDeltas[r] = { delta: diff, expiresAt: nowMs + 2800 };
        }
      }
    }
    appState.prevResources = { ...me.resources };

    $("my-resources-bar").innerHTML = RESOURCES.map((r) => {
      const cur = me.resources[r] || 0;
      const cost = previewCost ? (previewCost[r] || 0) : 0;
      const countHtml = cost > 0
        ? `${cur}<span class="delta-down">→${Math.max(0, cur - cost)}</span>`
        : `${cur}`;
      const rateNum = me.bank_rates ? me.bank_rates[r] : 4;
      const rate = `${rateNum}:1`;
      const rec = appState.recentResDeltas[r];
      const activeRec = rec && rec.expiresAt > nowMs ? rec : null;
      const freshDiff = newChanges[r] || 0;
      const flashCls = freshDiff > 0 ? "res-flash-gain" : freshDiff < 0 ? "res-flash-loss" : "";
      const floatHtml = freshDiff !== 0
        ? `<span class="res-delta-float ${freshDiff > 0 ? "gain" : "loss"}">${freshDiff > 0 ? `+${freshDiff}` : freshDiff}</span>`
        : "";
      const inlineDeltaHtml = !cost && activeRec
        ? `<span class="res-delta-pill ${activeRec.delta > 0 ? "gain" : "loss"}">${activeRec.delta > 0 ? `+${activeRec.delta}` : activeRec.delta}</span>`
        : "";
      return `
        <div class="res-chip res-${r} ${cur === 0 ? "res-empty" : ""} ${flashCls}" title="${RESOURCE_META[r].label}（当前 ${cur} 张 · 银行汇率 ${rate}）">
          ${floatHtml}
          <div class="res-tag">${RESOURCE_META[r].label}</div>
          <img src="${RESOURCE_CARD_IMG[r]}" class="res-card-art" alt="${RESOURCE_META[r].label}" decoding="async" draggable="false" />
          <div class="res-meta-row">
            <span class="res-count">${countHtml}${inlineDeltaHtml}</span>
            <span class="res-rate ${rateNum === 2 ? "rate-port-2" : rateNum === 3 ? "rate-port-3" : ""}">${rate}</span>
          </div>
        </div>
      `;
    }).join("");

    $("left-roads").textContent = me.roads_left;
    if ($("left-ships")) $("left-ships").textContent = me.ships_left ?? 15;
    if ($("left-move-ship")) {
      const movableCnt = Object.keys(la.movable_ship_edges || {}).length;
      $("left-move-ship").textContent = movableCnt > 0 ? "1" : "0";
    }
    $("left-settlements").textContent = me.settlements_left;
    $("left-cities").textContent = me.cities_left;
    $("left-devdeck").textContent = g.dev_deck_remaining;
    $("my-dev-count").textContent = me.unplayed_dev_cards;
  }

  // 4. Action buttons state + Seafarers 3x2 grid toggle + disabled reason popovers
  const buildSlotsEl = $("build-slots");
  if (buildSlotsEl) buildSlotsEl.classList.toggle("seafarers-grid", isSeafarers);
  const bottomDockEl = document.querySelector(".bottom-dock");
  if (bottomDockEl) bottomDockEl.classList.toggle("seafarers-dock", isSeafarers);
  $("btn-mode-ship")?.classList.toggle("hidden", !isSeafarers);
  $("btn-mode-move-ship")?.classList.toggle("hidden", !isSeafarers);

  const isMain = la.is_active && g.phase === "MAIN";
  const canAfford = (cost) => me?.resources && Object.entries(cost).every(([k, v]) => (me.resources[k] || 0) >= v);
  const missingText = (cost) => {
    if (!me?.resources) return "";
    const lacks = RESOURCES
      .filter((r) => (cost[r] || 0) > (me.resources[r] || 0))
      .map((r) => `${(cost[r] || 0) - (me.resources[r] || 0)}${RESOURCE_META[r].label}`);
    return lacks.length ? `资源不足，还缺：${lacks.join("、")}` : "资源不足";
  };
  const canRoad = isMain && (la.road_edges || []).length > 0;
  const canShip = isMain && isSeafarers && (la.ship_edges || []).length > 0;
  const movableShipKeys = Object.keys(la.movable_ship_edges || {});
  const canMoveShip = isMain && isSeafarers && movableShipKeys.length > 0;
  const canSett = isMain && (la.settlement_vertices || []).length > 0;
  const canCity = isMain && (la.city_vertices || []).length > 0;
  const canDev = isMain && Boolean(la.can_buy_dev_card);

  const roadReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.road)
      ? missingText(BUILD_COSTS.road)
      : (me?.roads_left <= 0 ? "道路棋子已用完" : "暂无合法修路位置");
  const shipReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(SHIP_COST)
      ? missingText(SHIP_COST)
      : ((me?.ships_left ?? 0) <= 0 ? "船只棋子已用完" : "暂无合法造船海域（需连接海岸村庄或开放船链，且避开海盗船）");
  const moveShipReason = !isMain
    ? "需在自己主行动阶段操作"
    : "本回合无可移动的开放末端船（每回合限移 1 次，本回合新造船、闭合航线与海盗船海域禁移）";
  const settReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.settlement)
      ? missingText(BUILD_COSTS.settlement)
      : (me?.settlements_left <= 0 ? "村庄棋子已用完" : (isSeafarers ? "暂无合法建村点（需连接己方道路或船只末端且满足间隔 2 格规则）" : "暂无合法建村点（需连接己方道路且满足间隔 2 格规则）"));
  const cityReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.city)
      ? missingText(BUILD_COSTS.city)
      : (me?.cities_left <= 0 ? "城市棋子已用完" : "当前没有可升级的村庄");
  const devReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.dev_card)
      ? missingText(BUILD_COSTS.dev_card)
      : "发展卡堆已空";

  appState.buildBtnMeta = {
    road:       { enabled: canRoad,     title: "修建道路 · 所需材料", cost: BUILD_COSTS.road,       reason: roadReason },
    ship:       { enabled: canShip,     title: "建造船只 · 所需材料", cost: SHIP_COST,              reason: shipReason },
    move_ship:  { enabled: canMoveShip, title: "移动航线船只（免费）", cost: {},                    reason: moveShipReason },
    settlement: { enabled: canSett,     title: "建造村庄 · 所需材料", cost: BUILD_COSTS.settlement, reason: settReason },
    city:       { enabled: canCity,     title: "升级城市 · 所需材料", cost: BUILD_COSTS.city,       reason: cityReason },
    dev_card:   { enabled: canDev,      title: "购买发展卡 · 所需材料", cost: BUILD_COSTS.dev_card, reason: devReason },
  };

  const btnMap = [
    ["btn-mode-road", canRoad, canRoad ? "点击在棋盘高亮处修建道路" : `${roadReason}（需 1砖 + 1木）`],
    ["btn-mode-ship", canShip, canShip ? "点击在海域高亮处建造船只" : `${shipReason}（需 1木 + 1羊）`],
    ["btn-mode-move-ship", canMoveShip, canMoveShip ? "点击选择可移动的末端船只（免费，每回合1次）" : moveShipReason],
    ["btn-mode-settlement", canSett, canSett ? "点击在棋盘高亮处建造村庄" : `${settReason}（需 1砖1木1羊1麦）`],
    ["btn-mode-city", canCity, canCity ? "点击在己方村庄升级为城市" : `${cityReason}（需 2麦 + 3矿）`],
    ["btn-buy-dev", canDev, canDev ? "购买 1 张发展卡" : `${devReason}（需 1羊1麦1矿）`],
  ];
  for (const [id, enabled, tip] of btnMap) {
    const b = $(id);
    if (!b) continue;
    b.disabled = false;
    b.classList.toggle("is-disabled", !enabled);
    b.setAttribute("aria-disabled", String(!enabled));
    b.title = tip;
  }

  ["road", "ship", "move_ship", "settlement", "city"].forEach((m) => {
    $(`btn-mode-${m.replaceAll("_", "-")}`)?.classList.toggle("selected", appState.buildMode === m);
  });

  $("btn-roll-dice").classList.toggle("hidden", !la.can_roll);
  $("btn-end-turn").classList.toggle("hidden", !la.can_end_turn);
  const atkBtn = $("btn-attack-fortress");
  if (atkBtn) {
    atkBtn.classList.toggle("hidden", !(g.config?.mode === "seafarers_pirates" && la.can_attack_fortress));
  }
  const wonBtn = $("btn-open-wonders");
  if (wonBtn) {
    const isWonders = g.config?.mode === "seafarers_wonders";
    wonBtn.classList.toggle("hidden", !isWonders);
    const hasBuildable = (la.buildable_wonders || []).length > 0;
    wonBtn.classList.toggle("has-ready-wonder", hasBuildable);
  }

  // 5. Action Confirm Bar (Fig 5) + Coastal Road/Ship Toggle + Two-Step Move Ship Controls
  const isCoastalPhase = la.is_active && (
    g.phase === "SETUP_ROUND_1_ROAD" ||
    g.phase === "SETUP_ROUND_2_ROAD" ||
    g.phase === "ROAD_BUILDING"
  );
  const showCoastalToggle = isCoastalPhase && (la.road_edges || []).length > 0 && (la.ship_edges || []).length > 0;
  const isMoveStep2Waiting = appState.buildMode === "move_ship" && appState.moveShipFrom !== null && !appState.pendingConfirm;

  const toggleEl = $("confirm-coastal-toggle");
  if (toggleEl) {
    toggleEl.classList.toggle("hidden", !showCoastalToggle);
    $("btn-coastal-road")?.classList.toggle("active", appState.coastalChoice === "road");
    $("btn-coastal-ship")?.classList.toggle("active", appState.coastalChoice === "ship");
  }

  const altBtn = $("btn-confirm-alt");
  const yesBtn = $("btn-confirm-yes");
  const noBtn = $("btn-confirm-no");

  if (appState.pendingConfirm) {
    $("confirm-text").textContent = appState.pendingConfirm.label;
    altBtn?.classList.toggle("hidden", !appState.pendingConfirm.isMoveShip);
    yesBtn?.classList.remove("hidden");
    noBtn?.classList.remove("hidden");
    $("confirm-bar").classList.remove("hidden");
  } else if (isMoveStep2Waiting) {
    $("confirm-text").textContent = "已选源船：请点击金色高亮的目标航线";
    altBtn?.classList.remove("hidden");
    yesBtn?.classList.add("hidden");
    noBtn?.classList.remove("hidden");
    $("confirm-bar").classList.remove("hidden");
  } else if (showCoastalToggle) {
    $("confirm-text").textContent = appState.coastalChoice === "ship"
      ? "海岸边默认：放船只（点击棋盘高亮边）"
      : "海岸边默认：放道路（点击棋盘高亮边）";
    altBtn?.classList.add("hidden");
    yesBtn?.classList.add("hidden");
    noBtn?.classList.add("hidden");
    $("confirm-bar").classList.remove("hidden");
  } else {
    $("confirm-bar").classList.add("hidden");
  }

  // 6. Incoming trade alert
  renderIncomingTradeAlert(snap);

  // 7. Event log / Stats / Chat panel
  if (!$("side-panel").classList.contains("hidden")) {
    if (appState.sideTab === "log") renderEventLog(g);
    else if (appState.sideTab === "stats") renderStats(g);
    else renderChat(snap);
  }

  // 8. Render SVG Board (pass gameSeq so fog reveals never rebuild the SVG!)
  boardView.render(
    g,
    {
      activeTargets: targets,
      pendingConfirm: appState.pendingConfirm,
      viewerId: snap.viewer_id,
    },
    appState.gameSeq
  );
  if (rolledNewTotal !== null) {
    boardView.highlightProducingHexes(rolledNewTotal, g.robber_tile_id);
  }

  // 9. Auto-triggered modals & live refresh
  if (g.phase === "GAME_OVER" && !appState.finalShown) {
    appState.finalShown = true;
    modals.openFinalScores(snap);
  } else if (g.phase === "DISCARD" && (la.must_discard_count || 0) > 0) {
    modals.openDiscard(snap);
  } else if (g.phase === "GOLD_PICK" && (la.must_pick_gold_count || 0) > 0) {
    modals.openGoldPick(snap);
  } else if (g.phase === "ROBBER_STEAL" && la.is_active) {
    modals.openSteal(snap);
  } else if (modals.isOpen("trade") && !modals.peeking) {
    modals.renderTrade(snap);
  } else if (modals.isOpen("dev") && !modals.peeking) {
    modals.renderDevCards(snap);
  } else if (modals.isOpen("discard") && (la.must_discard_count || 0) === 0) {
    modals.close();
  } else if (modals.isOpen("gold_pick") && (la.must_pick_gold_count || 0) === 0) {
    modals.close();
  } else if (modals.isOpen("steal") && (g.phase !== "ROBBER_STEAL" || !la.is_active)) {
    modals.close();
  } else {
    const briefingKey = `${snap.room_code}:${appState.gameSeq || 1}`;
    const isOpeningPhase =
      String(g.phase || "").startsWith("SETUP_") ||
      (g.phase === "PRE_ROLL" && (g.turn_number || 0) <= 1);
    if (
      appState.briefingShownKey !== briefingKey &&
      !snap.is_spectator &&
      !modals.isOpen() &&
      isOpeningPhase
    ) {
      appState.briefingShownKey = briefingKey;
      if (!isScenarioGuideDismissed(g.config?.mode)) {
        openCurrentScenarioGuide(true);
      }
    }
  }
}

function renderIncomingTradeAlert(snap) {
  const g = snap.game;
  const box = $("incoming-trade-box");
  const myId = snap.viewer_id;
  const pendingForMe = (g.trade_offers || []).filter(
    (o) => o.status === "open" && o.initiator_id !== myId && o.responses[myId] === "pending"
  );
  let hasBrandNew = false;
  for (const o of pendingForMe) {
    if (!appState.seenIncomingOfferIds.has(o.offer_id)) {
      appState.seenIncomingOfferIds.add(o.offer_id);
      hasBrandNew = true;
    }
  }
  if (hasBrandNew) soundFx.playTrade();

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
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button class="btn btn-teal btn-sm" data-quick-resp="${o.offer_id}" data-r="accept">接受</button>
          <button class="btn btn-gold btn-sm" data-quick-counter="${o.offer_id}">还价</button>
          <button class="btn btn-crimson btn-sm" data-quick-resp="${o.offer_id}" data-r="reject">拒绝</button>
          <button class="btn btn-ghost btn-sm" data-quick-mute="1">本回合免打扰</button>
        </div>
      </div>
    `;
  }).join("");

  box.querySelectorAll("[data-quick-resp]").forEach((b) => {
    b.onclick = () => sendAction("respond_trade", { offer_id: b.dataset.quickResp, response: b.dataset.r });
  });
  box.querySelectorAll("[data-quick-counter]").forEach((b) => {
    b.onclick = () => modals.openCounterOffer(snap, b.dataset.quickCounter);
  });
  box.querySelectorAll("[data-quick-mute]").forEach((b) => {
    b.onclick = () => sendAction("toggle_trade_mute", { muted: true });
  });
}

function renderStats(g) {
  const pane = $("pane-stats");
  if (!pane || !g) return;

  const isInf = Boolean(g.config?.infinite_bank);
  const bankCardsHtml = RESOURCES.map((r) => {
    const qty = isInf ? "∞" : (g.bank?.[r] ?? 0);
    const low = !isInf && (g.bank?.[r] ?? 0) <= 4;
    return `
      <div class="bank-stock-card ${low ? "low" : ""}" title="${RESOURCE_META[r].label}银行余量：${qty}">
        ${RESOURCE_META[r].svg}
        <span class="bank-stock-qty">${qty}</span>
        <span class="bank-stock-lbl">${RESOURCE_META[r].label}</span>
      </div>
    `;
  }).join("");

  const diceCounts = {};
  for (let n = 2; n <= 12; n++) diceCounts[n] = 0;
  let totalRolls = 0;
  const playerStats = {};
  for (const p of g.players) {
    playerStats[p.player_id] = { rolls: 0, builds: 0, trades: 0 };
  }
  if (g.stats && g.stats.dice_counts) {
    for (let n = 2; n <= 12; n++) {
      const cnt = Number(g.stats.dice_counts[String(n)] || 0);
      diceCounts[n] = cnt;
      totalRolls += cnt;
    }
    for (const p of g.players) {
      const ps = g.stats.players?.[p.player_id];
      if (ps) {
        playerStats[p.player_id] = {
          rolls: Number(ps.rolls || 0),
          builds: Number(ps.builds || 0) + Number(ps.dev_cards || 0),
          trades: Number(ps.trades || 0),
        };
      }
    }
  } else {
    for (const ev of (g.event_log || [])) {
      if (ev.type === "dice_rolled" && ev.total >= 2 && ev.total <= 12) {
        diceCounts[ev.total] += 1;
        totalRolls += 1;
        if (playerStats[ev.player_id]) playerStats[ev.player_id].rolls += 1;
      } else if (
        ev.type === "built_road" ||
        ev.type === "built_road_free" ||
        ev.type === "built_ship" ||
        ev.type === "built_ship_free" ||
        ev.type === "built_settlement" ||
        ev.type === "upgraded_city" ||
        ev.type === "bought_dev_card"
      ) {
        if (playerStats[ev.player_id]) playerStats[ev.player_id].builds += 1;
      } else if (ev.type === "trade_completed") {
        if (playerStats[ev.initiator_id]) playerStats[ev.initiator_id].trades += 1;
        if (playerStats[ev.counterparty_id]) playerStats[ev.counterparty_id].trades += 1;
      } else if (ev.type === "bank_trade") {
        if (playerStats[ev.player_id]) playerStats[ev.player_id].trades += 1;
      }
    }
  }

  const expectedProb = { 2: 1/36, 3: 2/36, 4: 3/36, 5: 4/36, 6: 5/36, 7: 6/36, 8: 5/36, 9: 4/36, 10: 3/36, 11: 2/36, 12: 1/36 };
  const maxVal = Math.max(1, ...Object.entries(diceCounts).map(([k, v]) => Math.max(v, totalRolls * expectedProb[k])));
  const diceBarsHtml = Object.keys(diceCounts).map((k) => {
    const n = Number(k);
    const cnt = diceCounts[n];
    const exp = totalRolls * expectedProb[n];
    const hPct = Math.round((cnt / maxVal) * 100);
    const expPct = Math.min(98, Math.round((exp / maxVal) * 100));
    const hot = n === 6 || n === 8;
    const fillCls = hot ? "hot" : (n === 7 ? "seven" : "");
    return `
      <div class="dice-bar-col" title="点数 ${n}：实际 ${cnt} 次 · 理论期望 ${exp.toFixed(1)} 次">
        <span class="dice-bar-num">${cnt || ""}</span>
        <div class="dice-bar-track">
          <div class="dice-bar-fill ${fillCls}" style="height:${hPct}%;"></div>
          ${totalRolls > 0 ? `<div class="dice-exp-mark" style="bottom:${expPct}%;"></div>` : ""}
        </div>
        <span class="dice-bar-lbl ${hot ? "hot" : ""}">${n}</span>
      </div>
    `;
  }).join("");

  const pRowsHtml = g.players.map((p) => {
    const st = playerStats[p.player_id] || { rolls: 0, builds: 0, trades: 0 };
    return `
      <div class="pstats-row">
        <span class="pstats-name"><span class="m-dot" style="background:${PLAYER_COLORS[p.color]};"></span>${esc(p.name)}</span>
        <span title="掷骰次数">🎲${st.rolls}</span>
        <span title="建造与买卡次数">🔨${st.builds}</span>
        <span title="玩家与银行交易次数">🤝${st.trades}</span>
      </div>
    `;
  }).join("");

  pane.innerHTML = `
    <div class="stats-section">
      <div class="stats-title">🏦 银行资源库存${isInf ? "（无限模式）" : "（≤4 标红预警）"}</div>
      <div class="bank-stock-grid">${bankCardsHtml}</div>
    </div>
    <div class="stats-section">
      <div class="stats-title">🎲 骰子点数分布（共 ${totalRolls} 次 · 白线为理论期望）</div>
      <div class="dice-chart">${diceBarsHtml}</div>
    </div>
    <div class="stats-section">
      <div class="stats-title">📊 玩家节奏统计</div>
      <div class="pstats-list">${pRowsHtml}</div>
    </div>
  `;
}

function renderEventLog(g) {
  const nameOf = (pid) => esc(g.players.find((p) => p.player_id === pid)?.name || pid);
  const lines = [...(g.event_log || [])].reverse().map((ev) => {
    switch (ev.type) {
      case "turn_started":
      case "setup_resources":
        return null;
      case "setup_settlement": return `${nameOf(ev.player_id)} 放置了初始村庄`;
      case "setup_road": return `${nameOf(ev.player_id)} 放置了初始道路`;
      case "setup_ship": return `${nameOf(ev.player_id)} 放置了初始船只 ⛵`;
      case "dice_rolled": return `${nameOf(ev.player_id)} 掷出 ${ev.dice[0]}+${ev.dice[1]} = <strong>${ev.total}</strong>`;
      case "production": {
        const parts = Object.entries(ev.distributed || {})
          .filter(([, bundle]) => Object.values(bundle || {}).some((v) => v > 0))
          .map(([pid, bundle]) => `${nameOf(pid)} +${esc(formatBundle(bundle))}`);
        return parts.length ? `点数 ${ev.number} 产出：${parts.join("；")}` : null;
      }
      case "discard_required": return `掷出 7，触发超限弃牌`;
      case "discarded": return `${nameOf(ev.player_id)} 弃掉了 ${ev.count} 张资源`;
      case "robber_skipped": return `无可放置目标，跳过强盗移动`;
      case "built_road": return `${nameOf(ev.player_id)} 修建了 1 条道路`;
      case "built_road_free": return `${nameOf(ev.player_id)} 免费修建了 1 条道路`;
      case "built_ship": return `${nameOf(ev.player_id)} 建造了 1 艘船只 ⛵`;
      case "built_ship_free": return `${nameOf(ev.player_id)} 免费建造了 1 艘船只 ⛵`;
      case "moved_ship": return `${nameOf(ev.player_id)} 调整了 1 艘船只航线`;
      case "built_settlement": return `${nameOf(ev.player_id)} 建造了 1 座村庄`;
      case "upgraded_city": return `${nameOf(ev.player_id)} 升级了 1 座城市`;
      case "bought_dev_card": return `${nameOf(ev.player_id)} 购买了 1 张发展卡`;
      case "played_dev_card": return `${nameOf(ev.player_id)} 打出了 ${esc(DEV_CARD_META[ev.card]?.label || ev.card)}`;
      case "bank_trade": return `${nameOf(ev.player_id)} 港口/银行兑换 (${ev.rate}:1)`;
      case "trade_proposed": return `${nameOf(ev.initiator_id)} 发起了玩家交易报价`;
      case "trade_accepted": return `${nameOf(ev.player_id)} 接受了交易报价`;
      case "trade_rejected": return `${nameOf(ev.player_id)} 拒绝了交易报价`;
      case "trade_countered": return `${nameOf(ev.player_id)} 提出了还价`;
      case "trade_cancelled": return `${nameOf(ev.initiator_id)} 取消了交易报价`;
      case "trade_expired": return `一条交易报价已超时失效`;
      case "trade_completed": return `${nameOf(ev.initiator_id)} 与 ${nameOf(ev.counterparty_id)} 达成交易`;
      case "robber_moved": return `${nameOf(ev.player_id)} 移动了强盗`;
      case "robber_stole": return `${nameOf(ev.thief_id)} 抢走了 ${nameOf(ev.victim_id)} 1 张资源`;
      case "pirate_moved": return `${nameOf(ev.player_id)} 移动了海盗船 🏴‍☠️`;
      case "pirate_stole": return `${nameOf(ev.thief_id)} 用海盗船抢走了 ${nameOf(ev.victim_id)} 1 张资源`;
      case "gold_picked": return `${nameOf(ev.player_id)} 从金河领取了 ${esc(formatBundle(ev.resources || {}))}`;
      case "gold_skipped_empty_bank": return `${nameOf(ev.player_id)} 因银行耗尽跳过金河领牌`;
      case "island_bonus_earned": return `${nameOf(ev.player_id)} 首次登陆外岛 #${ev.island_id}，获得 <strong>+${ev.vp || 2} 胜利分</strong> 🏝`;
      case "tribe_gift_claimed": {
        if (ev.kind === "vp") return `${nameOf(ev.player_id)} 获得部族馈赠：<strong>+${ev.vp || 1} 胜利分</strong> 🗿`;
        if (ev.kind === "dev_card") return `${nameOf(ev.player_id)} 获得部族馈赠：${ev.card_drawn ? "免费 1 张发展卡" : "（牌库已空）"} 📜`;
        const pt = ev.port_type === "3:1" ? "3:1 通用港" : `${RESOURCE_META[ev.port_type]?.label || ev.port_type} 2:1 港`;
        return `${nameOf(ev.player_id)} 获得部族馈赠：可搬运 <strong>${esc(pt)}</strong> ⚓`;
      }
      case "tribe_harbor_placed": {
        const pt = ev.port_type === "3:1" ? "3:1 通用港" : `${RESOURCE_META[ev.port_type]?.label || ev.port_type} 2:1 港`;
        return `${nameOf(ev.player_id)} 将 <strong>${esc(pt)}</strong> 安置在了主岛海岸 ⚓`;
      }
      case "tribe_harbor_forfeited": return `${nameOf(ev.player_id)} 无合法海岸建筑边，部族港口作废`;
      case "cloth_collected": return `${nameOf(ev.player_id)} ${ev.reason === "connect" ? "首次连通村落" : `骰点 ${ev.number} 产布`}，获得 <strong>+1 布匹</strong> 🧶（村落余 ${ev.cloth_left}）`;
      case "pirate_stole_cloth": return `${nameOf(ev.thief_id)} 用海盗船抢走了 ${nameOf(ev.victim_id)} <strong>1 匹布</strong> 🏴‍☠️🧶`;
      case "pirate_fleet_moved": return `🏴‍☠️ 海盗舰队顺时针巡航 <strong>${ev.steps}</strong> 格`;
      case "pirate_raid_repelled": return `⚔ ${nameOf(ev.player_id)} 凭借 <strong>${ev.warships}</strong> 艘战舰击退海盗（海盗战力 ${ev.strength}）`;
      case "pirate_raid_draw": return `🛡 ${nameOf(ev.player_id)} 与海盗势均力敌（战力 ${ev.strength}），未受损失`;
      case "pirate_raid_lost": return `🏴‍☠️ ${nameOf(ev.player_id)} 遭海盗劫掠，交出 <strong>${ev.count}</strong> 张资源牌`;
      case "seven_stole": return `${nameOf(ev.thief_id)} 掷出 7 点，顺手抢走了 ${nameOf(ev.victim_id)} 1 张资源牌`;
      case "ship_upgraded_warship": return `⚔ ${nameOf(ev.player_id)} 打出骑士，将一艘航船升级为 <strong>战舰</strong>（共 ${ev.total_warships} 艘）`;
      case "fortress_attacked": {
        if (ev.outcome === "conquered") return `🏰 ${nameOf(ev.player_id)} 战舰(${ev.warships}) > 掷骰(${ev.roll})，<strong>彻底攻破海盗要塞并建起定居点！</strong>`;
        if (ev.outcome === "hit") return `⚔ ${nameOf(ev.player_id)} 战舰(${ev.warships}) > 掷骰(${ev.roll})，削弱要塞 1 层（剩余 ${ev.layers_left} 层）`;
        return `💥 ${nameOf(ev.player_id)} 攻打要塞受挫（战舰 ${ev.warships} vs 骰点 ${ev.roll}），损失 ${ev.ships_lost} 艘船`;
      }
      case "wonder_built": return `🏛 ${nameOf(ev.player_id)} 推进奇观「<strong>${esc(ev.wonder_name || ev.wonder_id)}</strong>」至 <strong>Lv.${ev.level}/4</strong>`;
      case "fog_revealed": {
        const tLbl = TERRAIN_LABELS[ev.terrain] || ev.terrain;
        const numStr = ev.number ? `（${ev.number}）` : "";
        const bonusStr = ev.bonus_resource ? `，获 1 ${RESOURCE_META[ev.bonus_resource]?.label || ev.bonus_resource}` : "";
        return `${nameOf(ev.player_id)} 翻开迷雾：${esc(tLbl)}${numStr}${esc(bonusStr)} 🧭`;
      }
      case "longest_road_changed": return `${g.config?.is_seafarers ? "最长贸易路线" : "最长道路"}转移给 ${ev.new_holder ? nameOf(ev.new_holder) : "公共区"}`;
      case "largest_army_changed": return `最大军队转移给 ${nameOf(ev.new_holder)}`;
      case "game_over": return `${nameOf(ev.winner_id)} 达到 ${ev.total_vp} 分获胜！`;
      default: return `• ${esc(ev.type)}`;
    }
  }).filter(Boolean);
  $("pane-log").innerHTML = lines.map((l) => `<div class="log-entry">${l}</div>`).join("") || "<div class='muted-tip'>暂无记录</div>";
}

// ==================== WIRE UP UI CONTROLS ====================
function switchLobbyTab(which) {
  const isCreate = which === "create";
  $("tab-create").classList.toggle("active", isCreate);
  $("tab-join").classList.toggle("active", !isCreate);
  $("tab-create").setAttribute("aria-selected", String(isCreate));
  $("tab-join").setAttribute("aria-selected", String(!isCreate));
  $("panel-create").classList.toggle("hidden", !isCreate);
  $("panel-join").classList.toggle("hidden", isCreate);
  if (!isCreate) refreshOpenRooms();
}

$("tab-create").onclick = () => switchLobbyTab("create");
$("tab-join").onclick = () => switchLobbyTab("join");

function applyModeSelection(mode) {
  $("cfg-mode").value = mode;
  const is1v1 = mode === "1v1_fast";
  if (mode === "1v1_fast") $("cfg-vp").value = "15";
  else if (mode === "seafarers_shores" || mode === "seafarers_cloth") $("cfg-vp").value = "14";
  else if (mode === "seafarers_pirates" || mode === "seafarers_wonders") $("cfg-vp").value = "10";
  else if (mode === "seafarers_four_islands" || mode === "seafarers_tribe") $("cfg-vp").value = "13";
  else if (mode === "seafarers_fog" || mode === "seafarers_desert") $("cfg-vp").value = "12";
  else $("cfg-vp").value = "10";

  $("cfg-balanced-dice").checked = is1v1;
  $("cfg-friendly-robber").checked = is1v1;
  const aiSel = $("cfg-ai-count");
  if (is1v1 && Number(aiSel.value) > 1) aiSel.value = "1";
  updateModeShowcase(mode);
}

$("cfg-mode").onchange = () => applyModeSelection($("cfg-mode").value);
document.querySelectorAll("#expansion-tabs .exp-tab").forEach((btn) => {
  btn.addEventListener("click", () => switchExpansionTab(btn.dataset.expansion, true));
});
document.querySelectorAll('input[name="lobby_mode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    if (radio.checked) applyModeSelection(radio.value);
  });
});
updateModeShowcase($("cfg-mode").value);
preloadLobbyHeroImages();

let lobbySubmitting = false;

async function submitCreateRoom() {
  if (lobbySubmitting) return;
  showLobbyError("lobby-error", "");
  const btn = $("btn-create-room");
  const name = $("create-name").value.trim() || "Host";
  const config = {
    mode: $("cfg-mode").value,
    victory_points: Number($("cfg-vp").value),
    board_type: $("cfg-board").value,
    balanced_dice: $("cfg-balanced-dice").checked,
    friendly_robber: $("cfg-friendly-robber").checked,
    infinite_bank: $("cfg-infinite-bank").checked,
    turn_timeout_sec: $("cfg-timeout").value ? Number($("cfg-timeout").value) : null,
    ai_count: Number($("cfg-ai-count").value || 0),
  };
  lobbySubmitting = true;
  if (btn) btn.disabled = true;
  try {
    const res = await api.createRoom(name, config);
    enterRoom(res.room_code, res.player_id, res.token, res.state);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  } finally {
    lobbySubmitting = false;
    if (btn) btn.disabled = false;
  }
}

$("panel-create").addEventListener("submit", (ev) => {
  ev.preventDefault();
  submitCreateRoom();
});

async function submitJoinRoom() {
  if (lobbySubmitting) return;
  showLobbyError("lobby-error", "");
  const code = $("join-code").value.trim();
  const name = $("join-name").value.trim() || "Player";
  if (!code) {
    showLobbyError("lobby-error", "请输入 4 位房间号");
    $("join-code")?.focus();
    return;
  }
  const btn = $("btn-join-room");
  lobbySubmitting = true;
  if (btn) btn.disabled = true;
  try {
    const res = await api.joinRoom(code, name);
    enterRoom(res.room_code, res.player_id, res.token, res.state, false);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  } finally {
    lobbySubmitting = false;
    if (btn) btn.disabled = false;
  }
}

$("panel-join").addEventListener("submit", (ev) => {
  ev.preventDefault();
  submitJoinRoom();
});

$("btn-spectate-room").onclick = async () => {
  if (lobbySubmitting) return;
  showLobbyError("lobby-error", "");
  const code = $("join-code").value.trim();
  const name = $("join-name").value.trim() || "观战者";
  if (!code) {
    showLobbyError("lobby-error", "请输入 4 位房间号");
    $("join-code")?.focus();
    return;
  }
  lobbySubmitting = true;
  try {
    const res = await api.spectateRoom(code, name);
    enterRoom(res.room_code, res.player_id, res.token, res.state, true);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  } finally {
    lobbySubmitting = false;
  }
};

$("btn-refresh-rooms").onclick = () => refreshOpenRooms();

function enterRoom(room_code, player_id, token, initialState, is_spectator = false) {
  $("reconnect-banner")?.classList.add("hidden");
  appState.session = { room_code, player_id, token, is_spectator: Boolean(is_spectator) };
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

$("btn-add-ai").onclick = async () => {
  showLobbyError("waiting-error", "");
  try {
    const res = await api.addAi(appState.session.room_code, appState.session.token);
    if (res.state) onRoomState(res.state);
  } catch (err) {
    showLobbyError("waiting-error", err.message);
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

$("build-hint-popover").onclick = () => hideBuildHint();

["road", "ship", "move_ship", "settlement", "city"].forEach((mode) => {
  const btn = $(`btn-mode-${mode.replaceAll("_", "-")}`);
  if (!btn) return;
  btn.onclick = () => {
    if (!appState.buildBtnMeta[mode]?.enabled) {
      showBuildHint(mode);
      return;
    }
    hideBuildHint();
    appState.buildMode = appState.buildMode === mode ? null : mode;
    appState.moveShipFrom = null;
    appState.pendingConfirm = null;
    renderGame();
  };
});

$("btn-buy-dev").onclick = () => {
  if (!appState.buildBtnMeta.dev_card?.enabled) {
    showBuildHint("dev_card");
    return;
  }
  hideBuildHint();
  sendAction("buy_dev_card");
};
$("btn-roll-dice").onclick = () => sendAction("roll_dice");
if ($("dice-box")) {
  $("dice-box").onclick = () => {
    if (appState.room?.game?.legal_actions?.can_roll) sendAction("roll_dice");
  };
}
$("btn-end-turn").onclick = () => {
  appState.buildMode = null;
  appState.moveShipFrom = null;
  appState.pendingConfirm = null;
  sendAction("end_turn");
};
$("btn-open-trade").onclick = () => appState.room && modals.openTrade(appState.room, "players");
$("btn-open-dev").onclick = () => appState.room && modals.openDevCards(appState.room);
$("btn-attack-fortress") && ($("btn-attack-fortress").onclick = () => sendAction("attack_fortress", {}));
$("btn-open-wonders") && ($("btn-open-wonders").onclick = () => appState.room && modals.openWonders(appState.room));

$("btn-zoom-in").onclick = () => boardView.zoomIn();
$("btn-zoom-out").onclick = () => boardView.zoomOut();
$("btn-zoom-reset").onclick = () => boardView.resetView();
const SOUND_SVG_ON = `<svg viewBox="0 0 24 24" class="tool-svg"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.8 5.5a9 9 0 0 1 0 13"/></svg>`;
const SOUND_SVG_OFF = `<svg viewBox="0 0 24 24" class="tool-svg"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/></svg>`;

function renderSoundBtn() {
  const btn = $("btn-toggle-sound");
  if (!btn) return;
  const muted = soundFx.isMuted();
  btn.innerHTML = `${muted ? SOUND_SVG_OFF : SOUND_SVG_ON}<span class="btn-lbl">${muted ? "静音" : "音效"}</span>`;
  btn.classList.toggle("is-muted", muted);
  btn.title = muted ? "音效已静音（点击开启）" : "音效已开启（点击静音）";
}
renderSoundBtn();
if ($("btn-toggle-sound")) {
  $("btn-toggle-sound").onclick = () => {
    const muted = soundFx.toggleMute();
    renderSoundBtn();
    if (!muted) soundFx.playTurn();
    showToast(muted ? "🔇 已静音" : "🔊 已开启音效");
  };
}

function toggleSideTab(tab) {
  const panel = $("side-panel");
  const opening = panel.classList.contains("hidden") || appState.sideTab !== tab;
  panel.classList.toggle("hidden", !opening);
  if (opening) setSideTab(tab);
  else syncSideToolButtons();
}

if ($("btn-wait-guide-toggle")) {
  $("btn-wait-guide-toggle").onclick = () => {
    appState.waitGuideExpanded = !appState.waitGuideExpanded;
    applyWaitGuideExpandedUI();
  };
}
if ($("btn-desktop-goal-toggle")) {
  $("btn-desktop-goal-toggle").onclick = () => {
    appState.desktopGoalExpanded = !appState.desktopGoalExpanded;
    applyDesktopGoalExpandedUI();
  };
}
if ($("btn-toggle-guide")) {
  $("btn-toggle-guide").onclick = () => {
    if (modals.isOpen("scenario_guide")) modals.close();
    else openCurrentScenarioGuide(false);
  };
}
$("btn-toggle-log").onclick = () => toggleSideTab("log");
if ($("btn-toggle-stats")) $("btn-toggle-stats").onclick = () => toggleSideTab("stats");
$("btn-toggle-chat").onclick = () => toggleSideTab("chat");
if ($("desktop-bank-strip")) $("desktop-bank-strip").onclick = () => toggleSideTab("stats");
$("tab-side-log").onclick = () => setSideTab("log");
if ($("tab-side-stats")) $("tab-side-stats").onclick = () => setSideTab("stats");
$("tab-side-chat").onclick = () => setSideTab("chat");
$("btn-close-side").onclick = () => {
  $("side-panel").classList.add("hidden");
  syncSideToolButtons();
};

$("chat-form").onsubmit = async (ev) => {
  ev.preventDefault();
  const inp = $("chat-input");
  const txt = inp.value.trim();
  if (!txt || !appState.session) return;
  inp.value = "";
  try {
    const res = await api.sendChat(appState.session.room_code, appState.session.token, txt);
    if (res.state) onRoomState(res.state);
  } catch (err) {
    showToast(err.message);
  }
};

let lastEmoteAt = 0;
function setEmoteTrayOpen(open) {
  const tray = $("emote-tray");
  const btn = $("btn-emote-toggle");
  if (!tray || !btn) return;
  tray.classList.toggle("hidden", !open);
  btn.textContent = open ? "✕" : "😊";
  btn.classList.toggle("open", open);
}

$("btn-emote-toggle").onclick = () => {
  const tray = $("emote-tray");
  setEmoteTrayOpen(tray.classList.contains("hidden"));
};

document.querySelectorAll(".emote-btn").forEach((btn) => {
  btn.onclick = async () => {
    if (!appState.session) return;
    const now = Date.now();
    if (now - lastEmoteAt < 800) return;
    lastEmoteAt = now;
    if (window.innerWidth <= 820) setEmoteTrayOpen(false);
    try {
      const res = await api.sendEmote(appState.session.room_code, appState.session.token, btn.dataset.emote);
      if (res.state) onRoomState(res.state);
    } catch (err) {
      showToast(err.message);
    }
  };
});

$("spotlight-banner").onclick = () => dismissSpotlight();
$("dev-popup-backdrop").onclick = () => dismissDevPopup();

$("btn-leave-spectate").onclick = async () => {
  if (appState.session) {
    api.leaveRoom(appState.session.room_code, appState.session.token).catch(() => {});
  }
  returnToLobby();
};

$("btn-dev-quickstart").onclick = async () => {
  if (!appState.session) return;
  try {
    const res = await api.sendDev(appState.session.room_code, appState.session.token, "quick_start");
    if (res.state) onRoomState(res.state);
  } catch (err) {
    showToast(err.message);
  }
};

$("btn-dev-fill").onclick = async () => {
  if (!appState.session) return;
  try {
    const res = await api.sendDev(appState.session.room_code, appState.session.token, "fill_resources");
    if (res.state) onRoomState(res.state);
  } catch (err) {
    showToast(err.message);
  }
};

// ==================== STARTUP: STATIC SVG INIT + URL ?room=XXXX + RECONNECT ====================
(function init() {
  $("die-1").innerHTML = renderDieSvg("?", "red");
  $("die-2").innerHTML = renderDieSvg("?", "yellow");

  const params = new URLSearchParams(window.location.search);
  const urlRoom = params.get("room");
  if (urlRoom) {
    $("join-code").value = urlRoom.slice(0, 4);
    $("tab-join").click();
  }

  refreshOpenRooms();

  const saved = loadSession();
  if (saved && saved.room_code && saved.token) {
    $("reconnect-code").textContent = saved.room_code + (saved.is_spectator ? "（观战）" : "");
    $("reconnect-banner").classList.remove("hidden");
    $("btn-reconnect").onclick = async () => {
      try {
        const res = saved.is_spectator
          ? await api.spectateRoom(saved.room_code, null, saved.token)
          : await api.joinRoom(saved.room_code, null, saved.token);
        enterRoom(res.room_code, res.player_id, res.token, res.state, Boolean(saved.is_spectator));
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


// ==================== SAVE / LOAD GAME PROGRESS ====================
async function downloadCurrentSave() {
  if (!appState.roomCode || !appState.token) return;
  try {
    const res = await fetch(`/api/rooms/${encodeURIComponent(appState.roomCode)}/save`, {
      method: "GET",
      headers: { "X-Player-Token": appState.token },
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || "导出存档失败");
    const blob = new Blob([JSON.stringify(data.save, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = data.filename || `catan-save-${appState.roomCode}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast("存档已下载到本地！");
  } catch (err) {
    showToast(err.message || "导出存档失败");
  }
}

async function loadSaveIntoCurrentRoom(saveObj) {
  if (!appState.roomCode || !appState.token) return;
  try {
    const res = await fetch(`/api/rooms/${encodeURIComponent(appState.roomCode)}/load`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Player-Token": appState.token,
      },
      body: JSON.stringify({ save: saveObj }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || "加载存档失败");
    appState.buildMode = null;
    appState.moveShipFrom = null;
    appState.pendingConfirm = null;
    if (data.state) onRoomState(data.state);
    showToast("已成功恢复存档进度！");
  } catch (err) {
    showToast(err.message || "加载存档失败");
    throw err;
  }
}

async function importSaveFromLobby(file) {
  if (!file) return;
  showLobbyError("lobby-error", "");
  const btn = $("btn-lobby-import-save");
  if (btn) btn.disabled = true;
  try {
    const text = await file.text();
    const saveObj = JSON.parse(text);
    if (!saveObj || saveObj.format !== "catan_save_v1" || !saveObj.game) {
      throw new Error("无效的存档文件（请选择本游戏导出的 .json 存档）");
    }
    const hostName = ($("create-name")?.value || "").trim();
    const res = await fetch("/api/rooms/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: hostName, save: saveObj }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || "导入存档失败");
    enterRoom(data.room_code, data.player_id, data.token, data.state, false);
    showToast(`已从存档恢复对局（房间 ${data.room_code}）`);
  } catch (err) {
    showLobbyError("lobby-error", err.message || "读取存档失败");
  } finally {
    if (btn) btn.disabled = false;
  }
}

if ($("btn-open-saveload")) {
  $("btn-open-saveload").onclick = () => {
    const snap = appState.room;
    if (!snap || !snap.game) return;
    const mode = snap.game.config?.mode || "standard";
    modals.openSaveLoad(snap, {
      modeLabel: MODE_LABELS[mode] || mode,
      getModeLabel: (m) => MODE_LABELS[m] || m,
      onDownload: downloadCurrentSave,
      onLoad: loadSaveIntoCurrentRoom,
    });
  };
}

if ($("btn-lobby-import-save") && $("lobby-save-file")) {
  $("btn-lobby-import-save").onclick = () => $("lobby-save-file").click();
  $("lobby-save-file").onchange = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) await importSaveFromLobby(f);
  };
}
