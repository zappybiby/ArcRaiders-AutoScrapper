import multiprocessing
import sys

from autoscrapper.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if sys.platform == "win32" and sys.argv[1:] == [
        "-m",
        "autoscrapper.desktop.windows_overlay_window",
    ]:
        from autoscrapper.desktop.windows_overlay_window import main as run_overlay

        run_overlay()
    else:
        raise SystemExit(main())
