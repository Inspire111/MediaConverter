"""Video conversion, built on the FFmpeg program that ships with the app."""

from __future__ import annotations

import io
import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageSequence

from . import images
from .formats import FORMATS
from .options import RGB, ConversionError, Options, Task

# Keeps a console window from flashing up on Windows each time FFmpeg starts.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

STILL_FPS = 30
MAX_SIDE_FROM_IMAGE = 3840  # many players refuse larger H.264 video
MOTION_IMAGE = {  # frames per second and widest side for GIF, WebP and APNG made from video
    "small": (10, 480),
    "balanced": (15, 720),
    "best": (25, 0),
}
MPEG_RATES = (24000 / 1001, 24, 25, 30000 / 1001, 30, 50, 60000 / 1001, 60)
AUDIO_RATE = {"small": "128k", "balanced": "192k", "best": "256k"}
BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
EVEN = "scale=w='max(2,trunc(iw/2)*2)':h='max(2,trunc(ih/2)*2)'"


@dataclass
class VideoInfo:
    stream: str  # FFmpeg's name for the picture stream, such as "0:0"
    codec: str
    pix_fmt: str
    width: int
    height: int
    fps: float
    duration: float
    alpha: bool
    hdr: bool
    audio: str | None  # audio codec name


# Talking to FFmpeg


@lru_cache(maxsize=1)
def ffmpeg_path() -> str:
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except RuntimeError as exc:
        raise ConversionError("FFmpeg is missing. Download the app again.") from exc


@lru_cache(maxsize=1)
def _has_zscale() -> bool:
    listing = _capture(["-filters"]).stdout.decode("utf-8", "replace")
    return " zscale " in listing


def _capture(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-nostdin", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=NO_WINDOW,
        check=False,
    )


def probe(path: Path) -> VideoInfo:
    """Read a video's properties from the summary FFmpeg prints about it."""
    text = _capture(["-i", str(path)]).stderr.decode("utf-8", "replace")
    # Each stream's own lines, so that one stream's tags are not read as another's.
    blocks = re.split(r"\n(?=\s*Stream #0:)", text)
    picture = next(
        (b for b in blocks if re.search(r"Stream #0:.*Video:", b) and "attached pic" not in b), None
    )
    if picture is None:
        raise ConversionError(_explain(text, "There is no video in this file"))
    head = picture.strip().splitlines()[0]
    size = re.search(r", ([1-9]\d{0,4})x([1-9]\d{0,4})", head)
    if not size:
        raise ConversionError("Damaged: the video's size can't be read")
    fps = re.search(r"([\d.]+)(k?) (?:fps|tbr)", head)
    rate = float(fps[1]) * (1000 if fps[2] else 1) if fps else 25.0
    clock = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    pix_fmt = re.search(r"Video: [^,]*, (\w+)", head)
    pix_fmt = pix_fmt[1] if pix_fmt else ""
    audio = re.search(r"Stream #0:.*Audio: (\w+)", text)
    return VideoInfo(
        stream=re.search(r"Stream #(0:\d+)", head)[1],
        codec=re.search(r"Video: (\w+)", head)[1],
        pix_fmt=pix_fmt,
        width=int(size[1]),
        height=int(size[2]),
        fps=rate if 1 <= rate <= 240 else 25.0,
        duration=int(clock[1]) * 3600 + int(clock[2]) * 60 + float(clock[3]) if clock else 0.0,
        alpha=bool(
            re.search(r"alpha_mode\s*:\s*1", picture, re.IGNORECASE)
            or re.match(r"(yuva|gbrap|rgba|bgra|argb|abgr|ya8|ya16)", pix_fmt)
        ),
        hdr="arib-std-b67" in head or "smpte2084" in head,
        audio=audio[1] if audio else None,
    )


def _explain(log: str, fallback: str) -> str:
    """Turn FFmpeg's log into one sentence a person can act on."""
    known = {
        "No space left on device": "The disk is full",
        "Permission denied": "Windows won't allow writing to this folder",
        "moov atom not found": "Damaged, or the recording never finished",
        "Invalid data found when processing input": "Damaged, or not really a video",
        "No such file or directory": "The file was moved or deleted",
    }
    for needle, message in known.items():
        if needle in log:
            return message
    return fallback


def _run(
    args: list[str],
    task: Task,
    seconds: float = 0,
    span: tuple[float, float] = (0.0, 1.0),
    feed: Iterable[bytes] | None = None,
) -> None:
    """Run FFmpeg, report progress, and stop it when the user cancels.

    `span` is the part of the whole job this run covers. `feed` supplies raw frames on stdin.
    """
    task.check_cancel()
    command = [ffmpeg_path(), "-hide_banner", "-y", "-loglevel", "error"]
    command += ["-progress", "pipe:1", "-stats_period", "0.3"] if feed is None else []
    command += args
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL if feed is None else subprocess.PIPE,
            stdout=subprocess.PIPE if feed is None else subprocess.DEVNULL,
            stderr=log,
            creationflags=NO_WINDOW,
        )
        try:
            if feed is None:
                for line in process.stdout:
                    task.check_cancel()
                    done = re.match(rb"out_time_(?:us|ms)=(\d+)", line)
                    if done and seconds > 0:
                        part = min(1.0, int(done[1]) / 1_000_000 / seconds)
                        task.progress(span[0] + (span[1] - span[0]) * part)
            else:
                try:
                    for chunk in feed:
                        task.check_cancel()
                        process.stdin.write(chunk)
                    process.stdin.close()
                except OSError:
                    pass  # FFmpeg quit early; its exit code and log say why
            while True:
                try:
                    process.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    task.check_cancel()
        except BaseException:
            process.kill()
            process.wait()
            raise
        finally:
            for pipe in (process.stdin, process.stdout):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        if process.returncode:
            log.seek(0)
            text = log.read().decode("utf-8", "replace").strip()
            last = text.splitlines()[-1] if text else f"code {process.returncode}"
            raise ConversionError(_explain(text, f"FFmpeg stopped: {last[:200]}"))
    task.progress(span[1])


# Building the command


def _hex(color: RGB) -> str:
    return "0x{:02X}{:02X}{:02X}".format(*color)


def _input(src: Path, info: VideoInfo) -> list[str]:
    # FFmpeg's own VP8/VP9 decoders ignore transparency; the libvpx ones read it.
    decoder = {"vp9": "libvpx-vp9", "vp8": "libvpx"}.get(info.codec) if info.alpha else None
    return [*(["-c:v", decoder] if decoder else []), "-i", str(src)]


def _fill_filter(color: RGB) -> str:
    """Paint a solid color behind every frame."""
    return (
        "format=rgba,split[front][copy];"
        f"[copy]drawbox=c={_hex(color)}:t=fill:replace=1[back];"
        "[back][front]overlay=format=rgb"
    )


def _picture_filters(info: VideoInfo, target: str, options: Options) -> tuple[list[str], bool]:
    """Return the filters every output needs and whether transparency survives them."""
    if info.alpha:
        if options.fill is not None or not FORMATS[target].alpha:
            return [_fill_filter(options.backdrop)], False
        return [], True
    if info.hdr and _has_zscale():
        # Without this, HDR phone footage looks grey and washed out on normal screens.
        return [
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        ], False
    return [], False


def _encoder(target: str, options: Options, alpha: bool, fps: float, has_audio: bool) -> list[str]:
    """Codec settings for a video container."""
    level = {"small": 0, "balanced": 1, "best": 2}[options.quality]
    rate = AUDIO_RATE[options.quality]
    plain = ["-pix_fmt", "yuv420p"]

    if target == "webm":
        video = ["-c:v", "libvpx-vp9", "-crf", ("40", "32", "22")[level], "-b:v", "0"]
        video += ["-row-mt", "1", "-deadline", "good", "-cpu-used", "4"]
        video += ["-pix_fmt", "yuva420p", "-auto-alt-ref", "0"] if alpha else plain
        audio = ["-c:a", "libopus", "-ac", "2", "-b:a", rate]
    elif target == "mov" and alpha:
        video = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"]
        video += ["-vendor", "apl0"]
        audio = ["-c:a", "aac", "-b:a", rate]
    elif target == "avi":
        video = ["-c:v", "mpeg4", "-vtag", "xvid", "-q:v", ("8", "4", "2")[level], *plain]
        audio = ["-c:a", "libmp3lame", "-ac", "2", "-ar", "48000", "-b:a", rate]
    elif target == "wmv":
        video = ["-c:v", "wmv2", "-q:v", ("8", "4", "2")[level], *plain]
        audio = ["-c:a", "wmav2", "-ac", "2", "-ar", "48000", "-b:a", rate]
    elif target == "mpg":
        nearest = min(MPEG_RATES, key=lambda r: abs(r - fps))
        video = ["-c:v", "mpeg2video", "-q:v", ("8", "4", "2")[level], "-r", f"{nearest:.5f}"]
        video += ["-maxrate", "40M", "-bufsize", "8M", *plain]
        audio = ["-c:a", "mp2", "-ac", "2", "-ar", "48000", "-b:a", rate]
    elif target == "ogv":
        video = ["-c:v", "libtheora", "-q:v", ("5", "7", "9")[level], *plain]
        audio = ["-c:a", "libvorbis", "-ac", "2", "-b:a", rate]
    else:
        video = ["-c:v", "libx264", "-crf", ("28", "21", "16")[level], "-preset", "medium", *plain]
        audio = ["-c:a", "aac", "-b:a", rate]
        if target in ("flv", "3gp"):
            audio += ["-ac", "2", "-ar", "44100"]
    if target in ("mp4", "mov", "m4v", "3gp"):
        video += ["-movflags", "+faststart"]
    return video + (audio if has_audio else ["-an"])


def _container(target: str) -> list[str]:
    names = {"mkv": "matroska", "wmv": "asf", "mpg": "mpeg", "ts": "mpegts", "ogv": "ogg"}
    if target in ("m4v", "mov", "mp4"):
        return ["-f", "mp4" if target != "mov" else "mov"]
    return ["-f", names.get(target, target)]


# The conversions


def convert_video(task: Task) -> str:
    """Convert a video to any format. Returns a note, or an empty string."""
    info = probe(task.src)
    target = FORMATS[task.target]
    if target.kind == "video":
        return _video_to_video(task, info)
    if target.animated:
        _video_to_motion_image(task, info)
        return ""
    images.write_still(grab_frame(task.src, task.options.frame_at, info), task)
    return "one frame"


def _video_to_video(task: Task, info: VideoInfo) -> str:
    if _can_repackage(task, info):
        try:
            _repackage(task, info)
            return "no quality loss"
        except ConversionError:
            task.progress(0.0)  # odd stream inside, so convert it the normal way
    filters, alpha = _picture_filters(info, task.target, task.options)
    converted = bool(filters)
    if converted:
        filters.append(f"{EVEN}:out_color_matrix=bt709:out_range=tv")
    else:
        filters.append(EVEN)
    args = [
        *_input(task.src, info),
        "-filter_complex",
        f"[{info.stream}]{','.join(filters)}[v]",
        *("-map", "[v]", "-map", "0:a:0?", "-sn", "-dn"),
        *_encoder(task.target, task.options, alpha, info.fps, info.audio is not None),
        *(BT709 if converted else []),
        *_container(task.target),
        str(task.dst),
    ]
    _run(args, task, info.duration)
    return ""


def _can_repackage(task: Task, info: VideoInfo) -> bool:
    """True when the streams already suit the new container and can be copied as they are."""
    return (
        task.target in ("mp4", "mov", "mkv", "m4v")
        and task.options.quality != "small"
        and info.codec == "h264"
        and info.pix_fmt in ("yuv420p", "yuvj420p")
        and not info.hdr
        and info.audio in (None, "aac", "mp3")
    )


def _repackage(task: Task, info: VideoInfo) -> None:
    args = ["-i", str(task.src), "-map", info.stream, "-map", "0:a:0?", "-c", "copy"]
    args += ["-sn", "-dn"]
    if task.target != "mkv":
        args += ["-movflags", "+faststart"]
    _run([*args, *_container(task.target), str(task.dst)], task, info.duration)


def _video_to_motion_image(task: Task, info: VideoInfo) -> None:
    filters, alpha = _picture_filters(info, task.target, task.options)
    fps, widest = MOTION_IMAGE[task.options.quality]
    filters.append(f"fps={min(fps, info.fps):.4f}")
    if widest and max(info.width, info.height) > widest:
        filters.append(
            f"scale=w={widest}:h={widest}:force_original_aspect_ratio=decrease:flags=lanczos"
        )
    chain = f"[{info.stream}]{','.join(filters)}"
    source = _input(task.src, info)

    if task.target == "gif":
        # Two passes: GIF holds 256 colors, so choose the best ones for this video first.
        with tempfile.TemporaryDirectory() as folder:
            palette = str(Path(folder) / "palette.png")
            pick = f"palettegen=stats_mode=diff:reserve_transparent={int(alpha)}"
            head = f"{chain},format=rgba" if alpha else chain
            _run(
                [*source, "-filter_complex", f"{head},{pick}[p]", "-map", "[p]", palette],
                task,
                info.duration,
                (0.0, 0.4),
            )
            use = "paletteuse=dither=sierra2_4a" + (":alpha_threshold=128" if alpha else "")
            graph = f"{head}[v];[v][1:v]{use}[out]"
            _run(
                [*source, "-i", palette, "-filter_complex", graph, "-map", "[out]"]
                + ["-loop", "0", "-f", "gif", str(task.dst)],
                task,
                info.duration,
                (0.4, 1.0),
            )
        return

    if task.target == "webp":
        quality = str(images.QUALITY["webp"][task.options.quality])
        pixels = "yuva420p" if alpha else "yuv420p"
        encoder = ["-c:v", "libwebp_anim", "-q:v", quality, "-pix_fmt", pixels]
        encoder += ["-loop", "0", "-f", "webp"]
    else:
        encoder = ["-c:v", "apng", "-pix_fmt", "rgba" if alpha else "rgb24"]
        encoder += ["-plays", "0", "-f", "apng"]
    _run(
        [*source, "-filter_complex", f"{chain}[v]", "-map", "[v]", *encoder, str(task.dst)],
        task,
        info.duration,
    )


def grab_frame(src: Path, at: float, info: VideoInfo | None = None) -> Image.Image:
    """Return one frame of a video as a picture. Falls back to the start near the end."""
    info = info or probe(src)
    tone = _picture_filters(info, "png", Options())[0]
    for second in dict.fromkeys((max(0.0, at), max(0.0, info.duration - 0.2), 0.0)):
        if info.duration and second > info.duration:
            continue
        result = _capture(
            [*("-ss", f"{second:.3f}"), *_input(src, info), "-map", info.stream]
            + (["-vf", ",".join(tone)] if tone else [])
            + ["-frames:v", "1", "-pix_fmt", "rgba" if info.alpha else "rgb24"]
            + ["-c:v", "png", "-f", "image2pipe", "-"]
        )
        if result.stdout:
            return Image.open(io.BytesIO(result.stdout))
    log = result.stderr.decode("utf-8", "replace")
    raise ConversionError(_explain(log, "No picture could be read from this video"))


def convert_image_to_video(task: Task) -> str:
    """Turn a still image into a short clip, or an animated image into a video."""
    with images.open_image(task.src) as im:
        if images.is_animation(im):
            _animation_to_video(im, task)
            return ""
        picture = images.apply_background(images.normalise(im), task.target, task.options)
    picture = _fit(picture)
    alpha = picture.mode == "RGBA"
    seconds = max(0.1, task.options.still_seconds)
    with tempfile.TemporaryDirectory() as folder:
        still = str(Path(folder) / "still.png")
        picture.save(still, compress_level=1)
        args = ["-loop", "1", "-framerate", str(STILL_FPS), "-t", f"{seconds:.3f}", "-i", still]
        _run([*args, *_from_rgb(task, alpha, STILL_FPS)], task, seconds)
    return f"{seconds:g} s clip"


def _from_rgb(task: Task, alpha: bool, fps: float) -> list[str]:
    return [
        *("-vf", f"{EVEN}:out_color_matrix=bt709:out_range=tv"),
        *_encoder(task.target, task.options, alpha, fps, has_audio=False),
        *BT709,
        *_container(task.target),
        str(task.dst),
    ]


def _fit(picture: Image.Image) -> Image.Image:
    picture = picture.convert("RGBA" if picture.mode == "RGBA" else "RGB")
    picture.info.clear()  # a leftover color profile would tint the video
    if max(picture.size) > MAX_SIDE_FROM_IMAGE:
        picture.thumbnail((MAX_SIDE_FROM_IMAGE, MAX_SIDE_FROM_IMAGE), Image.Resampling.LANCZOS)
    return picture


def _animation_to_video(im: Image.Image, task: Task) -> None:
    total = images.frame_count(im)
    durations = []
    for frame in ImageSequence.Iterator(im):
        durations.append(max(10, int(frame.info.get("duration") or 100)))
    step = max(20, min(durations))  # milliseconds per video frame, at most 50 fps
    fps = 1000 / step
    im.seek(0)
    alpha = FORMATS[task.target].alpha and task.options.fill is None
    mode = "RGBA" if alpha else "RGB"
    size = _fit(im.copy().convert("RGB")).size

    def frames() -> Iterable[bytes]:
        clock, written = 0, 0
        for index, frame in enumerate(ImageSequence.Iterator(im)):
            picture = images.apply_background(
                images.normalise(frame.copy()), task.target, task.options
            )
            picture = _fit(picture).convert(mode)
            if picture.size != size:
                picture = picture.resize(size)
            data = picture.tobytes()
            clock += durations[index]
            # Frames can last different times; repeat each one until the clock catches up.
            while written * step < clock or written == 0:
                yield data
                written += 1
            task.progress(0.95 * (index + 1) / total)

    args = ["-f", "rawvideo", "-pix_fmt", mode.lower() if alpha else "rgb24"]
    args += ["-s", f"{size[0]}x{size[1]}", "-framerate", f"1000/{step}", "-i", "pipe:0"]
    _run([*args, *_from_rgb(task, alpha, fps)], task, feed=frames())
