/**
 * Decoupled theme, labels, colors, and resource metadata.
 * Swap icons or artwork here without touching game logic or rendering code.
 */

export const RESOURCES = ["brick", "wood", "sheep", "wheat", "ore"];

export const RESOURCE_META = {
  brick: { label: "砖块", icon: "🧱", color: "#c86442" },
  wood:  { label: "木材", icon: "🪵", color: "#3a7d44" },
  sheep: { label: "羊毛", icon: "🐑", color: "#97b848" },
  wheat: { label: "小麦", icon: "🌾", color: "#e5b749" },
  ore:   { label: "矿石", icon: "⛰️", color: "#7f8691" },
};

export const TERRAIN_META = {
  hills:     { label: "丘陵", fill: "#c86442", stroke: "#9c472b", icon: "🧱" },
  forest:    { label: "森林", fill: "#3a7d44", stroke: "#285a30", icon: "🪵" },
  pasture:   { label: "牧场", fill: "#97b848", stroke: "#6f8a30", icon: "🐑" },
  fields:    { label: "麦田", fill: "#e5b749", stroke: "#b78b26", icon: "🌾" },
  mountains: { label: "山脉", fill: "#7f8691", stroke: "#595f69", icon: "⛰️" },
  desert:    { label: "沙漠", fill: "#e3cfa6", stroke: "#bda474", icon: "🏜️" },
};

export const PLAYER_COLORS = {
  red:    "#d94136",
  blue:   "#2a7de1",
  green:  "#2f9e44",
  purple: "#9b3cc8",
};

export const BUILD_COSTS = {
  road:       { brick: 1, wood: 1 },
  settlement: { brick: 1, wood: 1, sheep: 1, wheat: 1 },
  city:       { wheat: 2, ore: 3 },
  dev_card:   { sheep: 1, wheat: 1, ore: 1 },
};

export const DEV_CARD_META = {
  knight:        { label: "骑士卡", icon: "⚔️", desc: "移动强盗并抢夺相邻对手 1 张资源；计入最大军队。" },
  victory_point: { label: "胜利分卡", icon: "🏆", desc: "隐藏 +1 胜利分，达标时自动亮牌获胜。" },
  road_building: { label: "道路建设", icon: "🛣️", desc: "免费修建最多 2 条合法道路。" },
  year_of_plenty:{ label: "丰收之年", icon: "🎁", desc: "从银行任选 2 张资源卡加入手牌。" },
  monopoly:      { label: "资源垄断", icon: "💰", desc: "指定 1 种资源，收缴所有对手手中的该种资源。" },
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
    if (n > 0) parts.push(`${RESOURCE_META[r].icon}×${n}`);
  }
  return parts.length ? parts.join(" ") : "无";
}
