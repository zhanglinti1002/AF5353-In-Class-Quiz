"""Transparent piggy-bank SVG generator: each point = one $1 coin inside the piggy bank."""

from __future__ import annotations

import math


# ---------------------------------------------------------------------------
# Glass piggy bank geometry (SVG coordinates, viewBox 360 x 520)
# ---------------------------------------------------------------------------
WIDTH, HEIGHT = 360, 520
BODY_PATH = (
    "M 50,300 "
    "C 50,236 84,190 150,177 "
    "C 214,164 272,180 303,218 "
    "C 328,248 337,280 334,309 "
    "C 331,346 303,379 251,392 "
    "C 204,403 135,399 92,377 "
    "C 62,361 50,334 50,300 Z"
)


def _coin(cx, cy, r, idx):
    fill = "#F7C948" if idx % 3 else "#F2BE36"
    stroke = "#B0812A"
    fs = max(6, min(11, int(r * 0.62)))
    return (
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1.3"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{max(2, r-3):.1f}" fill="none" '
        f'stroke="#E2A72E" stroke-width="0.9"/>'
        f'<text x="{cx:.1f}" y="{cy + fs*0.35:.1f}" text-anchor="middle" '
        f'font-family="Arial, Helvetica, sans-serif" font-weight="bold" '
        f'font-size="{fs}" fill="#7A5200">$1</text>'
    )


def _coins_svg(points: int) -> str:
    n_draw = min(points, 60)
    if n_draw <= 0:
        return ""
    cols = 5 if n_draw <= 30 else 6
    rows = max(1, math.ceil(n_draw / cols))
    gap_factor = 1.06
    # interior of the belly where coins are visible through the glass
    area_w, area_h = 224.0, 158.0
    r_w = area_w / (cols * 2 * gap_factor)
    r_h = area_h / (rows * 2 * gap_factor)
    r = max(5.0, min(18.0, min(r_w, r_h)))
    grid_w = cols * 2 * r * gap_factor
    start_x = 185 - grid_w / 2 + r * gap_factor
    bottom_y = 386.0
    coins = []
    for i in range(n_draw):
        row = i // cols
        col = i % cols
        cx = start_x + col * (2 * r * gap_factor)
        jx = ((i * 37) % 7 - 3) * 0.45
        jy = ((i * 53) % 5 - 2) * 0.45
        cy = bottom_y - r * gap_factor - row * (2 * r * gap_factor) + jy
        coins.append(_coin(cx + jx, cy, r, i))
    svg = "\n".join(coins)
    if points > n_draw:
        svg += (
            f'<text x="185" y="222" text-anchor="middle" '
            f'font-family="Arial, Helvetica, sans-serif" font-size="17" '
            f'font-weight="bold" fill="#7A5200">+{points - n_draw} more</text>'
        )
    return svg


def coin_bottle_svg(points: int, width: int = WIDTH, height: int = HEIGHT,
                    title: str | None = None) -> str:
    """Return an SVG string of a transparent glass piggy bank with `points` $1 coins.

    Each point = one $1 coin stacked inside the piggy bank.
    """
    points = max(0, int(points or 0))
    title = title or "My Piggy Bank"
    coins = _coins_svg(points)

    title_svg = (
        f'<text x="{width/2:.0f}" y="30" text-anchor="middle" '
        f'font-family="Georgia, \'Times New Roman\', serif" font-size="19" '
        f'font-weight="bold" fill="#1f3864">{title}</text>'
    )

    # Price tag / total label at bottom
    total_label = (
        f'<text x="{width/2:.0f}" y="{height - 16}" text-anchor="middle" '
        f'font-family="Arial, Helvetica, sans-serif" font-size="16" '
        f'font-weight="bold" fill="#1f3864">Total: {points} point'
        f'{"s" if points != 1 else ""}</text>'
    )

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="pigGlass" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#F8FBFF" stop-opacity="0.82"/>
      <stop offset="45%" stop-color="#E2EEF9" stop-opacity="0.62"/>
      <stop offset="100%" stop-color="#C6DCEF" stop-opacity="0.74"/>
    </linearGradient>
    <linearGradient id="pigSnout" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#F7E4E8" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="#E8C6CE" stop-opacity="0.85"/>
    </linearGradient>
    <linearGradient id="pigLeg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#E6F0FA" stop-opacity="0.85"/>
      <stop offset="100%" stop-color="#C6DCEF" stop-opacity="0.78"/>
    </linearGradient>
    <linearGradient id="slotMetal" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#53698A"/>
      <stop offset="100%" stop-color="#1f3864"/>
    </linearGradient>
    <radialGradient id="coinGlow" cx="0.35" cy="0.30" r="0.8">
      <stop offset="0%" stop-color="#FFF3C4" stop-opacity="0.85"/>
      <stop offset="100%" stop-color="#F7C948" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="pigClip">
      <path d="{BODY_PATH}"/>
    </clipPath>
    <filter id="softShadow" x="-20%" y="-20%" width="140%" height="140%">
      <feGaussianBlur in="SourceAlpha" stdDeviation="4"/>
      <feOffset dx="0" dy="4" result="offsetblur"/>
      <feComponentTransfer><feFuncA type="linear" slope="0.18"/></feComponentTransfer>
      <feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>

  <rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>
  {title_svg}

  <!-- ground shadow -->
  <ellipse cx="190" cy="449" rx="132" ry="12" fill="#DCE4EE" opacity="0.65"/>

  <!-- curly tail (behind body) -->
  <path d="M 54,292 C 24,286 20,254 42,249 C 57,246 63,260 52,269 C 46,274 35,267 39,258"
        fill="none" stroke="#6F8FB0" stroke-width="3.2" stroke-linecap="round"/>

  <!-- far legs (behind body) -->
  <rect x="128" y="362" width="30" height="68" rx="13" fill="#CFE1F2" stroke="#6F8FB0" stroke-width="2.2"/>
  <rect x="236" y="366" width="30" height="66" rx="13" fill="#CFE1F2" stroke="#6F8FB0" stroke-width="2.2"/>

  <!-- near legs -->
  <rect x="84" y="358" width="35" height="76" rx="15" fill="url(#pigLeg)" stroke="#6F8FB0" stroke-width="2.5"/>
  <rect x="262" y="360" width="35" height="74" rx="15" fill="url(#pigLeg)" stroke="#6F8FB0" stroke-width="2.5"/>

  <!-- glass body fill -->
  <path d="{BODY_PATH}" fill="url(#pigGlass)" stroke="none"/>

  <!-- coins inside the piggy bank (clipped to the belly) -->
  <g clip-path="url(#pigClip)">
    {coins}
    <ellipse cx="150" cy="330" rx="110" ry="70" fill="url(#coinGlow)" opacity="0.35"/>
  </g>

  <!-- glass body outline -->
  <path d="{BODY_PATH}" fill="none" stroke="#6F8FB0" stroke-width="2.7" stroke-linejoin="round"/>

  <!-- glass highlights -->
  <path d="M 92,236 C 122,198 176,183 228,185" fill="none" stroke="#FFFFFF"
        stroke-opacity="0.78" stroke-width="7" stroke-linecap="round"/>
  <path d="M 70,300 C 68,328 78,352 96,368" fill="none" stroke="#FFFFFF"
        stroke-opacity="0.55" stroke-width="4.5" stroke-linecap="round"/>
  <path d="M 300,250 C 314,270 318,292 316,312" fill="none" stroke="#FFFFFF"
        stroke-opacity="0.45" stroke-width="3.5" stroke-linecap="round"/>

  <!-- ear -->
  <path d="M 248,190 C 242,157 258,136 286,139 C 293,162 286,186 268,199 Z"
        fill="url(#pigGlass)" stroke="#6F8FB0" stroke-width="2.5" stroke-linejoin="round"/>
  <path d="M 257,184 C 255,165 263,151 278,150 C 282,164 278,180 268,189 Z"
        fill="#EBC9D1" opacity="0.55"/>

  <!-- snout (protruding on the right) -->
  <ellipse cx="330" cy="318" rx="26" ry="23" fill="url(#pigSnout)" stroke="#6F8FB0" stroke-width="2.4"/>
  <ellipse cx="323" cy="318" rx="3.4" ry="5.2" fill="#7A93AE" opacity="0.75"/>
  <ellipse cx="337" cy="318" rx="3.4" ry="5.2" fill="#7A93AE" opacity="0.75"/>

  <!-- eye (subtle, not cartoonish) -->
  <circle cx="282" cy="255" r="4.1" fill="#3D546C"/>
  <circle cx="283.3" cy="253.7" r="1.2" fill="#FFFFFF" opacity="0.85"/>
  <path d="M 295,267 C 301,271 305,275 307,280" fill="none" stroke="#6F8FB0"
        stroke-width="1.8" stroke-linecap="round" opacity="0.75"/>

  <!-- coin slot on the back -->
  <g transform="rotate(-7 185 208)">
    <rect x="146" y="201" width="78" height="12" rx="6" fill="url(#slotMetal)" stroke="#B08D57" stroke-width="1.6"/>
    <rect x="152" y="204.5" width="66" height="3" rx="1.5" fill="#93ABCA" opacity="0.7"/>
  </g>

  <!-- foot / bottom rim highlight -->
  <path d="M 80,382 C 120,399 190,404 250,395" fill="none" stroke="#FFFFFF"
        stroke-opacity="0.45" stroke-width="3" stroke-linecap="round"/>

  {total_label}
</svg>'''
    return svg


if __name__ == "__main__":
    import sys
    from pathlib import Path
    pts = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    out = Path(__file__).resolve().parent.parent / "qr_codes" / f"piggy_bank_example_{pts}.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(coin_bottle_svg(pts), encoding="utf-8")
    print("saved:", out)
