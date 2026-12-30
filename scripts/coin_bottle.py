"""Coin bottle SVG generator: each point = one $1 coin inside a glass jar."""

from __future__ import annotations

import math


def _coin(cx, cy, r, idx):
    # slightly darker edge / variation per coin
    fill = "#F7C948" if idx % 3 else "#F4BE3A"
    stroke = "#B8860B"
    fs = max(6, min(11, int(r * 0.62)))
    return (
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1.4"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{max(2, r-3):.1f}" fill="none" '
        f'stroke="#E0A800" stroke-width="1"/>'
        f'<text x="{cx:.1f}" y="{cy + fs*0.35:.1f}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-weight="bold" font-size="{fs}" '
        f'fill="#7A4F00">$1</text>'
    )


def coin_bottle_svg(points: int, width: int = 360, height: int = 500,
                    title: str | None = None) -> str:
    """Return an SVG string with `points` $1 coins stacked in a glass bottle."""
    points = max(0, int(points or 0))
    # Bottle geometry (SVG y increases downward)
    body_x, body_y, body_w, body_h = 52, 158, 256, 318
    inner_pad = 16
    inner_x = body_x + inner_pad
    inner_y = body_y + inner_pad
    inner_w = body_w - 2 * inner_pad
    inner_h = body_h - 2 * inner_pad

    # Draw up to 70 coins visually; if more, last coins shrink / note overflow
    n_draw = min(points, 70)
    if n_draw == 0:
        coins_svg = ""
    else:
        # choose columns so coins fit nicely
        cols = 5 if n_draw <= 40 else 6
        rows = max(1, math.ceil(n_draw / cols))
        # coin diameter: fit both width and height (with small gaps)
        gap_factor = 1.06
        r_w = inner_w / (cols * 2 * gap_factor)
        r_h = inner_h / (rows * 2 * gap_factor)
        r = max(5.0, min(23.0, min(r_w, r_h)))
        step_x = 2 * r * gap_factor * cols / cols
        # centre the grid inside inner area
        grid_w = cols * 2 * r * gap_factor
        grid_h = rows * 2 * r * gap_factor
        start_x = inner_x + (inner_w - grid_w) / 2 + r * gap_factor
        start_y = inner_y + inner_h - r * gap_factor  # bottom row centre
        coins = []
        for i in range(n_draw):
            row = i // cols
            col = i % cols
            # fill from bottom row to top; fill left-to-right bottom-up
            cx = start_x + col * (2 * r * gap_factor)
            # small deterministic jitter for a "pile" look
            jx = ((i * 37) % 7 - 3) * 0.55
            jy = ((i * 53) % 5 - 2) * 0.55
            cy = start_y - row * (2 * r * gap_factor) + jy
            coins.append(_coin(cx + jx, cy, r, i))
        coins_svg = "\n".join(coins)
        if points > n_draw:
            coins_svg += (
                f'<text x="{body_x + body_w/2:.1f}" y="{body_y + 28}" text-anchor="middle" '
                f'font-family="Arial, sans-serif" font-size="18" font-weight="bold" '
                f'fill="#7A4F00">+{points - n_draw} more</text>')

    title_svg = ""
    if title:
        title_svg = (f'<text x="{width/2:.0f}" y="26" text-anchor="middle" '
                     f'font-family="Arial, sans-serif" font-size="17" font-weight="bold" '
                     f'fill="#293B73">{title}</text>')

    # Bottle
    body = (
        f'<rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" rx="34" '
        f'fill="url(#glass)" stroke="#8FB3D9" stroke-width="4"/>'
        f'<rect x="142" y="70" width="76" height="58" rx="10" fill="url(#glass)" '
        f'stroke="#8FB3D9" stroke-width="4"/>'
        f'<rect x="134" y="42" width="92" height="30" rx="9" fill="#F2C14E" '
        f'stroke="#B8860B" stroke-width="2.5"/>'
        # glass highlights
        f'<path d="M78 {body_y+40} q-10 130 8 250" fill="none" stroke="#FFFFFF" '
        f'stroke-opacity="0.55" stroke-width="8" stroke-linecap="round"/>'
        f'<path d="M158 100 q0 25 0 55" fill="none" stroke="#FFFFFF" '
        f'stroke-opacity="0.5" stroke-width="5" stroke-linecap="round"/>'
        # body inner shading/outline
        f'<rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" rx="34" '
        f'fill="none" stroke="#6E9BC7" stroke-width="1.5" stroke-opacity="0.6"/>'
    )

    total_label = (
        f'<text x="{width/2:.0f}" y="{height - 14}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-size="16" font-weight="bold" '
        f'fill="#293B73">Total: {points} point{"s" if points != 1 else ""}</text>'
    )

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="glass" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#EAF3FB" stop-opacity="0.92"/>
      <stop offset="55%" stop-color="#D6E8F8" stop-opacity="0.86"/>
      <stop offset="100%" stop-color="#BFD9F0" stop-opacity="0.90"/>
    </linearGradient>
    <clipPath id="jarclip">
      <rect x="{body_x+6}" y="{body_y+6}" width="{body_w-12}" height="{body_h-12}" rx="28"/>
    </clipPath>
  </defs>
  <rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>
  {title_svg}
  {body}
  <g clip-path="url(#jarclip)">
    {coins_svg}
  </g>
  {total_label}
</svg>'''
    return svg


if __name__ == "__main__":
    import sys
    from pathlib import Path
    pts = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    out = Path(__file__).resolve().parent.parent / "qr_codes" / f"coin_bottle_example_{pts}.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(coin_bottle_svg(pts, title="My Coin Bottle"), encoding="utf-8")
    print("saved:", out)
