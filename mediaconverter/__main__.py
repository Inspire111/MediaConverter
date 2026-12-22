"""Start the app. Files or folders given as arguments are added to the list."""

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from mediaconverter import APP_NAME, __version__


def main() -> int:
    multiprocessing.freeze_support()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    from mediaconverter.ui import theme
    from mediaconverter.ui.main_window import MainWindow

    theme.load_fonts(app)
    theme.apply(app)
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: theme.apply(app))

    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        from mediaconverter.selftest import run

        return run(app, Path(sys.argv[2]))

    window = MainWindow()
    window.show()
    paths = [Path(arg).absolute() for arg in sys.argv[1:] if Path(arg).exists()]
    if paths:
        window.add_sources(paths)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
