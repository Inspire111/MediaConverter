# PyInstaller recipe for a single-file MediaConverter.exe
import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from mediaconverter import APP_NAME, __version__

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "mediaconverter" / "assets"), "mediaconverter/assets")],
    hiddenimports=["PySide6.QtSvg"],
    excludes=["tkinter", "numpy", "setuptools", "pytest"],
)

# Parts of Qt that the app never uses, about 40 MB in total.
unused = re.compile(
    r"opengl32sw|Qt6?(Quick|Qml|VirtualKeyboard|Network|OpenGL|Pdf)|translations"
    r"|plugins[\\/](platforminputcontexts|networkinformation|tls|generic)",
    re.IGNORECASE,
)
a.binaries = [entry for entry in a.binaries if not unused.search(entry[0])]
a.datas = [entry for entry in a.datas if not unused.search(entry[0])]

version = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    numbers = (*map(int, __version__.split(".")), 0)
    texts = {
        "FileDescription": APP_NAME,
        "ProductName": APP_NAME,
        "FileVersion": __version__,
        "ProductVersion": __version__,
        "OriginalFilename": "MediaConverter.exe",
    }
    version = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(*t) for t in texts.items()])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    name="MediaConverter",
    icon=str(ROOT / "mediaconverter" / "assets" / "icon.ico"),
    version=version,
    console=False,
    upx=False,
)
