/**
 * Upgraded SVG Catan board renderer adopting lightweight hand-drawn WebP art:
 * - Persistent SVG layer hierarchy (no full-DOM wipe on every state update)
 * - Organic irregular island shoal & sandy coastline + ocean waves, drifting cloud shadows, and seagulls
 * - Hand-drawn WebP terrain hexes with radial-gradient fallback and Safari-safe producing shine overlay
 * - Rope-medallion WebP harbor badges with smart outer-side 2:1 / 3:1 rate pills
 * - Canvas-multiply real-time player-color tinted settlement/city pieces + robber figurine (with SVG fallback)
 * - Cursor/pinch-anchored smooth pan & zoom via viewport transform (zero Chrome SVG image flicker)
 * - Spiral board intro animation (auto-skips on click or prefers-reduced-motion)
 */

import { NUMBER_PIPS, PLAYER_COLORS } from "./theme.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const HEX_W = Math.sqrt(3);
const MAX_ZOOM = 3.5;

const TERRAIN_GRAD = {
  forest: ["#4fae6e", "#2a8449"],
  hills: ["#dc9a6b", "#b96a3f"],
  pasture: ["#b6e380", "#84bd4d"],
  fields: ["#f5d76e", "#dcae33"],
  mountains: ["#b7c0c8", "#8493a0"],
  desert: ["#efe0b0", "#d8c081"],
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
    this.vpG = null;
    this.layers = {};
    this.isle = null;

    this.roadEls = new Map();
    this.buildingEls = new Map();
    this.tokenEls = new Map();
    this.robberEl = null;
    this.lastRobberTile = null;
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
    this.board = null;
    this.boardSig = null;
    this.lastGame = null;
    this.lastRobberTile = null;
    this.roadEls.clear();
    this.buildingEls.clear();
    this.tokenEls.clear();
    this.robberEl = null;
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

  _clampVB() {
    if (!this.baseVB || !this.vb) return;
    const minW = this.baseVB.w / MAX_ZOOM;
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

  zoomAt(factor, px, py, smooth = px === undefined) {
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
      this._applyVB();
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
    let dragging = false;
    let lastClientX = 0;
    let lastClientY = 0;
    let pinchDist = 0;

    this.viewport.addEventListener(
      "wheel",
      (e) => {
        if (!this.vb) return;
        e.preventDefault();
        const pt = this._svgPoint(e.clientX, e.clientY);
        const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
        this.zoomAt(factor, pt.x, pt.y, false);
      },
      { passive: false }
    );

    this.viewport.addEventListener("pointerdown", (e) => {
      if (this.introHandle) {
        this.introHandle.finish();
        this.introHandle = null;
      }
      if (e.target.closest(".legal-target") || !this.vb) return;
      dragging = true;
      lastClientX = e.clientX;
      lastClientY = e.clientY;
    });

    window.addEventListener("pointermove", (e) => {
      if (!dragging || !this.vb) return;
      const p0 = this._svgPoint(lastClientX, lastClientY);
      const p1 = this._svgPoint(e.clientX, e.clientY);
      lastClientX = e.clientX;
      lastClientY = e.clientY;
      this.vb.x -= p1.x - p0.x;
      this.vb.y -= p1.y - p0.y;
      this._clampVB();
      this._applyVB();
    });

    window.addEventListener("pointerup", () => {
      dragging = false;
    });

    this.viewport.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length === 2) {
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
          const midX = (e.touches[0].clientX + e.touches[1].clientX) / 2;
          const midY = (e.touches[0].clientY + e.touches[1].clientY) / 2;
          const pt = this._svgPoint(midX, midY);
          this.zoomAt(dist / pinchDist, pt.x, pt.y, false);
          pinchDist = dist;
        }
      },
      { passive: false }
    );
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

    const cloud = el("radialGradient", { id: "cloud-soft" }, defs);
    el("stop", { offset: "0%", "stop-color": "rgba(25,45,65,.18)" }, cloud);
    el("stop", { offset: "70%", "stop-color": "rgba(25,45,65,.11)" }, cloud);
    el("stop", { offset: "100%", "stop-color": "rgba(25,45,65,0)" }, cloud);
  }

  _initBoard(boardData) {
    this.board = boardData;
    this.svg.innerHTML = "";
    this.roadEls.clear();
    this.buildingEls.clear();
    this.tokenEls.clear();
    this.lastRobberTile = null;

    // Preload base white piece models
    getTintImage("/assets/opt/piece-settlement-white.webp");
    getTintImage("/assets/opt/piece-city-white.webp");

    const xs = [...boardData.vertices.map((v) => v.x), ...boardData.ports.map((p) => p.x)];
    const ys = [...boardData.vertices.map((v) => v.y), ...boardData.ports.map((p) => p.y)];
    const padX = 0.95;
    const padY = 1.05;
    const minX = Math.min(...xs) - padX;
    const minY = Math.min(...ys) - padY;
    const w = Math.max(...xs) - minX + padX;
    const h = Math.max(...ys) - minY + padY;

    this.baseVB = { x: minX, y: minY, w, h };
    this.vb = { ...this.baseVB };
    this.svg.setAttribute("viewBox", `${minX.toFixed(4)} ${minY.toFixed(4)} ${w.toFixed(4)} ${h.toFixed(4)}`);

    this._buildDefs();
    this.vpG = el("g", { id: "viewport" }, this.svg);
    this._applyVB();

    this.layers = {};
    for (const name of ["ambient", "island", "hexes", "tokens", "harbors", "roads", "roadHubs", "buildings", "robber", "sky", "hotspots"]) {
      this.layers[name] = el("g", { id: `layer-${name}` }, this.vpG);
    }

    // 1. Organic irregular shoal & sandy coastline
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    const hexR = Math.max(...boardData.tiles.map((t) => Math.hypot(t.x - cx, t.y - cy))) + 1;
    this.isle = { cx, cy, hexR };

    el(
      "path",
      {
        d: blobPath(cx, cy, hexR + 0.62, 0.18, 1.3),
        fill: "rgba(195,232,244,.30)",
        stroke: "rgba(255,255,255,.45)",
        "stroke-width": 0.035,
        "stroke-dasharray": ".16 .12",
      },
      this.layers.island
    );
    el(
      "path",
      {
        d: blobPath(cx, cy, hexR + 0.22, 0.1, 2.6),
        fill: "url(#island-sand)",
        stroke: "rgba(150,120,60,.36)",
        "stroke-width": 0.028,
      },
      this.layers.island
    );

    // Coastal sea waves
    for (let i = 0; i < 12; i++) {
      const a = (Math.PI / 6) * i + 0.33;
      const wr = hexR + 0.85 + (i % 3) * 0.2;
      const wx = cx + Math.cos(a) * wr;
      const wy = cy + Math.sin(a) * wr * 0.9;
      const wave = el(
        "path",
        { d: `M ${(wx - 0.16).toFixed(3)} ${wy.toFixed(3)} q .08 -.09 .16 0 q .08 .09 .16 0`, class: "sea-wave" },
        this.layers.island
      );
      wave.style.animationDelay = `${(i % 5) * 0.9}s`;
    }

    // 2. Ocean ambience: far waves, drifting cloud shadows, and occasional seagulls
    for (let i = 0; i < 10; i++) {
      const wx = minX + w * ((i * 0.37 + 0.13) % 1);
      const wy = minY + h * ((i * 0.53 + 0.07) % 1);
      if (Math.hypot(wx - cx, (wy - cy) / 0.9) < hexR + 1.15) continue;
      const wave = el(
        "path",
        { d: `M ${(wx - 0.28).toFixed(3)} ${wy.toFixed(3)} q .14 -.16 .28 0 q .14 .16 .28 0`, class: "sea-wave far" },
        this.layers.ambient
      );
      wave.style.animationDelay = `${(i % 7) * 1.1}s`;
    }

    [0.2, 0.52, 0.82].forEach((f, i) => {
      const g = el("g", { class: "cloud-shadow" }, this.layers.ambient);
      el("ellipse", { cx: 0, cy: 0, rx: 2.1 + i * 0.75, ry: 0.68 + i * 0.28, fill: "url(#cloud-soft)" }, g);
      const y = minY + h * f;
      const dur = 75 + i * 26;
      g.style.setProperty("--x0", `${(minX - 2.5).toFixed(2)}px`);
      g.style.setProperty("--y0", `${y.toFixed(2)}px`);
      g.style.setProperty("--x1", `${(minX + w + 2.5).toFixed(2)}px`);
      g.style.setProperty("--y1", `${(y + 0.85).toFixed(2)}px`);
      g.style.setProperty("--dur", `${dur}s`);
      g.style.animationDelay = `${(-dur * (0.2 + 0.28 * i)).toFixed(1)}s`;
    });

    for (let i = 0; i < 2; i++) {
      const flock = el("g", { class: "gull-flock" }, this.layers.sky);
      const offs = [[0, 0], [0.42, 0.18], [-0.36, 0.26]];
      offs.slice(0, 2 + i).forEach(([dx, dy], j) => {
        const p = el(
          "path",
          {
            d: `M ${dx - 0.16} ${dy} Q ${dx - 0.08} ${dy - 0.12} ${dx} ${dy} Q ${dx + 0.08} ${dy - 0.12} ${dx + 0.16} ${dy}`,
            class: "gull",
          },
          flock
        );
        p.style.animationDelay = `${j * 0.4}s`;
      });
      const y0 = minY + h * (0.16 + 0.55 * i);
      const dur = 420;
      const ltr = i === 0;
      flock.style.setProperty("--x0", `${(ltr ? minX - 1.5 : minX + w + 1.5).toFixed(2)}px`);
      flock.style.setProperty("--y0", `${y0.toFixed(2)}px`);
      flock.style.setProperty("--x1", `${(ltr ? minX + w + 1.5 : minX - 1.5).toFixed(2)}px`);
      flock.style.setProperty("--y1", `${(y0 + 0.55).toFixed(2)}px`);
      flock.style.setProperty("--dur", `${dur}s`);
      flock.style.animationDelay = `${(-dur * (0.72 + 0.5 * i)).toFixed(1)}s`;
    }

    // 3. Hand-drawn WebP hex tiles + fallback gradients + shine overlay + number tokens
    for (const tile of boardData.tiles) {
      const g = el("g", { class: "hexgroup" }, this.layers.hexes);
      const pts = hexCornerString(tile, 0.965);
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

      if (tile.number !== null) {
        this._drawNumberToken(tile);
      }
    }

    // 4. Authentic tabletop Catan harbors: two short wooden plank jetties at coastal vertices + cove ship medallion + colored sail badge
    for (const port of boardData.ports) {
      const [v1, v2] = port.vertex_ids.map((vid) => boardData.vertices[vid]);
      const pStyle = PORT_STYLE[port.port_type] || PORT_STYLE["3:1"];
      const hg = el("g", { class: "harbor-group" }, this.layers.harbors);

      // Outward unit normal from coastal edge midpoint toward water
      const mx = (v1.x + v2.x) / 2;
      const my = (v1.y + v2.y) / 2;
      let nx = port.x - mx;
      let ny = port.y - my;
      const nlen = Math.hypot(nx, ny) || 1;
      nx /= nlen;
      ny /= nlen;
      const angleDeg = (Math.atan2(ny, nx) * 180) / Math.PI;

      // Two short chunky wooden plank jetties extending out from v1 and v2 into the bay (real Catan board style)
      for (const v of [v1, v2]) {
        const jg = el(
          "g",
          { transform: `translate(${v.x.toFixed(4)}, ${v.y.toFixed(4)}) rotate(${angleDeg.toFixed(1)})` },
          hg
        );
        // Water foam shadow under jetty
        el("rect", { x: -0.02, y: -0.095, width: 0.30, height: 0.19, rx: 0.04, fill: "rgba(255,255,255,0.28)" }, jg);
        // Main wooden pier body
        el("rect", { x: -0.01, y: -0.075, width: 0.27, height: 0.15, rx: 0.025, fill: "#b5844c", stroke: "#5c3918", "stroke-width": 0.022 }, jg);
        // Wooden plank slat lines
        for (const px of [0.06, 0.13, 0.20]) {
          el("line", { x1: px, y1: -0.072, x2: px, y2: 0.072, stroke: "#6e461f", "stroke-width": 0.014 }, jg);
        }
        // Subtle coastal vertex indicator dot
        el("circle", { cx: 0, cy: 0, r: 0.055, fill: "#fff9e6", stroke: pStyle.bg, "stroke-width": 0.022 }, jg);
      }

      // Harbor cove position nestled neatly between the two jetties
      const hx = mx + nx * 0.56;
      const hy = my + ny * 0.56;

      // Soft sea-foam ripple ring under harbor ship
      el("circle", { cx: hx, cy: hy, r: 0.36, fill: "rgba(255,255,255,0.16)", stroke: "rgba(255,255,255,0.38)", "stroke-width": 0.018, "stroke-dasharray": "0.09 0.06" }, hg);
      // Warm emblem disc with terrain-colored trim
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

      // Crisp sail-style rate badge tucked cleanly on the outer side of the cove
      const rateY = hy + (hy < cy ? -0.37 : 0.37);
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

    // 5. Robber figurine (smooth CSS transform transition)
    this.robberEl = el("g", { id: "robber-piece" }, this.layers.robber);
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

    this._playBoardIntro();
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
    if (!this.layers.island || !this.layers.hexes || !this.isle) return;

    const anims = [];
    const timers = [];
    const run = (node, keyframes, opts) => {
      if (!node || typeof node.animate !== "function") return;
      node.style.transformBox = "fill-box";
      node.style.transformOrigin = "center";
      anims.push([node, node.animate(keyframes, { fill: "backwards", ...opts })]);
    };

    run(
      this.layers.island,
      [{ opacity: 0, transform: "scale(.86)" }, { opacity: 1, transform: "scale(1)" }],
      { duration: 480, easing: "cubic-bezier(.22,1,.36,1)" }
    );

    const HEX_START = 180;
    const RING_GAP = 160;
    let end = 0;
    this.board.tiles.forEach((tile, i) => {
      const g = this.layers.hexes.children[i];
      const ring = Math.round(Math.hypot(tile.x - this.isle.cx, tile.y - this.isle.cy) / HEX_W);
      const turn = (Math.atan2(tile.y - this.isle.cy, tile.x - this.isle.cx) / (2 * Math.PI) + 1) % 1;
      const delay = HEX_START + ring * RING_GAP + turn * 140;
      run(
        g,
        [
          { opacity: 0, transform: "translateY(-0.9px) scale(.62)" },
          { opacity: 1, transform: "translateY(0.03px) scale(1.03)", offset: 0.68 },
          { opacity: 1, transform: "none" },
        ],
        { duration: 380, delay, easing: "cubic-bezier(.3,.7,.4,1)" }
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
          { duration: 300, delay: delay + 210, easing: "ease-out" }
        );
      }
      end = Math.max(end, delay + 520);
    });

    [...this.layers.harbors.children].forEach((hg, i) => {
      run(
        hg,
        [{ opacity: 0, transform: "scale(.45)" }, { opacity: 1, transform: "scale(1)" }],
        { duration: 280, delay: Math.max(0, end - 220) + i * 35, easing: "cubic-bezier(.34,1.56,.64,1)" }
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
    timers.push(setTimeout(finish, end + 380));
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

  // ---------- Incremental Piece & Robber Updates ----------
  _updatePieces(game) {
    const { board, buildings, roads, robber_tile_id, players } = game;
    const colorByPlayer = {};
    for (const p of players) {
      colorByPlayer[p.player_id] = PLAYER_COLORS[p.color] || "#d94136";
    }

    // Roads: remove deleted, add new with pop animation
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

    // Clean white junction hub circles wherever 2+ roads meet at an unbuilt vertex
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

    // Buildings: settlement / city tinted white WebP with instant SVG fallback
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

    // Robber smooth positioning (offset slightly when tile has a number token so number stays readable)
    if (this.robberEl && robber_tile_id !== this.lastRobberTile) {
      const rtile = board.tiles[robber_tile_id];
      if (rtile) {
        const ox = rtile.number !== null ? 0.36 : 0;
        const oy = rtile.number !== null ? -0.14 : 0;
        this.robberEl.style.transform = `translate(${(rtile.x + ox).toFixed(4)}px, ${(rtile.y + oy).toFixed(4)}px)`;
        this.lastRobberTile = robber_tile_id;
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
        el("circle", { r: 0.32, fill: "transparent" }, g);
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectVertex(vid);
        });
      }
    } else if (activeTargets.type === "edge") {
      for (const eid of activeTargets.ids) {
        const edge = board.edges[eid];
        if (!edge) continue;
        const v1 = board.vertices[edge.vertex_ids[0]];
        const v2 = board.vertices[edge.vertex_ids[1]];
        const isPicked = pendingConfirm && pendingConfirm.targetId === eid;
        const g = el("g", { class: "legal-target" }, layer);
        el(
          "line",
          {
            x1: v1.x,
            y1: v1.y,
            x2: v2.x,
            y2: v2.y,
            stroke: isPicked ? "#0f6b5e" : "#ffe066",
            "stroke-width": isPicked ? 0.17 : 0.13,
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
            "stroke-width": 0.34,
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
      for (const tid of activeTargets.ids) {
        const tile = board.tiles[tid];
        if (!tile) continue;
        const isPicked = pendingConfirm && pendingConfirm.targetId === tid;
        const g = el("g", { class: `legal-target robber-tile-target ${isPicked ? "picked" : ""}` }, layer);
        // Translucent hex ring ONLY — never cover the center number token so players can read 6/8/etc.
        el(
          "polygon",
          {
            points: hexCornerString(tile, 0.93),
            fill: isPicked ? "rgba(15, 110, 98, 0.30)" : "rgba(210, 42, 34, 0.13)",
            stroke: isPicked ? "#4ce0c5" : "#ff6b5e",
            "stroke-width": isPicked ? 0.09 : 0.065,
            "stroke-dasharray": isPicked ? "none" : "0.18 0.09",
            class: "robber-hex-ring",
          },
          g
        );
        // Small non-obstructive pill tucked near bottom of hex (below the number token)
        const by = tile.y + 0.54;
        el(
          "rect",
          {
            x: (tile.x - 0.31).toFixed(4),
            y: (by - 0.12).toFixed(4),
            width: "0.62",
            height: "0.24",
            rx: "0.09",
            fill: isPicked ? "#0f6b5e" : "rgba(180, 34, 26, 0.88)",
            stroke: "#fff6df",
            "stroke-width": "0.024",
          },
          g
        );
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
          isPicked ? "已选中" : "移至此"
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectTile(tid);
        });
      }
    }
  }

  render(game, uiState) {
    if (!game || !game.board) return;
    this.lastGame = game;

    const sig = game.board.tiles.map((t) => `${t.terrain}:${t.number}`).join("|");
    if (sig !== this.boardSig) {
      this.boardSig = sig;
      this._initBoard(game.board);
    }

    this._updatePieces(game);
    this._renderHotspots(game, uiState);
  }
}
