"""Store artwork must be opaque (session 22): see-through pixels let the page behind shine
through, and the white app name disappeared on the Store's light background."""
from __future__ import annotations

from pathlib import Path

import pytest

Image = pytest.importorskip("PIL.Image")

ROOT = Path(__file__).resolve().parent.parent
_ART = sorted((ROOT / "assets" / "store").glob("*Art-*.png")) + sorted(
    (ROOT / "assets" / "store").glob("AppTileIcon-*.png"))


@pytest.mark.parametrize("path", _ART, ids=lambda p: p.name)
def test_store_art_is_opaque(path):
    with Image.open(path) as img:
        assert img.convert("RGBA").getextrema()[3] == (255, 255)


def test_social_preview_fits_github():
    path = ROOT / "assets" / "social" / "social-preview.png"
    assert path.stat().st_size < 1_000_000
    with Image.open(path) as img:
        assert img.size == (1280, 640)
