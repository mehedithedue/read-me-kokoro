"""Draw the extension icons (purple rounded square + white speaker + sound waves).

Usage: python3 tools/make-icons.py
Writes extension/icons/icon{16,32,48,128}.png. Needs Pillow.
Drawn once at 512 px and scaled down, which gives smooth anti-aliased edges.
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 512
OUT = Path(__file__).resolve().parent.parent / "extension" / "icons"


def draw() -> Image.Image:
    # Diagonal gradient #7c3aed → #4f46e5 (same colours as the page button)
    grad = Image.new("RGBA", (SIZE, SIZE))
    px = grad.load()
    a, b = (0x7C, 0x3A, 0xED), (0x4F, 0x46, 0xE5)
    for y in range(SIZE):
        for x in range(SIZE):
            t = (x + y) / (2 * SIZE - 2)
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3)) + (255,)

    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, SIZE - 1, SIZE - 1], radius=112, fill=255)
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    img.paste(grad, mask=mask)

    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    # Speaker: box + cone
    d.rectangle([104, 206, 176, 306], fill=white)
    d.polygon([(176, 206), (262, 128), (262, 384), (176, 306)], fill=white)
    # Two sound waves
    d.arc([212, 166, 352, 346], start=-50, end=50, fill=white, width=30)
    d.arc([200, 100, 432, 412], start=-50, end=50, fill=white, width=30)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw()
    for size in (16, 32, 48, 128):
        big.resize((size, size), Image.LANCZOS).save(OUT / f"icon{size}.png", optimize=True)
        print(f"wrote {OUT / f'icon{size}.png'}")


if __name__ == "__main__":
    main()
