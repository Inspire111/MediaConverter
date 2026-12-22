"""What can be read, what can be written, and what each output format supports."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Format:
    key: str
    label: str
    kind: str  # "image" or "video"
    ext: str
    alpha: bool = False  # can store transparency
    animated: bool = False  # image format that can hold moving frames
    pages: bool = False  # image format that can hold several pages
    lossy: bool = False  # the quality setting has an effect


def _f(key: str, label: str, kind: str, **flags) -> Format:
    return Format(key=key, label=label, kind=kind, ext=f".{key}", **flags)


OUTPUT_FORMATS: tuple[Format, ...] = (
    _f("png", "PNG", "image", alpha=True),
    _f("jpg", "JPG", "image", lossy=True),
    _f("jpeg", "JPEG", "image", lossy=True),
    _f("webp", "WebP", "image", alpha=True, animated=True, lossy=True),
    _f("avif", "AVIF", "image", alpha=True, lossy=True),
    _f("gif", "GIF", "image", alpha=True, animated=True),
    _f("apng", "APNG (animated PNG)", "image", alpha=True, animated=True),
    _f("heic", "HEIC (iPhone photo)", "image", alpha=True, lossy=True),
    _f("bmp", "BMP", "image"),
    _f("tiff", "TIFF", "image", alpha=True, pages=True),
    _f("ico", "ICO (Windows icon)", "image", alpha=True),
    _f("icns", "ICNS (Mac icon)", "image", alpha=True),
    _f("tga", "TGA", "image", alpha=True),
    _f("dds", "DDS (game texture)", "image", alpha=True),
    _f("jp2", "JPEG 2000", "image", alpha=True, lossy=True),
    _f("qoi", "QOI", "image", alpha=True),
    _f("ppm", "PPM", "image"),
    _f("pcx", "PCX", "image"),
    _f("pdf", "PDF", "image", pages=True),
    _f("mp4", "MP4", "video", lossy=True),
    _f("mov", "MOV", "video", alpha=True, lossy=True),
    _f("mkv", "MKV", "video", lossy=True),
    _f("webm", "WebM", "video", alpha=True, lossy=True),
    _f("avi", "AVI", "video", lossy=True),
    _f("wmv", "WMV", "video", lossy=True),
    _f("m4v", "M4V", "video", lossy=True),
    _f("mpg", "MPG", "video", lossy=True),
    _f("flv", "FLV", "video", lossy=True),
    _f("ts", "TS", "video", lossy=True),
    _f("ogv", "OGV", "video", lossy=True),
    _f("3gp", "3GP", "video", lossy=True),
)

FORMATS: dict[str, Format] = {f.key: f for f in OUTPUT_FORMATS}
IMAGE_FORMATS = tuple(f for f in OUTPUT_FORMATS if f.kind == "image")
VIDEO_FORMATS = tuple(f for f in OUTPUT_FORMATS if f.kind == "video")

IMAGE_INPUTS = frozenset(
    ".png .apng .jpg .jpeg .jpe .jfif .webp .avif .avifs .gif .bmp .dib .tif .tiff .ico .cur "
    ".icns .heic .heif .hif .tga .jp2 .j2k .jpx .jpf .ppm .pgm .pbm .pnm .pcx .dds .qoi .psd "
    ".svg .xbm .xpm .sgi".split()
)
VIDEO_INPUTS = frozenset(
    ".mp4 .m4v .mov .mkv .webm .avi .wmv .asf .flv .f4v .mpg .mpeg .m2v .ts .mts .m2ts .vob "
    ".ogv .3gp .3g2 .mxf .divx .rm .rmvb .dv .y4m".split()
)


def input_kind(path: Path) -> str | None:
    """Return "image", "video", or None when the file is neither."""
    ext = path.suffix.lower()
    if ext in IMAGE_INPUTS:
        return "image"
    if ext == ".ts":
        # TypeScript source files share this extension with MPEG transport streams.
        return "video" if _is_transport_stream(path) else None
    if ext in VIDEO_INPUTS:
        return "video"
    return None


def _is_transport_stream(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(189)
    except OSError:
        return False
    return len(head) == 189 and head[0] == 0x47 and head[188] == 0x47
