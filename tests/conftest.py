import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from mediaconverter.videos import ffmpeg_path


def make_video(path: Path, *encoder: str, size="160x120", seconds=1, audio=True) -> Path:
    command = [ffmpeg_path(), "-y", "-loglevel", "error"]
    command += ["-f", "lavfi", "-i", f"testsrc=s={size}:r=25:d={seconds}"]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=d={seconds}"]
    subprocess.run([*command, *encoder, str(path)], check=True)
    return path


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> dict[str, Path]:
    """Sample files: clear pictures, animations and videos."""
    folder = tmp_path_factory.mktemp("media")
    logo = Image.new("RGBA", (300, 201), (0, 0, 0, 0))
    ImageDraw.Draw(logo).ellipse((60, 40, 240, 160), fill=(220, 30, 30, 255))
    ImageDraw.Draw(logo).rectangle((0, 180, 300, 201), fill=(0, 0, 255, 128))
    logo.save(folder / "logo.png")
    Image.effect_mandelbrot((320, 240), (-2, -1.5, 1, 1.5), 50).convert("RGB").save(
        folder / "photo.jpg"
    )
    frames = []
    for step in range(6):
        frame = Image.new("RGBA", (120, 90), (0, 0, 0, 0))
        ImageDraw.Draw(frame).rectangle((step * 15, 20, step * 15 + 30, 60), fill=(0, 200, 0, 255))
        frames.append(frame)
    options = {"save_all": True, "append_images": frames[1:], "duration": 100, "loop": 0}
    frames[0].save(folder / "spin.gif", disposal=2, **options)
    frames[0].save(folder / "spin.webp", lossless=True, **options)
    make_video(folder / "clip.mp4", "-pix_fmt", "yuv420p", "-shortest")
    make_video(folder / "odd.mkv", "-c:v", "ffv1", size="161x121")
    clear = "[0:v]format=rgba,colorkey=black:0.1:0,format=yuva420p[v]"
    make_video(
        folder / "clear.webm",
        *("-filter_complex", clear, "-map", "[v]", "-c:v", "libvpx-vp9", "-auto-alt-ref", "0"),
        audio=False,
    )
    return {p.name: p for p in folder.iterdir()}
