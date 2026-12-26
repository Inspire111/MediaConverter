"""Finding files, choosing where results go, and running a whole batch."""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .formats import FORMATS, input_kind
from .images import convert_image
from .options import Cancelled, ConversionError, Options, Task
from .shrink import output_format, shrink_image, shrink_video
from .videos import convert_image_to_video, convert_video

OUTPUT_FOLDER = "Converted"
SKIPPED_FOLDERS = {"$recycle.bin", "system volume information", "__macosx"}


@dataclass(frozen=True)
class Item:
    """A file to convert. `root` is the folder the user added, if it came from one."""

    path: Path
    kind: str  # "image" or "video"
    size: int
    root: Path | None = None

    @property
    def folder(self) -> Path:
        """Folder inside `root`, or "." when there is none."""
        return self.path.parent.relative_to(self.root) if self.root else Path(".")


@dataclass(frozen=True)
class Result:
    status: str  # "done", "skipped", "failed" or "stopped"
    message: str = ""
    output: Path | None = None


# Finding files


def scan(
    sources: Iterable[Path],
    include_subfolders: bool,
    output_dir: Path | None = None,
    cancel: threading.Event | None = None,
) -> Iterator[Item]:
    """Yield every image and video in the given files and folders, each one once."""
    seen: set[str] = set()
    for source in sources:
        if source.is_dir():
            found = _walk(source, include_subfolders, output_dir)
            root = source
        else:
            found, root = [source], None
        for path in found:
            if cancel and cancel.is_set():
                return
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            kind = input_kind(path)
            if kind is None:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            seen.add(key)
            yield Item(path, kind, size, root)


def _walk(root: Path, include_subfolders: bool, output_dir: Path | None) -> Iterator[Path]:
    # Earlier results must not be converted again.
    ignore = {os.path.normcase(os.path.abspath(root / OUTPUT_FOLDER))}
    if output_dir and os.path.normcase(output_dir) != os.path.normcase(root):
        ignore.add(os.path.normcase(os.path.abspath(output_dir)))
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = sorted(
            name
            for name in subfolders
            if include_subfolders
            and not name.startswith(".")
            and name.lower() not in SKIPPED_FOLDERS
            and os.path.normcase(os.path.abspath(os.path.join(folder, name))) not in ignore
        )
        for name in sorted(files, key=str.lower):
            if not name.startswith("."):
                yield Path(folder, name)


# Choosing where results go


class OutputNames:
    """Hands out output paths so that no two files in a batch end up with the same one."""

    def __init__(self, options: Options):
        self.options = options
        self._taken: set[str] = set()
        self._lock = threading.Lock()

    def folder_for(self, item: Item) -> Path:
        if self.options.output_dir is None:
            return (item.root or item.path.parent) / OUTPUT_FOLDER / item.folder
        if item.root is None:
            return self.options.output_dir
        return self.options.output_dir / (item.root.name or "Drive") / item.folder

    def reserve(self, item: Item, ext: str) -> Path | None:
        """Return the path to write, or None when an existing file means skipping this one."""
        folder = self.folder_for(item)
        with self._lock:
            number = 0
            while True:
                suffix = f" ({number})" if number else ""
                path = folder / f"{item.path.stem}{suffix}{ext}"
                key = os.path.normcase(os.path.abspath(path))
                is_source = key == os.path.normcase(os.path.abspath(item.path))
                if key not in self._taken and not is_source:
                    if not path.exists() or self.options.if_exists == "replace":
                        self._taken.add(key)
                        return path
                    if self.options.if_exists == "skip":
                        return None
                number += 1


# Converting


def target_for(item: Item, options: Options) -> str | None:
    if options.shrink:
        return output_format(item.path, item.kind)
    return options.image_to if item.kind == "image" else options.video_to


def convert_item(
    item: Item,
    options: Options,
    names: OutputNames,
    progress: Callable[[float], None] = lambda _fraction: None,
    cancel: threading.Event | None = None,
) -> Result:
    """Convert one file. Problems come back as a Result, never as an exception."""
    cancel = cancel or threading.Event()
    target = target_for(item, options)
    if target is None:
        return Result("skipped", "Left as is")
    if cancel.is_set():
        return Result("stopped")
    partial: Path | None = None
    try:
        final = names.reserve(item, FORMATS[target].ext)
        if final is None:
            return Result("skipped", "Already exists")
        final.parent.mkdir(parents=True, exist_ok=True)
        # Write under a temporary name so a stopped or failed job never leaves a broken file.
        partial = final.with_name(f"~{final.stem}.partial{final.suffix}")
        task = Task(item.path, partial, target, options, progress, cancel)
        if options.shrink:
            note = _shrink(item, task)
        elif item.kind == "video":
            note = convert_video(task)
        elif FORMATS[target].kind == "video":
            note = convert_image_to_video(task)
        else:
            note = convert_image(task)
        task.check_cancel()
        os.replace(partial, final)
        return Result("done", note, final)
    except Cancelled:
        return Result("stopped")
    except ConversionError as exc:
        return Result("failed", str(exc))
    except MemoryError:
        return Result("failed", "Not enough memory for this file")
    except PermissionError:
        return Result("failed", "No permission to read this file or write to that folder")
    except FileNotFoundError:
        return Result("failed", "The file was moved or deleted")
    except Exception as exc:  # one odd file must not stop the rest of the batch
        return Result("failed", str(exc)[:200] or type(exc).__name__)
    finally:
        if partial is not None:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass


def _shrink(item: Item, task: Task) -> str:
    limit = task.options.shrink.limit(item.size)
    same_format = item.path.suffix.lower() == FORMATS[task.target].ext
    if item.size <= limit and same_format:
        shutil.copyfile(item.path, task.dst)
        return "already small enough"
    if item.kind == "video":
        return shrink_video(task, limit)
    return shrink_image(task, limit)


def run_batch(
    items: list[Item],
    options: Options,
    on_progress: Callable[[int, float], None],
    on_result: Callable[[int, Result], None],
    cancel: threading.Event,
) -> None:
    """Convert every item: several images at a time, then videos one by one.

    FFmpeg already uses every processor core, so running two videos at once gains nothing.
    """
    names = OutputNames(options)

    def work(index: int) -> None:
        on_progress(index, 0.0)
        result = convert_item(
            items[index], options, names, lambda part: on_progress(index, part), cancel
        )
        on_result(index, result)

    def uses_ffmpeg(item: Item) -> bool:
        target = target_for(item, options)
        return target is not None and (item.kind == "video" or FORMATS[target].kind == "video")

    light = [i for i, item in enumerate(items) if not uses_ffmpeg(item)]
    heavy = [i for i, item in enumerate(items) if uses_ffmpeg(item)]
    for indexes, workers in ((light, min(4, os.cpu_count() or 2)), (heavy, 1)):
        with ThreadPoolExecutor(workers) as pool:
            for future in [pool.submit(work, index) for index in indexes]:
                future.result()
