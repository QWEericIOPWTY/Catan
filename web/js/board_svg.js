/**
 * Flat SVG pointy-top hex board renderer with pan/zoom and mobile-friendly hit targets.
 */

import { NUMBER_PIPS, PLAYER_COLORS, RESOURCE_META, TERRAIN_META } from "./theme.js";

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

export class BoardView {
  constructor(svgEl, viewportEl, callbacks) {
    this.svg = svgEl;
    this.viewport = viewportEl;
    this.callbacks = callbacks; // { onSelectVertex, onSelectEdge, onSelectTile }

    this.scale = 1.0;
    this.tx = 0;
    this.ty = 0;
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

  zoomIn() {
    this.scale = Math.min(2.6, this.scale * 1.2);
    this._applyTransform();
  }

  zoomOut() {
    this.scale = Math.max(0.65, this.scale / 1.2);
    this._applyTransform();
  }

  resetView() {
    this.scale = 1.0;
    this.tx = 0;
    this.ty = 0;
    this._applyTransform();
  }

  _initPanZoom() {
    let dragging = false;
    let startX = 0;
    let startY = 0;
    let origTx = 0;
    let origTy = 0;
    let pinchDist = 0;
    let origScale = 1;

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
      startX = e.clientX;
      startY = e.clientY;
      origTx = this.tx;
      origTy = this.ty;
    });

    window.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const ratio = getSvgScale();
      this.tx = origTx + (e.clientX - startX) * ratio;
      this.ty = origTy + (e.clientY - startY) * ratio;
      this._applyTransform();
    });

    window.addEventListener("pointerup", () => {
      dragging = false;
    });

    // Two-finger pinch zoom for mobile/iPad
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

    // 1. Coastal sand border behind island
    const sandLayer = el("g", { class: "layer-sand" });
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
          "stroke-width": 26,
          "stroke-linejoin": "round",
        })
      );
    }
    root.appendChild(sandLayer);

    // 2. Ports & wooden piers
    const portLayer = el("g", { class: "layer-ports" });
    for (const port of board.ports) {
      const px = port.x * HEX_SCALE;
      const py = port.y * HEX_SCALE;
      for (const vid of port.vertex_ids) {
        const v = board.vertices[vid];
        portLayer.appendChild(
          el("line", {
            x1: px,
            y1: py,
            x2: v.x * HEX_SCALE,
            y2: v.y * HEX_SCALE,
            stroke: "#8d5b34",
            "stroke-width": 7,
            "stroke-linecap": "round",
          })
        );
      }
      const badge = el("g", { transform: `translate(${px.toFixed(1)}, ${py.toFixed(1)})` });
      badge.appendChild(
        el("rect", {
          x: -25,
          y: -17,
          width: 50,
          height: 34,
          rx: 10,
          fill: "#f8f2e1",
          stroke: "#8d5b34",
          "stroke-width": 2.2,
        })
      );
      if (port.port_type === "3:1") {
        badge.appendChild(
          el("text", {
            x: 0,
            y: 5,
            "text-anchor": "middle",
            "font-size": 14,
            "font-weight": 900,
            fill: "#2c241b",
          }, "3:1")
        );
      } else {
        const meta = RESOURCE_META[port.port_type];
        badge.appendChild(
          el("text", { x: 0, y: -1, "text-anchor": "middle", "font-size": 13 }, meta ? meta.icon : "")
        );
        badge.appendChild(
          el("text", {
            x: 0,
            y: 13,
            "text-anchor": "middle",
            "font-size": 11,
            "font-weight": 900,
            fill: "#2c241b",
          }, "2:1")
        );
      }
      portLayer.appendChild(badge);
    }
    root.appendChild(portLayer);

    // 3. Flat hex tiles + icons + number tokens
    const tileLayer = el("g", { class: "layer-tiles" });
    for (const tile of board.tiles) {
      const meta = TERRAIN_META[tile.terrain] || TERRAIN_META.desert;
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
          fill: meta.fill,
          stroke: "#f4e7c8",
          "stroke-width": 4,
          "stroke-linejoin": "round",
        })
      );

      const cx = tile.x * HEX_SCALE;
      const cy = tile.y * HEX_SCALE;

      // Subtle centered resource icon (lower part of hex, Fig 5 style)
      g.appendChild(
        el("text", {
          x: cx,
          y: cy + 32,
          "text-anchor": "middle",
          "font-size": 24,
          opacity: 0.92,
        }, meta.icon)
      );

      // Number token circle + probability pips
      if (tile.number !== null) {
        const isRed = tile.number === 6 || tile.number === 8;
        const tok = el("g", { transform: `translate(${cx.toFixed(1)}, ${(cy - 8).toFixed(1)})` });
        tok.appendChild(
          el("circle", {
            r: 22,
            fill: "#f9f3e3",
            stroke: isRed ? "#c92a2a" : "#b8a378",
            "stroke-width": isRed ? 2.5 : 2,
          })
        );
        tok.appendChild(
          el("text", {
            x: 0,
            y: 4,
            "text-anchor": "middle",
            "font-size": 18,
            "font-weight": 900,
            fill: isRed ? "#c92a2a" : "#2c241b",
          }, String(tile.number))
        );
        const pips = NUMBER_PIPS[tile.number] || 0;
        if (pips > 0) {
          tok.appendChild(
            el("text", {
              x: 0,
              y: 15,
              "text-anchor": "middle",
              "font-size": 10,
              "letter-spacing": 1,
              fill: isRed ? "#c92a2a" : "#5c4f3b",
            }, "•".repeat(pips))
          );
        }
        g.appendChild(tok);
      }
      tileLayer.appendChild(g);
    }
    root.appendChild(tileLayer);

    // 4. Placed roads
    const roadLayer = el("g", { class: "layer-roads" });
    for (const [eidStr, owner] of Object.entries(roads)) {
      const edge = board.edges[Number(eidStr)];
      if (!edge) continue;
      const v1 = board.vertices[edge.vertex_ids[0]];
      const v2 = board.vertices[edge.vertex_ids[1]];
      const x1 = v1.x * HEX_SCALE;
      const y1 = v1.y * HEX_SCALE;
      const x2 = v2.x * HEX_SCALE;
      const y2 = v2.y * HEX_SCALE;
      roadLayer.appendChild(
        el("line", {
          x1, y1, x2, y2,
          stroke: "#ffffff",
          "stroke-width": 13,
          "stroke-linecap": "round",
        })
      );
      roadLayer.appendChild(
        el("line", {
          x1, y1, x2, y2,
          stroke: colorByPlayer[owner] || "#333",
          "stroke-width": 8.5,
          "stroke-linecap": "round",
        })
      );
    }
    root.appendChild(roadLayer);

    // 5. Placed settlements & cities
    const bldLayer = el("g", { class: "layer-buildings" });
    for (const [vidStr, b] of Object.entries(buildings)) {
      const v = board.vertices[Number(vidStr)];
      if (!v) continue;
      const vx = v.x * HEX_SCALE;
      const vy = v.y * HEX_SCALE;
      const fill = colorByPlayer[b.player_id] || "#333";
      const g = el("g", { transform: `translate(${vx.toFixed(1)}, ${vy.toFixed(1)})` });
      if (b.type === "settlement") {
        g.appendChild(
          el("polygon", {
            points: "0,-15 13,-4 13,12 -13,12 -13,-4",
            fill,
            stroke: "#ffffff",
            "stroke-width": 2.8,
            "stroke-linejoin": "round",
          })
        );
      } else {
        // City silhouette (tall tower + lower wing)
        g.appendChild(
          el("polygon", {
            points: "-16,13 -16,-5 -6,-5 -6,-17 6,-23 16,-17 16,13",
            fill,
            stroke: "#ffe89e",
            "stroke-width": 3,
            "stroke-linejoin": "round",
          })
        );
      }
      bldLayer.appendChild(g);
    }
    root.appendChild(bldLayer);

    // 6. Robber pawn
    const robberTile = board.tiles[robber_tile_id];
    if (robberTile) {
      const rx = robberTile.x * HEX_SCALE + 26;
      const ry = robberTile.y * HEX_SCALE - 10;
      const rg = el("g", { transform: `translate(${rx.toFixed(1)}, ${ry.toFixed(1)})` });
      rg.appendChild(el("ellipse", { cx: 0, cy: 14, rx: 12, ry: 5, fill: "rgba(0,0,0,0.35)" }));
      rg.appendChild(el("path", { d: "M -9,13 L -5,-4 L 5,-4 L 9,13 Z", fill: "#262322", stroke: "#f8f2e1", "stroke-width": 2 }));
      rg.appendChild(el("circle", { cx: 0, cy: -10, r: 7.5, fill: "#262322", stroke: "#f8f2e1", "stroke-width": 2 }));
      root.appendChild(rg);
    }

    // 7. Interactive legal target overlay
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
            r: isPicked ? 20 : 16,
            fill: isPicked ? "#0f6b5e" : "rgba(244, 211, 126, 0.9)",
            stroke: "#ffffff",
            "stroke-width": 3,
            class: "legal-pulse",
          })
        );
        g.appendChild(
          el("circle", { r: 24, fill: "transparent" }) // generous touch target
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectVertex(vid);
        });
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
            x1: v1.x * HEX_SCALE,
            y1: v1.y * HEX_SCALE,
            x2: v2.x * HEX_SCALE,
            y2: v2.y * HEX_SCALE,
            stroke: isPicked ? "#0f6b5e" : "#ffe066",
            "stroke-width": isPicked ? 13 : 10,
            "stroke-linecap": "round",
            class: "legal-pulse",
          })
        );
        g.appendChild(
          el("line", {
            x1: v1.x * HEX_SCALE,
            y1: v1.y * HEX_SCALE,
            x2: v2.x * HEX_SCALE,
            y2: v2.y * HEX_SCALE,
            stroke: "transparent",
            "stroke-width": 26,
            "stroke-linecap": "round",
          })
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectEdge(eid);
        });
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
            fill: isPicked ? "rgba(15, 107, 94, 0.72)" : "rgba(201, 42, 42, 0.45)",
            stroke: "#fff",
            "stroke-width": 3,
            class: "legal-pulse",
          })
        );
        g.appendChild(
          el("text", { x: 0, y: 6, "text-anchor": "middle", "font-size": 16, fill: "#fff", "font-weight": 900 }, "劫")
        );
        g.addEventListener("click", (ev) => {
          ev.stopPropagation();
          this.callbacks.onSelectTile(tid);
        });
        legalLayer.appendChild(g);
      }
    }

    root.appendChild(legalLayer);
    this._applyTransform();
  }
}
