"""Generate high-resolution EYE68 application icons (.png and multi-size .ico)."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def render_icon(size: int = 1024) -> Image.Image:
    # Draw on a 1024x1024 supersampled canvas for crisp anti-aliased edges.
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.04)
    radius = int(size * 0.22)
    bg = (16, 18, 22, 255)
    border = (48, 56, 70, 255)
    draw.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=bg, outline=border, width=max(4, size // 64))

    lime = (212, 255, 0, 255)
    cx, cy = size * 0.5, size * 0.5
    ew = size * 0.34
    eh = size * 0.21

    # Parametric almond eye contour.
    top_pts = []
    bot_pts = []
    steps = 90
    for i in range(steps + 1):
        t = i / steps
        x = cx - ew + 2.0 * ew * t
        s = math.sin(math.pi * t) ** 0.85
        top_pts.append((x, cy - eh * s))
        bot_pts.append((x, cy + eh * s))
    eye_poly = top_pts + list(reversed(bot_pts))

    # Glow layer behind the eye outline and iris ring.
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.line(eye_poly + [eye_poly[0]], fill=(212, 255, 0, 170), width=max(10, size // 28), joint="curve")
    iris_r = size * 0.145
    gdraw.ellipse([cx - iris_r, cy - iris_r, cx + iris_r, cy + iris_r], outline=(212, 255, 0, 190), width=max(10, size // 30))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=size * 0.032))
    img = Image.alpha_composite(img, glow)

    draw = ImageDraw.Draw(img)
    # Crisp acid-lime eye contour.
    draw.line(eye_poly + [eye_poly[0]], fill=lime, width=max(8, size // 36), joint="curve")
    # Crisp virtual-cursor iris ring.
    draw.ellipse([cx - iris_r, cy - iris_r, cx + iris_r, cy + iris_r], outline=lime, width=max(8, size // 38))
    # Subtle dark pupil backing + acid-lime center dot.
    dot_r = size * 0.052
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=lime)
    return img


def main() -> None:
    assets_dir = Path(__file__).resolve().parent
    assets_dir.mkdir(parents=True, exist_ok=True)
    master = render_icon(1024)
    png_256 = master.resize((256, 256), Image.Resampling.LANCZOS)
    png_256.save(assets_dir / "eye68.png", format="PNG")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(assets_dir / "eye68.ico", format="ICO", sizes=sizes)
    print(f"Generated {assets_dir / 'eye68.png'} and {assets_dir / 'eye68.ico'}")


if __name__ == "__main__":
    main()
