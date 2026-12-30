/**
 * Upgraded SVG Catan board renderer supporting both Classic (single-island) and
 * Seafarers (multi-island, ships, pirate, gold river, incremental fog reveal):
 * - 13-layer persistent SVG hierarchy (zero full-DOM wipe on state update or fog reveal)
 * - Classic single-island organic blob coastline vs. Seafarers rounded-stroke multi-island shoal/sand
 * - Zero SVG blur/shadow filters & zero 60fps continuous SVG animations
 * - rAF-throttled pan/zoom via viewport transform (single-frame panFrame coalescing)
 * - Dynamic board.bounds viewBox padding & mobile MAX_ZOOM=4.8 for 42-hex Seafarers maps
 */

import { NUMBER_PIPS, PLAYER_COLORS } from "./theme.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const HEX_W = Math.sqrt(3);

const TERRAIN_GRAD = {
  forest: ["#4fae6e", "#2a8449"],
  hills: ["#dc9a6b", "#b96a3f"],
  pasture: ["#b6e380", "#84bd4d"],
  fields: ["#f5d76e", "#dcae33"],
  mountains: ["#b7c0c8", "#8493a0"],
  desert: ["#efe0b0", "#d8c081"],
  gold: ["#f7df6e", "#c98b18"],
  fog: ["#88aec4", "#517891"],
  sea: ["#166a94", "#0e486c"],
};

const PORT_STYLE = {
  brick: { bg: "#c94c28", border: "#f59d7d", label: "砖 2:1" },
  wood:  { bg: "#2e7d3a", border: "#7fd68b", label: "木 2:1" },
  sheep: { bg: "#79a628", border: "#c8eb78", label: "羊 2:1" },
  wheat: { bg: "#d49616", border: "#ffe07d", label: "麦 2:1" },
  ore:   { bg: "#5d6776", border: "#c6cedb", label: "矿 2:1" },
  "3:1": { bg: "#1b6f8a", border: "#90d8ee", label: "任意 3:1" },
};

// Visual bottom ratio inside each white-model WebP so piece bases sit cleanly on vertices
const BASE_FRAC = {
  settlement: 0.85,
  city: 0.93,
};

function el(tag, attrs = {}, parent = null, text = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}

function blobPath(cx, cy, r0, amp, seed) {
  const pts = [];
  const N = 48;
  for (let i = 0; i < N; i++) {
    const t = (Math.PI * 2 * i) / N;
    const r =
      r0 +
      amp *
        (Math.sin(3 * t + seed) * 0.55 +
          Math.sin(7 * t + seed * 2.3) * 0.3 +
          Math.sin(11 * t + seed * 4.1) * 0.15);
    pts.push(`${(cx + Math.cos(t) * r).toFixed(3)} ${(cy + Math.sin(t) * r * 0.98).toFixed(3)}`);
  }
  return `M ${pts.join(" L ")} Z`;
}

function hexCornerString(tile, r = 0.965) {
  const pts = [];
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 180) * (60 * i - 30);
    pts.push(`${(tile.x + Math.cos(a) * r).toFixed(4)},${(tile.y + Math.sin(a) * r).toFixed(4)}`);
  }
  return pts.join(" ");
}

function settlementPath(x, y) {
  return `M ${x - 0.17} ${y + 0.15} L ${x - 0.17} ${y - 0.05} L ${x} ${y - 0.21} L ${x + 0.17} ${y - 0.05} L ${x + 0.17} ${y + 0.15} Z`;
}

function cityPath(x, y) {
  return `M ${x - 0.24} ${y + 0.17} L ${x - 0.24} ${y - 0.03} L ${x - 0.12} ${y - 0.03} L ${x - 0.12} ${y - 0.24} L ${x + 0.03} ${y - 0.24} L ${x + 0.03} ${y - 0.03} L ${x + 0.24} ${y - 0.03} L ${x + 0.24} ${y + 0.17} Z`;
}

// ---------- Canvas-multiply white piece tinting with cache ----------
const tintImgs = new Map();
const tintCache = new Map();

function getTintImage(src) {
  if (!tintImgs.has(src)) {
    const img = new Image();
    img.src = src;
    tintImgs.set(src, img);
  }
  return tintImgs.get(src);
}

export class BoardView {
  constructor(svgEl, viewportEl, callbacks) {
    this.svg = svgEl;
    this.viewport = viewportEl;
    this.callbacks = callbacks;

    this.board = null;
    this.boardSig = null;
    this.baseVB = null;
    this.vb = null;
    this.vbAnim = 0;
    this.panFrame = 0;
    this.maxZoom = 3.5;
    this.vpG = null;
    this.layers = {};
    this.isle = null;
    this.isMultiIsland = false;

    this.tileEls = new Map();
    this.roadEls = new Map();
    this.shipEls = new Map();
    this.buildingEls = new Map();
    this.tokenEls = new Map();
    this.robberEl = null;
    this.pirateEl = null;
    this.lastRobberTile = null;
    this.lastPirateTile = null;
    this.lastGame = null;
    this.tintFrame = 0;
    this.introHandle = null;

    this._initPanZoom();
  }

  reset() {
    if (this.introHandle) {
      this.introHandle.finish();
      this.introHandle = null;
    }
    cancelAnimationFrame(this.vbAnim);
    cancelAnimationFrame(this.panFrame);
    cancelAnimationFrame(this.tintFrame);
    this.panFrame = 0;
    this.tintFrame = 0;
    this.board = null;
    this.boardSig = null;
    this.isMultiIsland = false;
    this.lastGame = null;
    this.lastRobberTile = null;
    this.lastPirateTile = null;
    this.tileEls.clear();
    this.roadEls.clear();
    this.shipEls.clear();
    this.buildingEls.clear();
    this.tokenEls.clear();
    this.robberEl = null;
    this.pirateEl = null;
    this.svg.innerHTML = "";
  }

  // ---------- Pan & Zoom (viewport transform, fixed SVG viewBox) ----------
  _applyVB() {
    if (!this.vpG || !this.baseVB || !this.vb) return;
    const s = this.baseVB.w / this.vb.w;
    this.vpG.setAttribute(
      "transform",
      `translate(${(this.baseVB.x - s * this.vb.x).toFixed(4)} ${(this.baseVB.y - s * this.vb.y).toFixed(4)}) scale(${s.toFixed(4)})`
    );
  }

  _scheduleApplyVB() {
    if (this.panFrame) return;
    this.panFrame = requestAnimationFrame(() => {
      this.panFrame = 0;
      this._applyVB();
    });
  }

  _clampVB() {
    if (!this.baseVB || !this.vb) return;
    const minW = this.baseVB.w / this.maxZoom;
    this.vb.w = Math.min(this.baseVB.w, Math.max(minW, this.vb.w));
    this.vb.h = this.vb.w * (this.baseVB.h / this.baseVB.w);
    this.vb.x = Math.min(this.baseVB.x + this.baseVB.w - this.vb.w, Math.max(this.baseVB.x, this.vb.x));
    this.vb.y = Math.min(this.baseVB.y + this.baseVB.h - this.vb.h, Math.max(this.baseVB.y, this.vb.y));
  }

  _svgPoint(clientX, clientY) {
    const pt = this.svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    const ctm = this.vpG && this.vpG.getScreenCTM();
    return ctm ? pt.matrixTransform(ctm.inverse()) : { x: 0, y: 0 };
  }

  _animateVBTo(target, ms = 320) {
    cancelAnimationFrame(this.vbAnim);
    if (!this.vb || document.hidden) {
      this.vb = { ...target };
      this._applyVB();
      return;
    }
    const start = { ...this.vb };
    const t0 = performance.now();
    const step = (t) => {
      const k = Math.min(1, (t - t0) / ms);
      const e = 1 - (1 - k) ** 3;
      this.vb = {
        x: start.x + (target.x - start.x) * e,
        y: start.y + (target.y - start.y) * e,
        w: start.w + (target.w - start.w) * e,
        h: start.h + (target.h - start.h) * e,
      };
      this._applyVB();
      if (k < 1) this.vbAnim = requestAnimationFrame(step);
    };
    this.vbAnim = requestAnimationFrame(step);
  }

  zoomAt(factor, px, py, smooth = px === undefined, coalesce = false) {
    if (!this.vb || !this.baseVB) return;
    if (px === undefined) {
      px = this.vb.x + this.vb.w / 2;
      py = this.vb.y + this.vb.h / 2;
    }
    const target = {
      x: px - (px - this.vb.x) / factor,
      y: py - (py - this.vb.y) / factor,
      w: this.vb.w / factor,
      h: this.vb.h / factor,
    };
    const saved = this.vb;
    this.vb = target;
    this._clampVB();
    const clamped = this.vb;
    this.vb = saved;
    if (smooth) {
      this._animateVBTo(clamped);
    } else {
      cancelAnimationFrame(this.vbAnim);
      this.vb = clamped;
      if (coalesce) this._scheduleApplyVB();
      else this._applyVB();
    }
  }

  zoomIn() {
    this.zoomAt(1.3, undefined, undefined, true);
  }

  zoomOut() {
    this.zoomAt(1 / 1.3, undefined, undefined, true);
  }

  resetView() {
    if (this.baseVB) this._animateVBTo({ ...this.baseVB });
  }

  _initPanZoom() {
    let pointerDown = false;
    let dragging = false;
    let startClientX = 0;
    let startClientY = 0;
    let lastClientX = 0;
    let lastClientY = 0;
    let pinchDist = 0;
    let suppressClickUntil = 0;

    this.viewport.addEventListener(
      "wheel",
      (e) => {
        if (!this.vb) return;
        e.preventDefault();
        const pt = this._svgPoint(e.clientX, e.clientY);
        const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
        this.zoomAt(factor, pt.x, pt.y, false, true);
      },
      { passive: false }
    );

    this.viewport.addEventListener(
      "click",
      (e) => {
        if (performance.now() < suppressClickUntil) {
          e.preventDefault();
          e.stopPropagation();
        }
      },
      true
    );

    this.viewport.addEventListener("pointerdown", (e) => {
      if (this.introHandle) {
        this.introHandle.finish();
        this.introHandle = null;
      }
      if (!this.vb || (e.pointerType === "mouse" && e.button !== 0)) return;
      pointerDown = true;
      dragging = false;
      startClientX = e.clientX;
      startClientY = e.clientY;
      lastClientX = e.clientX;
      lastClientY = e.clientY;
    });

    window.addEventListener("pointermove", (e) => {
      if (!pointerDown || !this.vb) return;
      if (!dragging) {
        if (Math.hypot(e.clientX - startClientX, e.clientY - startClientY) < 6) return;
        dragging = true;
        lastClientX = e.clientX;
        lastClientY = e.clientY;
        return;
      }
      const p0 = this._svgPoint(lastClientX, lastClientY);
      const p1 = this._svgPoint(e.clientX, e.clientY);
      lastClientX = e.clientX;
      lastClientY = e.clientY;
      this.vb.x -= p1.x - p0.x;
      this.vb.y -= p1.y - p0.y;
      this._clampVB();
      this._scheduleApplyVB();
    });

    const endPointer = () => {
      if (dragging) suppressClickUntil = performance.now() + 200;
      pointerDown = false;
      dragging = false;
    };
    window.addEventListener("pointerup", endPointer);
    window.addEventListener("pointercancel", endPointer);

    this.viewport.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length === 2) {
          pointerDown = false;
          dragging = false;
          pinchDist = Math.hypot(
            e.touches[0].clientX - e.touches[1].clientX,
            e.touches[0].clientY - e.touches[1].clientY
          );
        }
      },
      { passive: true }
    );

    this.viewport.addEventListener(
      "touchmove",
      (e) => {
        if (e.touches.length === 2 && pinchDist > 0 && this.vb) {
          e.preventDefault();
          const dist = Math.hypot(
            e.touches[0].clientX - e.touches[1].clientX,
            e.touches[0].clientY - e.touches[1].clientY
          );
          if (dist > 0) {
            const midX = (e.touches[0].clientX + e.touches[1].clientX) / 2;
            const midY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
            const pt = this._svgPoint(midX, midY);
            this.zoomAt(dist / pinchDist, pt.x, pt.y, false, true);
            pinchDist = dist;
          }
        }
      },
      { passive: false }
    );

    const endTouch = (e) => {
      if (e.touches.length < 2) pinchDist = 0;
    };
    this.viewport.addEventListener("touchend", endTouch, { passive: true });
    this.viewport.addEventListener("touchcancel", endTouch, { passive: true });
  }

  // ---------- Board Initialization (once per game) ----------
  _buildDefs() {
    const defs = el("defs", {}, this.svg);
    for (const [name, [c1, c2]] of Object.entries(TERRAIN_GRAD)) {
      const g = el("radialGradient", { id: `terra-${name}`, cx: "50%", cy: "40%", r: "78%" }, defs);
      el("stop", { offset: "0%", "stop-color": c1 }, g);
      el("stop", { offset: "100%", "stop-color": c2 }, g);
    }
    const sand = el("radialGradient", { id: "island-sand" }, defs);
    el("stop", { offset: "72%", "stop-color": "#f0e2b3" }, sand);
    el("stop", { offset: "92%", "stop-color": "#e5cf95" }, sand);
    el("stop", { offset: "100%", "stop-color": "#d5b878" }, sand);

    const tok = el("radialGradient", { id: "token-face", cx: "50%", cy: "38%", r: "72%" }, defs);
    el("stop", { offset: "0%", "stop-color": "#fdf7e4" }, tok);
    el("stop", { offset: "100%", "stop-color": "#ebd9ab" }, tok);
  }

  _drawIslandCoastTile(tile) {
    if (!this.layers.islandShoal || !this.layers.islandSand) return;
    el(
      "polygon",
      {
        points: hexCornerString(tile, 1.30),
        fill: "rgba(195,232,244,0.28)",
        stroke: "rgba(195,232,244,0.28)",
        "stroke-width": 0.22,
        "stroke-linejoin": "round",
      },
      this.layers.islandShoal
    );
    el(
      "polygon",
      {
        points: hexCornerString(tile, 1.15),
        fill: "url(#island-sand)",
        stroke: "#e5cf95",
        "stroke-width": 0.16,
        "stroke-linejoin": "round",
      },
      this.layers.islandSand
    );
  }

  _renderTileContent(g, tile) {
    while (g.firstChild) g.removeChild(g.firstChild);
    const isFog = Boolean(tile.is_fog || tile.terrain === "fog");

    if (tile.terrain === "sea") {
      el(
        "polygon",
        {
          points: hexCornerString(tile, 0.995),
          fill: "rgba(14,72,108,0.10)",
          stroke: "rgba(255,255,255,0.12)",
          "stroke-width": 0.025,
        },
        g
      );
      return;
    }

    const pts = hexCornerString(tile, 0.965);

    if (isFog) {
      el(
        "polygon",
        {
          points: pts,
          fill: "url(#terra-fog)",
          stroke: "rgba(216,238,248,0.48)",
          "stroke-width": 0.032,
        },
        g
      );
      // Lightweight static mist ribbons (zero blur / zero animation)
      el(
        "path",
        {
          d: `M ${(tile.x - 0.42).toFixed(3)} ${(tile.y - 0.22).toFixed(3)} q .22 -.14 .44 0 q .20 .12 .38 -.04`,
          fill: "none",
          stroke: "rgba(255,255,255,0.26)",
          "stroke-width": 0.075,
          "stroke-linecap": "round",
        },
        g
      );
      el(
        "path",
        {
          d: `M ${(tile.x - 0.36).toFixed(3)} ${(tile.y + 0.32).toFixed(3)} q .18 .12 .36 0 q .18 -.10 .36 .04`,
          fill: "none",
          stroke: "rgba(255,255,255,0.22)",
          "stroke-width": 0.065,
          "stroke-linecap": "round",
        },
        g
      );
      el(
        "circle",
        {
          cx: tile.x.toFixed(4),
          cy: tile.y.toFixed(4),
          r: 0.27,
          fill: "rgba(22, 46, 66, 0.52)",
          stroke: "rgba(232, 246, 255, 0.72)",
          "stroke-width": 0.03,
        },
        g
      );
      el(
        "text",
        {
          x: tile.x.toFixed(4),
          y: (tile.y + 0.105).toFixed(4),
          "text-anchor": "middle",
          class: "fog-badge-text",
        },
        g,
        "?"
      );
      return;
    }

    // Standard land terrain (forest / hills / pasture / fields / mountains / desert / gold)
    el("polygon", { points: pts, class: "hex-fallback", fill: `url(#terra-${tile.terrain})` }, g);
    el(
      "image",
      {
        href: `/assets/opt/tile-${tile.terrain}.webp`,
        x: (tile.x - HEX_W / 2).toFixed(4),
        y: (tile.y - 1).toFixed(4),
        width: HEX_W.toFixed(4),
        height: "2",
        class: "hex-img",
      },
      g
    );
    el("polygon", { points: pts, class: "hex-shine", "data-hex": tile.id }, g);
  }

  _initBoard(boardData) {
    this.board = boardData;
    this.svg.innerHTML = "";
    this.tileEls.clear();
    this.roadEls.clear();
    this.shipEls.clear();
    this.buildingEls.clear();
    this.tokenEls.clear();
    this.lastRobberTile = null;
    this.lastPirateTile = null;

    this.isMultiIsland = boardData.tiles.some((t) => t.terrain === "sea" || t.terrain === "fog" || t.is_fog);
    this.maxZoom = boardData.tiles.length > 25 ? 4.8 : 3.5;

    // Preload base white piece models
    getTintImage("/assets/opt/piece-settlement-white.webp");
    getTintImage("/assets/opt/piece-city-white.webp");
    if (this.isMultiIsland) {
      getTintImage("/assets/opt/piece-ship-white.webp");
    }

    const xs = [...boardData.vertices.map((v) => v.x), ...boardData.ports.map((p) => p.x)];
    const ys = [...boardData.vertices.map((v) => v.y), ...boardData.ports.map((p) => p.y)];
    const bnd = boardData.bounds;
    const rawMinX = bnd ? bnd.min_x : Math.min(...xs);
    const rawMaxX = bnd ? bnd.max_x : Math.max(...xs);
    const rawMinY = bnd ? bnd.min_y : Math.min(...ys);
    const rawMaxY = bnd ? bnd.max_y : Math.max(...ys);

    const isDesktop = window.innerWidth >= 821;
    let padLeft, padRight, padTop, padBottom;
    if (!this.isMultiIsland && !bnd) {
      padLeft = 0.95;
      padRight = 0.95;
      padTop = 1.05;
      padBottom = 1.05;
    } else if (isDesktop) {
      padLeft = 1.1;
      padRight = 0.7;
      padTop = 1.15;
      padBottom = 0.9;
    } else {
      padLeft = 0.65;
      padRight = 0.65;
      padTop = 0.8;
      padBottom = 0.65;
    }

    const minX = rawMinX - padLeft;
    const minY = rawMinY - padTop;
    const w = rawMaxX - rawMinX + padLeft + padRight;
    const h = rawMaxY - rawMinY + padTop + padBottom;

    this.baseVB = { x: minX, y: minY, w, h };
    this.vb = { ...this.baseVB };
    this.svg.setAttribute("viewBox", `${minX.toFixed(4)} ${minY.toFixed(4)} ${w.toFixed(4)} ${h.toFixed(4)}`);

    this._buildDefs();
    this.vpG = el("g", { id: "viewport" }, this.svg);
    this._applyVB();

    // 13-layer persistent SVG hierarchy
    this.layers = {};
    for (const name of [
      "ambient",
      "islandShoal",
      "islandSand",
      "hexes",
      "tokens",
      "harbors",
      "islandBadges",
      "roads",
      "ships",
      "roadHubs",
      "buildings",
      "robber",
      "tribeGifts",
      "villages",
      "pirateTrack",
      "fortresses",
      "wondersMarkers",
      "hotspots",
    ]) {
      this.layers[name] = el("g", { id: `layer-${name}` }, this.vpG);
    }

    const cx = (rawMinX + rawMaxX) / 2;
    const cy = (rawMinY + rawMaxY) / 2;
    const hexR = Math.max(...boardData.tiles.map((t) => Math.hypot(t.x - cx, t.y - cy))) + 1;
    this.isle = { cx, cy, hexR };

    // 1. Coastline: classic organic single-island blob vs. Seafarers multi-island rounded hex union
    if (!this.isMultiIsland) {
      el(
        "path",
        {
          d: blobPath(cx, cy, hexR + 0.62, 0.18, 1.3),
          fill: "rgba(195,232,244,.30)",
          stroke: "rgba(255,255,255,.45)",
          "stroke-width": 0.035,
          "stroke-dasharray": ".16 .12",
        },
        this.layers.islandShoal
      );
      el(
        "path",
        {
          d: blobPath(cx, cy, hexR + 0.22, 0.1, 2.6),
          fill: "url(#island-sand)",
          stroke: "rgba(150,120,60,.36)",
          "stroke-width": 0.028,
        },
        this.layers.islandSand
      );

      for (let i = 0; i < 12; i++) {
        const a = (Math.PI / 6) * i + 0.33;
        const wr = hexR + 0.85 + (i % 3) * 0.2;
        const wx = cx + Math.cos(a) * wr;
        const wy = cy + Math.sin(a) * wr * 0.9;
        el(
          "path",
          { d: `M ${(wx - 0.16).toFixed(3)} ${wy.toFixed(3)} q .08 -.09 .16 0 q .08 .09 .16 0`, class: "sea-wave" },
          this.layers.islandShoal
        );
      }

      for (let i = 0; i < 10; i++) {
        const wx = minX + w * ((i * 0.37 + 0.13) % 1);
        const wy = minY + h * ((i * 0.53 + 0.07) % 1);
        if (Math.hypot(wx - cx, (wy - cy) / 0.9) < hexR + 1.15) continue;
        el(
          "path",
          { d: `M ${(wx - 0.28).toFixed(3)} ${wy.toFixed(3)} q .14 -.16 .28 0 q .14 .16 .28 0`, class: "sea-wave far" },
          this.layers.ambient
        );
      }
    } else {
      // Subtle static far-ocean waves in ambient layer
      for (let i = 0; i < 12; i++) {
        const wx = minX + w * ((i * 0.37 + 0.09) % 1);
        const wy = minY + h * ((i * 0.53 + 0.11) % 1);
        el(
          "path",
          { d: `M ${(wx - 0.26).toFixed(3)} ${wy.toFixed(3)} q .13 -.14 .26 0 q .13 .14 .26 0`, class: "sea-wave far" },
          this.layers.ambient
        );
      }
    }

    // 2. Hex tiles + multi-island per-land coastline + number tokens
    for (const tile of boardData.tiles) {
      const isFog = Boolean(tile.is_fog || tile.terrain === "fog");
      const isLand = tile.terrain !== "sea" && !isFog;
      if (this.isMultiIsland && isLand) {
        this._drawIslandCoastTile(tile);
      }

      const g = el("g", { class: "hexgroup", "data-tile-id": tile.id }, this.layers.hexes);
      this._renderTileContent(g, tile);
      this.tileEls.set(tile.id, {
        g,
        terrain: tile.terrain,
        isFog,
        number: tile.number,
        hasCoast: this.isMultiIsland && isLand,
      });

      if (tile.number !== null && tile.number !== undefined) {
        this._drawNumberToken(tile);
      }
    }

    // 3. Harbors
    this.renderedPortCount = 0;
    this._syncHarbors(boardData);

    // 4. Robber figurine (hidden cleanly if robber_tile_id === null)
    this.robberEl = el("g", { id: "robber-piece", style: "display:none;" }, this.layers.robber);
    el("ellipse", { cx: 0, cy: 0.17, rx: 0.16, ry: 0.065, fill: "rgba(0,0,0,0.34)" }, this.robberEl);
    el(
      "image",
      {
        href: "/assets/opt/robber.webp",
        x: "-0.24",
        y: "-0.42",
        width: "0.48",
        height: "0.60",
        class: "hex-img",
      },
      this.robberEl
    );

    // 5. Seafarers Pirate Ship hand-painted WebP figurine (hidden when pirate_tile_id === null)
    this.pirateEl = el("g", { id: "pirate-piece", style: "display:none;" }, this.layers.robber);
    el("ellipse", { cx: 0, cy: 0.24, rx: 0.30, ry: 0.095, fill: "rgba(0,0,0,0.34)" }, this.pirateEl);
    el(
      "image",
      {
        href: "/assets/opt/pirate.webp",
        x: "-0.42",
        y: "-0.46",
        width: "0.84",
        height: "0.84",
        class: "hex-img",
      },
      this.pirateEl
    );

    this._playBoardIntro();
  }

  _updateRevealedTiles(boardData) {
    if (!boardData || !boardData.tiles) return;
    this.board = boardData;
    for (const tile of boardData.tiles) {
      const rec = this.tileEls.get(tile.id);
      if (!rec) continue;
      const isFog = Boolean(tile.is_fog || tile.terrain === "fog");
      if (rec.isFog && !isFog) {
        this._renderTileContent(rec.g, tile);
        rec.g.classList.remove("tile-revealed-pop");
        void rec.g.getBoundingClientRect();
        rec.g.classList.add("tile-revealed-pop");
        rec.terrain = tile.terrain;
        rec.isFog = false;
        rec.number = tile.number;

        if (tile.number !== null && tile.number !== undefined && !this.tokenEls.has(tile.id)) {
          this._drawNumberToken(tile);
        }
        if (this.isMultiIsland && tile.terrain !== "sea" && !rec.hasCoast) {
          this._drawIslandCoastTile(tile);
          rec.hasCoast = true;
        }
      }
    }
  }

  _drawNumberToken(tile) {
    const tg = el("g", { class: "num-token", "data-hex": tile.id }, this.layers.tokens);
    el("circle", { cx: tile.x + 0.02, cy: tile.y + 0.035, r: 0.3, fill: "rgba(70,45,10,.26)" }, tg);
    el("circle", { cx: tile.x, cy: tile.y, r: 0.3, class: "token-circle" }, tg);
    el("circle", { cx: tile.x, cy: tile.y, r: 0.255, class: "token-ring" }, tg);

    const red = tile.number === 6 || tile.number === 8;
    el(
      "text",
      {
        x: tile.x,
        y: tile.y + 0.08,
        class: `token-num${red ? " red" : ""}`,
      },
      tg,
      String(tile.number)
    );
    const dots = NUMBER_PIPS[tile.number] || 0;
    for (let i = 0; i < dots; i++) {
      el(
        "circle",
        {
          cx: tile.x + (i - (dots - 1) / 2) * 0.075,
          cy: tile.y + 0.175,
          r: 0.025,
          class: `token-dots${red ? " red" : ""}`,
        },
        tg
      );
    }
    this.tokenEls.set(tile.id, tg);
  }

  _playBoardIntro() {
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!this.layers.islandShoal || !this.layers.hexes || !this.isle) return;

    const anims = [];
    const timers = [];
    const run = (node, keyframes, opts) => {
      if (!node || typeof node.animate !== "function") return;
      node.style.transformBox = "fill-box";
      node.style.transformOrigin = "center";
      anims.push([node, node.animate(keyframes, { fill: "backwards", ...opts })]);
    };

    run(
      this.layers.islandShoal,
      [{ opacity: 0, transform: "scale(.88)" }, { opacity: 1, transform: "scale(1)" }],
      { duration: 420, easing: "cubic-bezier(.22,1,.36,1)" }
    );
    run(
      this.layers.islandSand,
      [{ opacity: 0, transform: "scale(.88)" }, { opacity: 1, transform: "scale(1)" }],
      { duration: 420, easing: "cubic-bezier(.22,1,.36,1)" }
    );

    const HEX_START = 140;
    const RING_GAP = this.isMultiIsland ? 95 : 160;
    let end = 0;
    this.board.tiles.forEach((tile, i) => {
      const g = this.layers.hexes.children[i];
      if (!g) return;
      const ring = Math.round(Math.hypot(tile.x - this.isle.cx, tile.y - this.isle.cy) / HEX_W);
      const turn = (Math.atan2(tile.y - this.isle.cy, tile.x - this.isle.cx) / (2 * Math.PI) + 1) % 1;
      const delay = HEX_START + ring * RING_GAP + turn * (this.isMultiIsland ? 90 : 140);
      run(
        g,
        [
          { opacity: 0, transform: "translateY(-0.9px) scale(.62)" },
          { opacity: 1, transform: "translateY(0.03px) scale(1.03)", offset: 0.68 },
          { opacity: 1, transform: "none" },
        ],
        { duration: 340, delay, easing: "cubic-bezier(.3,.7,.4,1)" }
      );
      const token = this.tokenEls.get(tile.id);
      if (token) {
        run(
          token,
          [
            { opacity: 0, transform: "scale(0)" },
            { opacity: 1, transform: "scale(1.15)", offset: 0.62 },
            { opacity: 1, transform: "scale(1)" },
          ],
          { duration: 280, delay: delay + 180, easing: "ease-out" }
        );
      }
      end = Math.max(end, delay + 460);
    });

    [...this.layers.harbors.children].forEach((hg, i) => {
      run(
        hg,
        [{ opacity: 0, transform: "scale(.45)" }, { opacity: 1, transform: "scale(1)" }],
        { duration: 260, delay: Math.max(0, end - 200) + i * 30, easing: "cubic-bezier(.34,1.56,.64,1)" }
      );
    });

    const finish = () => {
      timers.forEach(clearTimeout);
      for (const [node, a] of anims) {
        a.cancel();
        node.style.transformBox = "";
        node.style.transformOrigin = "";
      }
      this.introHandle = null;
    };
    timers.push(setTimeout(finish, end + 340));
    this.introHandle = { finish };
  }

  _tintedPiece(src, color) {
    const key = `${src}|${color}`;
    if (tintCache.has(key)) return tintCache.get(key);
    const img = getTintImage(src);
    if (!img.complete || !img.naturalWidth) {
      if (!img._catanBound) {
        img._catanBound = true;
        img.addEventListener("load", () => {
          if (!this.tintFrame) {
            this.tintFrame = requestAnimationFrame(() => {
              this.tintFrame = 0;
              if (this.lastGame) this._updatePieces(this.lastGame);
            });
          }
        });
      }
      return null;
    }
    const c = document.createElement("canvas");
    c.width = img.naturalWidth;
    c.height = img.naturalHeight;
    const ctx = c.getContext("2d");
    ctx.drawImage(img, 0, 0);
    ctx.globalCompositeOperation = "multiply";
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.globalCompositeOperation = "destination-in";
    ctx.drawImage(img, 0, 0);
    const url = c.toDataURL("image/png");
    tintCache.set(key, url);
    return url;
  }

  _renderIslandBadges(game, viewerId) {
    const layer = this.layers.islandBadges;
    if (!layer) return;
    while (layer.firstChild) layer.removeChild(layer.firstChild);
    if (!this.isMultiIsland) return;

    const mode = game.config?.mode || "";
    if (mode !== "seafarers_shores" && mode !== "seafarers_four_islands" && mode !== "seafarers_desert") {
      return;
    }

    const me = game.players.find((p) => p.player_id === viewerId);
    const earnedSet = new Set(me?.island_bonus_ids || []);
    const startingSet = new Set(me?.starting_island_ids || []);
    const isFourIslands = mode === "seafarers_four_islands";

    const groups = new Map();
    for (const tile of game.board.tiles) {
      const iid = tile.island_id;
      if (iid === null || iid === undefined || tile.terrain === "sea" || tile.is_fog) continue;
      if (isFourIslands) {
        if (startingSet.has(iid)) continue;
      } else {
        if (iid < 1) continue;
      }
      if (!groups.has(iid)) groups.set(iid, []);
      groups.get(iid).push(tile);
    }
    if (!groups.size) return;

    for (const [islandId, tiles] of groups.entries()) {
      const cx = tiles.reduce((s, t) => s + t.x, 0) / tiles.length;
      const cy = tiles.reduce((s, t) => s + t.y, 0) / tiles.length;
      // Nudge slightly up so it doesn't sit directly on top of a single-tile island's number token
      const by = tiles.length === 1 ? cy - 0.56 : cy - 0.44;
      const claimed = earnedSet.has(islandId);
      const bg = el("g", { class: `island-badge ${claimed ? "claimed" : ""}` }, layer);
      el(
        "rect",
        {
          x: (cx - 0.36).toFixed(4),
          y: (by - 0.13).toFixed(4),
          width: "0.72",
          height: "0.25",
          rx: "0.10",
          fill: claimed ? "rgba(71, 85, 105, 0.82)" : "rgba(217, 119, 6, 0.92)",
          stroke: claimed ? "#cbd5e1" : "#fef08a",
          "stroke-width": "0.025",
        },
        bg
      );
      el(
        "text",
        {
          x: cx.toFixed(4),
          y: (by + 0.055).toFixed(4),
          "text-anchor": "middle",
          "font-size": "0.14",
          "font-weight": "900",
          fill: claimed ? "#e2e8f0" : "#ffffff",
        },
        bg,
        claimed ? "✓ +2 VP" : "+2 VP"
      );
    }
  }

  // ---------- Incremental Piece, Ship, Robber & Pirate Updates ----------
  _updatePieces(game) {
    const { board, buildings, roads, ships = {}, robber_tile_id, pirate_tile_id, players } = game;
    const colorByPlayer = {};
    for (const p of players) {
      colorByPlayer[p.player_id] = PLAYER_COLORS[p.color] || "#d94136";
    }

    // 1. Roads: remove deleted, add new with pop animation
    for (const [eid, rec] of [...this.roadEls]) {
      if (roads[eid] === undefined) {
        rec.el.remove();
        this.roadEls.delete(eid);
      }
    }
    for (const [eid, owner] of Object.entries(roads)) {
      if (this.roadEls.has(eid)) continue;
      const edge = board.edges[Number(eid)];
      if (!edge) continue;
      const v1 = board.vertices[edge.vertex_ids[0]];
      const v2 = board.vertices[edge.vertex_ids[1]];
      const x1 = v1.x + (v2.x - v1.x) * 0.02;
      const y1 = v1.y + (v2.y - v1.y) * 0.02;
      const x2 = v1.x + (v2.x - v1.x) * 0.98;
      const y2 = v1.y + (v2.y - v1.y) * 0.98;
      const g = el("g", { class: "road-pop" }, this.layers.roads);
      el("line", { x1, y1, x2, y2, stroke: "rgba(255,253,247,0.95)", "stroke-width": 0.145, "stroke-linecap": "round" }, g);
      el("line", { x1, y1, x2, y2, stroke: colorByPlayer[owner] || "#333", "stroke-width": 0.095, "stroke-linecap": "round" }, g);
      this.roadEls.set(eid, { el: g });
    }

    // 2. Ships: Canvas-multiply tinted tabletop sailboat figurine (matching settlement/city style) + edge wake line
    for (const [eid, rec] of [...this.shipEls]) {
      if (ships[eid] !== rec.owner) {
        rec.el.remove();
        this.shipEls.delete(eid);
      }
    }
    const warshipSet = new Set((game.warships || []).map((x) => String(x)));
    for (const [eid, owner] of Object.entries(ships)) {
      const isWarship = warshipSet.has(String(eid));
      const existing = this.shipEls.get(eid);
      if (existing && existing.owner === owner && existing.isWarship === isWarship && !existing.pending) continue;
      if (existing) existing.el.remove();

      const edge = board.edges[Number(eid)];
      if (!edge) continue;
      const v1 = board.vertices[edge.vertex_ids[0]];
      const v2 = board.vertices[edge.vertex_ids[1]];
      const mx = (v1.x + v2.x) / 2;
      const my = (v1.y + v2.y) / 2;
      const color = colorByPlayer[owner] || "#333";

      const g = el("g", { class: existing ? "ship-piece" : "ship-piece road-pop" }, this.layers.ships);
      // Crisp colored sea-route wake line along the edge so shipping route connectivity is unmistakable
      el(
        "line",
        {
          x1: (v1.x + (v2.x - v1.x) * 0.12).toFixed(4),
          y1: (v1.y + (v2.y - v1.y) * 0.12).toFixed(4),
          x2: (v1.x + (v2.x - v1.x) * 0.88).toFixed(4),
          y2: (v1.y + (v2.y - v1.y) * 0.88).toFixed(4),
          stroke: color,
          "stroke-width": 0.055,
          "stroke-dasharray": "0.10 0.08",
          "stroke-linecap": "round",
          opacity: 0.72,
        },
        g
      );

      const tinted = this._tintedPiece("/assets/opt/piece-ship-white.webp", color);
      let pending = false;
      if (tinted) {
        const w = 0.62;
        el(
          "image",
          {
            href: tinted,
            x: (mx - w / 2).toFixed(4),
            y: (my - w * 0.58).toFixed(4),
            width: w,
            height: w,
            class: "piece-img",
          },
          g
        );
      } else {
        let deg = (Math.atan2(v2.y - v1.y, v2.x - v1.x) * 180) / Math.PI;
        if (deg > 90) deg -= 180;
        if (deg < -90) deg += 180;
        const fg = el("g", { transform: `translate(${mx.toFixed(4)}, ${my.toFixed(4)}) rotate(${deg.toFixed(1)})` }, g);
        el("path", { d: "M -0.25 0 L -0.16 0.10 L 0.16 0.10 L 0.25 0 Z", fill: color, stroke: "#fffdf7", "stroke-width": 0.03 }, fg);
        el("path", { d: "M -0.02 -0.02 L -0.02 -0.25 L 0.18 -0.05 Z", fill: "#fffdf7", stroke: color, "stroke-width": 0.024 }, fg);
        pending = true;
      }
      if (isWarship) {
        // Static red-gold warship shield emblem (zero 60fps animation)
        el("circle", {
          cx: (mx + 0.16).toFixed(4),
          cy: (my - 0.16).toFixed(4),
          r: "0.13",
          fill: "#b91c1c",
          stroke: "#fde047",
          "stroke-width": "0.032",
        }, g);
        el("text", {
          x: (mx + 0.16).toFixed(4),
          y: (my - 0.115).toFixed(4),
          "text-anchor": "middle",
          fill: "#fef9c3",
          "font-size": "0.13",
          "font-weight": "800",
        }, g, "⚔");
      }
      this.shipEls.set(eid, { el: g, owner, isWarship, pending });
    }

    // 3. Clean white junction hub circles ONLY where 2+ ROADS meet at an unbuilt vertex (never for ships)
    if (this.layers.roadHubs) {
      while (this.layers.roadHubs.firstChild) this.layers.roadHubs.removeChild(this.layers.roadHubs.firstChild);
      const roadCountByVertex = new Map();
      for (const eid of Object.keys(roads)) {
        const edge = board.edges[Number(eid)];
        if (!edge) continue;
        for (const vid of edge.vertex_ids) {
          roadCountByVertex.set(vid, (roadCountByVertex.get(vid) || 0) + 1);
        }
      }
      for (const [vid, cnt] of roadCountByVertex.entries()) {
        if (cnt < 2 || buildings[String(vid)]) continue;
        const v = board.vertices[vid];
        if (!v) continue;
        el(
          "circle",
          {
            cx: v.x.toFixed(4),
            cy: v.y.toFixed(4),
            r: "0.088",
            fill: "#fffdf7",
            stroke: "rgba(76, 56, 30, 0.38)",
            "stroke-width": "0.018",
          },
          this.layers.roadHubs
        );
      }
    }

    // 4. Buildings: settlement / city tinted white WebP with instant SVG fallback
    for (const [vid, rec] of [...this.buildingEls]) {
      if (!buildings[vid]) {
        rec.el.remove();
        this.buildingEls.delete(vid);
      }
    }
    for (const [vid, b] of Object.entries(buildings)) {
      const existing = this.buildingEls.get(vid);
      if (existing && existing.type === b.type && existing.player === b.player_id && !existing.pending) {
        continue;
      }
      if (existing) existing.el.remove();

      const v = board.vertices[Number(vid)];
      if (!v) continue;
      const color = colorByPlayer[b.player_id] || "#333";
      const g = el("g", { class: existing ? "" : "piece-pop" }, this.layers.buildings);
      const src = `/assets/opt/piece-${b.type}-white.webp`;
      const tinted = this._tintedPiece(src, color);
      let pending = false;
      if (tinted) {
        const w = b.type === "settlement" ? 0.64 : 0.58;
        const x = v.x - w / 2;
        const y = v.y + 0.02 - w * (BASE_FRAC[b.type] || 0.88);
        el("image", { href: tinted, x: x.toFixed(4), y: y.toFixed(4), width: w, height: w, class: "piece-img" }, g);
      } else {
        el(
          "path",
          {
            d: (b.type === "city" ? cityPath : settlementPath)(v.x, v.y),
            fill: color,
            stroke: "#fffdf7",
            "stroke-width": 0.03,
            "stroke-linejoin": "round",
          },
          g
        );
        pending = true;
      }
      this.buildingEls.set(vid, { el: g, type: b.type, player: b.player_id, pending });
    }

    // 5. Robber smooth positioning (hide cleanly when robber_tile_id === null)
    if (this.robberEl) {
      if (robber_tile_id === null || robber_tile_id === undefined) {
        this.robberEl.style.display = "none";
        this.lastRobberTile = null;
      } else {
        this.robberEl.style.display = "";
        if (robber_tile_id !== this.lastRobberTile) {
          const rtile = board.tiles[robber_tile_id];
          if (rtile) {
            const ox = rtile.number !== null ? 0.36 : 0;
            const oy = rtile.number !== null ? -0.14 : 0;
            this.robberEl.style.transform = `translate(${(rtile.x + ox).toFixed(4)}px, ${(rtile.y + oy).toFixed(4)}px)`;
            this.lastRobberTile = robber_tile_id;
          }
        }
      }
    }

    // 6. Pirate Ship smooth positioning (hide cleanly when pirate_tile_id === null)
    if (this.pirateEl) {
      if (pirate_tile_id === null || pirate_tile_id === undefined) {
        this.pirateEl.style.display = "none";
        this.lastPirateTile = null;
      } else {
        this.pirateEl.style.display = "";
        if (pirate_tile_id !== this.lastPirateTile) {
          const ptile = board.tiles[pirate_tile_id];
          if (ptile) {
            this.pirateEl.style.transform = `translate(${ptile.x.toFixed(4)}px, ${ptile.y.toFixed(4)}px)`;
            this.lastPirateTile = pirate_tile_id;
          }
        }
      }
    }
  }

  // ---------- Producing Hex Highlight on New Dice Roll ----------
  highlightProducingHexes(total, robberTileId) {
    if (!this.board || !this.layers.hexes || !total || total === 7) return;
    for (const tile of this.board.tiles) {
      if (tile.number === total && tile.id !== robberTileId) {
        const shine = this.layers.hexes.querySelector(`.hex-shine[data-hex="${tile.id}"]`);
        if (shine) {
          shine.classList.remove("producing");
          void shine.getBoundingClientRect();
          shine.classList.add("producing");
        }
      }
    }
  }

  // ---------- Interactive Legal Targets ----------
  _renderHotspots(game, uiState) {
    const layer = this.layers.hotspots;
    if (!layer) return;
    while (layer.firstChild) layer.removeChild(layer.firstChild);

    const { board } = game;
    const { activeTargets, pendingConfirm } = uiState || { activeTargets: { type: null, ids: [] } };
    if (!activeTargets || !activeTargets.type) return;

    if (activeTargets.type === "vertex") {
      for (const vid of activeTargets.ids) {
        const v = board.vertices[vid];
        if (!v) continue;
        const isPicked = pendingConfirm && pendingConfirm.targetId === vid;
        const g = el(
          "g",
          {
            class: "legal-target",
            transform: `translate(${v.x.toFixed(4)}, ${v.y.toFixed(4)})`,
          },
          layer
        );
        el(
          "circle",
          {
            r: isPicked ? 0.25 : 0.19,
            fill: isPicked ? "#0f6b5e" : "rgba(248, 215, 118, 0.92)",
            stroke: "#ffffff",
            "stroke-width": 0.04,
            class: "legal-pulse",
          },
          g
        );
        el("circle", { r: 0.36, fill: "transparent" }, g);
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectVertex(vid);
        });
      }
    } else if (activeTargets.type === "edge") {
      const style = activeTargets.style || "road";
      const isMoveSource = style === "move_ship_source";
      const isShip = style === "ship";
      const isHarbor = style === "harbor";
      for (const eid of activeTargets.ids) {
        const edge = board.edges[eid];
        if (!edge) continue;
        const v1 = board.vertices[edge.vertex_ids[0]];
        const v2 = board.vertices[edge.vertex_ids[1]];
        const isPicked = pendingConfirm && pendingConfirm.targetId === eid;
        const baseColor = isHarbor ? "#34d399" : (isMoveSource ? "#38bdf8" : (isShip ? "#7dd3fc" : "#ffe066"));
        const g = el("g", { class: "legal-target" }, layer);
        el(
          "line",
          {
            x1: v1.x,
            y1: v1.y,
            x2: v2.x,
            y2: v2.y,
            stroke: isPicked ? "#0f6b5e" : baseColor,
            "stroke-width": isPicked ? 0.18 : (isMoveSource ? 0.17 : 0.135),
            "stroke-linecap": "round",
            class: "legal-pulse",
          },
          g
        );
        el(
          "line",
          {
            x1: v1.x,
            y1: v1.y,
            x2: v2.x,
            y2: v2.y,
            stroke: "transparent",
            "stroke-width": 0.38,
            "stroke-linecap": "round",
          },
          g
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectEdge(eid);
        });
      }
    } else if (activeTargets.type === "tile") {
      const robberIds = activeTargets.robberIds || activeTargets.ids || [];
      const pirateIds = activeTargets.pirateIds || [];
      const hasPirate = pirateIds.length > 0;

      const drawTileTarget = (tid, isPirate) => {
        const tile = board.tiles[tid];
        if (!tile) return;
        const isPicked = pendingConfirm && pendingConfirm.targetId === tid;
        const cls = isPirate ? "pirate-tile-target" : "robber-tile-target";
        const g = el("g", { class: `legal-target ${cls} ${isPicked ? "picked" : ""}` }, layer);
        el(
          "polygon",
          {
            points: hexCornerString(tile, 0.93),
            fill: isPicked
              ? "rgba(15, 110, 98, 0.30)"
              : (isPirate ? "rgba(56, 189, 248, 0.16)" : "rgba(210, 42, 34, 0.13)"),
            stroke: isPicked ? "#4ce0c5" : (isPirate ? "#38bdf8" : "#ff6b5e"),
            "stroke-width": isPicked ? 0.09 : 0.065,
            "stroke-dasharray": isPicked ? "none" : "0.18 0.09",
            class: "robber-hex-ring",
          },
          g
        );
        const by = tile.y + (isPirate ? 0.06 : 0.54);
        el(
          "rect",
          {
            x: (tile.x - 0.34).toFixed(4),
            y: (by - 0.12).toFixed(4),
            width: "0.68",
            height: "0.24",
            rx: "0.09",
            fill: isPicked ? "#0f6b5e" : (isPirate ? "rgba(14, 116, 144, 0.92)" : "rgba(180, 34, 26, 0.88)"),
            stroke: "#fff6df",
            "stroke-width": "0.024",
          },
          g
        );
        const defaultLabel = isPirate ? "放海盗" : (hasPirate ? "放强盗" : "移至此");
        el(
          "text",
          {
            x: tile.x.toFixed(4),
            y: (by + 0.055).toFixed(4),
            "text-anchor": "middle",
            "font-size": "0.145",
            "font-weight": "900",
            fill: "#ffffff",
          },
          g,
          isPicked ? "已选中" : defaultLabel
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectTile(tid, isPirate ? "pirate" : "robber");
        });
      };

      for (const tid of robberIds) drawTileTarget(tid, false);
      for (const tid of pirateIds) drawTileTarget(tid, true);
    }
  }

  render(game, uiState, gameSeq = 0) {
    if (!game || !game.board) return;
    this.lastGame = game;

    const sig = `${gameSeq || 0}|${game.board.tiles.length}`;
    if (sig !== this.boardSig) {
      this.boardSig = sig;
      this._initBoard(game.board);
    } else {
      this._updateRevealedTiles(game.board);
    }

    this._syncHarbors(game.board);
    this._updatePieces(game);
    this._renderIslandBadges(game, uiState?.viewerId);
    this._renderTribeGifts(game);
    this._renderVillages(game);
    this._renderPirateTrack(game);
    this._renderFortresses(game);
    this._renderWondersMarkers(game);
    this._renderHotspots(game, uiState);
  }

  _syncHarbors(boardData) {
    const ports = boardData.ports || [];
    if (!this.layers.harbors) return;
    if (this.renderedPortCount === ports.length) return;
    if (this.renderedPortCount > ports.length) {
      this.layers.harbors.replaceChildren();
      this.renderedPortCount = 0;
    }
    for (let i = this.renderedPortCount; i < ports.length; i++) {
      const port = ports[i];
      const [v1, v2] = port.vertex_ids.map((vid) => boardData.vertices[vid]);
      if (!v1 || !v2) continue;
      const pStyle = PORT_STYLE[port.port_type] || PORT_STYLE["3:1"];
      const hg = el("g", { class: "harbor-group" }, this.layers.harbors);

      const mx = (v1.x + v2.x) / 2;
      const my = (v1.y + v2.y) / 2;
      let nx = (port.x ?? mx) - mx;
      let ny = (port.y ?? my) - my;
      const nlen = Math.hypot(nx, ny) || 1;
      nx /= nlen;
      ny /= nlen;
      const angleDeg = (Math.atan2(ny, nx) * 180) / Math.PI;

      for (const v of [v1, v2]) {
        const jg = el(
          "g",
          { transform: `translate(${v.x.toFixed(4)}, ${v.y.toFixed(4)}) rotate(${angleDeg.toFixed(1)})` },
          hg
        );
        el("rect", { x: -0.02, y: -0.095, width: 0.30, height: 0.19, rx: 0.04, fill: "rgba(255,255,255,0.28)" }, jg);
        el("rect", { x: -0.01, y: -0.075, width: 0.27, height: 0.15, rx: 0.025, fill: "#b5844c", stroke: "#5c3918", "stroke-width": 0.022 }, jg);
        for (const px of [0.06, 0.13, 0.20]) {
          el("line", { x1: px, y1: -0.072, x2: px, y2: 0.072, stroke: "#6e461f", "stroke-width": 0.014 }, jg);
        }
        el("circle", { cx: 0, cy: 0, r: 0.055, fill: "#fff9e6", stroke: pStyle.bg, "stroke-width": 0.022 }, jg);
      }

      const hx = mx + nx * 0.56;
      const hy = my + ny * 0.56;

      el("circle", { cx: hx, cy: hy, r: 0.36, fill: "rgba(255,255,255,0.16)", stroke: "rgba(255,255,255,0.38)", "stroke-width": 0.018, "stroke-dasharray": "0.09 0.06" }, hg);
      el("circle", { cx: hx + 0.02, cy: hy + 0.03, r: 0.31, fill: "rgba(20, 32, 46, 0.32)" }, hg);
      el("circle", { cx: hx, cy: hy, r: 0.30, fill: "#fbf1d6", stroke: pStyle.bg, "stroke-width": 0.045 }, hg);

      const imgType = port.port_type === "3:1" ? "any" : port.port_type;
      el(
        "image",
        {
          href: `/assets/opt/harbor-${imgType}.webp`,
          x: (hx - 0.27).toFixed(4),
          y: (hy - 0.27).toFixed(4),
          width: "0.54",
          height: "0.54",
          class: "hex-img",
        },
        hg
      );

      const rateY = hy + (ny < 0 ? -0.37 : 0.37);
      const pillW = port.port_type === "3:1" ? 0.74 : 0.62;
      el(
        "rect",
        {
          x: (hx - pillW / 2 + 0.018).toFixed(4),
          y: (rateY - 0.115 + 0.022).toFixed(4),
          width: pillW.toFixed(4),
          height: "0.23",
          rx: "0.09",
          fill: "rgba(18, 12, 6, 0.42)",
        },
        hg
      );
      el(
        "rect",
        {
          x: (hx - pillW / 2).toFixed(4),
          y: (rateY - 0.12).toFixed(4),
          width: pillW.toFixed(4),
          height: "0.23",
          rx: "0.09",
          fill: pStyle.bg,
          stroke: pStyle.border,
          "stroke-width": "0.026",
          class: "port-rate-pill",
        },
        hg
      );
      el(
        "text",
        {
          x: hx.toFixed(4),
          y: (rateY + 0.058).toFixed(4),
          class: "harbor-rate",
        },
        hg,
        pStyle.label
      );
    }
    this.renderedPortCount = ports.length;
  }

  _renderTribeGifts(game) {
    const layer = this.layers.tribeGifts;
    if (!layer) return;
    layer.replaceChildren();
    const gifts = game.board?.tribe_gifts;
    if (!gifts) return;

    const PORT_SHORT = { wood: "木2:1", brick: "砖2:1", sheep: "羊2:1", wheat: "麦2:1", ore: "矿2:1", "3:1": "3:1港" };
    for (const [eidStr, gift] of Object.entries(gifts)) {
      if (!gift || gift.claimed_by) continue;
      const edge = game.board.edges[Number(eidStr)];
      if (!edge) continue;
      const v1 = game.board.vertices[edge.vertex_ids[0]];
      const v2 = game.board.vertices[edge.vertex_ids[1]];
      if (!v1 || !v2) continue;
      const mx = (v1.x + v2.x) / 2;
      const my = (v1.y + v2.y) / 2;

      let bg = "#d97706";
      let text = "+1分";
      if (gift.kind === "dev_card") {
        bg = "#7c3aed";
        text = "发展卡";
      } else if (gift.kind === "harbor") {
        bg = "#0f766e";
        text = PORT_SHORT[gift.port_type] || "港口";
      }

      const g = el("g", { class: "tribe-gift-badge", "pointer-events": "none" }, layer);
      const pw = gift.kind === "vp" ? 0.50 : 0.64;
      el("rect", {
        x: (mx - pw / 2).toFixed(4),
        y: (my - 0.145).toFixed(4),
        width: pw.toFixed(4),
        height: "0.29",
        rx: "0.12",
        fill: bg,
        stroke: "#fef3c7",
        "stroke-width": "0.028",
      }, g);
      el("text", {
        x: mx.toFixed(4),
        y: (my + 0.055).toFixed(4),
        "text-anchor": "middle",
        fill: "#fffbeb",
        "font-size": "0.155",
        "font-weight": "700",
      }, g, text);
    }
  }

  _renderVillages(game) {
    const layer = this.layers.villages;
    if (!layer) return;
    layer.replaceChildren();
    const villages = game.board?.villages;
    if (!villages) return;

    for (const [vidStr, vil] of Object.entries(villages)) {
      const v = game.board.vertices[Number(vidStr)];
      if (!v || !vil) continue;
      const depleted = (vil.cloth_left || 0) <= 0;
      const isRed = vil.number === 6 || vil.number === 8;

      const g = el("g", { class: "cloth-village-badge", "pointer-events": "none" }, layer);
      el("circle", {
        cx: v.x.toFixed(4),
        cy: v.y.toFixed(4),
        r: "0.24",
        fill: depleted ? "#94a3b8" : "#fdf3d0",
        stroke: depleted ? "#475569" : "#9a3412",
        "stroke-width": "0.036",
      }, g);
      el("text", {
        x: v.x.toFixed(4),
        y: (v.y + 0.065).toFixed(4),
        "text-anchor": "middle",
        fill: depleted ? "#f1f5f9" : (isRed ? "#b91c1c" : "#1e293b"),
        "font-size": "0.21",
        "font-weight": "800",
      }, g, String(vil.number));

      // Cloth remaining pill below vertex
      el("rect", {
        x: (v.x - 0.24).toFixed(4),
        y: (v.y + 0.20).toFixed(4),
        width: "0.48",
        height: "0.21",
        rx: "0.09",
        fill: depleted ? "#64748b" : "#9a3412",
        stroke: "#fef3c7",
        "stroke-width": "0.02",
      }, g);
      el("text", {
        x: v.x.toFixed(4),
        y: (v.y + 0.345).toFixed(4),
        "text-anchor": "middle",
        fill: "#fffbeb",
        "font-size": "0.135",
        "font-weight": "700",
      }, g, depleted ? "售罄" : `布×${vil.cloth_left}`);
    }
  }

  _renderPirateTrack(game) {
    const layer = this.layers.pirateTrack;
    if (!layer) return;
    layer.replaceChildren();
    const track = game.board?.pirate_track;
    if (!Array.isArray(track) || track.length < 2) return;
    const pts = track.map((tid) => game.board.tiles[tid]).filter(Boolean);
    if (pts.length < 2) return;
    const d = pts.map((t, i) => `${i === 0 ? "M" : "L"} ${t.x.toFixed(4)} ${t.y.toFixed(4)}`).join(" ") + " Z";
    el("path", {
      d,
      fill: "none",
      stroke: "rgba(250, 204, 21, 0.55)",
      "stroke-width": "0.065",
      "stroke-dasharray": "0.16 0.12",
      "stroke-linecap": "round",
      "pointer-events": "none",
    }, layer);
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i];
      const b = pts[(i + 1) % pts.length];
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      const deg = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI;
      el("polygon", {
        points: "0.09,0 -0.06,-0.055 -0.06,0.055",
        fill: "#fde047",
        opacity: "0.85",
        transform: `translate(${mx.toFixed(4)}, ${my.toFixed(4)}) rotate(${deg.toFixed(1)})`,
        "pointer-events": "none",
      }, layer);
    }
  }

  _renderFortresses(game) {
    const layer = this.layers.fortresses;
    if (!layer) return;
    layer.replaceChildren();
    const forts = game.fortresses || game.board?.pirate_fortresses;
    if (!forts) return;
    for (const [vidStr, fort] of Object.entries(forts)) {
      if (!fort || fort.conquered) continue;
      const v = game.board.vertices[Number(vidStr)];
      if (!v) continue;
      const color = PLAYER_COLORS[fort.color] || "#dc2626";
      const g = el("g", { class: "pirate-fortress-badge", "pointer-events": "none" }, layer);
      el("circle", {
        cx: v.x.toFixed(4),
        cy: v.y.toFixed(4),
        r: "0.26",
        fill: "#1e1b4b",
        stroke: color,
        "stroke-width": "0.055",
      }, g);
      el("text", {
        x: v.x.toFixed(4),
        y: (v.y + 0.075).toFixed(4),
        "text-anchor": "middle",
        fill: "#fef08a",
        "font-size": "0.22",
      }, g, "🏴‍☠️");
      el("rect", {
        x: (v.x - 0.24).toFixed(4),
        y: (v.y + 0.21).toFixed(4),
        width: "0.48",
        height: "0.21",
        rx: "0.09",
        fill: color,
        stroke: "#fffbeb",
        "stroke-width": "0.022",
      }, g);
      el("text", {
        x: v.x.toFixed(4),
        y: (v.y + 0.355).toFixed(4),
        "text-anchor": "middle",
        fill: "#ffffff",
        "font-size": "0.135",
        "font-weight": "800",
      }, g, `🛡×${fort.layers}`);
    }
  }

  _renderWondersMarkers(game) {
    const layer = this.layers.wondersMarkers;
    if (!layer) return;
    layer.replaceChildren();
    if (game.config?.mode !== "seafarers_wonders") return;
    // Static wasteland crack markers on wasteland tiles
    for (const tile of (game.board?.tiles || [])) {
      if (!tile.is_wasteland) continue;
      const g = el("g", { "pointer-events": "none", opacity: "0.75" }, layer);
      el("path", {
        d: `M ${(tile.x - 0.35).toFixed(3)} ${(tile.y - 0.15).toFixed(3)} L ${(tile.x - 0.08).toFixed(3)} ${(tile.y + 0.02).toFixed(3)} L ${(tile.x + 0.12).toFixed(3)} ${(tile.y - 0.12).toFixed(3)} L ${(tile.x + 0.34).toFixed(3)} ${(tile.y + 0.14).toFixed(3)}`,
        fill: "none",
        stroke: "#57534e",
        "stroke-width": "0.045",
        "stroke-linecap": "round",
      }, g);
      el("text", {
        x: tile.x.toFixed(4),
        y: (tile.y + 0.34).toFixed(4),
        "text-anchor": "middle",
        fill: "#44403c",
        "font-size": "0.16",
        "font-weight": "700",
      }, g, "荒地");
    }
    // Static golden strait bridge markers on strait vertices
    for (const vid of (game.board?.strait_vertices || [])) {
      const v = game.board.vertices[vid];
      if (!v) continue;
      el("circle", {
        cx: v.x.toFixed(4),
        cy: v.y.toFixed(4),
        r: "0.11",
        fill: "rgba(250, 204, 21, 0.35)",
        stroke: "#ca8a04",
        "stroke-width": "0.03",
        "pointer-events": "none",
      }, layer);
    }
  }
}
