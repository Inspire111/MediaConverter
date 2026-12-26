"""Settings and small types shared by the image and video converters."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

RGB = tuple[int, int, int]
Progress = Callable[[float], None]

QUALITIES = ("small", "balanced", "best")
WHITE: RGB = (255, 255, 255)


class ConversionError(Exception):
    """A failure with a message that is ready to show to the user."""


class Cancelled(Exception):
    """The user pressed Stop."""


def readable_size(size: int) -> str:
    if size < 1000:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1000
        if value < 1000 or unit == "GB":
            break
    return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"


@dataclass(frozen=True)
class Shrink:
    """How small to make each file. Exactly one of the two is set."""

    percent: float | None = None  # how much smaller, so 75 leaves a quarter
    max_bytes: int | None = None

    def limit(self, size: int) -> int:
        """The largest a file of `size` bytes may come out."""
        if self.max_bytes is not None:
            return self.max_bytes
        return int(size * (1 - self.percent / 100))


@dataclass
class Options:
    image_to: str | None = "png"  # None leaves images alone
    video_to: str | None = "mp4"  # None leaves videos alone
    fill: RGB | None = None  # None keeps transparency where the output format can store it
    quality: str = "balanced"
    still_seconds: float = 5.0  # clip length when a still image becomes a video
    frame_at: float = 0.0  # which second to grab when a video becomes a still image
    output_dir: Path | None = None  # None saves to a "Converted" folder beside the originals
    if_exists: str = "rename"  # "rename", "replace" or "skip"
    shrink: Shrink | None = None  # set to make files smaller instead of converting them

    @property
    def backdrop(self) -> RGB:
        """Color used behind clear areas when they cannot stay transparent."""
        return self.fill or WHITE


@dataclass
class Task:
    """One file on its way from src to dst."""

    src: Path
    dst: Path
    target: str
    options: Options
    progress: Progress = lambda _fraction: None
    cancel: threading.Event = field(default_factory=threading.Event)

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled


def hex_to_rgb(text: str) -> RGB | None:
    """Parse "#rgb" or "#rrggbb" (the # is optional). Returns None when it is not a color."""
    text = text.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(c * 2 for c in text)
    if len(text) != 6:
        return None
    try:
        value = int(text, 16)
    except ValueError:
        return None
    return (value >> 16, (value >> 8) & 255, value & 255)


def rgb_to_hex(rgb: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)
