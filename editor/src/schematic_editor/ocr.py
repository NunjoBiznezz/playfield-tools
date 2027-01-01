"""Making a scan searchable, by running schematic-ocr as a separate program.

Separate, so the window stays usable during a long read, cancelling is clean, and the
memory the OCR engine takes is given back at the end.
"""

import importlib.util
import os
import re
import shutil
import signal
import sys
import tempfile
from pathlib import Path

import pikepdf
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
)

PASSES = 4  # schematic-ocr reads each page turned four ways

# Where Homebrew puts Poppler and Tesseract. An app started from Finder, not Terminal,
# is not told about these.
EXTRA_PATHS = ("/opt/homebrew/bin", "/usr/local/bin")


def search_path():
    paths = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join([*paths, *(p for p in EXTRA_PATHS if p not in paths)])


def engines():
    """The OCR engines that can be used here, best first, as (name, description)."""
    found = []
    # Only looked for, not imported: that takes seconds.
    if importlib.util.find_spec("doctr") and importlib.util.find_spec("torch"):
        found.append(("doctr", "docTR (best for hand lettering)"))
    if shutil.which("tesseract", path=search_path()):
        found.append(("tesseract", "Tesseract (for printed lettering)"))
    return found


def missing_tools():
    """What has to be installed before a scan can be read, or None."""
    if not shutil.which("pdftoppm", path=search_path()):
        return "Poppler is needed to read scans. On a Mac, install it with: brew install poppler"
    if not engines():
        return 'No OCR engine is installed. Add docTR with: pip install "python-doctr[torch]"'
    return None


def scan_resolution(path):
    """Dots per inch of the first page's largest image, or None if it has none."""
    try:
        with pikepdf.open(path) as pdf:
            page = pdf.pages[0]
            left, bottom, right, top = (float(value) for value in page.mediabox)
            # get_images replaced images in newer versions of pikepdf.
            images = page.get_images() if hasattr(page, "get_images") else page.images
            across = max((int(image.Width) for image in images.values()), default=0)
            down = max((int(image.Height) for image in images.values()), default=0)
    except (pikepdf.PdfError, AttributeError, ValueError, TypeError, IndexError):
        return None
    if not across or right == left or top == bottom:
        return None
    # A turned page swaps the two, so compare long side with long side.
    return round(max(across, down) / max(abs(right - left), abs(top - bottom)) * 72)


def free_name(path):
    """"X searchable.pdf" beside X.pdf, numbered if that exists."""
    path = Path(path)
    target = path.with_name(f"{path.stem} searchable.pdf")
    number = 2
    while target.exists():
        target = path.with_name(f"{path.stem} searchable {number}.pdf")
        number += 1
    return str(target)


class OcrDialog(QDialog):
    """Asks how to read a scan and where to put the result."""

    def __init__(self, source, has_labels, parent=None):
        super().__init__(parent)
        self.source = source
        self.setWindowTitle("Make Scan Searchable")
        form = QFormLayout(self)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        text = f"Reads the text in {os.path.basename(source)} and saves a new PDF. "
        text += "The original is not changed. A large schematic can take several minutes."
        if has_labels:
            text += "\n\nThis PDF already has labels. The new one starts again without your edits."
        intro = QLabel(text, wordWrap=True)
        intro.setMinimumWidth(460)
        form.addRow(intro)

        self.engine = QComboBox()
        for name, description in engines():
            self.engine.addItem(description, name)
        form.addRow("Read with", self.engine)
        if self.engine.findData("doctr") < 0:
            hint = QLabel(
                "docTR is not installed. Tesseract misses most hand lettering. To add docTR: "
                'pip install "python-doctr[torch]"',
                wordWrap=True,
            )
            form.addRow("", hint)

        native = scan_resolution(source)
        self.dpi = QComboBox()
        for dpi, note in ((200, "faster"), (300, "for small lettering"), (400, "slowest")):
            self.dpi.addItem(f"{dpi} dpi ({note})", dpi)
        # Reading finer than the scan itself only takes longer.
        self.dpi.setCurrentIndex(0 if native and native <= 250 else 1)
        form.addRow("Resolution", self.dpi)
        if native:
            form.addRow("", QLabel(f"The scan itself is about {native} dpi."))

        self.target = QLineEdit(free_name(source), readOnly=True)
        choose = QPushButton("Choose...", autoDefault=False)
        choose.clicked.connect(self._choose)
        row = QHBoxLayout()
        row.addWidget(self.target)
        row.addWidget(choose)
        form.addRow("Save as", row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        start = buttons.addButton("Start", QDialogButtonBox.ButtonRole.AcceptRole)
        start.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _choose(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Searchable PDF As", self.target.text(), "PDF files (*.pdf)"
        )
        if path:
            self.target.setText(path)

    def choices(self):
        return {
            "target": self.target.text(),
            "engine": self.engine.currentData(),
            "dpi": self.dpi.currentData(),
        }


class OcrJob(QObject):
    """One run of schematic-ocr."""

    progress = Signal(float, str)  # 0 to 1, and what it is doing
    said = Signal(str)  # a line for the Output panel
    finished = Signal(str)  # where the new PDF is
    failed = Signal(str)  # why; empty if it was cancelled

    def __init__(self, source, target, engine, dpi, parent=None):
        super().__init__(parent)
        self.source, self.target = source, target
        self._arguments = ["--engine", engine, "--dpi", str(dpi)]
        # schematic-ocr's own temporary files go here too, so a cancel leaves nothing.
        self._folder = tempfile.TemporaryDirectory(prefix="schematic-editor-")
        self._result = os.path.join(self._folder.name, "result.pdf")
        self._page = self._pages = self._pass = 0
        self._rest = ""
        self._errors = ""
        self._cancelled = self._over = False

        self._process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PATH", search_path())
        environment.insert("TMPDIR", self._folder.name)
        environment.insert("PYTHONIOENCODING", "utf-8")
        self._process.setProcessEnvironment(environment)
        if os.name == "posix":
            # Its own group, so a cancel also stops the programs it has started.
            parameters = QProcess.UnixProcessParameters()
            parameters.flags = QProcess.UnixProcessFlag.CreateNewSession
            self._process.setUnixProcessParameters(parameters)
        self._process.readyReadStandardOutput.connect(self._read)
        self._process.readyReadStandardError.connect(self._read_errors)
        self._process.errorOccurred.connect(self._broke)
        self._process.finished.connect(self._ended)

    def start(self):
        self.progress.emit(0, "Starting")
        self._process.start(
            sys.executable,
            ["-u", "-m", "schematic_ocr", self.source, self._result, *self._arguments],
        )

    def cancel(self):
        self._cancelled = True
        pid = self._process.processId()
        if os.name == "posix" and pid:
            try:
                os.killpg(pid, signal.SIGKILL)
                return
            except (ProcessLookupError, PermissionError):
                pass
        self._process.kill()

    def wait(self):
        """After cancel, when there is no time to wait for the signal."""
        self._process.waitForFinished(3000)

    def _read(self):
        self._rest += bytes(self._process.readAllStandardOutput()).decode("utf-8", "replace")
        # The tile count is rewritten in place, so a carriage return ends a line too.
        *lines, self._rest = re.split(r"[\r\n]", self._rest)
        # It comes before its line end, so look at the unfinished line as well.
        for line in lines:
            self._line(line)
        if re.search(r"\d+/\d+ tiles", self._rest):
            self._line(self._rest)
            self._rest = ""

    def _line(self, line):
        line = line.strip()
        if tiles := re.fullmatch(r"(\d+)/(\d+) tiles", line):
            self._report(int(tiles[1]) / int(tiles[2]))
            return
        if page := re.match(r"Page (\d+)/(\d+)", line):
            self._page, self._pages, self._pass = int(page[1]), int(page[2]), 0
        elif line.startswith("OCR pass"):
            self._pass += 1
            self._report(0)
        elif line.startswith("Writing"):
            self.progress.emit(1, "Saving")
        elif line.startswith(("Loading", "Rasterizing")):
            self.progress.emit(0, "Getting ready")
        if line and not line.startswith(("Done:", "To check and correct")):
            self.said.emit(line)

    def _report(self, part):
        done = (self._page - 1) * PASSES + self._pass - 1 + part
        where = f"page {self._page} of {self._pages}, " if self._pages > 1 else ""
        self.progress.emit(
            done / (self._pages * PASSES), f"Reading {where}pass {self._pass} of {PASSES}"
        )

    def _read_errors(self):
        text = bytes(self._process.readAllStandardError()).decode("utf-8", "replace")
        self._errors = (self._errors + text)[-20000:]

    def _broke(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._finish("The OCR program could not be started.")

    def _ended(self, code, status):
        self._read()
        self._read_errors()
        if self._cancelled:
            self._finish("")
        elif code or status != QProcess.ExitStatus.NormalExit or not os.path.exists(self._result):
            lines = [line.strip() for line in self._errors.splitlines() if line.strip()]
            problem = lines[-1] if lines else "The OCR program stopped unexpectedly."
            if "urlopen error" in problem:
                problem = (
                    "docTR could not download its reading models. It needs the internet "
                    "the first time it is used."
                )
            self._finish(problem)
        else:
            try:
                self._deliver()
            except OSError as error:
                self._finish(f"The new PDF could not be saved ({error.strerror}).")
            else:
                self._finish(None)

    def _deliver(self):
        """Copy beside the target first, so a full disk can't leave half a file there."""
        part = f"{self.target}.part"
        try:
            shutil.copyfile(self._result, part)
            os.replace(part, self.target)
        finally:
            if os.path.exists(part):
                os.remove(part)

    def _finish(self, problem):
        if self._over:
            return
        self._over = True
        self._folder.cleanup()
        if problem is None:
            self.finished.emit(self.target)
        else:
            self.failed.emit(problem)
