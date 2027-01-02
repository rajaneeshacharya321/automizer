"""Draws the extension logo: the Automizer ring-and-dot with an orbiting agent node. Run again after changing it."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
HERE = Path(__file__).resolve().parent


def draw() -> Image.Image:
    top, bottom = (124, 92, 255), (32, 190, 220)          # violet to cyan
    grad = Image.new("RGB", (1, S))
    for y in range(S):
        grad.putpixel((0, y), tuple(round(a + (b - a) * y / (S - 1)) for a, b in zip(top, bottom)))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=230, fill=255)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    im.paste(grad.resize((S, S)), (0, 0), mask)
    d = ImageDraw.Draw(im)
    white = (255, 255, 255, 255)
    d.arc((222, 222, 802, 802), start=-10, end=280, fill=white, width=104)   # ring, open at the top right
    d.ellipse((400, 400, 624, 624), fill=white)
    d.ellipse((646, 226, 798, 378), fill=white)                              # the node in the gap
    return im


if __name__ == "__main__":
    big = draw()
    for size in (16, 32, 48, 128):
        big.resize((size, size), Image.LANCZOS).save(HERE / f"{size}.png")
