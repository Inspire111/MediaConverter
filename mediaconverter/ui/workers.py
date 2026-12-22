"""Background threads, so the window never freezes."""

from __future__ import annotations

import threading
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, QRunnable, QThread, Signal
from PySide6.QtGui import QImage

from .. import images, videos
from ..jobs import Item, Result, run_batch, scan
from ..options import ConversionError, Options

PREVIEW_SIDE = 1600


class ScanThread(QThread):
    """Looks through the added files and folders."""

    counted = Signal(int)
    found = Signal(object)  # list[Item]

    def __init__(self, sources: list[Path], subfolders: bool, output_dir: Path | None, parent):
        super().__init__(parent)
        self._arguments = (list(sources), subfolders, output_dir)
        self.cancel = threading.Event()

    def run(self) -> None:
        items: list[Item] = []
        for item in scan(*self._arguments, cancel=self.cancel):
            items.append(item)
            if len(items) % 250 == 0:
                self.counted.emit(len(items))
        if not self.cancel.is_set():
            self.found.emit(items)


class ConvertThread(QThread):
    """Runs one batch."""

    progressed = Signal(int, float)
    finished_item = Signal(int, object)  # row, Result

    def __init__(self, items: list[Item], options: Options, parent):
        super().__init__(parent)
        self._items, self._options = items, options
        self._last: dict[int, float] = {}
        self.cancel = threading.Event()

    def run(self) -> None:
        run_batch(self._items, self._options, self._progress, self._result, self.cancel)

    def _progress(self, row: int, part: float) -> None:
        # One signal per percent is plenty and keeps the window responsive.
        if part - self._last.get(row, -1.0) >= 0.01:
            self._last[row] = part
            self.progressed.emit(row, part)

    def _result(self, row: int, result: Result) -> None:
        self.finished_item.emit(row, result)


class PreviewSignals(QObject):
    ready = Signal(object, object, str)  # path, QImage or None, caption or problem


class PreviewTask(QRunnable):
    def __init__(self, item: Item, signals: PreviewSignals):
        super().__init__()
        self._item, self._signals = item, signals

    def run(self) -> None:
        image, text = None, ""
        try:
            image, text = self._load()
        except ConversionError as exc:
            text = str(exc)
        except Exception:  # a preview is a nicety; converting reports the real problem
            text = "No preview for this file"
        try:
            self._signals.ready.emit(self._item.path, image, text)
        except RuntimeError:
            pass  # the window closed first

    def _load(self) -> tuple[QImage, str]:
        if self._item.kind == "video":
            info = videos.probe(self._item.path)
            picture = videos.grab_frame(self._item.path, min(1.0, info.duration / 2), info)
            minutes, seconds = divmod(round(info.duration), 60)
            caption = f"{info.width} × {info.height}, {minutes}:{seconds:02}"
            clear = info.alpha
        else:
            with images.open_image(self._item.path) as source:
                caption = f"{source.width} × {source.height}"
                if source.format == "JPEG":
                    source.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))
                picture = images.normalise(source)
            clear = images.has_transparency(picture)
        picture.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.BILINEAR)
        return _to_qimage(picture), caption + (", has transparent areas" if clear else "")


def _to_qimage(picture: Image.Image) -> QImage:
    if picture.mode == "RGBA":
        kind, depth = QImage.Format.Format_RGBA8888, 4
    else:
        picture = picture.convert("RGB")
        kind, depth = QImage.Format.Format_RGB888, 3
    data = picture.tobytes()
    return QImage(data, picture.width, picture.height, picture.width * depth, kind).copy()
