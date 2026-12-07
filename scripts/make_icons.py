#!/usr/bin/env python3
"""Draw the Coincide app icons with Pillow (dev-only; the PNGs are committed).

    pip install pillow && python scripts/make_icons.py

Two tilted swipe cards (coral behind, cream in front) with a green match dot. Palette matches app/static/styles.css.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

INK = (26, 23, 20)
CREAM = (243, 236, 223)
CORAL = (184, 67, 33)
GREEN = (15, 122, 74)
SS = 4  # supersampling for smooth edges

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icons"


def draw(size: int, scale: float, rounded: bool) -> Image.Image:
    """scale = how much of the canvas the artwork may fill (maskable uses a smaller safe zone)."""
    big = size * SS
    base = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    bg = ImageDraw.Draw(base)
    if rounded:
        bg.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * 0.225), fill=INK + (255,))
    else:
        bg.rectangle((0, 0, big, big), fill=INK + (255,))

    # Two swipe cards, tilted, with a green "match" dot on the front one.
    k = big * scale / 0.8
    cw, ch, rad = k * 0.34, k * 0.46, k * 0.06

    def card(angle: float, dx: float, colour: tuple[int, int, int]) -> None:
        layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        cx, cy = big / 2 + dx, big / 2
        d.rounded_rectangle((cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2), radius=int(rad), fill=colour + (255,))
        layer = layer.rotate(angle, center=(big / 2, big / 2), resample=Image.BICUBIC)
        base.alpha_composite(layer)

    card(14, k * 0.07, CORAL)
    card(-10, -k * 0.07, CREAM)
    # match dot: sits on the front (cream) card's lower area, rotated with it
    import math

    a = math.radians(-10)
    px, py = -k * 0.07, k * 0.09
    dot_x = big / 2 + px * math.cos(a) + py * math.sin(a)
    dot_y = big / 2 - px * math.sin(a) + py * math.cos(a)
    dr = k * 0.075
    ImageDraw.Draw(base).ellipse((dot_x - dr, dot_y - dr, dot_x + dr, dot_y + dr), fill=GREEN + (255,))
    return base.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # iOS rounds the corners itself and wants an opaque square.
    draw(180, 0.8, rounded=False).convert("RGB").save(OUT / "apple-touch-icon.png")
    draw(192, 0.8, rounded=True).save(OUT / "icon-192.png")
    draw(512, 0.8, rounded=True).save(OUT / "icon-512.png")
    # Maskable: full-bleed background, artwork inside the central 80% safe zone.
    draw(512, 0.62, rounded=False).convert("RGB").save(OUT / "icon-maskable-512.png")
    draw(192, 0.62, rounded=False).convert("RGB").save(OUT / "icon-maskable-192.png")
    print("wrote icons to", OUT)


if __name__ == "__main__":
    main()
