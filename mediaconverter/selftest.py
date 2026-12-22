"""Checks a finished build: `MediaConverter.exe --self-test <folder>`.

Converts sample files through the real window and leaves a report and screenshots in the folder.
The automatic Windows build runs this on the .exe itself before publishing it.
"""

from __future__ import annotations

import time
import traceback
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from .formats import IMAGE_FORMATS, VIDEO_FORMATS
from .jobs import OutputNames, convert_item, scan
from .options import Options
from .ui.main_window import MainWindow


def make_samples(folder: Path) -> None:
    """A small folder tree with clear pictures, a photo, an animation and a video."""
    (folder / "Logos" / "Old").mkdir(parents=True, exist_ok=True)
    for name, color in (("Logos/badge.png", "#D43D2A"), ("Logos/Old/badge 2019.png", "#2A62D4")):
        badge = Image.new("RGBA", (900, 600), (0, 0, 0, 0))
        draw = ImageDraw.Draw(badge)
        draw.ellipse((210, 60, 690, 540), fill=color)
        draw.polygon([(450, 140), (580, 420), (320, 420)], fill="#FFFFFF")
        badge.save(folder / name)
    sky = Image.linear_gradient("L").resize((1200, 800))
    photo = Image.merge("RGB", (sky, sky.point(lambda v: 90 + v // 2), sky.point(lambda v: 220)))
    ImageDraw.Draw(photo).polygon([(0, 800), (420, 330), (760, 800)], fill="#26453A")
    ImageDraw.Draw(photo).polygon([(500, 800), (880, 420), (1200, 800)], fill="#1B332B")
    photo.filter(ImageFilter.GaussianBlur(1)).save(folder / "mountains.jpg", quality=92)
    frames = []
    for step in range(20):
        frame = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
        ImageDraw.Draw(frame).ellipse((step * 12, 60, step * 12 + 80, 140), fill="#0A9C5B")
        frames.append(frame)
    frames[0].save(
        folder / "ball.gif",
        save_all=True,
        append_images=frames[1:],
        duration=50,
        loop=0,
        disposal=2,
    )
    options = Options(image_to="mp4", output_dir=folder)
    item = next(scan([folder / "ball.gif"], False))
    result = convert_item(item, options, OutputNames(options))
    if result.status != "done":
        raise RuntimeError(f"sample video: {result.message}")


def _wait(app: QApplication, ready, seconds: float) -> None:
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            raise TimeoutError("the window took too long")
        app.processEvents()
        time.sleep(0.01)


def run(app: QApplication, folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    lines, failures = [], 0
    try:
        samples = folder / "Samples"
        make_samples(samples)
        for target in (*IMAGE_FORMATS, *VIDEO_FORMATS):
            for item in scan([samples / "Logos" / "badge.png", samples / "ball.mp4"], False):
                options = Options(
                    target.key, target.key, output_dir=folder / "Every format", still_seconds=0.5
                )
                result = convert_item(item, options, OutputNames(options))
                failures += result.status != "done"
                lines.append(f"{result.status:7} {item.path.name} to {target.key} {result.message}")

        window = MainWindow(QSettings(str(folder / "settings.ini"), QSettings.Format.IniFormat))
        window.show()
        _wait(app, window.isVisible, 5)
        for _ in range(20):
            app.processEvents()
        window.grab().save(str(folder / "window-empty.png"))
        window.add_sources([samples])
        _wait(app, lambda: len(window.model.rows) == 5, 20)
        names = [row.item.path.name for row in window.model.rows]
        window.background.select((255, 194, 26))
        window.image_to.select("webp")
        window.table.selectRow(names.index("badge.png"))
        _wait(app, lambda: "transparent" in window.caption.text(), 20)
        window.grab().save(str(folder / "window-files.png"))
        window.start_conversion()
        _wait(app, lambda: window._batch is None, 120)
        window.grab().save(str(folder / "window-done.png"))
        for row in window.model.rows:
            failures += row.status != "done"
            lines.append(f"{row.status:7} window: {row.item.path.name} {row.message}")
        window.close()
    except Exception:
        failures += 1
        lines.append(traceback.format_exc())
    lines.append(f"{failures} failed" if failures else "All good")
    (folder / "report.txt").write_text("\n".join(lines), encoding="utf-8")
    return 1 if failures else 0
