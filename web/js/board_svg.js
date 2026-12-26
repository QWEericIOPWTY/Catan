/**
 * Tactile 2.5D-styled flat SVG pointy-top hex board renderer inspired by Catan Console/Mobile UI:
 * - Sunlit terrain gradients + custom vector terrain art inside each hex
 * - Decorative ocean islets & sailboats around the island
 * - Wooden dock piers + heraldic port shields with custom resource SVGs
 * - Embossed number tokens, bevelled roads/settlements/cities, and robber pawn
 * - Pan/zoom (mouse drag, wheel, touch drag, 2-finger pinch)
 */

import { NUMBER_PIPS, PLAYER_COLORS, TERRAIN_META } from "./theme.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const HEX_SCALE = 76;

function el(tag, attrs = {}, text = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = text;
  return node;
}

function buildDefs() {
  const defs = el("defs");

  for (const [terrain, meta] of Object.entries(TERRAIN_META)) {
    const grad = el("linearGradient", {
      id: `grad-${terrain}`,
      x1: "0%", y1: "0%", x2: "0%", y2: "100%",
    });
    grad.appendChild(el("stop", { offset: "0%", "stop-color": meta.fillTop }));
    grad.appendChild(el("stop", { offset: "100%", "stop-color": meta.fillBot }));
    defs.appendChild(grad);
  }

  // Soft drop shadow for tokens, buildings, and robber
  const shadow = el("filter", { id: "piece-shadow", x: "-30%", y: "-30%", width: "160%", height: "160%" });
  shadow.appendChild(el("feDropShadow", { dx: "0", dy: "3", stdDeviation: "2.5", "flood-color": "#1a130b", "flood-opacity": "0.38" }));
  defs.appendChild(shadow);

  const softShadow = el("filter", { id: "island-shadow", x: "-15%", y: "-15%", width: "130%", height: "130%" });
  softShadow.appendChild(el("feDropShadow", { dx: "0", dy: "10", stdDeviation: "10", "flood-color": "#0d2840", "flood-opacity": "0.45" }));
  defs.appendChild(softShadow);

  return defs;
}

/** Build custom vector terrain art positioned inside a hex tile (centered at cx, cy). */
function buildTerrainArt(terrain, cx, cy) {
  const g = el("g", { transform: `translate(${cx.toFixed(1)}, ${(cy + 26).toFixed(1)})` });

  if (terrain === "hills") {
    // Stacked clay bricks
    g.appendChild(el("rect", { x: -18, y: -1, width: 17, height: 9, rx: 1.5, fill: "#a63b1e", stroke: "#5c1b0a", "stroke-width": 1.3 }));
    g.appendChild(el("rect", { x: 1, y: -1, width: 17, height: 9, rx: 1.5, fill: "#bf4c2a", stroke: "#5c1b0a", "stroke-width": 1.3 }));
    g.appendChild(el("rect", { x: -9, y: -10, width: 18, height: 9, rx: 1.5, fill: "#da643e", stroke: "#5c1b0a", "stroke-width": 1.3 }));
  } else if (terrain === "forest") {
    // Stacked timber logs + pine accents
    g.appendChild(el("polygon", { points: "-24,6 -17,-9 -10,6", fill: "#1d4f25", opacity: 0.7 }));
    g.appendChild(el("polygon", { points: "10,6 17,-9 24,6", fill: "#1d4f25", opacity: 0.7 }));
    g.appendChild(el("rect", { x: -16, y: -1, width: 28, height: 8, rx: 3, fill: "#7a4a24", stroke: "#3f220c", "stroke-width": 1.3 }));
    g.appendChild(el("circle", { cx: 10, cy: 3, r: 3.6, fill: "#dfb17c", stroke: "#3f220c", "stroke-width": 1.1 }));
    g.appendChild(el("rect", { x: -12, y: -9, width: 26, height: 8, rx: 3, fill: "#945b2f", stroke: "#3f220c", "stroke-width": 1.3 }));
    g.appendChild(el("circle", { cx: 12, cy: -5, r: 3.6, fill: "#ecc491", stroke: "#3f220c", "stroke-width": 1.1 }));
  } else if (terrain === "pasture") {
    // Stylized fluffy sheep
    g.appendChild(el("line", { x1: -7, y1: 5, x2: -7, y2: 11, stroke: "#473c31", "stroke-width": 2.2, "stroke-linecap": "round" }));
    g.appendChild(el("line", { x1: 5, y1: 5, x2: 5, y2: 11, stroke: "#473c31", "stroke-width": 2.2, "stroke-linecap": "round" }));
    g.appendChild(el("circle", { cx: -7, cy: -1, r: 6.5, fill: "#fbf8ee", stroke: "#b7b099", "stroke-width": 1.1 }));
    g.appendChild(el("circle", { cx: 3, cy: -1, r: 6.5, fill: "#fbf8ee", stroke: "#b7b099", "stroke-width": 1.1 }));
    g.appendChild(el("circle", { cx: -2, cy: -5, r: 6.5, fill: "#ffffff", stroke: "#b7b099", "stroke-width": 1.1 }));
    g.appendChild(el("ellipse", { cx: 11, cy: -2, rx: 4.5, ry: 3.4, fill: "#4f4338" }));
    g.appendChild(el("circle", { cx: 12.5, cy: -2.8, r: 0.9, fill: "#fff" }));
  } else if (terrain === "fields") {
    // Crossed golden wheat stalks
    const stalk = el("g", { stroke: "#7a510c", "stroke-width": 1.2, fill: "#fde073" });
    stalk.appendChild(el("line", { x1: 0, y1: 11, x2: 0, y2: -13, stroke: "#8a5c10", "stroke-width": 2.2 }));
    stalk.appendChild(el("ellipse", { cx: -5, cy: 3, rx: 4.2, ry: 2.2, transform: "rotate(-35 -5 3)" }));
    stalk.appendChild(el("ellipse", { cx: 5, cy: 3, rx: 4.2, ry: 2.2, transform: "rotate(35 5 3)" }));
    stalk.appendChild(el("ellipse", { cx: -5, cy: -4, rx: 4.2, ry: 2.2, transform: "rotate(-35 -5 -4)" }));
    stalk.appendChild(el("ellipse", { cx: 5, cy: -4, rx: 4.2, ry: 2.2, transform: "rotate(35 5 -4)" }));
    stalk.appendChild(el("ellipse", { cx: 0, cy: -11, rx: 2.6, ry: 4.2 }));
    g.appendChild(stalk);
  } else if (terrain === "mountains") {
    // Faceted rocky mountain peak
    g.appendChild(el("polygon", { points: "-20,9 -8,-11 6,9", fill: "#5a606b", stroke: "#31353d", "stroke-width": 1.3, "stroke-linejoin": "round" }));
    g.appendChild(el("polygon", { points: "-4,9 9,-13 21,9", fill: "#6e7685", stroke: "#31353d", "stroke-width": 1.3, "stroke-linejoin": "round" }));
    g.appendChild(el("polygon", { points: "4,-4 9,-13 14,-4 9,-6", fill: "#e6ebf2" }));
  } else {
    // Desert dunes
    g.appendChild(el("path", { d: "M -28,6 Q -10,-6 6,5 T 28,2", fill: "none", stroke: "#b79962", "stroke-width": 2.4, "stroke-linecap": "round" }));
    g.appendChild(el("path", { d: "M -20,13 Q 0,4 20,12", fill: "none", stroke: "#c4a76e", "stroke-width": 2, "stroke-linecap": "round" }));
  }
  return g;
}

/** Mini resource emblem inside 2:1 port shield. */
function buildPortMiniIcon(portType) {
  const g = el("g", { transform: "translate(0, -6) scale(0.42)" });
  if (portType === "brick") {
    g.appendChild(el("rect", { x: -16, y: -2, width: 15, height: 9, rx: 1.5, fill: "#b94426", stroke: "#5c1b0a", "stroke-width": 2 }));
    g.appendChild(el("rect", { x: 1, y: -2, width: 15, height: 9, rx: 1.5, fill: "#d9603b", stroke: "#5c1b0a", "stroke-width": 2 }));
    g.appendChild(el("rect", { x: -8, y: -11, width: 16, height: 9, rx: 1.5, fill: "#e3744f", stroke: "#5c1b0a", "stroke-width": 2 }));
  } else if (portType === "wood") {
    g.appendChild(el("rect", { x: -16, y: -2, width: 30, height: 9, rx: 4, fill: "#7a4a24", stroke: "#3f220c", "stroke-width": 2 }));
    g.appendChild(el("rect", { x: -12, y: -11, width: 26, height: 9, rx: 4, fill: "#9b6032", stroke: "#3f220c", "stroke-width": 2 }));
  } else if (portType === "sheep") {
    g.appendChild(el("circle", { cx: -5, cy: -1, r: 8, fill: "#fff", stroke: "#99917e", "stroke-width": 1.8 }));
    g.appendChild(el("circle", { cx: 5, cy: -1, r: 8, fill: "#fff", stroke: "#99917e", "stroke-width": 1.8 }));
    g.appendChild(el("circle", { cx: 13, cy: -2, r: 5, fill: "#4f4338" }));
  } else if (portType === "wheat") {
    g.appendChild(el("line", { x1: 0, y1: 11, x2: 0, y2: -14, stroke: "#8a5c10", "stroke-width": 3.5 }));
    g.appendChild(el("ellipse", { cx: -6, cy: -2, rx: 5, ry: 2.8, fill: "#f4ce63", stroke: "#7a510c", "stroke-width": 1.6 }));
    g.appendChild(el("ellipse", { cx: 6, cy: -2, rx: 5, ry: 2.8, fill: "#f4ce63", stroke: "#7a510c", "stroke-width": 1.6 }));
  } else if (portType === "ore") {
    g.appendChild(el("polygon", { points: "-18,9 -4,-13 14,9", fill: "#6e7685", stroke: "#31353d", "stroke-width": 2.2 }));
    g.appendChild(el("polygon", { points: "-8,-5 -4,-13 2,-5", fill: "#e6ebf2" }));
  }
  return g;
}

/** Decorative background islets & tiny sailboats matching Fig 1 ocean ambience. */
function buildOceanDecor() {
  const g = el("g", { class: "layer-ocean-decor", opacity: 0.78 });
  // Top-left small islet
  g.appendChild(el("path", { d: "M -340,-260 Q -305,-295 -270,-265 Q -260,-230 -305,-220 Q -345,-225 -340,-260 Z", fill: "#d8c49a", stroke: "#b7a277", "stroke-width": 2 }));
  g.appendChild(el("path", { d: "M -325,-256 Q -304,-276 -284,-258 Q -286,-238 -310,-236 Z", fill: "#7ca355" }));
  // Bottom-right cove islet
  g.appendChild(el("path", { d: "M 305,215 Q 355,195 375,240 Q 368,295 320,285 Q 290,260 305,215 Z", fill: "#d8c49a", stroke: "#b7a277", "stroke-width": 2 }));
  g.appendChild(el("path", { d: "M 320,225 Q 350,215 360,248 Q 345,274 322,265 Z", fill: "#7ca355" }));
  // Tiny sailboats
  for (const [bx, by] of [[-260, 195], [275, -210], [320, 45]]) {
    const boat = el("g", { transform: `translate(${bx}, ${by})` });
    boat.appendChild(el("path", { d: "M -8,4 L 8,4 L 5,8 L -5,8 Z", fill: "#7a4924" }));
    boat.appendChild(el("polygon", { points: "0,-9 7,3 0,3", fill: "#fff8e7" }));
    g.appendChild(boat);
  }
  return g;
}

export class BoardView {
  constructor(svgEl, viewportEl, callbacks) {
    this.svg = svgEl;
    this.viewport = viewportEl;
    this.callbacks = callbacks;

    this.scale = 1.0;
    this.tx = 0;
    this.ty = 0;

    this.svg.appendChild(buildDefs());
    this.rootGroup = el("g", { id: "board-transform-root" });
    this.svg.appendChild(this.rootGroup);
    this._initPanZoom();
  }

  _applyTransform() {
    this.rootGroup.setAttribute(
      "transform",
      `translate(${this.tx.toFixed(1)}, ${this.ty.toFixed(1)}) scale(${this.scale.toFixed(3)})`
    );
  }

  zoomIn() { this.scale = Math.min(2.6, this.scale * 1.2); this._applyTransform(); }
  zoomOut() { this.scale = Math.max(0.65, this.scale / 1.2); this._applyTransform(); }
  resetView() { this.scale = 1.0; this.tx = 0; this.ty = 0; this._applyTransform(); }

  _initPanZoom() {
    let dragging = false;
    let startX = 0, startY = 0, origTx = 0, origTy = 0;
    let pinchDist = 0, origScale = 1;

    const getSvgScale = () => {
      const rect = this.svg.getBoundingClientRect();
      return rect.width > 0 ? 920 / rect.width : 1;
    };

    this.viewport.addEventListener("wheel", (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
      this.scale = Math.max(0.65, Math.min(2.6, this.scale * factor));
      this._applyTransform();
    }, { passive: false });

    this.viewport.addEventListener("pointerdown", (e) => {
      if (e.target.closest(".legal-target")) return;
      dragging = true;
      startX = e.clientX; startY = e.clientY;
      origTx = this.tx; origTy = this.ty;
    });

    window.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const ratio = getSvgScale();
      this.tx = origTx + (e.clientX - startX) * ratio;
      this.ty = origTy + (e.clientY - startY) * ratio;
      this._applyTransform();
    });

    window.addEventListener("pointerup", () => { dragging = false; });

    this.viewport.addEventListener("touchstart", (e) => {
      if (e.touches.length === 2) {
        dragging = false;
        pinchDist = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY
        );
        origScale = this.scale;
      }
    }, { passive: true });

    this.viewport.addEventListener("touchmove", (e) => {
      if (e.touches.length === 2 && pinchDist > 0) {
        e.preventDefault();
        const dist = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY
        );
        this.scale = Math.max(0.65, Math.min(2.6, origScale * (dist / pinchDist)));
        this._applyTransform();
      }
    }, { passive: false });
  }

  render(game, uiState) {
    if (!game || !game.board) return;
    const { board, buildings, roads, robber_tile_id, players } = game;
    const colorByPlayer = {};
    for (const p of players) {
      colorByPlayer[p.player_id] = PLAYER_COLORS[p.color] || "#d94136";
    }

    const root = this.rootGroup;
    while (root.firstChild) root.removeChild(root.firstChild);

    // 0. Ocean islets & sailboats
    root.appendChild(buildOceanDecor());

    // 1. Coastal beach halo & island drop-shadow
    const sandLayer = el("g", { class: "layer-sand", filter: "url(#island-shadow)" });
    for (const tile of board.tiles) {
      const pts = tile.vertex_ids
        .map((vid) => {
          const v = board.vertices[vid];
          return `${(v.x * HEX_SCALE).toFixed(1)},${(v.y * HEX_SCALE).toFixed(1)}`;
        })
        .join(" ");
      sandLayer.appendChild(
        el("polygon", {
          points: pts,
          fill: "#ead7b0",
          stroke: "#ead7b0",
          "stroke-width": 28,
          "stroke-linejoin": "round",
        })
      );
    }
    root.appendChild(sandLayer);

    // 2. Wooden dock piers & heraldic port shields
    const portLayer = el("g", { class: "layer-ports" });
    for (const port of board.ports) {
      const px = port.x * HEX_SCALE;
      const py = port.y * HEX_SCALE;
      for (const vid of port.vertex_ids) {
        const v = board.vertices[vid];
        portLayer.appendChild(
          el("line", {
            x1: px, y1: py,
            x2: v.x * HEX_SCALE, y2: v.y * HEX_SCALE,
            stroke: "#613a1c", "stroke-width": 9, "stroke-linecap": "round",
          })
        );
        portLayer.appendChild(
          el("line", {
            x1: px, y1: py,
            x2: v.x * HEX_SCALE, y2: v.y * HEX_SCALE,
            stroke: "#9e6637", "stroke-width": 5.5, "stroke-linecap": "round",
          })
        );
      }
      const badge = el("g", {
        transform: `translate(${px.toFixed(1)}, ${py.toFixed(1)})`,
        filter: "url(#piece-shadow)",
      });
      // Heraldic shield shape matching Fig 1/2
      badge.appendChild(
        el("path", {
          d: "M -21,-19 L 21,-19 L 21,6 Q 21,17 0,22 Q -21,17 -21,6 Z",
          fill: "#f9f3e2",
          stroke: "#b89c6a",
          "stroke-width": 2,
        })
      );
      if (port.port_type === "3:1") {
        badge.appendChild(
          el("text", {
            x: 0, y: 5, "text-anchor": "middle", "font-size": 15, "font-weight": 900, fill: "#2c241b",
          }, "3:1")
        );
      } else {
        badge.appendChild(buildPortMiniIcon(port.port_type));
        badge.appendChild(
          el("text", {
            x: 0, y: 14, "text-anchor": "middle", "font-size": 11.5, "font-weight": 900, fill: "#2c241b",
          }, "2:1")
        );
      }
      portLayer.appendChild(badge);
    }
    root.appendChild(portLayer);

    // 3. Bevelled hex tiles + custom terrain art + embossed number tokens
    const tileLayer = el("g", { class: "layer-tiles" });
    for (const tile of board.tiles) {
      const pts = tile.vertex_ids
        .map((vid) => {
          const v = board.vertices[vid];
          return `${(v.x * HEX_SCALE).toFixed(1)},${(v.y * HEX_SCALE).toFixed(1)}`;
        })
        .join(" ");

      const g = el("g");
      g.appendChild(
        el("polygon", {
          points: pts,
          fill: `url(#grad-${tile.terrain})`,
          stroke: "#f6e8c8",
          "stroke-width": 4.2,
          "stroke-linejoin": "round",
        })
      );

      const cx = tile.x * HEX_SCALE;
      const cy = tile.y * HEX_SCALE;
      g.appendChild(buildTerrainArt(tile.terrain, cx, cy));

      if (tile.number !== null) {
        const isRed = tile.number === 6 || tile.number === 8;
        const tok = el("g", {
          transform: `translate(${cx.toFixed(1)}, ${(cy - 12).toFixed(1)})`,
          filter: "url(#piece-shadow)",
        });
        tok.appendChild(
          el("circle", {
            r: 21,
            fill: "#fbf5e6",
            stroke: isRed ? "#c92a2a" : "#cbb382",
            "stroke-width": isRed ? 2.4 : 1.8,
          })
        );
        tok.appendChild(
          el("text", {
            x: 0, y: 4, "text-anchor": "middle", "font-size": 18, "font-weight": 900,
            fill: isRed ? "#c92a2a" : "#2c241b",
          }, String(tile.number))
        );
        const pips = NUMBER_PIPS[tile.number] || 0;
        if (pips > 0) {
          tok.appendChild(
            el("text", {
              x: 0, y: 15, "text-anchor": "middle", "font-size": 10, "letter-spacing": 1,
              fill: isRed ? "#c92a2a" : "#6b5a42",
            }, "•".repeat(pips))
          );
        }
        g.appendChild(tok);
      }
      tileLayer.appendChild(g);
    }
    root.appendChild(tileLayer);

    // 4. Placed 2.5D roads
    const roadLayer = el("g", { class: "layer-roads", filter: "url(#piece-shadow)" });
    for (const [eidStr, owner] of Object.entries(roads)) {
      const edge = board.edges[Number(eidStr)];
      if (!edge) continue;
      const v1 = board.vertices[edge.vertex_ids[0]];
      const v2 = board.vertices[edge.vertex_ids[1]];
      const x1 = v1.x * HEX_SCALE, y1 = v1.y * HEX_SCALE;
      const x2 = v2.x * HEX_SCALE, y2 = v2.y * HEX_SCALE;
      roadLayer.appendChild(el("line", { x1, y1, x2, y2, stroke: "#fffdf7", "stroke-width": 13.5, "stroke-linecap": "round" }));
      roadLayer.appendChild(el("line", { x1, y1, x2, y2, stroke: colorByPlayer[owner] || "#333", "stroke-width": 9, "stroke-linecap": "round" }));
      roadLayer.appendChild(el("line", { x1, y1: y1 - 1.5, x2, y2: y2 - 1.5, stroke: "#ffffff", opacity: 0.25, "stroke-width": 2.5, "stroke-linecap": "round" }));
    }
    root.appendChild(roadLayer);

    // 5. Placed 2.5D settlements & cities
    const bldLayer = el("g", { class: "layer-buildings", filter: "url(#piece-shadow)" });
    for (const [vidStr, b] of Object.entries(buildings)) {
      const v = board.vertices[Number(vidStr)];
      if (!v) continue;
      const vx = v.x * HEX_SCALE, vy = v.y * HEX_SCALE;
      const fill = colorByPlayer[b.player_id] || "#333";
      const g = el("g", { transform: `translate(${vx.toFixed(1)}, ${vy.toFixed(1)})` });
      if (b.type === "settlement") {
        g.appendChild(el("polygon", { points: "0,-16 14,-5 14,12 -14,12 -14,-5", fill, stroke: "#fffdf7", "stroke-width": 2.6, "stroke-linejoin": "round" }));
        g.appendChild(el("polygon", { points: "0,-16 14,-5 0,-5", fill: "#ffffff", opacity: 0.22 }));
      } else {
        g.appendChild(el("polygon", { points: "-17,13 -17,-4 -6,-4 -6,-17 6,-24 17,-17 17,13", fill, stroke: "#ffe699", "stroke-width": 2.8, "stroke-linejoin": "round" }));
        g.appendChild(el("polygon", { points: "6,-24 17,-17 17,13 6,13", fill: "#000000", opacity: 0.16 }));
      }
      bldLayer.appendChild(g);
    }
    root.appendChild(bldLayer);

    // 6. Robber pawn
    const robberTile = board.tiles[robber_tile_id];
    if (robberTile) {
      const rx = robberTile.x * HEX_SCALE + 26;
      const ry = robberTile.y * HEX_SCALE - 10;
      const rg = el("g", { transform: `translate(${rx.toFixed(1)}, ${ry.toFixed(1)})`, filter: "url(#piece-shadow)" });
      rg.appendChild(el("ellipse", { cx: 0, cy: 15, rx: 12, ry: 5, fill: "rgba(0,0,0,0.38)" }));
      rg.appendChild(el("path", { d: "M -9,14 L -5,-4 L 5,-4 L 9,14 Z", fill: "#2b2725", stroke: "#f8f2e1", "stroke-width": 2 }));
      rg.appendChild(el("circle", { cx: 0, cy: -10, r: 7.5, fill: "#2b2725", stroke: "#f8f2e1", "stroke-width": 2 }));
      root.appendChild(rg);
    }

    // 7. Interactive legal targets
    const legalLayer = el("g", { class: "layer-legal" });
    const { activeTargets, pendingConfirm } = uiState;

    if (activeTargets.type === "vertex") {
      for (const vid of activeTargets.ids) {
        const v = board.vertices[vid];
        const isPicked = pendingConfirm && pendingConfirm.targetId === vid;
        const g = el("g", {
          class: "legal-target",
          transform: `translate(${(v.x * HEX_SCALE).toFixed(1)}, ${(v.y * HEX_SCALE).toFixed(1)})`,
        });
        g.appendChild(
          el("circle", {
            r: isPicked ? 20 : 15,
            fill: isPicked ? "#0f6b5e" : "rgba(248, 215, 118, 0.92)",
            stroke: "#ffffff",
            "stroke-width": 3,
            class: "legal-pulse",
          })
        );
        g.appendChild(el("circle", { r: 24, fill: "transparent" }));
        g.addEventListener("click", (ev) => { ev.stopPropagation(); this.callbacks.onSelectVertex(vid); });
        legalLayer.appendChild(g);
      }
    } else if (activeTargets.type === "edge") {
      for (const eid of activeTargets.ids) {
        const edge = board.edges[eid];
        const v1 = board.vertices[edge.vertex_ids[0]];
        const v2 = board.vertices[edge.vertex_ids[1]];
        const isPicked = pendingConfirm && pendingConfirm.targetId === eid;
        const g = el("g", { class: "legal-target" });
        g.appendChild(
          el("line", {
            x1: v1.x * HEX_SCALE, y1: v1.y * HEX_SCALE,
            x2: v2.x * HEX_SCALE, y2: v2.y * HEX_SCALE,
            stroke: isPicked ? "#0f6b5e" : "#ffe066",
            "stroke-width": isPicked ? 13 : 10,
            "stroke-linecap": "round",
            class: "legal-pulse",
          })
        );
        g.appendChild(
          el("line", {
            x1: v1.x * HEX_SCALE, y1: v1.y * HEX_SCALE,
            x2: v2.x * HEX_SCALE, y2: v2.y * HEX_SCALE,
            stroke: "transparent", "stroke-width": 26, "stroke-linecap": "round",
          })
        );
        g.addEventListener("click", (ev) => { ev.stopPropagation(); this.callbacks.onSelectEdge(eid); });
        legalLayer.appendChild(g);
      }
    } else if (activeTargets.type === "tile") {
      for (const tid of activeTargets.ids) {
        const tile = board.tiles[tid];
        const isPicked = pendingConfirm && pendingConfirm.targetId === tid;
        const g = el("g", {
          class: "legal-target",
          transform: `translate(${(tile.x * HEX_SCALE).toFixed(1)}, ${(tile.y * HEX_SCALE).toFixed(1)})`,
        });
        g.appendChild(
          el("circle", {
            r: isPicked ? 34 : 28,
            fill: isPicked ? "rgba(15, 107, 94, 0.78)" : "rgba(196, 48, 38, 0.55)",
            stroke: "#fff8e7", "stroke-width": 3, class: "legal-pulse",
          })
        );
        g.appendChild(el("text", { x: 0, y: 6, "text-anchor": "middle", "font-size": 15, fill: "#fff", "font-weight": 900 }, "强盗"));
        g.addEventListener("click", (ev) => { ev.stopPropagation(); this.callbacks.onSelectTile(tid); });
        legalLayer.appendChild(g);
      }
    }

    root.appendChild(legalLayer);
    this._applyTransform();
  }
}
