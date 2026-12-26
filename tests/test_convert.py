import threading
from pathlib import Path

import pytest
from PIL import Image

from mediaconverter import images, jobs, videos
from mediaconverter.formats import IMAGE_FORMATS, VIDEO_FORMATS, input_kind
from mediaconverter.options import Options, Shrink, hex_to_rgb

GREEN = (0, 255, 0)


def convert(src: Path, target: str, out: Path, **settings) -> jobs.Result:
    options = Options(image_to=target, video_to=target, output_dir=out, **settings)
    item = next(jobs.scan([src], True))
    result = jobs.convert_item(item, options, jobs.OutputNames(options))
    assert result.status == "done", f"{src.name} to {target}: {result.message}"
    assert result.output.stat().st_size > 0
    assert not list(out.rglob("~*")), "a temporary file was left behind"
    return result


def near(a, b, tolerance=12) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a[:3], b[:3], strict=True))


@pytest.mark.parametrize("target", [f.key for f in IMAGE_FORMATS])
@pytest.mark.parametrize("source", ["logo.png", "photo.jpg", "spin.gif", "spin.webp", "clear.webm"])
def test_every_image_format(media, tmp_path, source, target):
    output = convert(media[source], target, tmp_path).output
    if target != "pdf":
        with images.open_image(output) as im:
            im.load()


@pytest.mark.parametrize("target", [f.key for f in VIDEO_FORMATS])
@pytest.mark.parametrize("source", ["clip.mp4", "odd.mkv", "clear.webm", "logo.png", "spin.gif"])
def test_every_video_format(media, tmp_path, source, target):
    output = convert(media[source], target, tmp_path, still_seconds=1).output
    info = videos.probe(output)
    assert info.width > 0
    assert (info.audio is not None) == (source in ("clip.mp4", "odd.mkv"))
    videos.grab_frame(output, 0).load()


@pytest.mark.parametrize("quality", ["small", "balanced", "best"])
@pytest.mark.parametrize("target", ["jpg", "webp", "avif", "heic", "jp2", "gif", "mp4", "webm"])
def test_every_quality(media, tmp_path, target, quality):
    convert(media["photo.jpg"], target, tmp_path, quality=quality, still_seconds=0.5)
    convert(media["clip.mp4"], target, tmp_path, quality=quality)


@pytest.mark.parametrize("target", ["png", "webp", "avif", "gif", "tiff", "heic", "tga", "qoi"])
def test_transparency_is_kept(media, tmp_path, target):
    output = convert(media["logo.png"], target, tmp_path).output
    with images.open_image(output) as im:
        assert im.convert("RGBA").getpixel((5, 5))[3] == 0
        assert im.convert("RGBA").getpixel((150, 100))[3] == 255


@pytest.mark.parametrize("target", ["png", "jpg", "webp", "avif", "gif", "bmp", "heic", "ico"])
def test_fill_color_replaces_clear_areas(media, tmp_path, target):
    output = convert(media["logo.png"], target, tmp_path, fill=GREEN).output
    with images.open_image(output) as im:
        pixel = im.convert("RGBA").getpixel((5, 5))
        assert near(pixel, GREEN) and pixel[3] == 255


def test_soft_edges_blend_into_the_fill(media, tmp_path):
    output = convert(media["logo.png"], "png", tmp_path, fill=(255, 255, 255)).output
    with Image.open(output) as im:
        assert near(im.getpixel((10, 190)), (127, 127, 255), 2)


def test_formats_without_transparency_default_to_white(media, tmp_path):
    output = convert(media["logo.png"], "jpg", tmp_path).output
    with Image.open(output) as im:
        assert near(im.getpixel((5, 5)), (255, 255, 255))


@pytest.mark.parametrize("target", ["mp4", "webm", "mov", "gif", "webp", "apng"])
@pytest.mark.parametrize("source", ["clear.webm", "spin.gif", "spin.webp"])
def test_fill_color_in_moving_pictures(media, tmp_path, source, target):
    output = convert(media[source], target, tmp_path, fill=(255, 0, 255)).output
    if target in ("gif", "webp", "apng"):
        with Image.open(output) as im:
            im.seek(images.frame_count(im) - 1)
            pixel = im.convert("RGBA").getpixel((2, im.height - 2))
    else:
        frame = videos.grab_frame(output, 0.4)
        pixel = frame.convert("RGBA").getpixel((2, frame.height - 3))
    assert near(pixel, (255, 0, 255), 25), pixel


@pytest.mark.parametrize("target", ["webm", "mov"])
@pytest.mark.parametrize("source", ["clear.webm", "spin.gif", "logo.png"])
def test_video_keeps_transparency(media, tmp_path, source, target):
    output = convert(media[source], target, tmp_path, still_seconds=0.5).output
    assert videos.probe(output).alpha
    frame = videos.grab_frame(output, 0)
    assert frame.convert("RGBA").getchannel("A").getextrema()[0] < 10


@pytest.mark.parametrize("target", ["gif", "webp", "apng"])
@pytest.mark.parametrize("source", ["clear.webm", "spin.gif", "spin.webp"])
def test_animations_keep_transparency_and_motion(media, tmp_path, source, target):
    output = convert(media[source], target, tmp_path).output
    with Image.open(output) as im:
        assert im.n_frames > 3
        for index in range(im.n_frames):
            im.seek(index)
            frame = im.convert("RGBA")
        assert frame.getchannel("A").getextrema() == (0, 255)
        if source.startswith("spin"):
            assert frame.getpixel((5, 40))[3] == 0, "an earlier frame is still showing"
            assert frame.getpixel((90, 40))[3] == 255


def test_animation_length_survives(media, tmp_path):
    output = convert(media["spin.gif"], "mp4", tmp_path).output
    assert abs(videos.probe(output).duration - 0.6) < 0.05


def test_still_clip_length(media, tmp_path):
    output = convert(media["photo.jpg"], "mp4", tmp_path, still_seconds=2.5).output
    assert abs(videos.probe(output).duration - 2.5) < 0.05


def test_compatible_video_is_repackaged(media, tmp_path):
    assert convert(media["clip.mp4"], "mkv", tmp_path).message == "no quality loss"


def test_hdr_video(media, tmp_path):
    from conftest import make_video

    tags = "colorspace=bt2020nc:color_primaries=bt2020:color_trc=arib-std-b67"
    source = make_video(
        tmp_path / "hdr.mov",
        *("-vf", f"format=yuv420p10le,setparams={tags}", "-c:v", "libx265", "-tag:v", "hvc1"),
        *("-x265-params", "log-level=none"),
    )
    assert videos.probe(source).hdr
    output = convert(source, "mp4", tmp_path / "out").output
    assert not videos.probe(output).hdr
    convert(source, "jpg", tmp_path / "out")


def test_sixteen_bit_and_cmyk(tmp_path):
    Image.new("I;16", (64, 64), 32768).save(tmp_path / "deep.png")
    Image.new("CMYK", (64, 64), (0, 255, 255, 0)).save(tmp_path / "print.jpg")
    with Image.open(convert(tmp_path / "deep.png", "jpg", tmp_path / "out").output) as im:
        assert abs(im.convert("L").getpixel((9, 9)) - 128) < 3
    with Image.open(convert(tmp_path / "print.jpg", "png", tmp_path / "out").output) as im:
        assert near(im.convert("RGB").getpixel((9, 9)), (255, 0, 0), 40)


def test_camera_rotation_is_applied(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (100, 50)).save(tmp_path / "turned.jpg", exif=exif)
    with Image.open(convert(tmp_path / "turned.jpg", "png", tmp_path / "out").output) as im:
        assert im.size == (50, 100)
        assert im.getexif().get(0x0112, 1) == 1


def test_svg(tmp_path):
    source = tmp_path / "shape.svg"
    source.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="10">'
        '<circle cx="10" cy="5" r="4" fill="red"/></svg>'
    )
    with Image.open(convert(source, "png", tmp_path / "out").output) as im:
        assert im.size == (1024, 512)
        assert im.getpixel((0, 0))[3] == 0


def test_folder_structure(media, tmp_path):
    root = tmp_path / "Holiday"
    (root / "day 1" / "é").mkdir(parents=True)
    for place in (root / "a.jpg", root / "day 1" / "b.jpg", root / "day 1" / "é" / "c.jpg"):
        place.write_bytes(media["photo.jpg"].read_bytes())
    (root / "notes.txt").write_text("not media")
    (root / "code.ts").write_text("export const a = 1;\n" * 20)

    assert [i.path.name for i in jobs.scan([root], False)] == ["a.jpg"]
    items = list(jobs.scan([root, root / "a.jpg"], True))
    assert sorted(i.path.name for i in items) == ["a.jpg", "b.jpg", "c.jpg"]

    results = {}
    options = Options(image_to="webp")
    jobs.run_batch(items, options, lambda *_: None, results.__setitem__, threading.Event())
    assert all(r.status == "done" for r in results.values()), results
    made = root / "Converted"
    assert {p.relative_to(made).as_posix() for p in made.rglob("*.webp")} == {
        "a.webp",
        "day 1/b.webp",
        "day 1/é/c.webp",
    }
    assert len(list(jobs.scan([root], True))) == 3, "results were picked up as new files"


def test_name_clashes(media, tmp_path):
    for name in ("same.png", "same.jpg"):
        Image.new("RGB", (8, 8)).save(tmp_path / name)
    items = list(jobs.scan([tmp_path], True))

    def run(if_exists):
        results = {}
        options = Options(image_to="bmp", if_exists=if_exists)
        jobs.run_batch(items, options, lambda *_: None, results.__setitem__, threading.Event())
        return sorted(r.status for r in results.values())

    count = lambda: len(list((tmp_path / "Converted").iterdir()))  # noqa: E731
    assert run("rename") == ["done", "done"] and count() == 2
    assert run("replace") == ["done", "done"] and count() == 2
    assert run("skip") == ["skipped", "skipped"] and count() == 2
    assert run("rename") == ["done", "done"] and count() == 4


def test_originals_are_never_overwritten(tmp_path):
    source = tmp_path / "keep.png"
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(source)
    before = source.read_bytes()
    output = convert(source, "png", tmp_path, fill=GREEN, if_exists="replace").output
    assert output.name == "keep (1).png" and source.read_bytes() == before


def test_bad_files_fail_with_a_message(tmp_path):
    options = Options(output_dir=tmp_path / "out")
    for name in ("broken.png", "broken.mp4", "empty.jpg"):
        (tmp_path / name).write_bytes(b"" if "empty" in name else b"nonsense" * 50)
        item = next(jobs.scan([tmp_path / name], True))
        result = jobs.convert_item(item, options, jobs.OutputNames(options))
        assert result.status == "failed" and "Damaged" in result.message, result
    assert not list((tmp_path / "out").rglob("*.*"))


def test_stop_leaves_nothing_behind(media, tmp_path):
    from conftest import make_video

    long = make_video(tmp_path / "long.mkv", "-c:v", "ffv1", size="640x480", seconds=20)
    options = Options(video_to="webm", output_dir=tmp_path / "out")
    cancel = threading.Event()
    item = next(jobs.scan([long], True))
    threading.Timer(1.0, cancel.set).start()
    result = jobs.convert_item(item, options, jobs.OutputNames(options), cancel=cancel)
    assert result.status == "stopped"
    assert not list((tmp_path / "out").iterdir())


def test_small_helpers(tmp_path):
    assert hex_to_rgb("#0f0") == GREEN and hex_to_rgb("00FF00") == GREEN
    assert hex_to_rgb("#12") is None and hex_to_rgb("zzzzzz") is None
    assert input_kind(Path("A.JPEG")) == "image" and input_kind(Path("a.docx")) is None


def shrink(src: Path, out: Path, **how) -> jobs.Result:
    options = Options(output_dir=out, shrink=Shrink(**how))
    item = next(jobs.scan([src], True))
    result = jobs.convert_item(item, options, jobs.OutputNames(options))
    assert result.status == "done", f"{src.name}: {result.message}"
    assert result.output.stat().st_size <= options.shrink.limit(item.size), result.message
    assert not list(out.rglob("~*")), "a temporary file was left behind"
    return result


@pytest.mark.parametrize(
    "ext", "png jpg webp avif heic jp2 gif bmp tiff tga qoi ppm pcx dds".split()
)
def test_shrink_picture_by_percentage(tmp_path, ext):
    noise = Image.effect_noise((400, 300), 60).convert("RGB")
    source = tmp_path / f"noise.{ext}"
    noise.save(source)
    output = shrink(source, tmp_path / "out", percent=60).output
    assert output.suffix == source.suffix
    with images.open_image(output) as im:
        im.load()


@pytest.mark.parametrize("ext", ["gif", "webp", "png"])
def test_shrink_keeps_animation(tmp_path, ext):
    frames = [Image.effect_noise((200, 150), 40 + i).convert("RGB") for i in range(5)]
    source = tmp_path / f"moving.{ext}"
    frames[0].save(source, save_all=True, append_images=frames[1:], duration=100, loop=0)
    output = shrink(source, tmp_path / "out", percent=50).output
    with Image.open(output) as im:
        assert im.n_frames == 5


@pytest.mark.parametrize("ext", ["mp4", "mkv", "webm", "avi"])
def test_shrink_video_to_a_size(tmp_path, ext):
    from conftest import make_video

    codec = ["-c:v", "ffv1"] if ext in ("mkv", "avi") else []
    source = make_video(tmp_path / f"v.{ext}", *codec, size="640x480", seconds=4)
    result = shrink(source, tmp_path / "out", max_bytes=150_000)
    assert result.output.suffix == (".mp4" if ext == "avi" else source.suffix)
    info = videos.probe(result.output)
    assert abs(info.duration - 4) < 0.2 and info.audio is not None


def test_shrink_video_by_percentage(tmp_path):
    from conftest import make_video

    source = make_video(tmp_path / "v.mp4", size="640x480", seconds=6)
    shrink(source, tmp_path / "out", percent=50)


def test_shrink_leaves_small_files_alone(media, tmp_path):
    result = shrink(media["photo.jpg"], tmp_path, max_bytes=50_000_000)
    assert result.message == "already small enough"
    assert result.output.read_bytes() == media["photo.jpg"].read_bytes()


def test_shrink_says_when_a_size_is_impossible(media, tmp_path):
    for name in ("photo.jpg", "clip.mp4"):
        options = Options(output_dir=tmp_path, shrink=Shrink(max_bytes=100))
        item = next(jobs.scan([media[name]], True))
        result = jobs.convert_item(item, options, jobs.OutputNames(options))
        assert result.status == "failed" and "Can't get" in result.message, result
    assert not list(tmp_path.iterdir())
