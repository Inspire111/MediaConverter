# Media Converter

A Windows app that converts images and videos to other formats, one file or a whole folder at a time.

![The app with a folder of files loaded](docs/window.png)

## Start it

1. Open the [latest release](../../releases/latest) and download `MediaConverter.exe`.
2. Double-click it. There is nothing to install, and nothing you convert leaves your computer.

Windows may show "Windows protected your PC" the first time, because the app isn't signed with a paid certificate. Click **More info**, then **Run anyway**.

You can also drag files or folders onto the `.exe` itself.

## What it does

- **Any image or video to any format.** Images can become videos, and videos can become GIFs or single pictures.
- **Smaller files.** The **Shrink** tab makes each file smaller by a percentage, or gets it under a size you choose.
- **Whole folders.** Add a folder and choose whether to include its subfolders. The results keep the same folder layout.
- **Transparent backgrounds.** Keep them, or fill them with a color. The preview shows the result before you convert.
- **Your originals are never changed.** Results go to a `Converted` folder, or to one you choose.

| | Formats |
| --- | --- |
| Save images as | PNG, JPG, JPEG, WebP, AVIF, GIF, APNG, HEIC, BMP, TIFF, ICO, ICNS, TGA, DDS, JPEG 2000, QOI, PPM, PCX, PDF |
| Save videos as | MP4, MOV, MKV, WebM, AVI, WMV, M4V, MPG, FLV, TS, OGV, 3GP |
| Also opens | SVG, PSD, CUR, XBM, XPM, SGI, VOB, MTS, M2TS, MXF, ASF, RM, DV and more |

## Good to know

- Formats that can hold transparency: PNG, WebP, AVIF, GIF, APNG, HEIC, TIFF, ICO, ICNS, TGA, DDS, JPEG 2000, QOI, WebM and MOV. Everywhere else, clear areas become white unless you pick a color.
- GIF pixels are either fully clear or fully solid, so soft edges look rougher there.
- A GIF made from a video is limited to 15 frames per second and 720 px. Choose **Best** for 25 frames per second at full size.
- MP4, MOV, MKV and M4V files that are already compatible are repackaged instead of re-encoded. That takes seconds and loses no quality. Choose **Smaller file** to compress them.
- Shrinking lowers quality first and then resolution. PNG may be reduced to 256 colors. Formats that can't be shrunk as they are become WebP (pictures) or MP4 (videos).
- Subtitles and extra audio tracks are not carried over. Images are saved with 8 bits per color channel.

## Run it from the source code

With [Python 3.11 or newer](https://www.python.org/downloads/) installed, double-click `run.bat`. The first start sets everything up.

On macOS or Linux:

```
pip install -r requirements.txt
python -m mediaconverter
```

## Build the .exe

GitHub builds and tests it on every push. Each finished run on the [Actions page](../../actions) keeps its `.exe` under **Artifacts**.

To publish a version for download:

1. For a new version, change the number in `mediaconverter/__init__.py` and `pyproject.toml`.
2. Open [New release](../../releases/new), type a new tag such as `v1.0.0`, and click **Publish release**.
3. The `.exe` appears on that release about five minutes later.

To build it on your own computer, run `packaging\build.bat`. The result is `dist\MediaConverter.exe`.

## How the code is organized

| Path | Contents |
| --- | --- |
| `mediaconverter/formats.py` | The formats and what each one supports |
| `mediaconverter/images.py`, `videos.py` | The conversions |
| `mediaconverter/shrink.py` | Making files smaller |
| `mediaconverter/jobs.py` | Folder scanning, output names, running a batch |
| `mediaconverter/ui/` | The window |
| `tests/` | Real conversions between every format |

## Third-party software

The `.exe` includes [FFmpeg](https://ffmpeg.org) (GPL v3), [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL v3), [Pillow](https://python-pillow.org) (MIT-CMU), [pillow-heif](https://github.com/bigcat88/pillow_heif) (BSD-3-Clause, with GPL and LGPL codecs) and the [Barlow](https://github.com/jpt/barlow) typeface (OFL 1.1). If you share the app publicly, their license terms apply to it.
