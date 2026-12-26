/**
 * Decoupled theme, labels, colors, and resource metadata.
 * Uses custom SVG artwork from icons.js for cohesive tabletop styling.
 */

import { RESOURCE_SVG } from "./icons.js";

export const RESOURCES = ["brick", "wood", "sheep", "wheat", "ore"];

export const RESOURCE_META = {
  brick: { label: "砖块", svg: RESOURCE_SVG.brick, color: "#c86442" },
  wood:  { label: "木材", svg: RESOURCE_SVG.wood,  color: "#3a7d44" },
  sheep: { label: "羊毛", svg: RESOURCE_SVG.sheep, color: "#97b848" },
  wheat: { label: "小麦", svg: RESOURCE_SVG.wheat, color: "#e5b749" },
  ore:   { label: "矿石", svg: RESOURCE_SVG.ore,   color: "#7f8691" },
};

export const TERRAIN_META = {
  hills:     { label: "丘陵", fillTop: "#dd7752", fillBot: "#b84e2e", stroke: "#8f391e" },
  forest:    { label: "森林", fillTop: "#4e9655", fillBot: "#2c6434", stroke: "#1f4a25" },
  pasture:   { label: "牧场", fillTop: "#b3d15e", fillBot: "#85a837", stroke: "#617c24" },
  fields:    { label: "麦田", fillTop: "#f4ce63", fillBot: "#d49f2d", stroke: "#a67919" },
  mountains: { label: "山脉", fillTop: "#9da4b0", fillBot: "#6e7582", stroke: "#4c515c" },
  desert:    { label: "沙漠", fillTop: "#efe0be", fillBot: "#d8be8a", stroke: "#b59a64" },
};

export const PLAYER_COLORS = {
  red:    "#d94136",
  blue:   "#2678d8",
  green:  "#2f9e44",
  purple: "#9636c4",
};

export const BUILD_COSTS = {
  road:       { brick: 1, wood: 1 },
  settlement: { brick: 1, wood: 1, sheep: 1, wheat: 1 },
  city:       { wheat: 2, ore: 3 },
  dev_card:   { sheep: 1, wheat: 1, ore: 1 },
};

export const DEV_CARD_META = {
  knight:        { label: "骑士卡", desc: "移动强盗并抢夺相邻对手 1 张资源；计入最大军队。" },
  victory_point: { label: "胜利分卡", desc: "隐藏 +1 胜利分，达标时自动亮牌获胜。" },
  road_building: { label: "道路建设", desc: "免费修建最多 2 条合法道路。" },
  year_of_plenty:{ label: "丰收之年", desc: "从银行任选 2 张资源卡加入手牌。" },
  monopoly:      { label: "资源垄断", desc: "指定 1 种资源，收缴所有对手手中的该种资源。" },
};

export const NUMBER_PIPS = {
  2: 1, 3: 2, 4: 3, 5: 4, 6: 5,
  8: 5, 9: 4, 10: 3, 11: 2, 12: 1,
};

export function formatBundle(bundle) {
  if (!bundle) return "无";
  const parts = [];
  for (const r of RESOURCES) {
    const n = bundle[r] || 0;
    if (n > 0) parts.push(`${RESOURCE_META[r].label}×${n}`);
  }
  return parts.length ? parts.join("、") : "无";
}

export function formatBundleHtml(bundle) {
  if (!bundle) return `<span class="muted-inline">无</span>`;
  const parts = [];
  for (const r of RESOURCES) {
    const n = bundle[r] || 0;
    if (n > 0) {
      parts.push(`<span class="mini-bundle-item">${RESOURCE_META[r].svg}<b>×${n}</b></span>`);
    }
  }
  return parts.length ? parts.join("") : `<span class="muted-inline">无</span>`;
}
