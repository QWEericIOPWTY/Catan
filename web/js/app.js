/**
 * Main Catan frontend application controller.
 * Connects lobby, waiting room, heraldic desktop/mobile HUD, SVG board, confirm bar, and modals.
 */

import { DEV_MODE, api, clearSession, loadSession, RealtimeClient, saveSession } from "./api.js";
import { BoardView } from "./board_svg.js";
import { DEV_CARD_IMG, HUD_SVG, RESOURCE_CARD_IMG, renderDieSvg } from "./icons.js";
import { ModalManager } from "./modals.js";
import { soundFx } from "./sound.js";
import { BUILD_COSTS, DEV_CARD_META, NUMBER_PIPS, PLAYER_COLORS, RESOURCE_META, RESOURCES, formatBundleHtml } from "./theme.js";

const $ = (id) => document.getElementById(id);

const appState = {
  session: null,      // { room_code, player_id, token, is_spectator }
  room: null,         // latest projected room snapshot
  buildMode: null,    // "road" | "settlement" | "city" | null
  pendingConfirm: null, // { action, payload, targetId, label, cost }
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
  buildBtnMeta: {},   // { road, settlement, city, dev_card: { enabled, title, cost, reason } }
  gameSeq: 0,
  lastActivePlayerId: null,
  seenIncomingOfferIds: new Set(),
  turnTimer: null,    // { totalSec, remAtSync, syncedAtMs }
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
  const chipsHtml = RESOURCES.filter((r) => (meta.cost[r] || 0) > 0).map((r) => {
    const need = meta.cost[r];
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
    <div class="build-hint-costs">${chipsHtml}</div>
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
    .replaceAll(">", "&gt;");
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
  boardView.reset();
  appState.session = null;
  appState.room = null;
  appState.buildMode = null;
  appState.pendingConfirm = null;
  appState.lastDiceKey = null;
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
function describeVertexYield(board, vid) {
  if (!board) return "";
  const v = board.vertices?.[vid] || (board.vertices || []).find((x) => x.id === vid);
  if (!v) return "";
  let totalPips = 0;
  const tilesDesc = [];
  for (const tid of (v.tile_ids || [])) {
    const t = board.tiles?.[tid] || (board.tiles || []).find((x) => x.id === tid);
    if (!t || !t.resource) continue;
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

function handleBoardPick(kind, id) {
  const g = appState.room?.game;
  if (!g) return;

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
  // 1. Chat messages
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

  // 2. Floating emotes (deduplicated by seenEmoteIds)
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
        effectPill = "⚔ 移动强盗 · 抢夺 1 张资源";
      } else if (e.card === "road_building") {
        effectPill = "🛤 免费修建最多 2 条道路";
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
      if (e.new_holder) {
        enqueueSpotlight({
          img: "/assets/icons/road.webp",
          title: "🛤 最长道路易主（+2 胜利分）",
          sub: `${nameOf(e.new_holder)} 连续道路达到 ${e.length} 段！`,
          color: colorOf(e.new_holder),
          duration: 3600,
        });
      } else {
        showToast("🛤 「最长道路」奖励暂时空置");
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
      if (e.total === 7) soundFx.playRobber();
      else soundFx.playDice();
    } else if (e.type === "built_road" || e.type === "built_settlement") {
      soundFx.playBuild();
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
    if (!rooms.length) {
      list.innerHTML = `<div class="muted-tip">暂无在线房间，可直接创建一间</div>`;
      return;
    }
    list.innerHTML = rooms.map((r) => {
      const canJoin = r.status === "lobby" && r.players_count < r.max_players;
      const statusLabel = r.status === "lobby" ? "候场中" : r.status === "playing" ? "对局中" : "已结束";
      return `
        <div class="open-room-row">
          <div>
            <strong>#${esc(r.room_code)}</strong> · ${esc(r.host_name)}
            <div class="open-room-sub">${statusLabel} · ${r.players_count}/${r.max_players}人${r.spectators_count ? ` · ${r.spectators_count}观战` : ""} · ${r.victory_points}分</div>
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
  const prevGameSeq = appState.gameSeq;
  if (snap.game_seq && prevGameSeq && snap.game_seq !== prevGameSeq) {
    // Host triggered a rematch: reset per-game UI state cleanly
    boardView.reset();
    modals.close();
    appState.buildMode = null;
    appState.pendingConfirm = null;
    appState.lastDiceKey = null;
    appState.prevResources = null;
    appState.recentResDeltas = {};
    appState.prevPlayerHands = null;
    appState.recentPlayerHandDeltas = {};
    appState.lastSeenEventSeq = null;
    appState.lastRollReminderId = 0;
    appState.finalShown = false;
    appState.lastActivePlayerId = null;
    appState.seenIncomingOfferIds.clear();
  }
  if (snap.game_seq) appState.gameSeq = snap.game_seq;

  appState.room = snap;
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

function renderWaitingRoom(snap) {
  $("wait-room-code").textContent = snap.room_code;
  const c = snap.config;
  $("wait-config-summary").textContent =
    `模式：${c.mode === "1v1_fast" ? "1v1 极速局" : "标准局"} · 目标 ${c.victory_points} 分 · ${c.board_type === "beginner" ? "新手平衡图" : "官方螺旋公平图"}` +
    (c.balanced_dice ? " · 平衡骰子" : "") +
    (c.friendly_robber ? " · 友善强盗" : "") +
    (c.infinite_bank ? " · 无限银行" : "");

  $("wait-seat-count").textContent = snap.seats.length;
  $("wait-max-players").textContent = snap.max_players;
  const isHost = !snap.is_spectator && snap.viewer_id === snap.host_player_id;
  $("wait-seats-list").innerHTML = snap.seats.map((s) => `
    <div class="seat-row">
      <div style="display:flex;align-items:center;gap:6px;">
        <span class="seat-dot ${s.connected ? "on" : "off"}"></span>
        <span class="seat-color-pill" style="background:${PLAYER_COLORS[s.color] || "#888"};"></span>
        <span>${esc(s.name)}${s.player_id === snap.host_player_id ? " [房主]" : ""}${s.is_ai ? " [电脑]" : ""}</span>
      </div>
      <div style="display:flex;align-items:center;gap:6px;">
        <span style="font-size:12px;color:#6c5b43;">${s.player_id === snap.viewer_id ? "（你）" : ""}</span>
        ${isHost && s.is_ai ? `<button type="button" class="btn btn-ghost btn-sm" data-remove-ai="${s.player_id}">移除</button>` : ""}
      </div>
    </div>
  `).join("");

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

  // Color picker (seated players only)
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

  // Host first-player selector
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
  let rolledNewTotal = null;
  if (g.last_roll) {
    const key = `${g.turn_number}-${g.last_roll[0]}-${g.last_roll[1]}`;
    $("die-1").innerHTML = renderDieSvg(g.last_roll[0], "red");
    $("die-2").innerHTML = renderDieSvg(g.last_roll[1], "yellow");
    if (key !== appState.lastDiceKey) {
      appState.lastDiceKey = key;
      rolledNewTotal = g.last_roll[0] + g.last_roll[1];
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

  $("desktop-players-list").innerHTML = g.players.map((p) => {
    const isAct = p.player_id === g.current_player_id;
    const isDiscarding = g.phase === "DISCARD" && g.pending_discards[p.player_id];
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
    return `
      <div class="player-card parchment-card ${isAct ? "active-turn" : ""}" style="--pcolor:${pColor};">
        <div class="pcard-head" style="background:${pColor};">
          <div class="pcard-avatar">${esc(initial)}</div>
          <div class="pcard-name" title="${esc(p.name)}">
            ${esc(p.name)}${p.player_id === snap.viewer_id ? " (你)" : ""}${seat.is_ai ? " [电脑]" : ""}${!seat.connected ? " [离线]" : ""}
          </div>
          <div class="pcard-vp" title="胜利分">${vpDisplay} 分</div>
        </div>
        <div class="pstat-grid">
          <div class="pstat-cell ${handFlashCls}" title="资源手牌数">${HUD_SVG.bag}<span class="pstat-lbl">手牌</span><b>${p.hand_size}</b>${handDeltaPill}</div>
          <div class="pstat-cell" title="未打发展卡">${HUD_SVG.dev}<span class="pstat-lbl">发展卡</span><b>${p.unplayed_dev_cards}</b></div>
          <div class="pstat-cell ${hasArmy ? "pstat-award-held" : ""}" title="${hasArmy ? "持有最大军队 +2分" : "已打骑士数"}">${HUD_SVG.knight}<span class="pstat-lbl">骑士</span><b>${p.knights_played}</b>${hasArmy ? `<b class="m-award-tag">+2</b>` : ""}</div>
          <div class="pstat-cell ${hasRoad ? "pstat-award-held" : ""}" title="${hasRoad ? "持有最长道路 +2分" : "最长道路"}">${HUD_SVG.road}<span class="pstat-lbl">道路</span><b>${p.longest_road_length}</b>${hasRoad ? `<b class="m-award-tag">+2</b>` : ""}</div>
        </div>
        ${isHost && !seat.connected && !seat.is_ai ? `
          <div class="autopilot-chip">
            <span>极简托管</span>
            <button class="btn btn-sm ${seat.autopilot ? "btn-gold" : "btn-ghost"}" data-auto-pid="${p.player_id}" data-auto-val="${!seat.autopilot}">
              ${seat.autopilot ? "已开启" : "开启"}
            </button>
          </div>` : ""}
        ${isDiscarding ? `<div class="acting-bubble">弃牌中…</div>` : ""}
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
          <span class="${hasArmy ? "m-award-held" : ""}" title="${hasArmy ? "持有最大军队 +2分" : "已打骑士卡"}">${HUD_SVG.knight}${p.knights_played}${hasArmy ? `<b class="m-award-tag">+2</b>` : ""}</span>
          <span class="${hasRoad ? "m-award-held" : ""}" title="${hasRoad ? "持有最长道路 +2分" : "最长连续道路"}">${HUD_SVG.road}${p.longest_road_length}${hasRoad ? `<b class="m-award-tag">+2</b>` : ""}</span>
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

  // Spectator banner & dev toolbar visibility
  $("spectator-bar").classList.toggle("hidden", !snap.is_spectator);
  document.querySelector(".bottom-dock").classList.toggle("hidden", Boolean(snap.is_spectator));
  $("dev-toolbar").classList.toggle("hidden", !(DEV_MODE && !snap.is_spectator && g.phase !== "GAME_OVER"));

  // 3. Bottom personal resources bar with +1/-1 gain/loss popups & LIVE COST DELTA PREVIEW
  const previewCost = appState.pendingConfirm?.cost || (appState.buildMode ? BUILD_COSTS[appState.buildMode] : null);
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
    $("left-settlements").textContent = me.settlements_left;
    $("left-cities").textContent = me.cities_left;
    $("left-devdeck").textContent = g.dev_deck_remaining;
    $("my-dev-count").textContent = me.unplayed_dev_cards;
  }

  // 4. Action buttons state + clickable disabled state so mobile users can tap to inspect cost recipes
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
  const canSett = isMain && (la.settlement_vertices || []).length > 0;
  const canCity = isMain && (la.city_vertices || []).length > 0;
  const canDev = isMain && Boolean(la.can_buy_dev_card);

  const roadReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.road)
      ? missingText(BUILD_COSTS.road)
      : (me?.roads_left <= 0 ? "道路棋子已用完" : "暂无合法修路位置");
  const settReason = !isMain
    ? "需在自己主行动阶段操作"
    : !canAfford(BUILD_COSTS.settlement)
      ? missingText(BUILD_COSTS.settlement)
      : (me?.settlements_left <= 0 ? "村庄棋子已用完" : "暂无合法建村点（需连接己方道路且满足间隔 2 格规则）");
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
    road:       { enabled: canRoad, title: "修建道路 · 所需材料", cost: BUILD_COSTS.road,       reason: roadReason },
    settlement: { enabled: canSett, title: "建造村庄 · 所需材料", cost: BUILD_COSTS.settlement, reason: settReason },
    city:       { enabled: canCity, title: "升级城市 · 所需材料", cost: BUILD_COSTS.city,       reason: cityReason },
    dev_card:   { enabled: canDev,  title: "购买发展卡 · 所需材料", cost: BUILD_COSTS.dev_card, reason: devReason },
  };

  const btnMap = [
    ["btn-mode-road", canRoad, canRoad ? "点击在棋盘高亮处修建道路" : `${roadReason}（需 1砖 + 1木）`],
    ["btn-mode-settlement", canSett, canSett ? "点击在棋盘高亮处建造村庄" : `${settReason}（需 1砖1木1羊1麦）`],
    ["btn-mode-city", canCity, canCity ? "点击在己方村庄升级为城市" : `${cityReason}（需 2麦 + 3矿）`],
    ["btn-buy-dev", canDev, canDev ? "购买 1 张发展卡" : `${devReason}（需 1羊1麦1矿）`],
  ];
  for (const [id, enabled, tip] of btnMap) {
    const b = $(id);
    b.disabled = false;
    b.classList.toggle("is-disabled", !enabled);
    b.setAttribute("aria-disabled", String(!enabled));
    b.title = tip;
  }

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

  // 7. Event log / Stats / Chat panel
  if (!$("side-panel").classList.contains("hidden")) {
    if (appState.sideTab === "log") renderEventLog(g);
    else if (appState.sideTab === "stats") renderStats(g);
    else renderChat(snap);
  }

  // 8. Render SVG Board
  boardView.render(g, {
    activeTargets: targets,
    pendingConfirm: appState.pendingConfirm,
  });
  if (rolledNewTotal !== null) {
    boardView.highlightProducingHexes(rolledNewTotal, g.robber_tile_id);
  }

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

  // 1. Bank resource stock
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

  // 2. Dice roll distribution (2..12) vs theoretical expected line
  const diceCounts = {};
  for (let n = 2; n <= 12; n++) diceCounts[n] = 0;
  let totalRolls = 0;
  const playerStats = {};
  for (const p of g.players) {
    playerStats[p.player_id] = { rolls: 0, builds: 0, trades: 0 };
  }
  for (const ev of (g.event_log || [])) {
    if (ev.type === "dice_rolled" && ev.total >= 2 && ev.total <= 12) {
      diceCounts[ev.total] += 1;
      totalRolls += 1;
      if (playerStats[ev.player_id]) playerStats[ev.player_id].rolls += 1;
    } else if (ev.type === "built_road" || ev.type === "built_settlement" || ev.type === "upgraded_city" || ev.type === "bought_dev_card") {
      if (playerStats[ev.player_id]) playerStats[ev.player_id].builds += 1;
    } else if (ev.type === "trade_completed") {
      if (playerStats[ev.initiator_id]) playerStats[ev.initiator_id].trades += 1;
      if (playerStats[ev.counterparty_id]) playerStats[ev.counterparty_id].trades += 1;
    } else if (ev.type === "bank_trade") {
      if (playerStats[ev.player_id]) playerStats[ev.player_id].trades += 1;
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

  // 3. Per-player tempo stats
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
  $("pane-log").innerHTML = lines.map((l) => `<div class="log-entry">${l}</div>`).join("") || "<div class='muted-tip'>暂无记录</div>";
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
  refreshOpenRooms();
};

$("cfg-mode").onchange = () => {
  const is1v1 = $("cfg-mode").value === "1v1_fast";
  $("cfg-vp").value = is1v1 ? "15" : "10";
  $("cfg-balanced-dice").checked = is1v1;
  $("cfg-friendly-robber").checked = is1v1;
  const aiSel = $("cfg-ai-count");
  if (is1v1 && Number(aiSel.value) > 1) aiSel.value = "1";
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
    ai_count: Number($("cfg-ai-count").value || 0),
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
    enterRoom(res.room_code, res.player_id, res.token, res.state, false);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  }
};

$("btn-spectate-room").onclick = async () => {
  showLobbyError("lobby-error", "");
  const code = $("join-code").value.trim();
  const name = $("join-name").value.trim() || "观战者";
  if (!code) { showLobbyError("lobby-error", "请输入 4 位房间号"); return; }
  try {
    const res = await api.spectateRoom(code, name);
    enterRoom(res.room_code, res.player_id, res.token, res.state, true);
  } catch (err) {
    showLobbyError("lobby-error", err.message);
  }
};

$("btn-refresh-rooms").onclick = () => refreshOpenRooms();

function enterRoom(room_code, player_id, token, initialState, is_spectator = false) {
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

["road", "settlement", "city"].forEach((mode) => {
  $(`btn-mode-${mode}`).onclick = () => {
    if (!appState.buildBtnMeta[mode]?.enabled) {
      showBuildHint(mode);
      return;
    }
    hideBuildHint();
    appState.buildMode = appState.buildMode === mode ? null : mode;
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
  appState.pendingConfirm = null;
  sendAction("end_turn");
};
$("btn-open-trade").onclick = () => appState.room && modals.openTrade(appState.room, "players");
$("btn-open-dev").onclick = () => appState.room && modals.openDevCards(appState.room);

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
