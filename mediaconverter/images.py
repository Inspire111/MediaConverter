"""Image reading and writing, built on Pillow."""

from __future__ import annotations

import io
from pathlib import Path

import pillow_heif
from PIL import Image, ImageCms, ImageOps, ImageSequence, UnidentifiedImageError

from .formats import FORMATS
from .options import RGB, ConversionError, Options, Task

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 1_000_000_000  # these are the user's own files, so allow big scans

SVG_MIN_SIDE = 1024
QUALITY = {
    "jpg": {"small": 65, "balanced": 85, "best": 95},
    "webp": {"small": 60, "balanced": 82, "best": 95},
    "avif": {"small": 45, "balanced": 65, "best": 85},
    "heic": {"small": 45, "balanced": 65, "best": 85},
    "jp2": {"small": 32, "balanced": 38, "best": 46},  # signal-to-noise ratio in dB
}
SIDE_LIMITS = {"jpg": 65500, "jpeg": 65500, "webp": 16383, "gif": 65535}
KEEPS_EXIF = {"jpg", "jpeg", "png", "webp", "tiff", "avif", "heic"}
KEEPS_PROFILE = KEEPS_EXIF | {"jp2"}


# Reading


def open_image(path: Path) -> Image.Image:
    if path.suffix.lower() == ".svg":
        return _render_svg(path)
    try:
        return Image.open(path)
    except UnidentifiedImageError as exc:
        raise ConversionError("Damaged, or not really an image") from exc


def _render_svg(path: Path) -> Image.Image:
    from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        raise ConversionError("This SVG can't be read")
    size = renderer.defaultSize()
    if size.isEmpty():
        size = QSize(SVG_MIN_SIDE, SVG_MIN_SIDE)
    if max(size.width(), size.height()) < SVG_MIN_SIDE:
        size.scale(SVG_MIN_SIDE, SVG_MIN_SIDE, Qt.AspectRatioMode.KeepAspectRatio)
    canvas = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    canvas.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data())))


def frame_count(im: Image.Image) -> int:
    return getattr(im, "n_frames", 1)


def is_animation(im: Image.Image) -> bool:
    return frame_count(im) > 1 and im.format in {"GIF", "WEBP", "PNG", "AVIF"}


def normalise(im: Image.Image) -> Image.Image:
    """Apply the camera rotation and reduce any pixel layout to L, RGB or RGBA."""
    im = ImageOps.exif_transpose(im)
    if im.mode in ("L", "RGB", "RGBA"):
        if "transparency" in im.info and im.mode != "RGBA":
            im = im.convert("RGBA")
    elif im.mode.startswith("I;16"):
        im = im.point(lambda v: v / 256).convert("L")
    elif im.mode == "I":
        low, high = im.getextrema()
        scale = 256 if high > 255 or low < 0 else 1
        im = im.point(lambda v: v / scale).convert("L")
    elif im.mode == "F":
        low, high = im.getextrema()
        span = (high - low) or 1
        im = im.point(lambda v: v * (255 / span) - low * (255 / span)).convert("L")
    elif im.mode == "CMYK":
        im = _from_cmyk(im)
    elif im.mode == "1":
        im = im.convert("L")
    elif im.mode in ("P", "PA", "LA", "La", "RGBa"):
        im = im.convert("RGBA" if im.mode != "P" or "transparency" in im.info else "RGB")
    else:
        im = im.convert("RGB")
    if im.mode == "RGBA" and im.getchannel("A").getextrema()[0] == 255:
        im = im.convert("RGB")  # an alpha channel that hides nothing only wastes space
    return im


def _from_cmyk(im: Image.Image) -> Image.Image:
    profile = im.info.get("icc_profile")
    if profile:
        try:
            result = ImageCms.profileToProfile(
                im, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
            result.info.pop("icc_profile", None)
            return result
        except ImageCms.PyCMSError:
            pass
    result = im.convert("RGB")
    result.info.pop("icc_profile", None)
    return result


def has_transparency(im: Image.Image) -> bool:
    return im.mode == "RGBA"  # normalise() drops alpha channels that hide nothing


def flatten(im: Image.Image, color: RGB) -> Image.Image:
    """Put a solid color behind the picture. Soft edges blend into it."""
    if im.mode != "RGBA":
        return im
    if im.info.get("icc_profile"):
        color = _color_in_profile(color, im.info["icc_profile"])
    backdrop = Image.new("RGBA", im.size, (*color, 255))
    result = Image.alpha_composite(backdrop, im).convert("RGB")
    result.info = dict(im.info)
    return result


def _color_in_profile(color: RGB, profile: bytes) -> RGB:
    """Translate the picked sRGB color so it looks the same inside a wide-gamut picture."""
    try:
        pixel = ImageCms.profileToProfile(
            Image.new("RGB", (1, 1), color), ImageCms.createProfile("sRGB"), io.BytesIO(profile)
        )
        return pixel.getpixel((0, 0))
    except (ImageCms.PyCMSError, OSError, ValueError):
        return color


def apply_background(im: Image.Image, target: str, options: Options) -> Image.Image:
    if options.fill is not None or not FORMATS[target].alpha:
        return flatten(im, options.backdrop)
    return im


# Writing


def convert_image(task: Task) -> str:
    """Convert an image file to another image format. Returns a note, or an empty string."""
    target = FORMATS[task.target]
    with open_image(task.src) as im:
        count = frame_count(im)
        if is_animation(im) and target.animated:
            _save_animation(im, task)
            return ""
        if count > 1 and target.pages:
            _save_pages(im, task)
            return ""
        note = ""
        if count > 1:
            note = "first frame only" if is_animation(im) else "first page only"
            im.seek(0)
        write_still(im, task)
        return note


def write_still(im: Image.Image, task: Task) -> None:
    source_info = dict(im.info)
    im = normalise(im)
    task.check_cancel()
    im = apply_background(im, task.target, task.options)
    limit = SIDE_LIMITS.get(task.target)
    if limit and max(im.size) > limit:
        raise ConversionError(f"Too large for {FORMATS[task.target].label} (limit {limit:,} px)")
    if task.target in ("ico", "icns"):
        im = _square(im, task.options)
    if task.target == "gif":
        im = _hard_edges(im)
    save_args = _save_args(task.target, task.options, im)
    if task.target in KEEPS_EXIF:
        exif = im.info.get("exif")
        if exif and "exif" in source_info:
            save_args["exif"] = exif
    if task.target in KEEPS_PROFILE and im.info.get("icc_profile"):
        save_args["icc_profile"] = im.info["icc_profile"]
    im.info.pop("transparency", None)
    im.save(task.dst, **save_args)
    task.progress(1.0)


def _save_args(target: str, options: Options, im: Image.Image) -> dict:
    quality = options.quality
    if target in ("jpg", "jpeg"):
        args = {"format": "JPEG", "quality": QUALITY["jpg"][quality], "optimize": True}
        if quality == "best":
            args["subsampling"] = 0
        return args
    if target == "webp":
        return {"format": "WEBP", "quality": QUALITY["webp"][quality], "method": 4}
    if target == "avif":
        return {"format": "AVIF", "quality": QUALITY["avif"][quality], "speed": 6}
    if target == "heic":
        return {"format": "HEIF", "quality": QUALITY["heic"][quality]}
    if target == "jp2":
        return {
            "format": "JPEG2000",
            "quality_mode": "dB",
            "quality_layers": [QUALITY["jp2"][quality]],
            "irreversible": True,
        }
    if target in ("png", "apng"):
        return {"format": "PNG"}
    if target == "tiff":
        return {"format": "TIFF", "compression": "tiff_lzw"}
    if target == "tga":
        return {"format": "TGA", "compression": "tga_rle"}
    if target == "ico":
        side = max(im.size)
        sizes = [s for s in (16, 24, 32, 48, 64, 128, 256) if s <= side] or [side]
        return {"format": "ICO", "sizes": [(s, s) for s in sizes]}
    if target == "pdf":
        return {"format": "PDF", "resolution": 150.0, "quality": 92}
    return {"format": {"ppm": "PPM", "icns": "ICNS"}.get(target, target.upper())}


def _square(im: Image.Image, options: Options) -> Image.Image:
    """Icons must be square, so center the picture on a square canvas."""
    side = max(im.size)
    if im.width == im.height:
        return im
    color = (*options.fill, 255) if options.fill else (0, 0, 0, 0)
    canvas = Image.new("RGBA", (side, side), color)
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return canvas


def _hard_edges(im: Image.Image) -> Image.Image:
    """GIF pixels are either clear or solid, so round soft edges to one or the other."""
    if im.mode != "RGBA":
        return im
    im = im.copy()
    im.putalpha(im.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
    return im


def _save_animation(im: Image.Image, task: Task) -> None:
    frames, durations = [], []
    total = frame_count(im)
    loop = im.info.get("loop", 0)
    for index, frame in enumerate(ImageSequence.Iterator(im)):
        task.check_cancel()
        durations.append(int(frame.info.get("duration") or 100))
        picture = apply_background(normalise(frame.copy()), task.target, task.options)
        picture = picture.convert("RGBA" if picture.mode == "RGBA" else "RGB")
        frames.append(_hard_edges(picture) if task.target == "gif" else picture)
        task.progress(0.6 * (index + 1) / total)
    if any(f.mode == "RGBA" for f in frames):
        frames = [f.convert("RGBA") for f in frames]
    for frame in frames:
        frame.info.clear()
    save_args = _save_args(task.target, task.options, frames[0])
    if task.target == "gif":
        save_args["disposal"] = 2 if frames[0].mode == "RGBA" else 1
    if task.target == "apng":
        save_args["default_image"] = False
    frames[0].save(
        task.dst,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=loop,
        **save_args,
    )
    task.progress(1.0)


def _save_pages(im: Image.Image, task: Task) -> None:
    pages = []
    for index in range(frame_count(im)):
        task.check_cancel()
        im.seek(index)
        pages.append(apply_background(normalise(im.copy()), task.target, task.options))
        task.progress(0.6 * (index + 1) / frame_count(im))
    pages[0].save(
        task.dst,
        save_all=True,
        append_images=pages[1:],
        **_save_args(task.target, task.options, pages[0]),
    )
    task.progress(1.0)
