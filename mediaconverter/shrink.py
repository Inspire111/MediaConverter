"""Making files smaller: by a percentage or down to a fixed size.

Each file keeps its format where that format can be made smaller. Quality is lowered first, and
the picture is only resized when quality alone is not enough.
"""

from __future__ import annotations

import io
import tempfile
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageSequence

from . import images, videos
from .formats import FORMATS
from .options import ConversionError, Task, readable_size

# Inputs that keep their own format. Anything else is saved as WebP (pictures) or MP4 (videos).
IMAGE_KEEPS = {
    **{f".{k}": k for k in ("png", "apng", "jpg", "jpeg", "webp", "avif", "gif", "heic")},
    **{f".{k}": k for k in ("bmp", "tiff", "tga", "dds", "jp2", "qoi", "ppm", "pcx")},
    ".jpe": "jpg",
    ".jfif": "jpg",
    ".tif": "tiff",
    ".heif": "heic",
    ".hif": "heic",
}
VIDEO_KEEPS = {f".{k}": k for k in ("mp4", "mov", "mkv", "m4v", "webm")}

# The lowest and highest quality worth using. Below the lowest, a smaller picture looks better.
QUALITY_RANGE = {
    "jpg": (40, 95),
    "jpeg": (40, 95),
    "webp": (35, 95),
    "avif": (35, 90),
    "heic": (35, 90),
    "jp2": (30, 48),  # signal-to-noise ratio in dB
}
SMALLEST_SIDE = 16
BITS_PER_PIXEL = 0.05  # below this, H.264 turns blocky, so the video is scaled down instead
LOWEST_VIDEO_RATE = 20_000  # bits per second


def output_format(path: Path, kind: str) -> str:
    ext = path.suffix.lower()
    if kind == "video":
        return VIDEO_KEEPS.get(ext, "mp4")
    return IMAGE_KEEPS.get(ext, "webp")


def _too_small(limit: int) -> ConversionError:
    return ConversionError(f"Can't get this one down to {readable_size(limit)}")


# Pictures


def _largest_fitting(low: int, high: int, make: Callable[[int], bytes], limit: int):
    """Search for the highest value whose file fits. Returns (value, data) or None."""
    best = None
    while low <= high:
        middle = (low + high) // 2
        data = make(middle)
        if len(data) <= limit:
            best, low = (middle, data), middle + 1
        else:
            high = middle - 1
    return best


def _resized(picture: Image.Image, side: int) -> Image.Image:
    longest = max(picture.size)
    if side >= longest:
        return picture
    size = tuple(max(1, round(n * side / longest)) for n in picture.size)
    smaller = picture.resize(size, Image.Resampling.LANCZOS)
    smaller.info = dict(picture.info)
    return smaller


class _Picture:
    """A picture, moving or not, that can be encoded at any size and quality."""

    def __init__(self, im: Image.Image, task: Task):
        self.task, self.target = task, task.target
        self.durations: list[int] = []
        self.loop = im.info.get("loop", 0)
        moving = images.is_animation(im) and FORMATS[self.target].animated
        moving = moving or (images.is_animation(im) and self.target == "png")
        several = images.frame_count(im) > 1
        pages = several and not images.is_animation(im) and FORMATS[self.target].pages
        self.note = ""
        if several and not (moving or pages):
            self.note = "first frame only"
        frames = ImageSequence.Iterator(im) if moving or pages else [im]
        self.frames = []
        for frame in frames:
            task.check_cancel()
            if moving:
                self.durations.append(int(frame.info.get("duration") or 100))
            picture = images.normalise(frame.copy() if moving or pages else frame)
            self.frames.append(images.apply_background(picture, self.target, task.options))
        if len(self.frames) > 1 and any(f.mode == "RGBA" for f in self.frames):
            self.frames = [f.convert("RGBA") for f in self.frames]
        self.size = self.frames[0].size

    def encode(self, side: int, quality: int | None = None, colors: int = 0) -> bytes:
        self.task.check_cancel()
        frames = [_resized(f, side) for f in self.frames]
        first = frames[0]
        args = images._save_args(self.target, self.task.options, first)
        if quality is not None:
            if self.target == "jp2":
                args["quality_layers"] = [quality]
            else:
                args["quality"] = quality
                args.pop("subsampling", None)
        if self.target in ("png", "apng"):
            args["optimize"] = True
        info = first.info
        if self.target in images.KEEPS_EXIF and info.get("exif"):
            args["exif"] = info["exif"]
        if self.target in images.KEEPS_PROFILE and info.get("icc_profile"):
            args["icc_profile"] = info["icc_profile"]
        if colors:
            method = Image.Quantize.FASTOCTREE if first.mode == "RGBA" else None
            first = first.quantize(colors, method=method)
        if self.target == "gif":
            frames = [images._hard_edges(f) for f in frames]
            first = frames[0]
        first.info.pop("transparency", None)
        if len(frames) > 1:
            args.update(save_all=True, append_images=frames[1:])
            if self.durations:
                args.update(duration=self.durations, loop=self.loop)
                if self.target == "gif":
                    args["disposal"] = 2 if first.mode == "RGBA" else 1
        buffer = io.BytesIO()
        first.save(buffer, **args)
        return buffer.getvalue()


def shrink_image(task: Task, limit: int) -> str:
    """Write `task.src` to `task.dst` in at most `limit` bytes. Returns a note."""
    with images.open_image(task.src) as im:
        picture = _Picture(im, task)
    longest = max(picture.size)
    target = task.target
    quality_range = QUALITY_RANGE.get(target)
    data, side = None, longest
    task.progress(0.2)

    # First try to fit without resizing.
    if quality_range:
        low, high = quality_range
        found = _largest_fitting(low, high, lambda q: picture.encode(longest, q), limit)
        data = found[1] if found else None
    else:
        choices = [0]
        if target == "png" and len(picture.frames) == 1:
            choices.append(256)  # a 256 color palette is often a third of the size
        for colors in choices:
            attempt = picture.encode(longest, colors=colors)
            if len(attempt) <= limit:
                data = attempt
                break
    task.progress(0.6)

    # Then make the picture smaller.
    if data is None:
        if quality_range:
            quality = (quality_range[0] + quality_range[1]) // 2
            make = lambda s: picture.encode(s, quality)  # noqa: E731
        else:
            colors = 256 if target == "png" and len(picture.frames) == 1 else 0
            make = lambda s: picture.encode(s, colors=colors)  # noqa: E731
        found = _largest_fitting(min(SMALLEST_SIDE, longest), longest, make, limit)
        if found is None:
            raise _too_small(limit)
        side, data = found

    task.dst.write_bytes(data)
    task.progress(1.0)
    notes = [readable_size(len(data))]
    if side < longest:
        width, height = _resized(picture.frames[0], side).size
        notes.append(f"resized to {width} × {height}")
    if picture.note:
        notes.append(picture.note)
    if task.src.suffix.lower() not in IMAGE_KEEPS:
        notes.append(f"saved as {FORMATS[target].label}")
    return ", ".join(notes)


# Videos


def shrink_video(task: Task, limit: int) -> str:
    """Encode a video twice over so that it lands at or just under `limit` bytes."""
    info = videos.probe(task.src)
    if info.duration <= 0:
        raise ConversionError("This video's length can't be read, so its size can't be set")
    total = limit * 8 * 0.96 / info.duration  # bits per second, leaving room for the container
    audio = 0
    if info.audio is not None:
        audio = int(min(128_000, max(32_000, total * 0.1)))
        if total - audio < LOWEST_VIDEO_RATE:
            audio = 0  # no room for sound
    video = int(total - audio)

    for _attempt in range(4):
        if video < LOWEST_VIDEO_RATE:
            break
        scale = _encode(task, info, video, audio)
        size = task.dst.stat().st_size
        if size <= limit:
            break
        video = int(video * limit / size * 0.93)
        task.progress(0.0)
    if not task.dst.exists() or task.dst.stat().st_size > limit:
        raise _too_small(limit)

    notes = [readable_size(task.dst.stat().st_size)]
    if scale < 1:
        notes.append("lower resolution")
    if info.audio is not None and not audio:
        notes.append("sound removed")
    if task.src.suffix.lower() not in VIDEO_KEEPS:
        notes.append(f"saved as {FORMATS[task.target].label}")
    return ", ".join(notes)


def _encode(task: Task, info: videos.VideoInfo, video: int, audio: int) -> float:
    """One two-pass encode at the given bit rates. Returns how much the picture was scaled."""
    filters, alpha = videos._picture_filters(info, task.target, task.options)
    converted = bool(filters)
    affordable = video / (min(info.fps, 60) * BITS_PER_PIXEL)  # pixels per frame
    scale = min(1.0, (affordable / (info.width * info.height)) ** 0.5)
    scale = min(1.0, max(scale, 160 / max(info.width, info.height)))
    resize = (
        f"scale=w='max(2,trunc(iw*{scale:.4f}/2)*2)':h='max(2,trunc(ih*{scale:.4f}/2)*2)'"
        ":flags=lanczos"
    )
    if converted:
        resize += ":out_color_matrix=bt709:out_range=tv"
    filters.append(resize)

    webm = task.target == "webm"
    if webm:
        codec = ["-c:v", "libvpx-vp9", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]
        codec += ["-pix_fmt", "yuva420p" if alpha else "yuv420p"]
        codec += ["-auto-alt-ref", "0"] if alpha else []
        sound = ["-c:a", "libopus", "-ac", "2", "-b:a", str(audio)]
    else:
        codec = ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p"]
        sound = ["-c:a", "aac", "-ac", "2", "-b:a", str(audio)]
    # Both passes must see exactly the same frames, or the second one fails.
    codec += ["-b:v", str(video), "-fps_mode", "passthrough"]
    source = [
        *videos._input(task.src, info),
        *("-map", info.stream, "-vf", ",".join(filters), "-sn", "-dn"),
    ]
    with tempfile.TemporaryDirectory() as folder:
        log = ["-passlogfile", str(Path(folder) / "pass")]
        first = [*source, *codec, "-pass", "1", *log, "-an", "-f", "null", "-"]
        videos._run(first, task, info.duration, (0.0, 0.4))
        second = [*source, *codec, "-pass", "2", *log]
        second += ["-map", "0:a:0?", *sound] if audio else ["-an"]
        second += videos.BT709 if converted else []
        second += [] if webm or task.target == "mkv" else ["-movflags", "+faststart"]
        second += [*videos._container(task.target), str(task.dst)]
        videos._run(second, task, info.duration, (0.4, 1.0))
    return scale
