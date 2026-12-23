"""Build the rounded app icon (PNG + multi-size ICO) from the whale-girl source.

The source is `whaledock/assets/whaledock_source.jpg` (copied from the user's
downloaded avatar). Keeping the source in the repo means `build.ps1` and future
rebuilds reproduce the same icon instead of falling back to the old whale-tail.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    assets = root / "whaledock" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    source = assets / "whaledock_source.jpg"
    if not source.is_file():
        source = assets / "whaledock_source.png"
    if not source.is_file():
        raise SystemExit(f"Missing icon source in {assets}")

    with Image.open(source) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGBA")
    image = ImageOps.fit(image, (512, 512), method=Image.Resampling.LANCZOS)

    # Rounded square with transparent corners, supersampled for a clean edge.
    mask = Image.new("L", (2048, 2048), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 2047, 2047), radius=372, fill=255)
    mask = mask.resize((512, 512), Image.Resampling.LANCZOS)
    image.putalpha(mask)

    png = assets / "whaledock.png"
    image.save(png, "PNG", optimize=True)
    sizes = [256, 128, 64, 48, 32, 24, 16]
    image.resize((256, 256), Image.Resampling.LANCZOS).save(
        assets / "whaledock.ico",
        format="ICO",
        sizes=[(size, size) for size in sizes],
    )
    print("wrote", png, "and", assets / "whaledock.ico")


if __name__ == "__main__":
    main()
