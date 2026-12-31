/**
 * Modals for Trade (Fig 3 style), Parallel Discard (with Board Peek),
 * Gold River Resource Pick, Development Cards, Robber/Pirate Steal target selection,
 * and Final Scores (Fig 6, with Seafarers outer-island bonus VP column).
 */

import { DEV_CARD_IMG, HUD_SVG } from "./icons.js";
import { DEV_CARD_META, PLAYER_COLORS, RESOURCE_META, RESOURCES, formatBundle, formatBundleHtml } from "./theme.js";

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

const DEV_ICON_MAP = {
  knight: HUD_SVG.knight,
  victory_point: HUD_SVG.vp,
  road_building: HUD_SVG.road,
  year_of_plenty: HUD_SVG.bag,
  monopoly: HUD_SVG.dev,
};

export class ModalManager {
  constructor(backdropEl, boxEl, resumeBtnEl, actions) {
    this.backdrop = backdropEl;
    this.box = boxEl;
    this.resumeBtn = resumeBtnEl;
    this.actions = actions; // { sendAction, showToast, returnToLobby, rematch }
    this.currentModal = null;
    this.peeking = false;
    this.latestRoomState = null;

    this.resumeBtn.addEventListener("click", () => {
      this.peeking = false;
      this.resumeBtn.classList.add("hidden");
      if (this.currentModal) {
        this.backdrop.classList.remove("hidden");
        if (this.latestRoomState) {
          if (this.currentModal.type === "trade") this.renderTrade(this.latestRoomState);
          else if (this.currentModal.type === "discard") this.renderDiscard(this.latestRoomState);
          else if (this.currentModal.type === "gold_pick") this.renderGoldPick(this.latestRoomState);
          else if (this.currentModal.type === "dev") this.renderDevCards(this.latestRoomState);
        }
      }
    });

    this.backdrop.addEventListener("click", (ev) => {
      if (ev.target !== this.backdrop || !this.currentModal) return;
      if (this.currentModal.type === "scenario_guide" || this.currentModal.type === "wonders") {
        this.close();
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape" || !this.currentModal) return;
      if (this.currentModal.type === "scenario_guide" || this.currentModal.type === "wonders") {
        this.close();
      }
    });
  }

  setRoomState(roomState) {
    this.latestRoomState = roomState;
  }

  _resetModalClasses() {
    this.backdrop.classList.remove("is-sheet-backdrop");
    this.box.classList.remove("gold-pick-modal", "scenario-guide-modal");
    delete this.box.dataset.expansionTheme;
  }

  close() {
    this.currentModal = null;
    this.peeking = false;
    this.backdrop.classList.add("hidden");
    this.resumeBtn.classList.add("hidden");
    this._resetModalClasses();
    this.box.innerHTML = "";
  }

  peekBoard() {
    this.peeking = true;
    this.backdrop.classList.add("hidden");
    this.resumeBtn.classList.remove("hidden");
  }

  isOpen(type = null) {
    if (!this.currentModal) return false;
    return type ? this.currentModal.type === type : true;
  }

  // ==================== 1. TRADE MODAL (FIG 3 STYLE) ====================
  openTrade(roomState, defaultTab = "players") {
    this._resetModalClasses();
    this.currentModal = {
      type: "trade",
      tab: defaultTab,
      give: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      want: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      counterOfferId: null,
      counterGive: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      counterWant: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      bankGive: null,
      bankReceive: null,
    };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    this.renderTrade(roomState);
  }

  openCounterOffer(roomState, offerId) {
    const g = roomState.game;
    const me = g.players.find((p) => p.player_id === roomState.viewer_id);
    const offer = (g.trade_offers || []).find((o) => o.offer_id === offerId && o.status === "open");
    if (!me || !offer) {
      this.actions.showToast("该报价已过期或结束");
      return;
    }
    const cg = { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 };
    const cw = { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 };
    const prevCounter = offer.counter_offers?.[me.player_id];
    const baseGive = prevCounter ? prevCounter.give : offer.give;
    const baseWant = prevCounter ? prevCounter.want : offer.want;
    for (const r of RESOURCES) {
      cg[r] = baseGive?.[r] || 0;
      cw[r] = Math.min(me.resources[r] || 0, baseWant?.[r] || 0);
    }
    this._resetModalClasses();
    this.currentModal = {
      type: "trade",
      tab: "players",
      give: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      want: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
      counterOfferId: offerId,
      counterGive: cg,
      counterWant: cw,
      bankGive: null,
      bankReceive: null,
    };
    this._resetModalClasses();
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    this.renderTrade(roomState);
  }

  _renderEditableTray(bundle, dataAttr) {
    const chips = [];
    for (const r of RESOURCES) {
      const n = bundle[r] || 0;
      if (n > 0) {
        chips.push(
          `<button type="button" class="trade-tray-chip" ${dataAttr}="${r}" title="点击减少 1 张">${RESOURCE_META[r].svg}<b>×${n}</b><span class="tray-minus">−</span></button>`
        );
      }
    }
    return chips.length ? chips.join("") : `<span class="muted-inline">无</span>`;
  }

  renderTrade(roomState) {
    this.latestRoomState = roomState;
    const g = roomState.game;
    const me = g.players.find((p) => p.player_id === roomState.viewer_id);
    if (!me) return;
    const st = this.currentModal;
    const isMyTurnMain = g.current_player_id === me.player_id && g.phase === "MAIN";
    const openOffers = (g.trade_offers || []).filter((o) => o.status === "open");
    const counterOffer = st.counterOfferId ? openOffers.find((o) => o.offer_id === st.counterOfferId) : null;
    if (st.counterOfferId && !counterOffer) {
      st.counterOfferId = null;
    }

    // Clamp stale draft values against live hand & bank stock
    for (const r of RESOURCES) {
      const avail = me.resources?.[r] || 0;
      if ((st.give[r] || 0) > avail) st.give[r] = avail;
      if ((st.counterWant[r] || 0) > avail) st.counterWant[r] = avail;
    }
    if (st.bankGive) {
      const rate = me.bank_rates?.[st.bankGive] || 4;
      if ((me.resources?.[st.bankGive] || 0) < rate) {
        st.bankGive = null;
        st.bankReceive = null;
      }
    }
    if (st.bankReceive) {
      const hasStock = Boolean(g.config.infinite_bank) || (g.bank?.[st.bankReceive] || 0) > 0;
      if (!st.bankGive || st.bankReceive === st.bankGive || !hasStock) {
        st.bankReceive = null;
      }
    }

    let bodyHtml = `
      <div class="modal-header">
        <span class="modal-title">贸易中心</span>
        <div style="display:flex;gap:6px;">
          <button id="m-peek" class="btn btn-parchment btn-sm">看棋盘</button>
          <button id="m-close" class="btn btn-crimson btn-sm">✕</button>
        </div>
      </div>
      <div class="lobby-tabs">
        <button id="t-tab-players" class="tab-btn ${st.tab === "players" ? "active" : ""}">玩家交易 (PLAYERS)</button>
        <button id="t-tab-supply" class="tab-btn ${st.tab === "supply" ? "active" : ""}">银行 / 港口 (SUPPLY)</button>
      </div>
    `;

    if (st.tab === "players") {
      if (counterOffer) {
        const initP = g.players.find((p) => p.player_id === counterOffer.initiator_id);
        bodyHtml += `
          <div class="counter-box">
            <div class="counter-head">
              <span>向 <strong>${esc(initP?.name)}</strong> 提出还价 (${counterOffer.expires_in_sec}s)</span>
              <button id="c-cancel" class="btn btn-ghost btn-sm" type="button">取消还价</button>
            </div>
            <div style="font-size:12px;font-weight:800;color:#6c5b43;">1. 要求对方给你（点击增加，点托盘减少）</div>
            <div class="trade-grid">
              ${RESOURCES.map((r) => `
                <button class="trade-res-btn ${st.counterGive[r] > 0 ? "picked" : ""}" data-cgive="${r}">
                  ${RESOURCE_META[r].svg}
                  <div>${RESOURCE_META[r].label}</div>
                  <div style="color:#0f6e62;">↓ +${st.counterGive[r]}</div>
                </button>
              `).join("")}
            </div>
            <div class="trade-tray"><span>对方给你：</span>${this._renderEditableTray(st.counterGive, "data-dec-cgive")}</div>

            <div style="font-size:12px;font-weight:800;color:#6c5b43;margin-top:8px;">2. 你愿意给出（点击增加，点托盘减少）</div>
            <div class="trade-tray"><span>你给出：</span>${this._renderEditableTray(st.counterWant, "data-dec-cwant")}</div>
            <div class="trade-grid">
              ${RESOURCES.map((r) => {
                const cur = me.resources[r] || 0;
                const after = cur - (st.counterWant[r] || 0) + (st.counterGive[r] || 0);
                let preview = `${cur}`;
                if (after > cur) preview = `${cur}<span class="delta-up">→${after}</span>`;
                else if (after < cur) preview = `${cur}<span class="delta-down">→${after}</span>`;
                return `
                  <button class="trade-res-btn ${st.counterWant[r] > 0 ? "picked" : ""}" data-cwant="${r}" ${cur <= (st.counterWant[r] || 0) ? "disabled" : ""}>
                    ${RESOURCE_META[r].svg}
                    <div class="res-count">${preview}</div>
                  </button>
                `;
              }).join("")}
            </div>
            <div style="display:flex;justify-content:center;gap:8px;margin-top:10px;">
              <button id="c-reset" class="btn btn-ghost btn-sm" type="button">清空</button>
              <button id="c-submit" class="btn btn-gold btn-hex-cta" type="button">发送还价 ⇅</button>
            </div>
          </div>
        `;
      } else if (!isMyTurnMain) {
        bodyHtml += `
          <div class="muted-tip">仅当前回合玩家可在主行动阶段发起报价；你可对收到的报价直接接受、拒绝或还价。</div>
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:700;margin:8px 0;">
            <input id="t-mute-toggle" type="checkbox" ${me.trade_muted_this_turn ? "checked" : ""} />
            本回合自动拒绝所有报价（免打扰）
          </label>
        `;
      } else {
        bodyHtml += `
          <div style="font-size:12px;font-weight:800;color:#6c5b43;">索要资源（Want ↓，点击增加，点托盘减 1）</div>
          <div class="trade-grid">
            ${RESOURCES.map((r) => `
              <button class="trade-res-btn ${st.want[r] > 0 ? "picked" : ""}" data-want="${r}">
                ${RESOURCE_META[r].svg}
                <div>${RESOURCE_META[r].label}</div>
                <div style="color:#0f6e62;">↓ +${st.want[r]}</div>
              </button>
            `).join("")}
          </div>
          <div class="trade-tray"><span>索要：</span>${this._renderEditableTray(st.want, "data-dec-want")}</div>

          <div class="ornament-divider">◆</div>

          <div style="display:flex;justify-content:center;align-items:center;gap:10px;margin:8px 0;">
            <button id="t-reset" class="btn btn-ghost btn-sm">清空</button>
            <button id="t-submit-offer" class="btn btn-teal btn-hex-cta">发起报价 ⇅ (${g.offers_created_this_turn}/${g.config.max_offers_per_turn})</button>
          </div>

          <div class="ornament-divider">◆</div>

          <div class="trade-tray"><span>给出：</span>${this._renderEditableTray(st.give, "data-dec-give")}</div>
          <div style="font-size:12px;font-weight:800;color:#6c5b43;margin-top:6px;">你的手牌（点击加入给出 ↑，点托盘减 1）</div>
          <div class="trade-grid">
            ${RESOURCES.map((r) => {
              const cur = me.resources[r] || 0;
              const after = cur - (st.give[r] || 0) + (st.want[r] || 0);
              let preview = `${cur}`;
              if (after > cur) preview = `${cur}<span class="delta-up">→${after}</span>`;
              else if (after < cur) preview = `${cur}<span class="delta-down">→${after}</span>`;
              return `
                <button class="trade-res-btn ${st.give[r] > 0 ? "picked" : ""}" data-give="${r}" ${cur <= (st.give[r] || 0) ? "disabled" : ""}>
                  ${RESOURCE_META[r].svg}
                  <div class="res-count">${preview}</div>
                </button>
              `;
            }).join("")}
          </div>
        `;
      }

      if (openOffers.length) {
        bodyHtml += `<div class="ornament-divider">◆</div><div style="font-size:13px;font-weight:800;">当前进行中的报价</div>`;
        for (const o of openOffers) {
          const initP = g.players.find((p) => p.player_id === o.initiator_id);
          bodyHtml += `<div class="trade-alert-card" style="margin-top:6px;">
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:4px;">
              <strong>${esc(initP?.name)}</strong> 给出 ${formatBundleHtml(o.give)} 换取 ${formatBundleHtml(o.want)}
              <span style="color:#6c5b43;">(${o.expires_in_sec}s)</span>
            </div>
            <div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:6px;">`;
          if (o.initiator_id === me.player_id) {
            for (const [pid, resp] of Object.entries(o.responses)) {
              const op = g.players.find((p) => p.player_id === pid);
              if (resp === "accepted") {
                bodyHtml += `<button class="btn btn-teal btn-sm" data-confirm-offer="${o.offer_id}" data-cp="${pid}">确认与 ${esc(op?.name)} 成交</button>`;
              } else if (resp === "countered") {
                const co = o.counter_offers[pid];
                bodyHtml += `<button class="btn btn-gold btn-sm" data-confirm-offer="${o.offer_id}" data-cp="${pid}">接受 ${esc(op?.name)} 还价 (${formatBundle(co.give)}→${formatBundle(co.want)})</button>`;
              } else {
                bodyHtml += `<span style="font-size:11px;color:#6c5b43;">${esc(op?.name)}: ${resp === "rejected" ? "已拒" : "思考中"}</span>`;
              }
            }
            bodyHtml += `<button class="btn btn-ghost btn-sm" data-cancel-offer="${o.offer_id}">撤销</button>`;
          } else {
            const myResp = o.responses[me.player_id];
            bodyHtml += `<button class="btn btn-teal btn-sm" data-resp-offer="${o.offer_id}" data-resp="accept" ${myResp === "accepted" ? "disabled" : ""}>接受</button>
                         <button class="btn btn-gold btn-sm" data-start-counter="${o.offer_id}">${myResp === "countered" ? "修改还价" : "还价"}</button>
                         <button class="btn btn-crimson btn-sm" data-resp-offer="${o.offer_id}" data-resp="reject" ${myResp === "rejected" ? "disabled" : ""}>拒绝</button>`;
          }
          bodyHtml += `</div></div>`;
        }
      }
    } else {
      // SUPPLY (Bank / Port 4:1, 3:1, 2:1)
      bodyHtml += `
        <div style="font-size:12px;font-weight:800;color:#6c5b43;">1. 选择你要交出的资源（已自动识别港口汇率）</div>
        <div class="trade-grid">
          ${RESOURCES.map((r) => {
            const rate = me.bank_rates[r];
            const cur = me.resources[r] || 0;
            const ok = cur >= rate && isMyTurnMain;
            return `
              <button class="trade-res-btn ${st.bankGive === r ? "picked" : ""}" data-bgive="${r}" ${!ok ? "disabled" : ""}>
                ${RESOURCE_META[r].svg}
                <div>${rate}:1</div>
                <div style="font-size:11px;color:#6c5b43;">余 ${cur}</div>
              </button>
            `;
          }).join("")}
        </div>
        <div class="ornament-divider">◆</div>
        <div style="font-size:12px;font-weight:800;color:#6c5b43;">2. 选择从银行换取 1 张资源</div>
        <div class="trade-grid">
          ${RESOURCES.map((r) => {
            const stock = g.config.infinite_bank ? "∞" : g.bank[r];
            const ok = isMyTurnMain && st.bankGive && st.bankGive !== r && (g.config.infinite_bank || g.bank[r] > 0);
            return `
              <button class="trade-res-btn ${st.bankReceive === r ? "picked" : ""}" data-brecv="${r}" ${!ok ? "disabled" : ""}>
                ${RESOURCE_META[r].svg}
                <div>${RESOURCE_META[r].label}</div>
                <div style="font-size:11px;color:#6c5b43;">库 ${stock}</div>
              </button>
            `;
          }).join("")}
        </div>
        <div style="display:flex;justify-content:center;margin-top:12px;">
          <button id="t-exec-bank" class="btn btn-teal btn-hex-cta" ${!(isMyTurnMain && st.bankGive && st.bankReceive) ? "disabled" : ""}>
            确认银行 / 港口兑换 ⇅
          </button>
        </div>
      `;
    }

    this.box.innerHTML = bodyHtml;
    this.box.querySelector("#m-close").onclick = () => this.close();
    this.box.querySelector("#m-peek").onclick = () => this.peekBoard();
    this.box.querySelector("#t-tab-players").onclick = () => { st.tab = "players"; this.renderTrade(roomState); };
    this.box.querySelector("#t-tab-supply").onclick = () => { st.tab = "supply"; this.renderTrade(roomState); };

    const muteEl = this.box.querySelector("#t-mute-toggle");
    if (muteEl) {
      muteEl.onchange = () => this.actions.sendAction("toggle_trade_mute", { muted: muteEl.checked });
    }

    this.box.querySelectorAll("[data-want]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.want;
        st.give[r] = 0;
        st.want[r] = (st.want[r] || 0) + 1;
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-give]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.give;
        st.want[r] = 0;
        st.give[r] = Math.min(me.resources[r] || 0, (st.give[r] || 0) + 1);
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-dec-want]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.decWant;
        st.want[r] = Math.max(0, (st.want[r] || 0) - 1);
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-dec-give]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.decGive;
        st.give[r] = Math.max(0, (st.give[r] || 0) - 1);
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-cgive]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.cgive;
        st.counterWant[r] = 0;
        st.counterGive[r] = (st.counterGive[r] || 0) + 1;
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-cwant]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.cwant;
        st.counterGive[r] = 0;
        st.counterWant[r] = Math.min(me.resources[r] || 0, (st.counterWant[r] || 0) + 1);
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-dec-cgive]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.decCgive;
        st.counterGive[r] = Math.max(0, (st.counterGive[r] || 0) - 1);
        this.renderTrade(roomState);
      };
    });
    this.box.querySelectorAll("[data-dec-cwant]").forEach((btn) => {
      btn.onclick = () => {
        const r = btn.dataset.decCwant;
        st.counterWant[r] = Math.max(0, (st.counterWant[r] || 0) - 1);
        this.renderTrade(roomState);
      };
    });
    const cCancel = this.box.querySelector("#c-cancel");
    if (cCancel) {
      cCancel.onclick = () => { st.counterOfferId = null; this.renderTrade(roomState); };
    }
    const cReset = this.box.querySelector("#c-reset");
    if (cReset) {
      cReset.onclick = () => {
        for (const r of RESOURCES) { st.counterGive[r] = 0; st.counterWant[r] = 0; }
        this.renderTrade(roomState);
      };
    }
    const cSubmit = this.box.querySelector("#c-submit");
    if (cSubmit) {
      cSubmit.onclick = async () => {
        const oid = st.counterOfferId;
        const cg = { ...st.counterGive };
        const cw = { ...st.counterWant };
        if (!oid) return;
        const ok = await this.actions.sendAction("respond_trade", {
          offer_id: oid,
          response: "counter",
          counter_give: cg,
          counter_want: cw,
        });
        if (ok) {
          st.counterOfferId = null;
          this.actions.showToast("已发送还价报价");
          if (this.isOpen("trade") && this.latestRoomState) this.renderTrade(this.latestRoomState);
        }
      };
    }
    const resetBtn = this.box.querySelector("#t-reset");
    if (resetBtn) {
      resetBtn.onclick = () => {
        for (const r of RESOURCES) { st.give[r] = 0; st.want[r] = 0; }
        this.renderTrade(roomState);
      };
    }
    const submitBtn = this.box.querySelector("#t-submit-offer");
    if (submitBtn) {
      submitBtn.onclick = async () => {
        const giveCopy = { ...st.give };
        const wantCopy = { ...st.want };
        const ok = await this.actions.sendAction("propose_trade", { give: giveCopy, want: wantCopy });
        if (ok) {
          for (const r of RESOURCES) { st.give[r] = 0; st.want[r] = 0; }
          if (this.isOpen("trade") && this.latestRoomState) this.renderTrade(this.latestRoomState);
        }
      };
    }
    this.box.querySelectorAll("[data-confirm-offer]").forEach((btn) => {
      btn.onclick = () => this.actions.sendAction("confirm_trade", {
        offer_id: btn.dataset.confirmOffer,
        counterparty_id: btn.dataset.cp,
      });
    });
    this.box.querySelectorAll("[data-cancel-offer]").forEach((btn) => {
      btn.onclick = () => this.actions.sendAction("cancel_trade", { offer_id: btn.dataset.cancelOffer });
    });
    this.box.querySelectorAll("[data-resp-offer]").forEach((btn) => {
      btn.onclick = () => this.actions.sendAction("respond_trade", {
        offer_id: btn.dataset.respOffer,
        response: btn.dataset.resp,
      });
    });
    this.box.querySelectorAll("[data-start-counter]").forEach((btn) => {
      btn.onclick = () => this.openCounterOffer(roomState, btn.dataset.startCounter);
    });

    this.box.querySelectorAll("[data-bgive]").forEach((btn) => {
      btn.onclick = () => { st.bankGive = btn.dataset.bgive; if (st.bankReceive === st.bankGive) st.bankReceive = null; this.renderTrade(roomState); };
    });
    this.box.querySelectorAll("[data-brecv]").forEach((btn) => {
      btn.onclick = () => { st.bankReceive = btn.dataset.brecv; this.renderTrade(roomState); };
    });
    const execBank = this.box.querySelector("#t-exec-bank");
    if (execBank) {
      execBank.onclick = async () => {
        const bg = st.bankGive;
        const br = st.bankReceive;
        if (!bg || !br) return;
        const ok = await this.actions.sendAction("bank_trade", {
          give_resource: bg,
          receive_resource: br,
        });
        if (ok) {
          st.bankGive = null;
          st.bankReceive = null;
          if (this.isOpen("trade") && this.latestRoomState) this.renderTrade(this.latestRoomState);
        }
      };
    }
  }

  // ==================== 2. PARALLEL DISCARD MODAL ====================
  openDiscard(roomState) {
    const need = roomState.game.legal_actions.must_discard_count || 0;
    if (need <= 0) return;
    if (this.currentModal && this.currentModal.type === "discard") {
      if (!this.peeking) this.renderDiscard(roomState);
      return;
    }
    this._resetModalClasses();
    this.currentModal = {
      type: "discard",
      picked: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
    };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    this.renderDiscard(roomState);
  }

  renderDiscard(roomState) {
    const g = roomState.game;
    const me = g.players.find((p) => p.player_id === roomState.viewer_id);
    const need = g.legal_actions.must_discard_count || 0;
    if (!me || need <= 0) { this.close(); return; }
    const picked = this.currentModal.picked;
    const total = Object.values(picked).reduce((a, b) => a + b, 0);

    this.box.innerHTML = `
      <div class="modal-header">
        <span class="modal-title" style="display:flex;align-items:center;gap:6px;">
          ${HUD_SVG.robber} 强盗来袭：请弃掉 ${need} 张手牌
        </span>
        <button id="d-peek" class="btn btn-parchment btn-sm">偷看棋盘</button>
      </div>
      <div class="ornament-divider">◆</div>
      <div class="muted-tip">掷出了 7 且你的手牌超过安全上限（已选 <strong>${total} / ${need}</strong>）</div>
      <div class="trade-grid">
        ${RESOURCES.map((r) => {
          const cur = me.resources[r] || 0;
          const p = picked[r] || 0;
          return `
            <div class="trade-res-btn">
              ${RESOURCE_META[r].svg}
              <div class="res-count">${cur}${p > 0 ? `<span class="delta-down">→${cur - p}</span>` : ""}</div>
              <div style="display:flex;justify-content:center;gap:4px;margin-top:4px;">
                <button class="btn btn-ghost btn-sm" data-dminus="${r}" ${p <= 0 ? "disabled" : ""}>-</button>
                <button class="btn btn-parchment btn-sm" data-dplus="${r}" ${p >= cur || total >= need ? "disabled" : ""}>+</button>
              </div>
            </div>
          `;
        }).join("")}
      </div>
      <button id="d-confirm" class="btn btn-crimson btn-block" style="margin-top:12px;" ${total !== need ? "disabled" : ""}>确认弃牌（${total}/${need}）</button>
    `;

    this.box.querySelector("#d-peek").onclick = () => this.peekBoard();
    this.box.querySelectorAll("[data-dplus]").forEach((b) => {
      b.onclick = () => { picked[b.dataset.dplus]++; this.renderDiscard(roomState); };
    });
    this.box.querySelectorAll("[data-dminus]").forEach((b) => {
      b.onclick = () => { picked[b.dataset.dminus]--; this.renderDiscard(roomState); };
    });
    this.box.querySelector("#d-confirm").onclick = async () => {
      const ok = await this.actions.sendAction("discard_resources", { cards: picked });
      if (ok) this.close();
    };
  }

  // ==================== 2B. SEAFARERS GOLD RIVER PICK MODAL ====================
  openGoldPick(roomState) {
    const need = roomState.game.legal_actions.must_pick_gold_count || 0;
    if (need <= 0) return;
    if (this.currentModal && this.currentModal.type === "gold_pick") {
      if (!this.peeking) this.renderGoldPick(roomState);
      return;
    }
    this._resetModalClasses();
    this.box.classList.add("gold-pick-modal");
    this.currentModal = {
      type: "gold_pick",
      picked: { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 },
    };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    this.renderGoldPick(roomState);
  }

  renderGoldPick(roomState) {
    const g = roomState.game;
    const me = g.players.find((p) => p.player_id === roomState.viewer_id);
    const need = g.legal_actions.must_pick_gold_count || 0;
    if (!me || need <= 0) { this.close(); return; }

    const isInf = Boolean(g.config?.infinite_bank);
    const picked = this.currentModal.picked;

    // Dynamically clamp picks if finite bank stock shrank while another player submitted first
    for (const r of RESOURCES) {
      const maxStock = isInf ? need : (g.bank?.[r] ?? 0);
      if ((picked[r] || 0) > maxStock) picked[r] = Math.max(0, maxStock);
    }
    let total = Object.values(picked).reduce((a, b) => a + b, 0);
    while (total > need) {
      const r = RESOURCES.find((k) => (picked[k] || 0) > 0);
      if (!r) break;
      picked[r] -= 1;
      total -= 1;
    }

    this.box.innerHTML = `
      <div class="modal-header">
        <span class="modal-title" style="display:flex;align-items:center;gap:6px;">
          ✨ 金河产出：自选 ${need} 张任意资源
        </span>
        <button id="gp-peek" class="btn btn-parchment btn-sm">偷看棋盘</button>
      </div>
      <div class="ornament-divider">◆</div>
      <div class="muted-tip">你相邻的金河产出资源！请从银行任选 <strong>${need}</strong> 张（已选 <strong>${total} / ${need}</strong>）</div>
      <div class="trade-grid">
        ${RESOURCES.map((r) => {
          const stock = isInf ? Infinity : (g.bank?.[r] ?? 0);
          const stockLabel = isInf ? "库 ∞" : `库 ${stock}`;
          const p = picked[r] || 0;
          const canAdd = total < need && p < stock;
          return `
            <div class="trade-res-btn ${p > 0 ? "picked" : ""}">
              ${RESOURCE_META[r].svg}
              <div style="font-size:11px;font-weight:800;color:${!isInf && stock === 0 ? "#c92a2a" : "#6c5b43"};">${stockLabel}</div>
              <div class="res-count">${p > 0 ? `<span class="delta-up">+${p}</span>` : "0"}</div>
              <div style="display:flex;justify-content:center;gap:4px;margin-top:4px;">
                <button class="btn btn-ghost btn-sm" data-gpminus="${r}" ${p <= 0 ? "disabled" : ""}>-</button>
                <button class="btn btn-parchment btn-sm" data-gpplus="${r}" ${!canAdd ? "disabled" : ""}>+</button>
              </div>
            </div>
          `;
        }).join("")}
      </div>
      <button id="gp-confirm" class="btn btn-gold btn-block" style="margin-top:12px;" ${total !== need ? "disabled" : ""}>确认领取（${total}/${need}）</button>
    `;

    this.box.querySelector("#gp-peek").onclick = () => this.peekBoard();
    this.box.querySelectorAll("[data-gpplus]").forEach((b) => {
      b.onclick = () => { picked[b.dataset.gpplus]++; this.renderGoldPick(roomState); };
    });
    this.box.querySelectorAll("[data-gpminus]").forEach((b) => {
      b.onclick = () => { picked[b.dataset.gpminus]--; this.renderGoldPick(roomState); };
    });
    this.box.querySelector("#gp-confirm").onclick = async () => {
      const payload = {};
      for (const r of RESOURCES) {
        if ((picked[r] || 0) > 0) payload[r] = picked[r];
      }
      const ok = await this.actions.sendAction("pick_gold_resources", { cards: payload });
      if (ok) this.close();
    };
  }

  // ==================== 3. DEVELOPMENT CARDS MODAL ====================
  openDevCards(roomState) {
    this._resetModalClasses();
    this.currentModal = { type: "dev", yopPicks: [], monoRes: null };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    this.renderDevCards(roomState);
  }

  renderDevCards(roomState) {
    this.latestRoomState = roomState;
    const g = roomState.game;
    const me = g.players.find((p) => p.player_id === roomState.viewer_id);
    if (!me) return;
    const playableSet = new Set(g.legal_actions.playable_dev_cards || []);
    const st = this.currentModal;
    const isInf = Boolean(g.config?.infinite_bank);
    const totalBank = isInf ? 99 : RESOURCES.reduce((s, r) => s + (g.bank?.[r] || 0), 0);
    const yopExpected = totalBank >= 2 ? 2 : 1;

    const counts = {};
    for (const c of me.dev_cards || []) counts[c] = (counts[c] || 0) + 1;
    const newCounts = {};
    for (const c of me.new_dev_cards || []) newCounts[c] = (newCounts[c] || 0) + 1;

    let html = `
      <div class="modal-header">
        <span class="modal-title" style="display:flex;align-items:center;gap:6px;">
          ${HUD_SVG.dev} 我的发展卡
        </span>
        <button id="dev-close" class="btn btn-crimson btn-sm">✕</button>
      </div>
      <div class="ornament-divider">◆</div>
      <div style="display:flex;flex-direction:column;gap:8px;">
    `;

    for (const [ctype, meta] of Object.entries(DEV_CARD_META)) {
      const ready = counts[ctype] || 0;
      const locked = newCounts[ctype] || 0;
      if (ready === 0 && locked === 0) continue;
      const canPlay = playableSet.has(ctype);
      html += `
        <div class="trade-alert-card dev-card-item">
          <img src="${DEV_CARD_IMG[ctype] || "/assets/opt/dev-card.webp"}" class="dev-card-thumb" alt="${meta.label}" decoding="async" draggable="false" />
          <div class="dev-card-body">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>
                ${meta.label}（可用 ${ready}${locked ? ` · 本回合新购 ${locked}` : ""}）
              </strong>
              ${ctype !== "victory_point" ? `<button class="btn btn-teal btn-sm" data-play-dev="${ctype}" ${!canPlay ? "disabled" : ""}>打出</button>` : `<span style="color:#0f6e62;font-weight:800;">自动计分</span>`}
            </div>
            <div style="font-size:11px;color:#6c5b43;margin-top:4px;">${meta.desc}</div>
          </div>
        </div>
      `;
    }

    if ((me.dev_cards?.length || 0) + (me.new_dev_cards?.length || 0) === 0) {
      html += `<div class="muted-tip">你目前没有未打出的发展卡。</div>`;
    }

    if (st.subMode === "year_of_plenty") {
      // Clamp picks against live bank stock
      const pickCounts = { brick: 0, wood: 0, sheep: 0, wheat: 0, ore: 0 };
      const validPicks = [];
      for (const r of st.yopPicks) {
        if (validPicks.length >= yopExpected) break;
        const stock = isInf ? 99 : (g.bank?.[r] || 0);
        if (pickCounts[r] < stock) {
          pickCounts[r] += 1;
          validPicks.push(r);
        }
      }
      st.yopPicks = validPicks;
      html += `
        <div class="trade-alert-card" style="border-color:#0f6e62;">
          <div><strong>选择 ${yopExpected} 张要从银行领取的资源（已选 ${st.yopPicks.length}/${yopExpected}）</strong></div>
          <div class="trade-grid">
            ${RESOURCES.map((r) => {
              const stock = isInf ? "∞" : (g.bank?.[r] || 0);
              const pickedN = pickCounts[r] || 0;
              const rem = isInf ? 99 : (g.bank?.[r] || 0) - pickedN;
              const canPick = st.yopPicks.length < yopExpected && rem > 0;
              return `<button class="trade-res-btn ${pickedN > 0 ? "picked" : ""}" data-yop="${r}" ${!canPick ? "disabled" : ""}>
                ${RESOURCE_META[r].svg}
                <div>${RESOURCE_META[r].label}${pickedN > 0 ? ` ×${pickedN}` : ""}</div>
                <div style="font-size:11px;color:#6c5b43;">库 ${stock}</div>
              </button>`;
            }).join("")}
          </div>
          <div style="display:flex;gap:6px;margin-top:6px;">
            <button id="yop-clear" class="btn btn-ghost btn-sm">重选</button>
            <button id="yop-go" class="btn btn-teal btn-sm" ${st.yopPicks.length !== yopExpected ? "disabled" : ""}>确认领取 (${st.yopPicks.length}/${yopExpected})</button>
          </div>
        </div>
      `;
    } else if (st.subMode === "monopoly") {
      html += `
        <div class="trade-alert-card" style="border-color:#0f6e62;">
          <div><strong>选择要垄断收缴的资源种类</strong></div>
          <div class="trade-grid">
            ${RESOURCES.map((r) => `<button class="trade-res-btn ${st.monoRes === r ? "picked" : ""}" data-mono="${r}">${RESOURCE_META[r].svg}<div>${RESOURCE_META[r].label}</div></button>`).join("")}
          </div>
          <button id="mono-go" class="btn btn-teal btn-block" style="margin-top:6px;" ${!st.monoRes ? "disabled" : ""}>发动资源垄断</button>
        </div>
      `;
    }

    html += `</div>`;
    this.box.innerHTML = html;
    this.box.querySelector("#dev-close").onclick = () => this.close();
    this.box.querySelectorAll("[data-play-dev]").forEach((btn) => {
      btn.onclick = async () => {
        const ct = btn.dataset.playDev;
        if (ct === "year_of_plenty") { st.subMode = "year_of_plenty"; st.yopPicks = []; this.renderDevCards(roomState); return; }
        if (ct === "monopoly") { st.subMode = "monopoly"; st.monoRes = null; this.renderDevCards(roomState); return; }
        const ok = await this.actions.sendAction("play_dev_card", { card_type: ct });
        if (ok) this.close();
      };
    });
    this.box.querySelectorAll("[data-yop]").forEach((b) => {
      b.onclick = () => {
        if (st.yopPicks.length < yopExpected) st.yopPicks.push(b.dataset.yop);
        this.renderDevCards(roomState);
      };
    });
    const yopClear = this.box.querySelector("#yop-clear");
    if (yopClear) yopClear.onclick = () => { st.yopPicks = []; this.renderDevCards(roomState); };
    const yopGo = this.box.querySelector("#yop-go");
    if (yopGo) yopGo.onclick = async () => {
      const ok = await this.actions.sendAction("play_dev_card", { card_type: "year_of_plenty", resources: st.yopPicks });
      if (ok) this.close();
    };
    this.box.querySelectorAll("[data-mono]").forEach((b) => {
      b.onclick = () => { st.monoRes = b.dataset.mono; this.renderDevCards(roomState); };
    });
    const monoGo = this.box.querySelector("#mono-go");
    if (monoGo) monoGo.onclick = async () => {
      const ok = await this.actions.sendAction("play_dev_card", { card_type: "monopoly", monopoly_resource: st.monoRes });
      if (ok) this.close();
    };
  }

  // ==================== 4. ROBBER / PIRATE STEAL TARGET MODAL ====================
  openSteal(roomState) {
    const targets = roomState.game.legal_actions.steal_targets || [];
    if (!targets.length) return;
    const isPirate = roomState.game.active_raider === "pirate";
    const sig = `${isPirate ? "p" : "r"}:${targets.map((pid) => {
      const p = roomState.game.players.find((x) => x.player_id === pid);
      return `${pid}:${p ? p.hand_size : 0}`;
    }).join(",")}`;
    if (this.currentModal && this.currentModal.type === "steal" && this.currentModal.sig === sig) {
      return;
    }
    this._resetModalClasses();
    this.currentModal = { type: "steal", sig };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    const rows = targets.map((pid) => {
      const p = roomState.game.players.find((x) => x.player_id === pid);
      return `<button class="btn btn-teal btn-block" data-steal="${pid}" style="margin-top:8px;background:${PLAYER_COLORS[p.color]};">
        从 ${esc(p.name)} 随机抽取 1 张资源（手牌 ${p.hand_size}）
      </button>`;
    }).join("");

    this.box.innerHTML = `
      <div class="modal-header">
        <span class="modal-title" style="display:flex;align-items:center;gap:6px;">
          ${isPirate ? "🏴‍☠️ 海盗船掠夺：选择对象" : `${HUD_SVG.robber} 选择抢劫对象`}
        </span>
      </div>
      <div class="ornament-divider">◆</div>
      <div class="muted-tip">${isPirate ? "该海域相邻多位对手的船只，请选择 1 名进行随机抽牌：" : "该地块相邻多位对手，请选择 1 名进行随机抽牌："}</div>
      ${rows}
    `;
    this.box.querySelectorAll("[data-steal]").forEach((b) => {
      b.onclick = async () => {
        const ok = await this.actions.sendAction("steal_resource", { target_id: b.dataset.steal });
        if (ok) this.close();
      };
    });
  }

  // ==================== 5. FINAL SCORES MODAL (FIG 6 STYLE) ====================
  openFinalScores(roomState) {
    const scores = roomState.game.final_scores;
    if (!scores) return;
    this._resetModalClasses();
    this.currentModal = { type: "final" };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");

    const isSeafarers = Boolean(roomState.game?.config?.is_seafarers);
    const gridCls = isSeafarers ? "seafarers-score" : "";
    const ranks = ["1st", "2nd", "3rd", "4th"];
    const diamond = (val) => (val > 0 ? `<span class="score-diamond"><span>+${val}</span></span>` : `<span style="opacity:0.45;">0</span>`);

    const rowsHtml = scores.map((r, idx) => `
      <div class="score-row ${gridCls}" style="background:${PLAYER_COLORS[r.color] || "#333"};">
        <div>${ranks[idx] || idx + 1}</div>
        <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.name)}</div>
        <div class="score-cell">${diamond(r.settlements)}</div>
        <div class="score-cell">${diamond(r.cities * 2)}</div>
        <div class="score-cell">${diamond(r.largest_army_vp)}</div>
        <div class="score-cell">${diamond(r.longest_road_vp)}</div>
        <div class="score-cell">${diamond(r.vp_cards)}</div>
        ${isSeafarers ? `<div class="score-cell">${diamond(r.bonus_vp || 0)}</div>` : ""}
        <div class="score-cell">
          <div class="score-diamond score-total-diamond"><span>${r.total_vp}</span></div>
          <div style="font-size:9px;color:#ffe59e;margin-top:2px;">★</div>
        </div>
      </div>
    `).join("");

    this.box.innerHTML = `
      <div style="text-align:center;">
        <img src="/assets/opt/victory-banner.webp" class="victory-banner-img" alt="胜利" decoding="async" draggable="false" />
        <div class="ribbon-title">终局得分榜 · Final Scores</div>
      </div>
      <div class="ornament-divider">◆</div>
      <div class="score-head ${gridCls}">
        <div>名次</div>
        <div style="text-align:left;">玩家</div>
        <div title="村庄">${HUD_SVG.settlement}<br/>村庄</div>
        <div title="城市">${HUD_SVG.city}<br/>城市</div>
        <div title="最大军队">${HUD_SVG.knight}<br/>军队</div>
        <div title="${isSeafarers ? "最长贸易路线" : "最长道路"}">${HUD_SVG.road}<br/>${isSeafarers ? "路线" : "道路"}</div>
        <div title="胜利分卡">${HUD_SVG.vp}<br/>分卡</div>
        ${isSeafarers ? `<div title="外岛开拓奖励分">🏝<br/>外岛</div>` : ""}
        <div>总分</div>
      </div>
      ${rowsHtml}
      ${(!roomState.is_spectator && roomState.viewer_id === roomState.host_player_id) ? `
        <button id="fin-rematch" class="btn btn-gold btn-block" style="margin-top:12px;">🔄 原班人马再来一局</button>
      ` : `<div class="muted-tip" style="margin-top:10px;">等待房主点击「再来一局」，或自行返回大厅</div>`}
      <div style="display:flex;gap:8px;margin-top:8px;">
        <button id="fin-close" class="btn btn-parchment" style="flex:1;">查看棋盘</button>
        <button id="fin-lobby" class="btn btn-teal" style="flex:2;">返回大厅开新局</button>
      </div>
    `;
    const rematchBtn = this.box.querySelector("#fin-rematch");
    if (rematchBtn) {
      rematchBtn.onclick = async () => {
        rematchBtn.disabled = true;
        const ok = await this.actions.rematch();
        if (ok) this.close();
        else rematchBtn.disabled = false;
      };
    }
    this.box.querySelector("#fin-close").onclick = () => this.close();
    this.box.querySelector("#fin-lobby").onclick = () => {
      this.close();
      this.actions.returnToLobby();
    };
  }

  openWonders(roomState) {
    const g = roomState.game;
    if (!g || g.config?.mode !== "seafarers_wonders") return;
    this._resetModalClasses();
    this.currentModal = { type: "wonders" };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.remove("hidden");
    const wonders = Object.values(g.wonders || {});
    const buildable = new Set(g.legal_actions?.buildable_wonders || []);
    const playerById = Object.fromEntries((g.players || []).map((p) => [p.player_id, p]));
    const me = playerById[roomState.viewer_id];
    const costHtml = (cost) =>
      Object.entries(cost || {})
        .map(([r, n]) => `<span class="wonder-cost-chip">${RESOURCE_META[r]?.svg || ""}${esc(RESOURCE_META[r]?.label || r)}×${n}</span>`)
        .join(" ");

    const cardsHtml = wonders.map((w) => {
      const owner = w.owner_id ? playerById[w.owner_id] : null;
      const isMine = w.owner_id && w.owner_id === roomState.viewer_id;
      const canBuild = buildable.has(w.id);
      const bars = [1, 2, 3, 4]
        .map((lv) => `<span class="wonder-seg ${w.level >= lv ? "filled" : ""}"></span>`)
        .join("");
      const ownerTag = owner
        ? `<span class="wonder-owner-badge" style="background:${PLAYER_COLORS[owner.color] || "#555"};">${esc(owner.name)} · Lv.${w.level}/4</span>`
        : `<span class="wonder-owner-badge unclaimed">${w.prereq_met_for_viewer ? "前置已满足 · 可认领" : "未认领"}</span>`;
      const btnText = isMine ? `升级至 Lv.${w.level + 1}` : "认领并建造 Lv.1";
      return `
        <div class="wonder-card ${isMine ? "is-mine" : ""} ${owner && !isMine ? "is-taken" : ""}">
          <div class="wonder-card-head">
            <div class="wonder-name">🏛 ${esc(w.name)}</div>
            ${ownerTag}
          </div>
          <div class="wonder-prereq">前置条件：${esc(w.prereq || "")}</div>
          <div class="wonder-cost">每级消耗：${costHtml(w.cost)}</div>
          <div class="wonder-progress-bar" aria-label="奇观进度 ${w.level}/4">${bars}</div>
          ${canBuild ? `<button class="btn btn-gold btn-sm btn-block" data-build-wonder="${esc(w.id)}">${btnText}</button>` : ""}
        </div>
      `;
    }).join("");

    this.box.innerHTML = `
      <div class="modal-header">
        <h3 class="modal-title">🏛 卡坦岛的奇观</h3>
        <button id="wonders-close" class="btn btn-ghost btn-sm">✕</button>
      </div>
      <div class="muted-tip" style="margin-bottom:8px;">
        获胜条件：率先建成 <strong>4 级奇观</strong>，或达到 <strong>10 分且奇观等级严格领先</strong> 所有对手。
        ${me?.wonder_id ? `你当前奇观：<strong>Lv.${me.wonder_level}/4</strong>` : "你尚未认领奇观"}
      </div>
      <div class="wonders-list">${cardsHtml}</div>
    `;
    this.box.querySelector("#wonders-close").onclick = () => this.close();
    this.box.querySelectorAll("[data-build-wonder]").forEach((btn) => {
      btn.onclick = async () => {
        const wid = btn.getAttribute("data-build-wonder");
        btn.disabled = true;
        const ok = await this.actions.sendAction("build_wonder", { wonder_id: wid });
        if (ok) this.close();
        else btn.disabled = false;
      };
    });
  }

  // ==================== 8. SCENARIO GUIDE / OPENING BRIEFING ====================
  openScenarioGuide(roomState, guideInfo, opts = {}) {
    if (!guideInfo) return;
    const isAutoBriefing = Boolean(opts.isAutoBriefing);
    const isDismissed = Boolean(opts.isDismissed);
    const onToggleDismiss = typeof opts.onToggleDismiss === "function" ? opts.onToggleDismiss : null;
    const expTheme = guideInfo.expansion === "seafarers" ? "seafarers" : "base";
    const specials = Array.isArray(guideInfo.specials) ? guideInfo.specials : [];
    const controls = Array.isArray(guideInfo.controls) ? guideInfo.controls : [];
    const setupTip = guideInfo.setupTip || "";
    const inSetup = Boolean(
      roomState?.game?.phase && String(roomState.game.phase).startsWith("SETUP_")
    );

    this._resetModalClasses();
    this.currentModal = { type: "scenario_guide", isAutoBriefing };
    this.peeking = false;
    this.resumeBtn.classList.add("hidden");
    this.backdrop.classList.add("is-sheet-backdrop");
    this.box.classList.add("scenario-guide-modal");
    this.box.dataset.expansionTheme = expTheme;
    this.backdrop.classList.remove("hidden");

    const specialsHtml = specials.length
      ? `<div class="guide-section">
          <div class="guide-section-title">⚙ 本局特有规则</div>
          <ul class="guide-bullets">${specials.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
        </div>`
      : "";

    const controlsHtml = controls.length
      ? `<div class="guide-section">
          <div class="guide-section-title">🕹 基础操作指引</div>
          <ol class="guide-steps">${controls.map((step, idx) => `<li><span class="guide-step-num">${idx + 1}</span><span>${esc(step)}</span></li>`).join("")}</ol>
        </div>`
      : "";

    const setupTipHtml = inSetup && setupTip
      ? `<div class="guide-setup-tip"><span class="guide-tip-tag">开局建议</span><span>${esc(setupTip)}</span></div>`
      : "";

    const prefLabel = isAutoBriefing ? "本剧本以后不再自动弹出" : "本剧本开局不再自动弹出";
    const ctaLabel = isAutoBriefing ? "⚓ 知道了，开始游戏" : "关闭提示";

    this.box.innerHTML = `
      <div class="sheet-grabber" aria-hidden="true"><span></span></div>
      <div class="guide-modal-top">
        <div class="guide-hero-thumb">
          <img src="${esc(guideInfo.img)}" alt="${esc(guideInfo.title)}" width="156" height="104" decoding="async" />
        </div>
        <div class="guide-hero-meta">
          <div class="guide-kicker-row">
            <span class="guide-badge">${esc(guideInfo.badge || "")}</span>
            ${guideInfo.stars ? `<span class="guide-stars">${esc(guideInfo.stars)}</span>` : ""}
          </div>
          <h3 class="guide-modal-title">${esc(guideInfo.title || "玩法指南")}</h3>
          <p class="guide-modal-desc">${esc(guideInfo.desc || "")}</p>
        </div>
        <button id="guide-close-x" type="button" class="close-x guide-close-x" aria-label="关闭">✕</button>
      </div>

      <div class="guide-modal-scroll">
        <div class="guide-win-callout">
          <span class="guide-win-ico" aria-hidden="true">🏆</span>
          <div>
            <div class="guide-win-label">获胜目标</div>
            <div class="guide-win-val">${esc(guideInfo.winText || guideInfo.win || "")}</div>
          </div>
        </div>
        ${setupTipHtml}
        ${specialsHtml}
        ${controlsHtml}
      </div>

      <div class="guide-modal-footer">
        <label class="guide-dismiss-opt">
          <input id="guide-dismiss-chk" type="checkbox" ${isDismissed ? "checked" : ""} />
          <span>${prefLabel}</span>
        </label>
        <button id="guide-confirm-btn" type="button" class="btn ${expTheme === "seafarers" ? "btn-teal" : "btn-gold"} guide-cta-btn">${ctaLabel}</button>
      </div>
    `;

    const chk = this.box.querySelector("#guide-dismiss-chk");
    if (chk && onToggleDismiss) {
      chk.onchange = () => onToggleDismiss(Boolean(chk.checked));
    }
    const closeNow = () => this.close();
    this.box.querySelector("#guide-close-x").onclick = closeNow;
    this.box.querySelector("#guide-confirm-btn").onclick = closeNow;
  }

  // ==================== SAVE / LOAD PROGRESS MODAL ====================
  openSaveLoad(roomState, handlers) {
    this.latestRoomState = roomState;
    this.currentModal = { type: "saveload" };
    const g = roomState?.game;
    const modeName = handlers?.modeLabel || g?.config?.mode || "standard";
    const turnNum = g?.turn_number ?? 0;
    const playersText = (roomState?.seats || [])
      .map((s) => `${s.name}${s.is_ai ? "[AI]" : ""}`)
      .join(" · ");

    this.box.innerHTML = `
      <div class="modal-head">
        <h3>💾 存档与读档</h3>
        <button id="m-close" class="btn btn-ghost btn-sm">关闭</button>
      </div>
      <div class="saveload-modal">
        <div class="saveload-card">
          <div class="saveload-card-title">⬇ 下载当前进度</div>
          <p class="saveload-meta">当前剧本：<strong>${esc(modeName)}</strong> · 第 <strong>${turnNum}</strong> 回合<br/>玩家：${esc(playersText)}</p>
          <button id="sl-download-btn" type="button" class="btn btn-teal btn-block">⬇ 下载存档文件（.json）</button>
        </div>

        <div class="saveload-card">
          <div class="saveload-card-title">📂 加载存档覆盖当前对局</div>
          <p class="saveload-meta">选择此前保存的 <code>.json</code> 存档文件，恢复完整棋盘、手牌、发展卡与所有剧本进度。</p>
          <input id="sl-file-input" type="file" accept=".json,application/json" class="visually-hidden" />
          <button id="sl-pick-btn" type="button" class="btn btn-parchment btn-block">选择本地存档文件…</button>
          <div id="sl-preview" class="saveload-preview hidden"></div>
          <button id="sl-confirm-load" type="button" class="btn btn-crimson btn-block hidden">⚠ 确认覆盖并恢复此存档</button>
        </div>

        <p class="saveload-tip">💡 提示：在大厅首页也可直接点击「从存档文件继续对局」一键建房续玩，即使服务器休眠重启也能随时恢复进度。</p>
      </div>
    `;
    this.backdrop.classList.remove("hidden");

    let parsedSave = null;
    this.box.querySelector("#m-close").onclick = () => this.close();

    const dlBtn = this.box.querySelector("#sl-download-btn");
    dlBtn.onclick = async () => {
      dlBtn.disabled = true;
      try {
        await handlers.onDownload();
      } finally {
        dlBtn.disabled = false;
      }
    };

    const fileInput = this.box.querySelector("#sl-file-input");
    const pickBtn = this.box.querySelector("#sl-pick-btn");
    const previewEl = this.box.querySelector("#sl-preview");
    const confirmBtn = this.box.querySelector("#sl-confirm-load");

    pickBtn.onclick = () => fileInput.click();
    fileInput.onchange = async () => {
      const f = fileInput.files?.[0];
      if (!f) return;
      try {
        const text = await f.text();
        const obj = JSON.parse(text);
        if (!obj || obj.format !== "catan_save_v1" || !obj.game) {
          throw new Error("不是有效的卡坦岛存档文件（需要 catan_save_v1 JSON）");
        }
        parsedSave = obj;
        const m = obj.meta || {};
        const pList = (m.players || []).map((x) => `${x.name}${x.is_ai ? "[AI]" : ""}`).join("、");
        previewEl.innerHTML = `
          <div><strong>文件名：</strong>${esc(f.name)}</div>
          <div><strong>剧本：</strong>${esc(handlers?.getModeLabel?.(m.mode) || m.mode || "未知")} · 第 <strong>${esc(m.turn_number ?? 0)}</strong> 回合</div>
          <div><strong>玩家：</strong>${esc(pList || "—")}</div>
        `;
        previewEl.classList.remove("hidden");
        confirmBtn.classList.remove("hidden");
      } catch (err) {
        parsedSave = null;
        previewEl.classList.add("hidden");
        confirmBtn.classList.add("hidden");
        this.actions.showToast(err.message || "读取存档文件失败");
      }
    };

    confirmBtn.onclick = async () => {
      if (!parsedSave) return;
      confirmBtn.disabled = true;
      try {
        await handlers.onLoad(parsedSave);
        this.close();
      } finally {
        confirmBtn.disabled = false;
      }
    };
  }

}
