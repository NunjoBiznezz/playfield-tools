"""The main window: menus, toolbar, panels, tabs, and opening files."""

import os
from pathlib import Path

from PySide6.QtCore import QBuffer, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QUndoGroup
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__, components
from .catalog import SYMBOLS, split_location, suggest_name
from .coil_panel import CoilPanel
from .component_panel import ComponentsPanel, NewComponentDialog
from .find import FindBar, matches
from .glossary_panel import GlossaryPanel, add_entries
from .labels import LabelFile, SaveError, to_show
from .misreadings import find_misreadings
from .ocr import OcrDialog, OcrJob, missing_tools
from .panels import OutputPanel, PagesPanel, Placeholder, PropertiesPanel
from .pdf_view import PdfView
from .replace import ReplaceDialog, replaced
from .suggest import suggest
from .suggest_dialog import SuggestDialog, page_picture
from .symbol_search import Search, SymbolReview, in_lettering

MAX_RECENT = 10
LAYOUT_VERSION = 3  # raise when docks or toolbars change

LOAD_ERRORS = {
    QPdfDocument.Error.InvalidFileFormat: "This is not a PDF, or it is damaged.",
    QPdfDocument.Error.UnsupportedSecurityScheme: "Its encryption is not supported.",
}


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.settings = settings or QSettings()
        self.setWindowTitle("Schematic Editor")
        self.resize(1360, 860)
        self.setAcceptDrops(True)

        self.tabs = QTabWidget(tabsClosable=True, movable=True, documentMode=True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        welcome = QLabel("Open a schematic PDF with File > Open, or drop one here.")
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack = QStackedWidget()
        self.stack.addWidget(welcome)
        self.stack.addWidget(self.tabs)
        middle = QWidget()
        column = QVBoxLayout(middle)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_notice())
        self.find_bar = FindBar()
        self.find_bar.changed.connect(lambda: self._find(0))
        self.find_bar.step.connect(self._find)
        self.find_bar.closed.connect(self._close_find)
        self.find_bar.replace_wanted.connect(self._replace)
        column.addWidget(self.find_bar)
        column.addWidget(self.stack)
        self.setCentralWidget(middle)
        self.ocr_job = None
        self.search = None  # for symbols, while one is running

        self.undo_group = QUndoGroup(self)
        self._view_actions = []  # enabled only while a PDF is open
        self._label_actions = []  # enabled only while a PDF with labels is open
        self._build_panels()
        self._build_menus()
        self._build_toolbar()
        self._build_status_bar()

        self._default_layout = self.saveState(LAYOUT_VERSION)
        if geometry := self.settings.value("geometry"):
            self.restoreGeometry(geometry)
        if layout := self.settings.value("layout"):
            self.restoreState(layout, LAYOUT_VERSION)
        self._tab_changed()

    # --- building the window ---------------------------------------------

    def _build_notice(self):
        """A strip above a PDF with no labels, offering to read it."""
        self.notice = QFrame(visible=False)
        row = QHBoxLayout(self.notice)
        self.notice_text = QLabel()
        row.addWidget(self.notice_text)
        self.notice_button = QPushButton("Make Searchable...")
        self.notice_button.clicked.connect(lambda: self.make_searchable())
        self.tables_button = QPushButton("Read Printed Tables...")
        self.tables_button.clicked.connect(lambda: self._read_tables())
        self.glossary_button = QPushButton("Add Williams List")
        self.glossary_button.clicked.connect(lambda: self._add_williams())
        row.addWidget(self.notice_button)
        row.addWidget(self.tables_button)
        row.addWidget(self.glossary_button)
        row.addStretch()
        hide = QPushButton("Not Now", flat=True)
        hide.clicked.connect(self._dismiss_notice)
        row.addWidget(hide)
        return self.notice

    def _build_panels(self):
        area = Qt.DockWidgetArea
        self.pages_panel = PagesPanel()
        self.pages_panel.page_chosen.connect(lambda n: self.view and self.view.go_to_page(n))
        self.output = OutputPanel()
        self.properties = PropertiesPanel()
        self.properties.join_wanted.connect(self._join)
        self.properties.similar_wanted.connect(self._find_similar)
        self.properties.suggest_wanted.connect(self._suggest_components)
        self.properties.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.glossary = GlossaryPanel()
        self.glossary.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.glossary.copy_wanted.connect(self._copy_glossary)
        self.components = ComponentsPanel()
        self.components.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.components.new_wanted.connect(self._new_component)
        self.components.place_chosen.connect(self._go_to_place)
        self.coils = CoilPanel()
        self.coils.place_chosen.connect(self._go_to_place)
        self.coils.square_chosen.connect(self._go_to_square)
        self.docks = {}
        for name, widget, side in (
            ("Pages", self.pages_panel, area.LeftDockWidgetArea),
            ("Components", self.components, area.LeftDockWidgetArea),
            ("Glossary", self.glossary, area.LeftDockWidgetArea),
            ("Coils", self.coils, area.LeftDockWidgetArea),
            (
                "Sections",
                Placeholder("Named areas of the schematic, such as WIRE COLOR CODE."),
                area.LeftDockWidgetArea,
            ),
            ("Properties", self.properties, area.RightDockWidgetArea),
            ("Output", self.output, area.BottomDockWidgetArea),
            (
                "Word List",
                Placeholder("Every label on the schematic, filterable, for spotting typos."),
                area.BottomDockWidgetArea,
            ),
        ):
            dock = QDockWidget(name, self)
            dock.setObjectName(name)  # saveState needs it
            dock.setWidget(widget)
            self.addDockWidget(side, dock)
            self.docks[name] = dock
        for first, *others in (
            ("Pages", "Components", "Glossary", "Coils", "Sections"),
            ("Output", "Word List"),
        ):
            for other in others:
                self.tabifyDockWidget(self.docks[first], self.docks[other])
            self.docks[first].raise_()
        self.setCorner(Qt.Corner.BottomLeftCorner, area.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, area.RightDockWidgetArea)
        self.resizeDocks(
            [self.docks["Pages"], self.docks["Properties"]], [290, 250], Qt.Orientation.Horizontal
        )
        self.resizeDocks([self.docks["Output"]], [120], Qt.Orientation.Vertical)

    def _action(self, menu, text, slot=None, keys=None, needs_view=False, needs_labels=False):
        """Add a menu item. With no slot it is a greyed-out placeholder."""
        action = QAction(text, self)
        if keys:
            action.setShortcut(QKeySequence(keys))
        if slot:
            action.triggered.connect(lambda _checked=False: slot())
        else:
            action.setEnabled(False)
        if needs_view:
            self._view_actions.append(action)
        if needs_labels:
            self._label_actions.append(action)
        menu.addAction(action)
        return action

    def _build_menus(self):
        add, std, bar = self._action, QKeySequence.StandardKey, self.menuBar()

        file = bar.addMenu("&File")
        self.open_action = add(file, "&Open...", self.open_dialog, std.Open)
        self.recent_menu = file.addMenu("Open &Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._fill_recent()
        file.addSeparator()
        self.save_action = add(file, "&Save", self.save, std.Save, needs_labels=True)
        self.save_as_action = add(file, "Save &As...", self.save_as, std.SaveAs, needs_labels=True)
        export = file.addMenu("&Export")
        add(export, "Labels and Components (CSV)...")
        add(export, "Modern Schematic (SVG)...")
        file.addSeparator()
        add(file, "&Close", self.close_tab, std.Close, needs_view=True)
        file.addSeparator()
        extras = file.addMenu("In the Saved PDF")
        self.extras_actions = []
        for name, text in (
            ("navigation", "&Bookmarks, Links and Index of Components"),
            ("outlines", "&Outlines and Switch Letters on the Sheet"),
        ):
            action = QAction(text, self, checkable=True)
            action.setChecked(self.settings.value(f"saved pdf/{name}", True, type=bool))
            action.toggled.connect(lambda on, name=name: self._extras_chosen(name, on))
            extras.addAction(action)
            self.extras_actions.append(action)
        self.extras_actions[1].setEnabled(self.extras_actions[0].isChecked())
        file.addSeparator()
        # Quit has no standard key on Windows.
        quit_action = add(file, "&Quit", self.close, "Ctrl+Q")
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)

        edit = bar.addMenu("&Edit")
        self.undo_action = add(edit, "&Undo", self._undo, std.Undo)
        self.redo_action = add(edit, "&Redo", self._redo, std.Redo)
        group = self.undo_group
        group.canUndoChanged.connect(self.undo_action.setEnabled)
        group.canRedoChanged.connect(self.redo_action.setEnabled)
        group.undoTextChanged.connect(lambda t: self.undo_action.setText(f"&Undo {t}".strip()))
        group.redoTextChanged.connect(lambda t: self.redo_action.setText(f"&Redo {t}".strip()))
        self.undo_action.setEnabled(False)
        self.redo_action.setEnabled(False)
        edit.addSeparator()
        add(edit, "Cu&t", keys=std.Cut)
        add(edit, "&Copy", keys=std.Copy)
        add(edit, "&Paste", keys=std.Paste)
        self.delete_action = add(edit, "&Delete", self._delete)
        # The Mac's delete key is Backspace; a full keyboard has both.
        self.delete_action.setShortcuts([QKeySequence("Backspace"), QKeySequence("Del")])
        self.join_action = add(edit, "&Join Labels", self._join, "J")
        self.turn_action = add(edit, "Tu&rn Label", self._turn, "R")
        self.redraw_action = add(edit, "Redraw &Box", self._redraw, "B")
        edit.addSeparator()
        add(edit, "&Find...", self._open_find, std.Find, needs_labels=True)
        add(edit, "Find &Next", lambda: self._find(1), std.FindNext, needs_labels=True)
        add(edit, "&Replace...", lambda: self._open_find(True), "Ctrl+Alt+F", needs_labels=True)
        add(edit, "Find Pre&vious", lambda: self._find(-1), std.FindPrevious, needs_labels=True)

        view = bar.addMenu("&View")
        self.zoom_in = add(
            view, "Zoom &In", lambda: self.view.zoom_step(1.25), std.ZoomIn, True
        )
        self.zoom_in.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        self.zoom_out = add(
            view, "Zoom &Out", lambda: self.view.zoom_step(0.8), "Ctrl+-", True
        )
        add(view, "&Actual Size", lambda: self.view.zoom_step(1 / self.view.zoom), "Ctrl+1", True)
        self.fit_page = add(view, "Fit &Page", lambda: self.view.set_fit("page"), "Ctrl+0", True)
        self.fit_width = add(view, "Fit &Width", lambda: self.view.set_fit("width"), "Ctrl+2", True)
        view.addSeparator()
        add(view, "P&revious Page", lambda: self._turn_page(-1), "Alt+Up", True)
        add(view, "&Next Page", lambda: self._turn_page(1), "Alt+Down", True)
        view.addSeparator()
        self.show_labels = add(view, "Show &Labels", self._labels_toggled, "Ctrl+L")
        self.show_labels.setCheckable(True)
        self.show_labels.setChecked(True)
        panels = view.addMenu("Pa&nels")
        for dock in self.docks.values():
            panels.addAction(dock.toggleViewAction())
        add(view, "Reset &Layout", self.reset_layout)

        schematic = bar.addMenu("&Schematic")
        self.ocr_action = add(schematic, "Make Scan &Searchable (OCR)...", self.make_searchable)
        self.next_action = add(
            schematic, "&Next Label to Check", self._next_to_check, "N", needs_labels=True
        )
        self.check_action = add(
            schematic, "&Mark Checked", self._mark_checked, "C", needs_labels=True
        )
        schematic.addSeparator()
        self.new_component_action = add(
            schematic, "New &Component...", self._new_component, "K", needs_labels=True
        )
        self.similar_action = add(
            schematic, "&Find Similar Symbols...", self._find_similar, "F", needs_labels=True
        )
        add(
            schematic, "Correct &Misreadings...", self._correct_misreadings, needs_labels=True
        )
        add(
            schematic, "S&uggest Components...", self._suggest_components, needs_labels=True
        )
        add(schematic, "&Read Printed Tables...", self._read_tables, needs_labels=True)
        add(schematic, "Add Williams &Abbreviations and Colors", self._add_williams, needs_labels=True)
        schematic.addSeparator()
        add(schematic, "Check &Wiring")
        add(schematic, "Si&mulate")

        tools = bar.addMenu("&Tools")
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        for name, keys in (
            ("Select", "V"),
            ("Pan", "H"),
            ("Label", "L"),
            ("Symbol", "S"),
            ("Wire", "W"),
            ("Section", "E"),
        ):
            built = name in ("Select", "Pan", "Label", "Symbol")
            action = add(tools, name, self._tool_changed if built else None, keys)
            action.setCheckable(True)
            self.tool_group.addAction(action)
            self.tool_actions[name] = action
        self.tool_actions["Pan"].setChecked(True)

        help_menu = bar.addMenu("&Help")
        about = add(help_menu, "&About Schematic Editor", self.about)
        about.setMenuRole(QAction.MenuRole.AboutRole)

    def _build_toolbar(self):
        bar = self.addToolBar("Main")
        bar.setObjectName("Main")
        bar.setIconSize(QSize(16, 16))
        bar.addActions([self.open_action, self.save_action])
        bar.addSeparator()
        bar.addActions(list(self.tool_actions.values()))
        bar.addSeparator()
        bar.addActions([self.next_action, self.check_action])
        bar.addSeparator()
        bar.addActions([self.zoom_out, self.zoom_in, self.fit_page, self.fit_width])
        bar.addSeparator()
        bar.addWidget(QLabel(" Page "))
        self.page_box = QSpinBox(minimum=1, keyboardTracking=False)
        self.page_box.valueChanged.connect(lambda n: self.view and self.view.go_to_page(n - 1))
        bar.addWidget(self.page_box)
        self.page_total = QLabel()
        bar.addWidget(self.page_total)

    def _build_status_bar(self):
        self.ocr_label = QLabel()
        self.ocr_bar = QProgressBar(maximum=1000, textVisible=False, maximumWidth=160)
        self.ocr_cancel = QPushButton("Cancel")
        self.ocr_cancel.clicked.connect(lambda: self.ocr_job and self.ocr_job.cancel())
        for widget in (self.ocr_label, self.ocr_bar, self.ocr_cancel):
            widget.hide()
            self.statusBar().addPermanentWidget(widget)
        self.position_label, self.zoom_label = QLabel(), QLabel()
        self.statusBar().addPermanentWidget(self.position_label)
        self.statusBar().addPermanentWidget(self.zoom_label)

    # --- opening and closing ---------------------------------------------

    @property
    def view(self) -> PdfView | None:
        return self.tabs.currentWidget()

    def open_dialog(self):
        folder = self.settings.value("folder", str(Path.home()))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open Schematic", folder, "PDF files (*.pdf)")
        for path in paths:
            self.open_path(path)

    def open_path(self, path):
        """Open a PDF in a new tab, or show its tab if it is already open."""
        path = os.path.realpath(os.path.expanduser(path))
        for index in range(self.tabs.count()):
            if self.tabs.widget(index).path == path:
                self.tabs.setCurrentIndex(index)
                return True

        document = QPdfDocument(self)
        try:
            content = Path(path).read_bytes()
        except OSError as problem:
            document.deleteLater()
            return self._not_opened(path, f"The file could not be read ({problem.strerror}).")
        # Shown from memory, so the file itself is free to be replaced by a save.
        buffer = QBuffer(document)
        buffer.setData(to_show(content))
        buffer.open(QBuffer.OpenModeFlag.ReadOnly)
        document.load(buffer)
        error = document.error()
        locked = error == QPdfDocument.Error.IncorrectPassword
        while error == QPdfDocument.Error.IncorrectPassword:
            password, ok = QInputDialog.getText(
                self,
                "Password Needed",
                f"Password for {os.path.basename(path)}:",
                QLineEdit.EchoMode.Password,
            )
            if not ok:
                document.deleteLater()
                return False
            document.setPassword(password)
            buffer.seek(0)
            document.load(buffer)
            error = document.error()
        if error != QPdfDocument.Error.None_ or document.pageCount() == 0:
            document.deleteLater()
            return self._not_opened(path, LOAD_ERRORS.get(error, "The file could not be read."))

        view = PdfView(document, path)
        view.locked = locked
        view.selection_changed.connect(self._show_selection)
        view.labels_changed.connect(self._labels_changed)
        view.menu_wanted.connect(self._label_menu)
        view.symbol_drawn.connect(self._ask_symbol)
        view.undo_stack.cleanChanged.connect(lambda _clean: self._show_names())
        self.undo_group.addStack(view.undo_stack)
        view.zoom_changed.connect(self._show_zoom)
        view.page_changed.connect(self._show_page)
        view.cursor_moved.connect(self._show_position)
        self._load_labels(view)
        self.tabs.setCurrentIndex(self.tabs.addTab(view, ""))
        self._show_names()
        self._tool_changed()
        self._remember(path)
        size = document.pagePointSize(0) / 72
        self.log(
            f"Opened {path}: {document.pageCount()} page(s), "
            f"first is {size.width():.1f} x {size.height():.1f} in"
        )
        if view.label_file:
            everything = [label for page in view.label_file.pages for label in page]
            labels = [label for label in everything if not label.symbol]
            symbols = len(everything) - len(labels)
            unchecked = sum(not label.checked for label in labels)
            doubtful = sum(label.state in ("unsure", "doubtful") for label in labels)
            detail = f", {doubtful} of them unsure or doubtful" if doubtful else ""
            drawn = f", and {symbols} symbols" if symbols else ""
            self.log(f"{len(labels)} labels, {unchecked} not checked yet{detail}{drawn}")
        return True

    def _not_opened(self, path, reason):
        self.log(f"Could not open {path}: {reason}")
        self.show_error(f"Could not open {os.path.basename(path)}", reason)
        return False

    def _remember(self, path):
        self.settings.setValue("folder", os.path.dirname(path))
        self._set_recent([path, *(p for p in self._recent() if p != path)])

    def _load_labels(self, view):
        """Show the PDF's labels. A problem with them doesn't stop it opening."""
        try:
            view.set_label_file(LabelFile(view.path))
        except ValueError as error:
            self.log(f"Labels not shown: {error}")
            return
        view.show_labels(self.show_labels.isChecked())

    def close_tab(self, index=None):
        index = self.tabs.currentIndex() if index is None else index
        view = self.tabs.widget(index)
        if not view or not self._ok_to_close(view):
            return False
        self.tabs.removeTab(index)
        self.undo_group.removeStack(view.undo_stack)
        view.deleteLater()
        return True

    def _ok_to_close(self, view):
        """Offer to save unsaved edits. False if the person cancels or saving fails."""
        self._commit()
        if view.undo_stack.isClean():
            return True
        self.tabs.setCurrentWidget(view)
        answer = self.ask_unsaved(os.path.basename(view.path))
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def ask_unsaved(self, name):
        button = QMessageBox.StandardButton
        return QMessageBox.question(
            self,
            "Unsaved Changes",
            f"Save your changes to {name}?",
            button.Save | button.Discard | button.Cancel,
            button.Save,
        )

    # --- reading a scan --------------------------------------------------

    def _show_ocr_state(self):
        view, free = self.view, self.ocr_job is None
        can_read = view is not None and not view.locked
        self.ocr_action.setEnabled(can_read and free)
        self.notice_button.setEnabled(free)
        unread = can_read and view.label_file is None
        plain = view is not None and view.label_file is not None and not view.label_file.glossary
        self.notice_text.setText(
            "This PDF has no labels yet."
            if unread
            else "Abbreviations and wire colors can be spelled out for searching, such as "
            "G-Y as GREEN-YELLOW."
        )
        self.notice_button.setVisible(unread)
        self.tables_button.setVisible(plain)
        self.glossary_button.setVisible(plain)
        self.notice.setVisible((unread or plain) and not view.notice_hidden)
        for widget in (self.ocr_label, self.ocr_bar, self.ocr_cancel):
            widget.setVisible(not free)

    def _dismiss_notice(self):
        self.view.notice_hidden = True
        self._show_ocr_state()

    def make_searchable(self):
        problem = missing_tools()
        if problem:
            self.show_error("Could not read this scan", problem)
            return
        choices = self.ask_ocr(self.view.path, self.view.label_file is not None)
        if choices is None:
            return
        target = os.path.realpath(choices["target"])
        if any(self.tabs.widget(i).path == target for i in range(self.tabs.count())):
            self.show_error(
                "Could not read this scan",
                f"{os.path.basename(target)} is open. Choose another name, or close it first.",
            )
            return
        job = OcrJob(self.view.path, target, choices["engine"], choices["dpi"], self)
        job.progress.connect(self._ocr_progress)
        job.said.connect(self.log)
        job.finished.connect(self._ocr_finished)
        job.failed.connect(self._ocr_failed)
        self.ocr_job = job
        self.log(f"Reading {job.source}")
        self._show_ocr_state()
        job.start()

    def ask_ocr(self, source, has_labels):
        dialog = OcrDialog(source, has_labels, self)
        return dialog.choices() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _ocr_progress(self, part, doing):
        self.ocr_bar.setValue(round(part * 1000))
        self.ocr_label.setText(f"{doing} ({part:.0%})" if part else doing)

    def _ocr_over(self):
        self.ocr_job.deleteLater()
        self.ocr_job = None
        self._show_ocr_state()

    def _ocr_finished(self, path):
        self._ocr_over()
        self.log(f"Saved {path}")
        if self.open_path(path):
            self.statusBar().showMessage("Ready. Press N to go through the labels to check", 10000)

    def _ocr_failed(self, problem):
        source = self.ocr_job.source
        self._ocr_over()
        if problem:
            self.log(f"Could not read {source}: {problem}")
            self.show_error(f"Could not read {os.path.basename(source)}", problem)
        else:
            self.log("Reading cancelled")

    def ask_stop_ocr(self):
        button = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Still Reading", "A scan is still being read. Stop it and quit?",
            button.Yes | button.No, button.No,
        )
        return answer == button.Yes

    # --- saving ----------------------------------------------------------

    def _extras(self):
        """What to add for other viewers when saving; see LabelFile.save."""
        navigation, outlines = (action.isChecked() for action in self.extras_actions)
        return navigation, navigation and outlines

    def _extras_chosen(self, name, on):
        self.settings.setValue(f"saved pdf/{name}", on)
        self.extras_actions[1].setEnabled(self.extras_actions[0].isChecked())
        self._show_names()
        self.statusBar().showMessage("This is used from the next save on", 6000)

    def save(self):
        self._commit()
        if self.view.undo_stack.isClean() and self.view.label_file.extras == self._extras():
            return True
        return self._save_to(self.view.path)

    def save_as(self):
        self._commit()
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Schematic As", self.view.path, "PDF files (*.pdf)"
        )
        return bool(path) and self._save_to(os.path.realpath(path))

    def _save_to(self, path):
        view = self.view
        name = os.path.basename(path)
        others = (self.tabs.widget(index) for index in range(self.tabs.count()))
        if any(other is not view and other.path == path for other in others):
            self.show_error(f"Could not save {name}", "It is open in another tab. Close that first.")
            return False
        try:
            if not view.label_file.changed_on_disk():
                additions = view.label_file.additions()
                if additions and not self.ask_lose(name, additions):
                    return False
            problem = view.label_file.save(path, self._extras())
            if problem:
                self.log(f"Saved without bookmarks and index, which failed: {problem}")
        except SaveError as error:
            self.log(f"Could not save {path}: {error}")
            self.show_error(f"Could not save {name}", str(error))
            return False
        view.path = path
        view.undo_stack.setClean()
        self._show_names()
        self._remember(path)
        self.log(f"Saved {path}")
        self.statusBar().showMessage(f"Saved {name}", 4000)
        return True

    def ask_lose(self, name, additions):
        button = QMessageBox.StandardButton
        answer = QMessageBox.warning(
            self,
            "Save Schematic",
            f"This PDF also has {' and '.join(additions)}, added by another program. "
            f"They will not be in {name} after saving. Save anyway?",
            button.Save | button.Cancel,
            button.Cancel,
        )
        return answer == button.Save

    def show_error(self, title, text):
        QMessageBox.warning(self, title, f"{title}.\n\n{text}")

    def log(self, text):
        self.output.appendPlainText(text)

    # --- recent files ----------------------------------------------------

    def _recent(self):
        value = self.settings.value("recent") or []
        # Some platforms hand a one-item list back as a plain string.
        return [value] if isinstance(value, str) else list(value)

    def _set_recent(self, paths):
        self.settings.setValue("recent", paths[:MAX_RECENT])
        self._fill_recent()

    def _fill_recent(self):
        self.recent_menu.clear()
        paths = self._recent()
        for path in paths:
            action = self._action(
                self.recent_menu,
                os.path.basename(path).replace("&", "&&"),
                lambda path=path: self.open_path(path),
            )
            action.setParent(self.recent_menu)  # so clear() deletes it
            action.setToolTip(path)
        self.recent_menu.setToolTipsVisible(True)
        self.recent_menu.addSeparator()
        clear = self._action(self.recent_menu, "Clear List", lambda: self._set_recent([]))
        clear.setParent(self.recent_menu)
        clear.setEnabled(bool(paths))

    # --- keeping the window in step with the current tab -----------------

    def _tab_changed(self, _index=None):
        view = self.view
        self.stack.setCurrentIndex(1 if view else 0)
        for action in self._view_actions:
            action.setEnabled(view is not None)
        for action in self._label_actions:
            action.setEnabled(view is not None and view.label_file is not None)
        for name in ("Label", "Symbol"):
            self.tool_actions[name].setEnabled(view is not None and view.label_file is not None)
            if self.tool_actions[name].isChecked() and not self.tool_actions[name].isEnabled():
                self.tool_actions["Pan"].trigger()
        self._selection_actions()
        self._show_ocr_state()
        self.undo_group.setActiveStack(view.undo_stack if view else None)
        self.page_box.setEnabled(view is not None)
        self.pages_panel.show_view(view)
        self.position_label.clear()
        self.properties.show_view(view)
        self.components.show_view(view)
        self.glossary.show_view(view)
        self.coils.show_view(view)
        self._show_names()
        self._update_found()
        if view:
            self.page_box.blockSignals(True)  # setMaximum can change the value
            self.page_box.setMaximum(len(view.pages))
            self.page_box.blockSignals(False)
            self.page_total.setText(f" of {len(view.pages)} ")
            self._show_page(view.page)
            self._show_zoom(view.zoom)
        else:
            self.page_total.clear()
            self.zoom_label.clear()

    def _show_page(self, number):
        if self.sender() in (None, self.view, self.tabs):
            self.page_box.blockSignals(True)
            self.page_box.setValue(number + 1)
            self.page_box.blockSignals(False)
            self.pages_panel.setCurrentRow(number)

    def _show_names(self):
        """Tab and window titles, with a mark on anything unsaved."""
        for index in range(self.tabs.count()):
            view = self.tabs.widget(index)
            name = os.path.basename(view.path).replace("&", "&&")
            self.tabs.setTabText(index, name if view.undo_stack.isClean() else f"* {name}")
            self.tabs.setTabToolTip(index, view.path)
        view = self.view
        self.setWindowFilePath(view.path if view else "")
        name = f"{os.path.basename(view.path)}[*] - " if view else ""
        self.setWindowTitle(f"{name}Schematic Editor")
        self.setWindowModified(bool(view) and not view.undo_stack.isClean())

    def _show_selection(self):
        if self.sender() is self.view:
            self.properties.show_view(self.view)
            self.components.follow_selection()
            self._selection_actions()
            self._show_found_count()

    def _selection_actions(self):
        chosen = len(self.view.selected_items()) if self.view else 0
        drawn = self.view is not None and any(i.label.symbol for i in self.view.selected_items())
        self.similar_action.setEnabled(drawn and self.search is None)
        self.properties.similar_button.setEnabled(self.search is None)
        self.delete_action.setEnabled(chosen > 0)
        self.join_action.setEnabled(chosen > 1)
        self.turn_action.setEnabled(chosen > 0)
        self.redraw_action.setEnabled(chosen == 1)

    def _delete(self):
        self._commit()
        self.view.delete_selected()

    def _turn(self):
        self._commit()
        self.view.turn_selected()

    def _redraw(self):
        self._commit()
        self.view.redraw_selected()
        self.statusBar().showMessage("Drag a new box for this label, or press Esc", 8000)

    def _join(self):
        self._commit()
        problem = self.view.join_problem()
        if problem:
            self.statusBar().showMessage(problem, 6000)
        else:
            self.view.join_selected()

    def _labels_changed(self):
        self.properties.refresh()
        self.components.rebuild()
        self.glossary.refresh()
        self.coils.refresh()
        self._show_ocr_state()
        self._update_found()

    # --- glossary --------------------------------------------------------

    def _add_williams(self):
        self._commit()
        self.glossary.add_williams()

    def _read_tables(self):
        self._commit()
        self.glossary.read_tables()

    def _copy_glossary(self, path):
        self._commit()
        try:
            records = LabelFile(path).glossary.records()
        except ValueError as error:
            self.show_error("Could not copy the glossary", str(error))
            return
        added = add_entries(self.view, records, "Copy Glossary")
        name = os.path.basename(path)
        self.statusBar().showMessage(f"Added {added} new entries from {name}", 6000)

    # --- components ------------------------------------------------------

    def _new_component(self):
        self._commit()
        items = self.view.selected_items()
        name, location = self._name_for(items)
        choices = self.ask_component(name, len(items), location)
        if choices is None:
            return
        known = self.view.label_file.catalog.find(choices["name"])
        if known:
            components.link(self.view, items, choices["name"])
        else:
            known = components.create(self.view, items=items, **choices)
        self.docks["Components"].show()
        self.docks["Components"].raise_()
        self.components.choose(known)

    def _name_for(self, items):
        """(name, location) for a component of these, from a label among them, or else from
        the lettering beside a symbol."""
        file = self.view.label_file
        for item in items:
            if item.label.text:
                readings = file.glossary.expand(item.label.text)
                return split_location(suggest_name(item.label, readings))
        for item in items:
            page = [i for i in self.view.label_items if i.parentItem() is item.parentItem()]
            for found in suggest(page, file.catalog, file.glossary):
                if found.item is item:
                    return found.name, found.location
        return "", ""

    def ask_component(self, name, labels, location=""):
        dialog = NewComponentDialog(self.view.label_file.catalog, name, labels, self, location)
        return dialog.choices() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _go_to_square(self, page, column, row):
        self._commit()
        self.view.select_items([])
        self.view.go_to_square(page, column, row)

    def _go_to_place(self, item):
        if not self.show_labels.isChecked():
            self.show_labels.trigger()
        self.view.go_to(item)

    def _label_menu(self, position):
        self.label_menu().popup(position)

    def label_menu(self):
        menu = QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.addActions([self.check_action, self.join_action])
        menu.addSeparator()
        menu.addAction(self.new_component_action)
        menu.addSeparator()
        menu.addActions([self.turn_action, self.redraw_action])
        menu.addSeparator()
        menu.addAction(self.delete_action)
        if self.similar_action.isEnabled():
            menu.insertAction(self.check_action, self.similar_action)
        view = self.view
        if any(not item.label.symbol for item in view.selected_items()):
            kinds = QMenu("Change to Symbol", menu)
            for kind, title in SYMBOLS.items():
                kinds.addAction(title, lambda kind=kind: (self._commit(), view.make_symbols(kind)))
            menu.insertMenu(self.delete_action, kinds)
            labels = [item for item in view.selected_items() if not item.label.symbol]
            note = QAction("Note", menu, checkable=True)
            note.setChecked(all(item.label.is_note for item in labels))
            note.triggered.connect(lambda yes: (self._commit(), view.set_note(labels, yes)))
            menu.insertAction(self.delete_action, note)
        return menu

    # --- symbols ---------------------------------------------------------

    def _ask_symbol(self, position):
        """A box was drawn with the Symbol tool: ask what is in it, right there."""
        menu, view = self.symbol_menu(), self.view
        # Dismissing the menu drops the box. Choosing comes after hiding, so wait for it.
        menu.aboutToHide.connect(lambda: QTimer.singleShot(0, view, view.finish_symbol))
        menu.popup(position)

    def symbol_menu(self):
        menu, view = QMenu(self), self.view
        for kind, title in SYMBOLS.items():
            action = menu.addAction(title)
            action.triggered.connect(lambda _checked=False, kind=kind: view.finish_symbol(kind))
        menu.aboutToHide.connect(menu.deleteLater)
        return menu

    def _find_similar(self):
        self._commit()
        view = self.view
        chosen = [item for item in view.selected_items() if item.label.symbol]
        if self.search is not None or not chosen:
            return
        if len({(item.label.symbol, item.parentItem().number) for item in chosen}) > 1:
            self.statusBar().showMessage("Select symbols of one kind, on one page", 6000)
            return
        page = chosen[0].parentItem()
        known = [
            item.label.word["box"] for item in view.label_items
            if item.label.symbol and item.parentItem() is page
            # Marked as one or two single ones, a make-break is still to be found.
            and (chosen[0].label.symbol != "switch-both" or item.label.symbol == "switch-both")
        ]
        self.search = Search(
            view, page.number, view.label_file.page_image(page.number),
            [item.label.word["box"] for item in chosen], chosen[0].label.symbol, known, self,
        )
        self.search.finished.connect(self._searched)
        self._selection_actions()
        self.statusBar().showMessage("Looking for similar symbols...")
        self.search.start()

    def _searched(self):
        search, self.search = self.search, None
        self.statusBar().clearMessage()
        self._selection_actions()
        search.deleteLater()
        if search.problem:
            self.log(f"Find Similar failed: {search.problem}")
            self.show_error("Could not look for symbols", search.problem)
            return
        if search.view not in (self.tabs.widget(i) for i in range(self.tabs.count())):
            return  # closed meanwhile
        if search.kind == "contact":  # a little circle, and so is the O in any name
            labels = search.view.label_file.pages[search.page]
            search.found = [find for find in search.found if not in_lettering(find[0], labels)]
        if not search.found:
            self.statusBar().showMessage("No others like it were found", 8000)
            return
        self.tabs.setCurrentWidget(search.view)
        chosen = self.ask_symbols(search.image, search.found)
        if chosen:
            file = search.view.label_file
            scale = 72 / file.dpi
            symbols = [
                file.new_symbol(search.page, [v * scale for v in box], kind, turned)
                for box, kind, turned in chosen
            ]
            search.view.add_symbols(symbols, [search.page] * len(symbols))
            self.statusBar().showMessage(
                f"Added {len(symbols)} symbols. Suggest Components works out what they belong to", 12000
            )

    def _suggest_components(self):
        """Name the symbols that belong to nothing yet by the labels above them."""
        self._commit()
        view = self.view
        file, scale = view.label_file, view.label_file.dpi / 72
        loose = [
            i for i in view.label_items if i.label.symbol and not i.label.word.get("component")
        ]
        if not loose:
            self.statusBar().showMessage(
                "There are no symbols without a component. Mark some with the Symbol tool", 8000
            )
            return
        found = []
        for number in sorted({item.parentItem().number for item in loose}):
            items = [i for i in view.label_items if i.parentItem().number == number]
            page = page_picture(file.page_image(number))
            found += [(s, page, scale) for s in suggest(items, file.catalog, file.glossary)]
        if not found:
            self.statusBar().showMessage("No labels were found above the symbols", 8000)
            return
        groups = self.ask_suggestions(found)
        if groups:
            components.assign(view, groups)
            self.docks["Components"].show()
            self.docks["Components"].raise_()
            named = sum(len(places) for _name, _type, places, _location in groups)
            self.statusBar().showMessage(
                f"{named} symbols now belong to a component, {len(loose) - named} do not", 12000
            )

    def ask_suggestions(self, found):
        dialog = SuggestDialog(found, self.view.label_file.catalog, self)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def ask_symbols(self, image, found):
        dialog = SymbolReview(image, found, self)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None

    # --- finding ---------------------------------------------------------

    def _open_find(self, replace=False):
        if not self.show_labels.isChecked():
            self.show_labels.trigger()
        self.find_bar.open(replace)
        self._update_found()

    def _replace(self):
        """Put other text for what is being looked for, in all labels that have it."""
        self._commit()
        bar, view = self.find_bar, self.view
        if not view or not view.label_file:
            return
        wanted, new, whole = bar.box.text(), bar.new_box.text(), bar.whole_words.isChecked()
        found = []
        for item in view.label_items:
            after = replaced(item.label.text, wanted, new, whole)
            if after != item.label.text:
                found.append((item, after, True))
        if not found:
            hint = " as a whole word" if whole else ""
            self.statusBar().showMessage(f"No printed text has “{wanted}”{hint}", 8000)
            return
        self._change_texts(found, "Replace")

    def _correct_misreadings(self):
        self._commit()
        view = self.view
        found = find_misreadings(view.label_items, view.label_file.glossary)
        if not found:
            self.statusBar().showMessage("No likely misreadings in labels not checked yet", 8000)
            return
        found.sort(key=lambda one: not one[2])  # the sure ones first
        self._change_texts(found, "Correct Misreadings")

    def _change_texts(self, found, title):
        answer = self.ask_texts(found, title)
        if answer:
            changes, checked = answer
            self.view.replace_texts(changes, checked, title)
            self.statusBar().showMessage(f"Changed {len(changes)} labels", 8000)

    def ask_texts(self, found, title):
        dialog = ReplaceDialog(self.view.label_file, found, self, title)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.chosen(), dialog.checked.isChecked()

    def _close_find(self):
        self.find_bar.hide()
        self._update_found()
        if self.view:
            self.view.setFocus()

    def _update_found(self):
        """Work out again what matches, after the search, the labels or the tab changed."""
        wanted = self.find_bar.wanted()
        self.found = []
        if self.view and self.view.label_file:
            terms = self.view.label_file.terms
            if wanted:
                self.found = [i for i in self.view.label_items if matches(terms(i.label), wanted)]
            self.view.mark_found(set(self.found))
        self._show_found_count()

    def _show_found_count(self):
        if not self.find_bar.wanted():
            text = ""
        elif not self.found:
            text = "Not found"
        else:
            at = self._found_at()
            total = len(self.found)
            text = f"{total} found" if at is None else f"{at + 1} of {total}"
        self.find_bar.count.setText(text)

    def _found_at(self):
        """Which match is selected, or None."""
        chosen = self.view.selected_items() if self.view else []
        return self.found.index(chosen[0]) if len(chosen) == 1 and chosen[0] in self.found else None

    def _find(self, step):
        """Go to another match: 1 for the next, -1 for the one before. 0 is for while the
        search is being typed: stay put if the selected label still matches."""
        if not self.find_bar.isVisible():
            self._open_find()
        self.properties.commit()
        self._update_found()
        if not self.found:
            return
        at = self._found_at()
        if at is not None:
            at += step
        else:
            at = -1 if step < 0 else 0
        self.view.go_to(self.found[at % len(self.found)])

    def _commit(self):
        """Apply anything typed but not yet entered."""
        if self.view:
            self.view.finish_typing()
        self.properties.commit()
        self.components.commit()
        self.glossary.commit()

    def _undo(self):
        self._commit()  # so half-typed text is what gets undone
        self.undo_group.undo()

    def _redo(self):
        self._commit()
        self.undo_group.redo()

    def _mark_checked(self):
        self._commit()
        self.view.mark_checked()

    def _next_to_check(self):
        self._commit()
        if not self.show_labels.isChecked():
            self.show_labels.trigger()
        if not self.view.next_to_check():
            self.statusBar().showMessage("Every label has been checked", 4000)

    def _labels_toggled(self):
        for index in range(self.tabs.count()):
            self.tabs.widget(index).show_labels(self.show_labels.isChecked())

    def _show_zoom(self, zoom):
        self.zoom_label.setText(f"{zoom:.0%}")

    def _show_position(self, page, point):
        place = self.view.place_at(page, (point.x(), point.y()) * 2)
        self.position_label.setText(
            f"{place + '   ' if place else ''}Page {page + 1}   {point.x() / 72:.2f} x {point.y() / 72:.2f} in"
        )

    def _turn_page(self, step):
        self.view.go_to_page(self.view.page + step)

    def _tool_changed(self):
        tool = self.tool_group.checkedAction().text()
        if tool in ("Label", "Symbol") and not self.show_labels.isChecked():
            self.show_labels.trigger()
        for index in range(self.tabs.count()):
            self.tabs.widget(index).set_tool(tool)

    def reset_layout(self):
        self.restoreState(self._default_layout, LAYOUT_VERSION)

    def about(self):
        QMessageBox.about(
            self,
            "About Schematic Editor",
            f"Schematic Editor {__version__}\n\nFor scanned pinball schematics.",
        )

    # --- window events ---------------------------------------------------

    @staticmethod
    def _dropped_pdfs(event):
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        return [path for path in paths if path.lower().endswith(".pdf")]

    def dragEnterEvent(self, event):
        if self._dropped_pdfs(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for path in self._dropped_pdfs(event):
            self.open_path(path)
        event.acceptProposedAction()

    def closeEvent(self, event):
        for view in [self.tabs.widget(index) for index in range(self.tabs.count())]:
            if not self._ok_to_close(view):
                event.ignore()
                return
        if self.ocr_job is not None:
            if not self.ask_stop_ocr():
                event.ignore()
                return
            if self.ocr_job is not None:  # it may have finished while asking
                job = self.ocr_job
                job.cancel()
                job.wait()
        if self.search is not None:
            self.search.finished.disconnect()
            self.search.wait()
            self.search = None
        for index in range(self.tabs.count()):
            # An undo stack signals once more as it is destroyed, after the tabs are gone.
            self.tabs.widget(index).undo_stack.blockSignals(True)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("layout", self.saveState(LAYOUT_VERSION))
        super().closeEvent(event)
