"""Colour-contrast and alt-text checks. WCAG 2.x AA: 4.5:1 for normal text, 3:1 for large text/UI."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
CSS = (STATIC / "styles.css").read_text()
JS = (STATIC / "app.js").read_text()


def var(name: str) -> str:
    return re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})", CSS).group(1)


def luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(fg: str, bg: str) -> float:
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_known_ratio_sanity():
    assert round(ratio("#000000", "#ffffff"), 1) == 21.0
    assert round(ratio("#d4532b", "#ffffff"), 2) < 4.5  # the old coral failed: this is what we fixed


def test_love_button_white_text_passes_aa():
    assert re.search(r"\.vote\.love\s*\{[^}]*background:\s*var\(--coral\)[^}]*color:\s*white", CSS)
    value = ratio("#ffffff", var("coral"))
    print(f"white on coral {var('coral')}: {value:.2f}:1")
    assert value >= 4.5


def test_map_link_passes_aa_on_card_background():
    assert re.search(r"\.map\s*\{[^}]*color:\s*var\(--coral\)", CSS)
    value = ratio(var("coral"), var("card"))
    print(f"map link coral {var('coral')} on card {var('card')}: {value:.2f}:1")
    assert value >= 4.5


def test_yes_button_and_no_text_and_muted_pass_aa():
    assert ratio("#ffffff", var("yes")) >= 4.5  # white on Yes button
    assert ratio(var("no"), "#ffffff") >= 4.5  # No button text on white
    assert ratio(var("muted"), var("card")) >= 4.5  # address / hint text on card
    assert ratio(var("ink"), var("paper")) >= 4.5
    assert ratio("#f6f1e7", var("ink")) >= 4.5  # primary button text


def test_card_photos_have_the_place_name_as_alt_text():
    assert 'alt="${esc(card.title)}"' in JS
    assert '<img alt=""' not in JS
