#!/usr/bin/env python3
"""Builds every BIP brand asset from one shared geometry.

The mark is the BIP mascot face: a black notch-shaped loaf head with two small cat ears,
two warm-white flat-lidded eyes, and the iridescent rim the app's edge glow uses.
It is drawn here as plain SVG so it stays crisp from a 16 px favicon to a 1024 px app icon.

Usage: python3 assets/brand/build_brand.py
Writes the SVG sources next to this file, then renders the PNGs and `AppIcon.icns`
with headless Google Chrome and `iconutil` (both ship on a stock developer Mac).
"""

from __future__ import annotations

import math
import pathlib
import shutil
import subprocess
import tempfile
import time

BRAND_DIR = pathlib.Path(__file__).resolve().parent
CHROME = pathlib.Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# Design tokens: warm-neutral blacks, porcelain text, warm-white eye light.
INK_0 = "#050506"
INK_1 = "#0C0C0F"
INK_2 = "#141418"
BONE = "#F2EFE8"
EYE_CORE = "#FFF4E6"
EYE_GLOW = "#FFE7C8"

# The iridescent edge-glow palette of the notch app, as (position, rgb) stops.
IRIDESCENT_STOPS = [
    (0.00, (107, 224, 255)),
    (0.18, (128, 140, 255)),
    (0.36, (222, 135, 255)),
    (0.54, (255, 231, 200)),
    (0.72, (255, 196, 140)),
    (0.88, (125, 245, 222)),
    (1.00, (107, 224, 255)),
]

# Head geometry on a 1000 x 1000 design grid, centred on x = 500.
# The top edge between the ears is flat like the hardware notch; the body melts into a round loaf.
HEAD_PATH = (
    "M500 300"
    " L612 300"
    " C628 300 640 293 650 281"
    " L712 207"
    " C730 186 762 192 769 219"
    " L790 300"
    " C838 360 868 440 868 528"
    " C868 700 712 806 500 806"
    " C288 806 132 700 132 528"
    " C132 440 162 360 210 300"
    " L231 219"
    " C238 192 270 186 288 207"
    " L350 281"
    " C360 293 372 300 388 300"
    " Z"
)
HEAD_CENTER = (500, 540)
EYE_Y = 486
EYE_HALF_GAP = 118
EYE_WIDTH = 132
EYE_HEIGHT = 76


def eye_path(center_x: float, top_y: float, width: float, height: float) -> str:
    """A flat upper lid over a round lower half: BIP's deadpan, slightly smug look."""
    left = center_x - width / 2
    right = center_x + width / 2
    corner = width * 0.06
    return (
        f"M{left + corner:.1f} {top_y:.1f}"
        f" H{right - corner:.1f}"
        f" Q{right:.1f} {top_y:.1f} {right:.1f} {top_y + corner:.1f}"
        f" C{right:.1f} {top_y + height * 0.72:.1f} {center_x + width * 0.28:.1f} {top_y + height:.1f} {center_x:.1f} {top_y + height:.1f}"
        f" C{center_x - width * 0.28:.1f} {top_y + height:.1f} {left:.1f} {top_y + height * 0.72:.1f} {left:.1f} {top_y + corner:.1f}"
        f" Q{left:.1f} {top_y:.1f} {left + corner:.1f} {top_y:.1f} Z"
    )


EYES_PATH = " ".join(
    eye_path(500 + side * EYE_HALF_GAP, EYE_Y, EYE_WIDTH, EYE_HEIGHT) for side in (-1, 1)
)


def iridescent_color(position: float) -> str:
    position %= 1.0
    for (start, start_rgb), (end, end_rgb) in zip(IRIDESCENT_STOPS, IRIDESCENT_STOPS[1:]):
        if start <= position <= end:
            mix = (position - start) / (end - start)
            rgb = [round(a + (b - a) * mix) for a, b in zip(start_rgb, end_rgb)]
            return "#{:02X}{:02X}{:02X}".format(*rgb)
    return "#{:02X}{:02X}{:02X}".format(*IRIDESCENT_STOPS[0][1])


def conic_wedges(center: tuple[float, float], radius: float, start_degrees: float, count: int = 120) -> str:
    """SVG has no conic gradient, so the rim colour is a fan of thin wedges, blurred to hide seams."""
    cx, cy = center
    wedges = []
    for index in range(count):
        a0 = math.radians(start_degrees + 360 * index / count)
        a1 = math.radians(start_degrees + 360 * (index + 1.6) / count)
        x0, y0 = cx + radius * math.cos(a0), cy + radius * math.sin(a0)
        x1, y1 = cx + radius * math.cos(a1), cy + radius * math.sin(a1)
        color = iridescent_color((index + 0.5) / count)
        wedges.append(f'<path d="M{cx} {cy} L{x0:.1f} {y0:.1f} L{x1:.1f} {y1:.1f} Z" fill="{color}"/>')
    return "\n      ".join(wedges)


def squircle_path(center_x: float, center_y: float, size: float, exponent: float = 5.0, steps: int = 240) -> str:
    """macOS app icon outline: a superellipse approximating Apple's continuous-corner squircle."""
    half = size / 2
    points = []
    for step in range(steps):
        theta = 2 * math.pi * step / steps
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        x = center_x + half * math.copysign(abs(cos_t) ** (2 / exponent), cos_t)
        y = center_y + half * math.copysign(abs(sin_t) ** (2 / exponent), sin_t)
        points.append(f"{x:.2f} {y:.2f}")
    return "M" + " L".join(points) + " Z"


def mascot_defs(prefix: str, rim_width: float) -> str:
    """Gradients, filters and masks for one mascot instance (ids are prefixed so variants can share a file)."""
    return f"""
    <linearGradient id="{prefix}-body" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{INK_0}"/>
      <stop offset="0.55" stop-color="#08080A"/>
      <stop offset="1" stop-color="#16151B"/>
    </linearGradient>
    <radialGradient id="{prefix}-sheen" cx="0.36" cy="0.30" r="0.55">
      <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.16"/>
      <stop offset="0.6" stop-color="#FFFFFF" stop-opacity="0.03"/>
      <stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="{prefix}-glass-fade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0.35" stop-color="#FFFFFF" stop-opacity="0"/>
      <stop offset="1" stop-color="#FFFFFF" stop-opacity="1"/>
    </linearGradient>
    <clipPath id="{prefix}-head-clip"><path d="{HEAD_PATH}"/></clipPath>
    <mask id="{prefix}-rim-mask" maskUnits="userSpaceOnUse" x="0" y="0" width="1000" height="1000">
      <path d="{HEAD_PATH}" fill="none" stroke="#FFFFFF" stroke-width="{rim_width}" stroke-linejoin="round"/>
    </mask>
    <mask id="{prefix}-glow-mask" maskUnits="userSpaceOnUse" x="0" y="0" width="1000" height="1000">
      <path d="{HEAD_PATH}" fill="none" stroke="#FFFFFF" stroke-width="{rim_width * 4}" stroke-linejoin="round" filter="url(#{prefix}-soft)"/>
    </mask>
    <mask id="{prefix}-inner-mask" maskUnits="userSpaceOnUse" x="0" y="0" width="1000" height="1000">
      <rect width="1000" height="1000" fill="url(#{prefix}-glass-fade)"/>
    </mask>
    <filter id="{prefix}-seams" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="3"/></filter>
    <filter id="{prefix}-soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="16"/></filter>
    <filter id="{prefix}-inner-blur" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="38"/></filter>
    <filter id="{prefix}-eye-glow" x="-60%" y="-120%" width="220%" height="340%"><feGaussianBlur stdDeviation="22"/></filter>
    <g id="{prefix}-conic" filter="url(#{prefix}-seams)">
      {conic_wedges(HEAD_CENTER, 620, start_degrees=150)}
    </g>"""


def mascot_body(prefix: str, rim_width: float, glow: bool = True) -> str:
    """The head on the 1000-unit grid: black-to-glass body, iridescent rim, glowing eyes."""
    outer_glow = (
        f'<g mask="url(#{prefix}-glow-mask)" opacity="0.55"><use href="#{prefix}-conic"/></g>' if glow else ""
    )
    eye_glow = (
        f'<path d="{EYES_PATH}" fill="{EYE_GLOW}" opacity="0.55" filter="url(#{prefix}-eye-glow)"/>' if glow else ""
    )
    return f"""
    {outer_glow}
    <path d="{HEAD_PATH}" fill="url(#{prefix}-body)"/>
    <g clip-path="url(#{prefix}-head-clip)">
      <g mask="url(#{prefix}-inner-mask)" opacity="0.22" filter="url(#{prefix}-inner-blur)"><use href="#{prefix}-conic"/></g>
      <path d="{HEAD_PATH}" fill="url(#{prefix}-sheen)"/>
    </g>
    <g mask="url(#{prefix}-rim-mask)"><use href="#{prefix}-conic"/></g>
    {eye_glow}
    <path d="{EYES_PATH}" fill="{EYE_CORE}"/>"""


def svg_document(width: float, height: float, body: str, view_box: str | None = None) -> str:
    view_box = view_box or f"0 0 {width:g} {height:g}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{width:g}" height="{height:g}" viewBox="{view_box}">{body}\n</svg>\n'
    )


def app_icon_svg(light: bool) -> str:
    """macOS app icon on Apple's 1024 grid: an 824 squircle (macOS adds the shadow)."""
    prefix = "light" if light else "dark"
    squircle = squircle_path(512, 506, 824)
    if light:
        plate = f"""
    <linearGradient id="plate" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FBFAF7"/>
      <stop offset="1" stop-color="#E7E3DB"/>
    </linearGradient>"""
        hairline = "#FFFFFF"
        hairline_opacity = 0.9
    else:
        plate = f"""
    <linearGradient id="plate" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#1A1A20"/>
      <stop offset="0.45" stop-color="{INK_1}"/>
      <stop offset="1" stop-color="{INK_0}"/>
    </linearGradient>"""
        hairline = "#FFFFFF"
        hairline_opacity = 0.14
    body = f"""
  <defs>{plate}
    <clipPath id="plate-clip"><path d="{squircle}"/></clipPath>{mascot_defs(prefix, rim_width=15)}
  </defs>
  <path d="{squircle}" fill="url(#plate)"/>
  <g clip-path="url(#plate-clip)">
    <g transform="translate(512 528) scale(0.80) translate(-500 -540)">{mascot_body(prefix, rim_width=15)}
    </g>
  </g>
  <path d="{squircle}" fill="none" stroke="{hairline}" stroke-opacity="{hairline_opacity}" stroke-width="2"/>"""
    return svg_document(1024, 1024, body)


def mark_svg() -> str:
    """The bare mark on a transparent background (README, docs, favicon at large sizes)."""
    body = f"""
  <defs>{mascot_defs("mark", rim_width=16)}
  </defs>{mascot_body("mark", rim_width=16)}"""
    return svg_document(1000, 1000, body, view_box="90 150 820 720")


def favicon_svg() -> str:
    """Tiny sizes: no glow, a thicker rim and slightly bigger eyes so the face survives 16 px."""
    body = f"""
  <defs>{mascot_defs("fav", rim_width=44)}
  </defs>{mascot_body("fav", rim_width=44, glow=False)}"""
    return svg_document(64, 64, body, view_box="110 160 780 680")


# "BIP" wordmark: drawn as round-capped strokes so the lockup needs no font file.
WORDMARK_STROKE = 92
WORDMARK = (
    # B
    "M46 46 V454"
    " M46 46 H196 C268 46 314 88 314 150 C314 212 268 246 196 246 H46"
    " M46 246 H214 C292 246 340 292 340 352 C340 414 292 454 214 454 H46"
    # I
    " M512 46 V454"
    # P
    " M678 46 V454"
    " M678 46 H838 C918 46 966 98 966 166 C966 234 918 286 838 286 H678"
)


def lockup_svg(dark_background: bool) -> str:
    """README header: mark plus wordmark. Text colour follows the page theme it is shown on."""
    text = BONE if dark_background else INK_0
    prefix = "lock"
    body = f"""
  <defs>{mascot_defs(prefix, rim_width=16)}
  </defs>
  <g transform="translate(0 0) scale(0.5) translate(-90 -150)">{mascot_body(prefix, rim_width=16)}
  </g>
  <g transform="translate(470 92) scale(0.4)">
    <path d="{WORDMARK}" fill="none" stroke="{text}" stroke-width="{WORDMARK_STROKE}" stroke-linecap="round" stroke-linejoin="round"/>
  </g>"""
    return svg_document(900, 360, body)


def write_sources() -> dict[str, pathlib.Path]:
    sources = {
        "app-icon-dark": app_icon_svg(light=False),
        "app-icon-light": app_icon_svg(light=True),
        "bip-mark": mark_svg(),
        "bip-favicon": favicon_svg(),
        "bip-lockup-dark": lockup_svg(dark_background=True),
        "bip-lockup-light": lockup_svg(dark_background=False),
    }
    paths = {}
    for name, svg in sources.items():
        path = BRAND_DIR / f"{name}.svg"
        path.write_text(svg)
        paths[name] = path
    return paths


def render_png(svg_path: pathlib.Path, png_path: pathlib.Path, size: int) -> None:
    """Chrome's SVG renderer handles masks and filters exactly like GitHub and browsers do."""
    with tempfile.TemporaryDirectory() as scratch:
        page = pathlib.Path(scratch) / "page.html"
        page.write_text(
            "<!doctype html><html><head><style>html,body{margin:0;background:transparent}"
            f"img{{display:block;width:{size}px;height:{size}px}}</style></head>"
            f'<body><img src="{svg_path.as_uri()}"></body></html>'
        )
        shot = pathlib.Path(scratch) / "shot.png"
        # Headless Chrome writes the screenshot and then often never exits, so poll for the file and stop it.
        chrome = subprocess.Popen(
            [
                str(CHROME),
                "--headless",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                "--allow-file-access-from-files",
                f"--user-data-dir={scratch}/profile",
                "--default-background-color=00000000",
                f"--window-size={size},{size}",
                f"--screenshot={shot}",
                page.as_uri(),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 60
            previous_size = -1
            while time.monotonic() < deadline:
                size_now = shot.stat().st_size if shot.exists() else 0
                if size_now and size_now == previous_size:
                    break
                previous_size = size_now
                time.sleep(0.5)
            else:
                raise RuntimeError(f"Chrome did not render {svg_path.name}")
        finally:
            chrome.kill()
            chrome.wait()
        shutil.move(shot, png_path)


def build_icns(master_png: pathlib.Path, icns_path: pathlib.Path) -> None:
    """Every iconset size is downsampled from the 1024 master with `sips` (headless Chrome has a minimum window size)."""
    with tempfile.TemporaryDirectory() as scratch:
        iconset = pathlib.Path(scratch) / "AppIcon.iconset"
        iconset.mkdir()
        for points in (16, 32, 128, 256, 512):
            for scale, suffix in ((1, ""), (2, "@2x")):
                pixels = points * scale
                target = iconset / f"icon_{points}x{points}{suffix}.png"
                subprocess.run(
                    ["sips", "-z", str(pixels), str(pixels), str(master_png), "--out", str(target)],
                    check=True,
                    capture_output=True,
                )
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)


def main() -> None:
    sources = write_sources()
    render_png(sources["app-icon-dark"], BRAND_DIR / "app-icon-dark-1024.png", 1024)
    render_png(sources["app-icon-light"], BRAND_DIR / "app-icon-light-1024.png", 1024)
    build_icns(BRAND_DIR / "app-icon-dark-1024.png", BRAND_DIR / "AppIcon.icns")
    print(f"BIP brand assets written to {BRAND_DIR}")


if __name__ == "__main__":
    main()
