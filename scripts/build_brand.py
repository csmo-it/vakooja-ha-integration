"""Render the Home Assistant brand images from the Vakooja webapp logo.

Source is the webapp's public/brand/ (built by docs/brand/tools/build_logo.py
there). Home Assistant 2026.3+ serves custom_components/vakooja/brand/*.png
for the integration. Requirements:
https://contributors.home-assistant.io/core/integrations/brands/

- icon:  the Vakooja pin, square 256 px (@2x 512 px), transparent
- logo:  pin + "vakooja" wordmark, 256 px high (@2x 512 px), transparent
- dark_*: the variants the webapp uses on dark grounds (light-indigo pin,
  white wordmark), for Home Assistant's dark theme

Each SVG is rendered at its final size with its viewBox cropped to the
artwork, so the images carry no padding.

    python -m venv .venv && .venv/bin/pip install playwright pillow
    .venv/bin/playwright install chromium
    .venv/bin/python scripts/build_brand.py ../vakooja-webapp/public/brand

CHROMIUM_PATH points Playwright at an existing Chromium instead.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
import re
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "custom_components" / "vakooja" / "brand"

LIGHT_PIN = "#6366f1"  # vakooja-pin.svg: logo indigo
DARK_PIN = "#a5b4fc"  # pin colour in vakooja-logo-inverse.svg


def icon_svg(src: Path, pin_fill: str) -> str:
    svg = src.read_text(encoding="utf-8")
    svg, count = re.subn(f'fill="{LIGHT_PIN}"', f'fill="{pin_fill}"', svg)
    if count != 1:
        raise SystemExit(f"{src}: expected one pin fill {LIGHT_PIN}, found {count}")
    return svg


# file name -> (svg source, square?)
def images(brand: Path) -> dict[str, tuple[str, bool]]:
    pin = brand / "vakooja-pin.svg"
    return {
        "icon": (icon_svg(pin, LIGHT_PIN), True),
        "dark_icon": (icon_svg(pin, DARK_PIN), True),
        "logo": ((brand / "vakooja-logo.svg").read_text(encoding="utf-8"), False),
        "dark_logo": ((brand / "vakooja-logo-inverse.svg").read_text(encoding="utf-8"), False),
    }


# Crop the viewBox to the artwork and size the SVG; returns [width, height].
FIT_JS = """([square, height]) => {
  const svg = document.querySelector('svg');
  const b = svg.getBBox();
  let x = b.x, y = b.y, w = b.width, h = b.height;
  if (square) {
    const s = Math.max(w, h);
    x -= (s - w) / 2; y -= (s - h) / 2; w = h = s;
  }
  const width = square ? height : Math.round(height * w / h);
  svg.setAttribute('viewBox', `${x} ${y} ${w} ${h}`);
  svg.setAttribute('width', width);
  svg.setAttribute('height', height);
  svg.style.display = 'block';
  document.body.style.margin = '0';
  return [width, height];
}"""


def render(page, svg: str, square: bool, height: int) -> bytes:
    page.set_content(svg)
    width, height = page.evaluate(FIT_JS, [square, height])
    page.set_viewport_size({"width": width, "height": height})
    clip = {"x": 0, "y": 0, "width": width, "height": height}
    png = page.screenshot(omit_background=True, clip=clip)
    out = io.BytesIO()
    Image.open(io.BytesIO(png)).save(out, "PNG", optimize=True)
    return out.getvalue()


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    brand = Path(sys.argv[1])
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        page = browser.new_page(device_scale_factor=1)
        for name, (svg, square) in images(brand).items():
            for suffix, height in (("", 256), ("@2x", 512)):
                target = OUT / f"{name}{suffix}.png"
                target.write_bytes(render(page, svg, square, height))
                with Image.open(target) as img:
                    print(f"{target.name}: {img.width}x{img.height}")
        browser.close()


if __name__ == "__main__":
    main()
