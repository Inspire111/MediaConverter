"""Draws the app icon: a transparency checkerboard, half of it filled in.

Run `python packaging/make_icon.py` after changing it.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent.parent / "mediaconverter" / "assets"
SIDE = 1024


def draw() -> Image.Image:
    board = Image.new("RGB", (SIDE, SIDE), "#FFFFFF")
    pen = ImageDraw.Draw(board)
    cell = SIDE // 4
    for row in range(4):
        for column in range(row % 2, 4, 2):
            box = (column * cell, row * cell, (column + 1) * cell - 1, (row + 1) * cell - 1)
            pen.rectangle(box, fill="#9A9A9A")
    pen.polygon([(SIDE, 0), (SIDE, SIDE), (0, SIDE)], fill="#FFC21A")
    pen.line([(SIDE, 0), (0, SIDE)], fill="#1C1C1C", width=52)
    mask = Image.new("L", (SIDE, SIDE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SIDE - 1, SIDE - 1), radius=150, fill=255)
    edge = ImageDraw.Draw(board)
    edge.rounded_rectangle((0, 0, SIDE - 1, SIDE - 1), radius=150, outline="#1C1C1C", width=52)
    icon = board.convert("RGBA")
    icon.putalpha(mask)
    return icon


if __name__ == "__main__":
    picture = draw()
    picture.resize((256, 256), Image.Resampling.LANCZOS).save(ASSETS / "icon.png")
    picture.resize((256, 256), Image.Resampling.LANCZOS).save(
        ASSETS / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)]
    )
