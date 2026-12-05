from pathlib import Path
import sys

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_delvewheel_libs_directory,
    collect_submodules,
    copy_metadata,
)
from tessdata import data_path

here = Path(SPECPATH)
datas = collect_data_files(
    "autoscrapper",
    includes=[
        "items/items_rules.default.json",
        "progress/data/**/*.json",
        "inventory/templates/*.png",
        "tui/*.tcss",
    ],
)
datas += [(str(Path(data_path()) / "eng.traineddata"), "share/tessdata")]
datas += collect_data_files("textual") + copy_metadata("textual")
hidden = collect_submodules("textual.widgets")
binaries = []
if sys.platform == "win32":
    datas, binaries = collect_delvewheel_libs_directory(
        "tesserocr", datas=datas, binaries=binaries
    )
    hidden.append("textual.drivers.windows_driver")
else:
    hidden += ["textual.drivers.linux_driver", "Xlib.support.unix_connect"]
    hidden += collect_submodules("Xlib.ext") + collect_submodules("Xlib.keysymdef")

a = Analysis(
    [str(here / "launcher.py")],
    pathex=[str(here.parent / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
)
if sys.platform == "win32":
    # The scanner reads screenshots. Only OpenCV's video file backend uses this DLL.
    a.binaries = [
        entry for entry in a.binaries
        if not Path(entry[0]).match("cv2/opencv_videoio_ffmpeg*.dll")
    ]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="autoscrapper", console=True, upx=False)
dist = COLLECT(exe, a.binaries, a.datas, name="autoscrapper", upx=False)
