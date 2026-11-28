"""Brand images Home Assistant 2026.3+ serves from custom_components/vakooja/brand/."""

from __future__ import annotations

from pathlib import Path
import struct

import pytest

BRAND = Path(__file__).parent.parent / "custom_components" / "vakooja" / "brand"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
RGBA = 6


def png_header(path: Path) -> tuple[int, int, int]:
    """Width, height and colour type from the IHDR chunk."""
    data = path.read_bytes()[:26]
    assert data[:8] == PNG_SIGNATURE, f"{path.name} is not a PNG"
    assert data[12:16] == b"IHDR"
    width, height = struct.unpack(">II", data[16:24])
    return width, height, data[25]


@pytest.mark.parametrize("variant", ["", "dark_"])
def test_icon(variant: str) -> None:
    """Square, 256 px and 512 px for @2x, with transparency."""
    assert png_header(BRAND / f"{variant}icon.png") == (256, 256, RGBA)
    assert png_header(BRAND / f"{variant}icon@2x.png") == (512, 512, RGBA)


@pytest.mark.parametrize("variant", ["", "dark_"])
def test_logo(variant: str) -> None:
    """Landscape, shortest side 128-256 px, @2x exactly twice the size."""
    width, height, colour = png_header(BRAND / f"{variant}logo.png")
    assert colour == RGBA
    assert 128 <= height <= 256 < width
    assert png_header(BRAND / f"{variant}logo@2x.png") == (2 * width, 2 * height, RGBA)


def test_only_known_files() -> None:
    """Home Assistant ignores other names; a typo would silently drop an image."""
    allowed = {
        f"{variant}{kind}{suffix}.png"
        for variant in ("", "dark_")
        for kind in ("icon", "logo")
        for suffix in ("", "@2x")
    }
    assert {p.name for p in BRAND.iterdir()} == allowed
