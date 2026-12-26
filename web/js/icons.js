/**
 * Hand-drawn WebP artwork for Catan resources, cards, HUD emblems, and dice.
 * Lightweight (< 1.3 MB total with board art) and served with immutable cache headers.
 */

const RETRY_ATTR = `onerror="if(!this.dataset.r){this.dataset.r='1';this.src=this.src.split('?')[0]+'?r=1';}"`;

const icoImg = (src, cls, alt) =>
  `<img src="${src}" class="${cls}" alt="${alt}" decoding="async" draggable="false" ${RETRY_ATTR} />`;

export const RESOURCE_SVG = {
  brick: icoImg("/assets/opt/icon-brick.webp", "ico-svg", "砖块"),
  wood: icoImg("/assets/opt/icon-wood.webp", "ico-svg", "木材"),
  sheep: icoImg("/assets/opt/icon-sheep.webp", "ico-svg", "羊毛"),
  wheat: icoImg("/assets/opt/icon-wheat.webp", "ico-svg", "小麦"),
  ore: icoImg("/assets/opt/icon-ore.webp", "ico-svg", "矿石"),
};

export const RESOURCE_CARD_IMG = {
  brick: "/assets/opt/resource-brick.webp",
  wood: "/assets/opt/resource-wood.webp",
  sheep: "/assets/opt/resource-sheep.webp",
  wheat: "/assets/opt/resource-wheat.webp",
  ore: "/assets/opt/resource-ore.webp",
};

export const DEV_CARD_IMG = {
  knight: "/assets/opt/dev-knight.webp",
  road_building: "/assets/opt/dev-road.webp",
  year_of_plenty: "/assets/opt/dev-plenty.webp",
  monopoly: "/assets/opt/dev-monopoly.webp",
  victory_point: "/assets/opt/dev-vp.webp",
};

export const HUD_SVG = {
  bag: icoImg("/assets/icons/cards.webp", "hud-ico", "手牌"),
  dev: icoImg("/assets/icons/cardback.webp", "hud-ico", "发展卡"),
  knight: icoImg("/assets/icons/knight.webp", "hud-ico", "骑士"),
  road: icoImg("/assets/icons/road.webp", "hud-ico", "道路"),
  settlement: icoImg("/assets/icons/settlement.webp", "hud-ico", "村庄"),
  city: icoImg("/assets/icons/city.webp", "hud-ico", "城市"),
  robber: icoImg("/assets/opt/robber.webp", "hud-ico", "强盗"),
  vp: icoImg("/assets/icons/trophy.webp", "hud-ico", "胜利分"),
};

/** Render hand-drawn WebP die (1..6), with crisp SVG '?' before first roll. */
export function renderDieSvg(val, variant = "red") {
  const n = Number(val);
  if (n >= 1 && n <= 6) {
    return `<img src="/assets/opt/die-${n}.webp" class="die-svg die-img die-${variant}" alt="${n}" decoding="async" draggable="false" ${RETRY_ATTR} />`;
  }

  const bg = variant === "red" ? "#c92a2a" : "#f2c94c";
  const pip = variant === "red" ? "#ffe066" : "#b82920";
  const border = variant === "red" ? "#8c1b1b" : "#c79a1e";
  return `<svg viewBox="0 0 48 48" class="die-svg">
    <rect x="2" y="2" width="44" height="44" rx="10" fill="${bg}" stroke="${border}" stroke-width="3"/>
    <rect x="5" y="5" width="38" height="12" rx="6" fill="#ffffff" opacity="0.16"/>
    <text x="24" y="31" text-anchor="middle" font-size="22" font-weight="900" fill="${pip}">?</text>
  </svg>`;
}
