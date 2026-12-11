"""Generate original geometric WhoPrint logo assets (PNG and ICO)."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

NAVY = (11, 18, 32, 255)        # #0B1220
NAVY_MID = (17, 28, 46, 255)    # #111C2E
TURQUOISE = (34, 199, 165, 255) # #22C7A5
TURQ_SOFT = (34, 199, 165, 85)
WHITE = (255, 255, 255, 255)    # #FFFFFF


def _draw_smooth_arc(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    start_deg: float,
    end_deg: float,
    width: float,
    color: tuple[int, int, int, int],
) -> None:
    """Draw a silky-smooth rounded-cap elliptical arc without polyline joint notches."""
    r = width / 2.0
    steps = max(120, int(abs(end_deg - start_deg) * 3))
    for i in range(steps + 1):
        angle = math.radians(start_deg + (end_deg - start_deg) * (i / steps))
        px = cx + rx * math.cos(angle)
        py = cy + ry * math.sin(angle)
        draw.ellipse((px - r, py - r, px + r, py + r), fill=color)


def render_whoprint_logo(size: int = 512) -> Image.Image:
    """Render an antialiased WhoPrint logo at the given square size."""
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = int(s * 0.04)
    radius = int(s * 0.22)

    # Outer deep navy rounded squircle with turquoise tech border
    draw.rounded_rectangle(
        (margin, margin, s - margin, s - margin),
        radius=radius,
        fill=NAVY,
        outline=TURQUOISE,
        width=int(s * 0.024),
    )

    # Subtle inner geometric frame
    inner_margin = int(s * 0.095)
    draw.rounded_rectangle(
        (inner_margin, inner_margin, s - inner_margin, s - inner_margin),
        radius=int(s * 0.17),
        fill=NAVY_MID,
        outline=TURQ_SOFT,
        width=max(2, int(s * 0.005)),
    )

    cx = s / 2.0
    cy = s / 2.0

    # Concentric fingerprint ridges (slightly taller oval proportions)
    ring_specs = [
        (0.295, 0.345, [(132, 245), (266, 398), (22, 112)]),
        (0.232, 0.278, [(145, 315), (338, 410), (24, 125)]),
        (0.170, 0.212, [(168, 362), (24, 146)]),
    ]
    stroke = s * 0.025
    for rx_r, ry_r, segments in ring_specs:
        for start_deg, end_deg in segments:
            _draw_smooth_arc(
                draw,
                cx,
                cy,
                s * rx_r,
                s * ry_r,
                start_deg,
                end_deg,
                stroke,
                TURQUOISE,
            )

    # Minimal geometric person / identity symbol at the center (White)
    head_r = s * 0.062
    head_cy = cy - s * 0.062
    draw.ellipse(
        (cx - head_r, head_cy - head_r, cx + head_r, head_cy + head_r),
        fill=WHITE,
    )

    shoulder_w = s * 0.112
    shoulder_h = s * 0.088
    shoulder_top = cy + s * 0.022
    draw.pieslice(
        (
            cx - shoulder_w,
            shoulder_top,
            cx + shoulder_w,
            shoulder_top + shoulder_h * 2,
        ),
        start=180,
        end=360,
        fill=WHITE,
    )
    cap_h = s * 0.020
    draw.rounded_rectangle(
        (
            cx - shoulder_w,
            shoulder_top + shoulder_h - cap_h * 0.45,
            cx + shoulder_w,
            shoulder_top + shoulder_h + cap_h * 0.75,
        ),
        radius=int(cap_h * 0.6),
        fill=WHITE,
    )

    # Corner geometric node accents
    node_r = s * 0.016
    for nx, ny in [
        (s * 0.175, s * 0.175),
        (s * 0.825, s * 0.175),
        (s * 0.175, s * 0.825),
        (s * 0.825, s * 0.825),
    ]:
        draw.ellipse((nx - node_r, ny - node_r, nx + node_r, ny + node_r), fill=TURQUOISE)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_all_assets(assets_dir: Path | None = None) -> dict[str, Path]:
    """Generate assets/logo.png, assets/logo_small.png, and assets/logo.ico."""
    target_dir = assets_dir or (Path(__file__).resolve().parent.parent / "assets")
    target_dir.mkdir(parents=True, exist_ok=True)

    logo_512 = render_whoprint_logo(512)
    logo_path = target_dir / "logo.png"
    logo_512.save(logo_path, format="PNG")

    logo_small = logo_512.resize((64, 64), Image.Resampling.LANCZOS)
    logo_small_path = target_dir / "logo_small.png"
    logo_small.save(logo_small_path, format="PNG")

    ico_path = target_dir / "logo.ico"
    logo_512.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )

    return {
        "logo": logo_path,
        "logo_small": logo_small_path,
        "ico": ico_path,
    }


if __name__ == "__main__":
    paths = generate_all_assets()
    for name, path in paths.items():
        print(f"Generated {name}: {path}")
