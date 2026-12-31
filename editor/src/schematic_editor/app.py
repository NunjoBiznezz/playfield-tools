"""Start-up: command line, and files opened from Finder."""

import sys

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from . import __version__
from .main_window import MainWindow


class App(QApplication):
    """Handles macOS "Open With", which arrives as an event, not an argument."""

    def __init__(self, argv):
        super().__init__(argv)
        self.setOrganizationName("playfield-tools")
        self.setApplicationName("Schematic Editor")
        self.setApplicationVersion(__version__)
        self.window = None
        self._pending = []

    def event(self, event):
        if event.type() == QEvent.Type.FileOpen:
            if self.window:
                self.window.open_path(event.file())
            else:
                self._pending.append(event.file())
            return True
        return super().event(event)

    def start(self, paths):
        self.window = MainWindow()
        self.window.show()
        for path in [*paths, *self._pending]:
            self.window.open_path(path)


def main():
    app = App(sys.argv)
    app.start(app.arguments()[1:])
    return app.exec()
