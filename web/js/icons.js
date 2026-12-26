/**
 * Custom crisp SVG icons for Catan resources, terrains, HUD emblems, and dice pips.
 * Replaces OS emojis so Desktop, iPad, and Mobile render identically with tabletop polish.
 */

export const RESOURCE_SVG = {
  brick: `<svg viewBox="0 0 40 40" class="ico-svg">
    <polygon points="20,4 35,12.5 35,27.5 20,36 5,27.5 5,12.5" fill="#d9754f" stroke="#8e3b1f" stroke-width="2"/>
    <g transform="translate(8,12)">
      <rect x="2" y="9" width="11" height="6" rx="1" fill="#b94426" stroke="#6d2211" stroke-width="1.2"/>
      <rect x="13" y="9" width="10" height="6" rx="1" fill="#c95232" stroke="#6d2211" stroke-width="1.2"/>
      <rect x="7" y="3" width="11" height="6" rx="1" fill="#df6642" stroke="#6d2211" stroke-width="1.2"/>
    </g>
  </svg>`,

  wood: `<svg viewBox="0 0 40 40" class="ico-svg">
    <polygon points="20,4 35,12.5 35,27.5 20,36 5,27.5 5,12.5" fill="#4f9454" stroke="#26542b" stroke-width="2"/>
    <g transform="translate(8,12)">
      <rect x="2" y="9" width="20" height="6" rx="2.5" fill="#7c4b27" stroke="#472812" stroke-width="1.2"/>
      <circle cx="20" cy="12" r="2.8" fill="#d7a874" stroke="#472812" stroke-width="1"/>
      <rect x="5" y="3" width="18" height="6" rx="2.5" fill="#945b30" stroke="#472812" stroke-width="1.2"/>
      <circle cx="21" cy="6" r="2.8" fill="#e6be8a" stroke="#472812" stroke-width="1"/>
    </g>
  </svg>`,

  sheep: `<svg viewBox="0 0 40 40" class="ico-svg">
    <polygon points="20,4 35,12.5 35,27.5 20,36 5,27.5 5,12.5" fill="#9fc252" stroke="#5c7822" stroke-width="2"/>
    <g transform="translate(8,11)">
      <line x1="8" y1="15" x2="8" y2="20" stroke="#4a4035" stroke-width="2" stroke-linecap="round"/>
      <line x1="16" y1="15" x2="16" y2="20" stroke="#4a4035" stroke-width="2" stroke-linecap="round"/>
      <circle cx="9" cy="11" r="5" fill="#fcfaf2" stroke="#b9b29f" stroke-width="1"/>
      <circle cx="15" cy="11" r="5" fill="#fcfaf2" stroke="#b9b29f" stroke-width="1"/>
      <circle cx="12" cy="8" r="5" fill="#ffffff" stroke="#b9b29f" stroke-width="1"/>
      <ellipse cx="20" cy="10" rx="3.4" ry="2.6" fill="#52463a"/>
      <circle cx="21" cy="9.4" r="0.7" fill="#fff"/>
    </g>
  </svg>`,

  wheat: `<svg viewBox="0 0 40 40" class="ico-svg">
    <polygon points="20,4 35,12.5 35,27.5 20,36 5,27.5 5,12.5" fill="#ecc054" stroke="#9e7419" stroke-width="2"/>
    <g transform="translate(9,9)" stroke="#7a510c" stroke-width="1.2" fill="#f9d866">
      <line x1="11" y1="22" x2="11" y2="4" stroke="#8a5d10" stroke-width="2"/>
      <ellipse cx="7.5" cy="15" rx="3.2" ry="1.8" transform="rotate(-35 7.5 15)"/>
      <ellipse cx="14.5" cy="15" rx="3.2" ry="1.8" transform="rotate(35 14.5 15)"/>
      <ellipse cx="7.5" cy="10" rx="3.2" ry="1.8" transform="rotate(-35 7.5 10)"/>
      <ellipse cx="14.5" cy="10" rx="3.2" ry="1.8" transform="rotate(35 14.5 10)"/>
      <ellipse cx="11" cy="5" rx="2.2" ry="3.4"/>
    </g>
  </svg>`,

  ore: `<svg viewBox="0 0 40 40" class="ico-svg">
    <polygon points="20,4 35,12.5 35,27.5 20,36 5,27.5 5,12.5" fill="#8b939e" stroke="#4c525c" stroke-width="2"/>
    <g transform="translate(8,11)">
      <polygon points="3,17 9,5 17,7 22,17" fill="#636a75" stroke="#363a42" stroke-width="1.3" stroke-linejoin="round"/>
      <polygon points="9,5 17,7 13,17 3,17" fill="#7c8491" stroke="#363a42" stroke-width="1.1" stroke-linejoin="round"/>
      <polygon points="10,9 14,10 12,13" fill="#c5ccd6"/>
    </g>
  </svg>`,
};

export const HUD_SVG = {
  bag: `<svg viewBox="0 0 24 24" class="hud-ico"><path d="M9 5h6l1 2.5C18.5 9 20 11.8 20 15a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5c0-3.2 1.5-6 4-7.5L9 5z" fill="currentColor"/><path d="M8.5 3h7L14 5.5h-4L8.5 3z" fill="currentColor"/></svg>`,
  dev: `<svg viewBox="0 0 24 24" class="hud-ico"><rect x="5" y="3" width="11" height="15" rx="2" fill="currentColor" opacity="0.45"/><rect x="8" y="6" width="11" height="15" rx="2" fill="currentColor"/></svg>`,
  knight: `<svg viewBox="0 0 24 24" class="hud-ico"><path d="M12 3c4.2 0 7 3.1 7 7.5V17l-7 4-7-4v-6.5C5 6.1 7.8 3 12 3zm-3.5 7.5v2h7v-2h-7zm2.5 2v4.5h2v-4.5h-2z" fill="currentColor"/></svg>`,
  road: `<svg viewBox="0 0 24 24" class="hud-ico"><path d="M6 19l5.5-5.5L8 10l7-6 3 2.5-5 4.3 3.8 3.6L9 21.5 6 19z" fill="currentColor"/></svg>`,
  settlement: `<svg viewBox="0 0 24 24" class="hud-ico"><polygon points="12,3 21,10 21,20 3,20 3,10" fill="currentColor"/></svg>`,
  city: `<svg viewBox="0 0 24 24" class="hud-ico"><polygon points="3,20 3,10 10,10 10,5 15,2 21,5 21,20" fill="currentColor"/></svg>`,
  robber: `<svg viewBox="0 0 24 24" class="hud-ico"><circle cx="12" cy="6.5" r="3.5" fill="currentColor"/><path d="M7.5 19.5L9.5 11h5l2 8.5h-9z" fill="currentColor"/><ellipse cx="12" cy="20" rx="6.5" ry="2" fill="currentColor" opacity="0.4"/></svg>`,
  vp: `<svg viewBox="0 0 24 24" class="hud-ico"><polygon points="12,2 15,8.5 22,9.3 17,14 18.4,21 12,17.6 5.6,21 7,14 2,9.3 9,8.5" fill="currentColor"/></svg>`,
};

/** Render crisp SVG pips (1..6) for a 2D tactile Catan die. */
export function renderDieSvg(val, variant = "red") {
  const n = Number(val);
  const bg = variant === "red" ? "#c92a2a" : "#f2c94c";
  const pip = variant === "red" ? "#ffe066" : "#b82920";
  const border = variant === "red" ? "#8c1b1b" : "#c79a1e";

  const coords = {
    1: [[20, 20]],
    2: [[11, 11], [29, 29]],
    3: [[11, 11], [20, 20], [29, 29]],
    4: [[11, 11], [29, 11], [11, 29], [29, 29]],
    5: [[11, 11], [29, 11], [20, 20], [11, 29], [29, 29]],
    6: [[11, 10], [29, 10], [11, 20], [29, 20], [11, 30], [29, 30]],
  }[n];

  if (!coords) {
    return `<svg viewBox="0 0 40 40" class="die-svg">
      <rect x="2" y="2" width="36" height="36" rx="8" fill="${bg}" stroke="${border}" stroke-width="2.5"/>
      <text x="20" y="26" text-anchor="middle" font-size="18" font-weight="900" fill="${pip}">?</text>
    </svg>`;
  }

  const dots = coords.map(([cx, cy]) => `<circle cx="${cx}" cy="${cy}" r="3.4" fill="${pip}"/>`).join("");
  return `<svg viewBox="0 0 40 40" class="die-svg">
    <rect x="2" y="2" width="36" height="36" rx="8" fill="${bg}" stroke="${border}" stroke-width="2.5"/>
    <rect x="4" y="4" width="32" height="10" rx="5" fill="#ffffff" opacity="0.16"/>
    ${dots}
  </svg>`;
}
