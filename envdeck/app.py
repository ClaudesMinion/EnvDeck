"""The EnvDeck window."""
import signal
import sys
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from . import __version__, catalog, community, safeio, settings, umu
from . import launchers as L
from . import launchopts as lo
from .launchopts import EnvVar

BG, SIDE, CARD, BORDER, FIELD = "#0e1118", "#11151e", "#161b27", "#252d3e", "#121620"
TEXT, SOFT, MUTED = "#e8ebf2", "#b7bfd0", "#8b94a9"
CYAN, VIOLET, GREEN, AMBER, RED = "#22e1ff", "#6d5dfc", "#3ddc97", "#ffb020", "#ff5c7a"
TIERS = {"platinum": "#b4c7dc", "gold": "#cfb53b", "silver": "#a6a6a6", "bronze": "#cd7f32", "borked": RED, "native": GREEN}

STYLE = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 10pt; }}
QLabel, QFrame#card QWidget, QFrame#row QWidget {{ background: transparent; }}
QLabel#title {{ font-size: 18pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 12pt; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#warn {{ color: {AMBER}; }}
QLabel#mono {{ color: {SOFT}; font-family: "JetBrains Mono", "Noto Sans Mono", monospace; }}
QLabel#box {{ background: {FIELD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 8px 10px; color: {SOFT};
             font-family: "JetBrains Mono", "Noto Sans Mono", monospace; font-size: 9pt; }}
QLabel#chip {{ background: #1d2433; border-radius: 8px; padding: 3px 9px; color: {SOFT}; font-size: 9pt; }}
QFrame#side {{ background: {SIDE}; border-right: 1px solid {BORDER}; }}
QFrame#side QLabel {{ background: transparent; }}
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#bar {{ background: {SIDE}; border-top: 1px solid {BORDER}; }}
QFrame#bar QLabel {{ background: transparent; }}
QFrame#card QLineEdit, QFrame#card QComboBox, QLineEdit, QComboBox {{
    background: {FIELD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 10px; selection-background-color: {VIOLET}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {CYAN}; }}
QLineEdit:disabled {{ color: {MUTED}; }}
QComboBox QLineEdit {{ border: none; padding: 0; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{Path(__file__).with_name("arrow.svg").as_posix()}"); width: 12px; height: 12px; }}
QComboBox[plain="true"]::drop-down {{ width: 0; }}
QComboBox[plain="true"]::down-arrow {{ image: none; }}
QComboBox QAbstractItemView, QMenu {{ background: {FIELD}; border: 1px solid {BORDER}; selection-background-color: {VIOLET}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {VIOLET}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QPushButton, QFrame#card QPushButton {{ background: #1d2433; border: 1px solid {BORDER}; border-radius: 7px; padding: 7px 14px; }}
QPushButton:hover, QPushButton:focus, QFrame#card QPushButton:hover, QFrame#card QPushButton:focus {{ border-color: {CYAN}; }}
QPushButton:disabled, QFrame#card QPushButton:disabled {{ color: #566079; border-color: #1c2230; }}
QPushButton#primary {{ background: {VIOLET}; border-color: {VIOLET}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #7f71ff; }}
QPushButton#primary:disabled {{ background: #2b2f55; border-color: #2b2f55; color: #8d90b8; }}
QFrame#card QPushButton#x {{ padding: 6px 10px; color: {MUTED}; }}
QListWidget {{ background: {SIDE}; border: none; outline: 0; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 8px; }}
QListWidget::item:selected {{ background: #262c47; color: {TEXT}; }}
QListWidget::item:hover:!selected {{ background: #171c28; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2a3245; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: {BORDER}; }}
QToolTip {{ background: #1b2130; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px 7px; }}
"""


class Job(QRunnable):
    """Run fn in the thread pool and hand its result to done() in the window's thread."""

    class Signals(QObject):
        finished = Signal(object, str)

    _alive = set()

    def __init__(self, fn, done):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.signals = fn, self.Signals()
        self.signals.finished.connect(lambda r, e: (Job._alive.discard(self), done(r, e)), Qt.ConnectionType.QueuedConnection)
        Job._alive.add(self)
        QThreadPool.globalInstance().start(self)

    def run(self):
        try:
            result, err = self.fn(), ""
        except Exception as e:  # noqa: BLE001 - shown in the window
            result, err = None, f"{type(e).__name__}: {e}"
        self.signals.finished.emit(result, err)


def label(text="", name="", wrap=False, selectable=False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)  # titles and scripts come from outside
    w.setObjectName(name)
    w.setWordWrap(wrap)
    if selectable:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def button(text, slot, name="", tip="") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.clicked.connect(lambda: slot())
    b.setToolTip(tip)
    return b


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Card(QFrame):
    def __init__(self, title, sub=""):
        super().__init__()
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(8)
        self.head = QHBoxLayout()
        self.head.addWidget(label(title, "h2"))
        self.head.addStretch()
        outer.addLayout(self.head)
        self.sub = label(sub, "muted", wrap=True)
        self.sub.setVisible(bool(sub))
        outer.addWidget(self.sub)
        self.body = QVBoxLayout()
        self.body.setSpacing(7)
        outer.addLayout(self.body)


class NoWheelCombo(QComboBox):
    def wheelEvent(self, e):
        e.ignore()  # scrolling the page must not change values


class Row(QFrame):
    """One editable variable."""
    changed = Signal()
    removed = Signal(object)

    def __init__(self, var: EnvVar, launcher: str, known: set[str]):
        super().__init__()
        self.setObjectName("row")
        self.var, self.launcher, self.known = var, launcher, known
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        line = QHBoxLayout()
        line.setSpacing(6)
        self.key = QLineEdit(var.key)
        self.key.setPlaceholderText("NAME")
        self.key.setAccessibleName("Variable name")
        self.value = NoWheelCombo()
        self.value.setEditable(True)
        self.value.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.value.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseSensitive)
        self.value.setAccessibleName("Value")
        info = catalog.BY_KEY.get(var.key)
        self.value.addItems(info.choices if info else ())
        self.value.setProperty("plain", not self.value.count())
        self.value.setCurrentText(var.value)
        self.value.lineEdit().setCursorPosition(0)
        line.addWidget(self.key, 5)
        line.addWidget(self.value, 6)
        x = button("✕", lambda: self.removed.emit(self), "x", "Remove this variable")
        x.setAccessibleName("Remove variable")
        line.addWidget(x)
        col.addLayout(line)
        self.hint = label("", "warn", wrap=True)
        col.addWidget(self.hint)
        self.key.textChanged.connect(self._edited)
        self.value.editTextChanged.connect(self._edited)
        self._check()

    def _edited(self):
        self._check()
        self.changed.emit()

    def _check(self):
        info = catalog.BY_KEY.get(self.key.text().strip())
        tip = info.help if info else ""
        self.key.setToolTip(tip)
        self.value.setToolTip(tip)
        text = catalog.hint(self.key.text().strip(), self.value.currentText(), self.launcher, self.known)
        self.hint.setText(text)
        self.hint.setVisible(bool(text))

    def get(self) -> EnvVar:
        key, value = self.key.text().strip(), self.value.currentText()
        if (key, value) == (self.var.key, self.var.value):
            return self.var  # keeps the original spelling
        return EnvVar(key, value)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("EnvDeck")
        self.resize(1180, 820)
        self.games: list[L.Game] = []
        self.game: L.Game | None = None
        self.loaded: L.Overrides | None = None
        self.rows: list[Row] = []
        self.db, self.fixes, self.proton = umu.Database([]), {}, umu.ProtonInfo()
        self.online = {"tier": {}, "lutris": [], "hits": [], "errors": [], "busy": True}
        self._filling = False

        split = QSplitter()
        split.addWidget(self._sidebar())
        split.addWidget(self._detail())
        split.setStretchFactor(1, 1)
        split.setSizes([320, 860])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(1)
        self.setCentralWidget(split)
        for seq, slot in ((QKeySequence.StandardKey.Save, self.apply), (QKeySequence.StandardKey.Find, self.search.setFocus),
                          (QKeySequence.StandardKey.Refresh, self.reload)):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(lambda _=False, s=slot: s())
            self.addAction(a)
        self.scan()
        Job(self._load_reference, self._got_reference)

    # --- building ---

    def _sidebar(self):
        side = QFrame()
        side.setObjectName("side")
        side.setMinimumWidth(250)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 14, 12, 12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search games")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.which = QComboBox()
        self.which.currentIndexChanged.connect(self._filter)
        self.list = QListWidget()
        self.list.setIconSize(QSize(36, 36))
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.currentItemChanged.connect(self._picked)
        v.addWidget(self.search)
        v.addWidget(self.which)
        v.addWidget(self.list, 1)
        self.count = label("", "muted", wrap=True)
        v.addWidget(self.count)
        return side

    def _detail(self):
        right = QWidget()
        v = QVBoxLayout(right)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        self.page = QVBoxLayout(page)
        self.page.setContentsMargins(24, 20, 24, 24)
        self.page.setSpacing(14)
        self.title = label("", "title", wrap=True)
        self.page.addWidget(self.title)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.page.addLayout(self.chips)

        self.mine = Card("Your variables")
        self.add = QPushButton("Add variable")
        self.add.setMenu(QMenu(self.add))
        self.mine.head.addWidget(self.add)
        self.notice = label("", "warn", wrap=True)
        self.mine.body.addWidget(self.notice)
        self.rowbox = QVBoxLayout()
        self.rowbox.setSpacing(6)
        self.mine.body.addLayout(self.rowbox)
        self.empty = label("No variables set for this game.", "muted")
        self.mine.body.addWidget(self.empty)
        self.wrapper, self.args = QLineEdit(), QLineEdit()
        self.wrapper.setPlaceholderText("e.g. gamemoderun mangohud")
        self.args.setPlaceholderText("e.g. -novid")
        self.wrapper_label, self.args_label = label("Wrapper command", "muted"), label("Game arguments", "muted")
        for name, field in ((self.wrapper_label, self.wrapper), (self.args_label, self.args)):
            field.textChanged.connect(self._edited)
            field.setAccessibleName(name.text())
            self.mine.body.addWidget(name)
            self.mine.body.addWidget(field)
        self.mine.body.addWidget(label("Result", "muted"))
        self.preview = label("", "box", wrap=True, selectable=True)
        self.mine.body.addWidget(self.preview)
        self.inherited = label("", "muted", wrap=True, selectable=True)
        self.mine.body.addWidget(self.inherited)
        self.shadowed = label("", "warn", wrap=True, selectable=True)
        self.mine.body.addWidget(self.shadowed)

        self.auto = Card("Automatic fixes", "What umu-protonfixes and Proton already do for this game.")
        self.auto_box = QVBoxLayout()
        self.auto.body.addLayout(self.auto_box)
        self.others = Card("Community")
        self.others_box = QVBoxLayout()
        self.others.body.addLayout(self.others_box)
        for c in (self.mine, self.auto, self.others):
            self.page.addWidget(c)
        self.page.addStretch()
        self.scroll.setWidget(page)
        v.addWidget(self.scroll, 1)

        bar = QFrame()
        bar.setObjectName("bar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(24, 10, 24, 10)
        self.status = label("", "muted", wrap=True)
        h.addWidget(self.status, 1)
        self.backups = QPushButton("Backups")
        self.backups.setMenu(QMenu(self.backups))
        self.backups.menu().aboutToShow.connect(self._fill_backups)
        self.revert = button("Revert", self.show_loaded, tip="Drop the changes you haven't applied")
        self.save = button("Apply", self.apply, "primary", "Save to the launcher's settings (Ctrl+S)")
        for b in (self.backups, self.revert, self.save):
            h.addWidget(b)
        v.addWidget(bar)
        return right

    # --- games ---

    def scan(self):
        keep = self.game.uid if self.game else None
        self.installs, self.games, problems = L.discover()
        for g in self.games:
            settings.resolve(g, self.db)
        names = list(dict.fromkeys(i.launcher for i in self.installs))
        self.which.blockSignals(True)
        chosen = self.which.currentData()
        self.which.clear()
        self.which.addItem("All launchers", None)
        for n in names:
            self.which.addItem(f"{L.ADAPTERS[n].label} ({sum(g.launcher == n for g in self.games)})", n)
        self.which.setCurrentIndex(max(0, self.which.findData(chosen)))
        self.which.blockSignals(False)
        self.list.blockSignals(True)
        self.list.clear()
        flavors = {(i.launcher, i.flavor) for i in self.installs}
        for g in self.games:
            where = L.ADAPTERS[g.launcher].label
            if sum(f[0] == g.launcher for f in flavors) > 1:
                where += f" ({g.flavor})"
            item = QListWidgetItem(f"{g.title}\n{where}")
            item.setData(Qt.ItemDataRole.UserRole, g)
            item.setToolTip(g.title)
            item.setIcon(self._icon(g))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._filter()
        self.setWindowTitle("EnvDeck")
        if problems:
            self.say("Could not read " + "; ".join(problems), RED)
        row = next((i for i, g in enumerate(self.games) if g.uid == keep), 0)
        if self.games:
            self.game = None
            self.list.setCurrentRow(row)
            if self.game is None:
                self._open(self.games[row])
        else:
            self.title.setText("No games found")
            for c in (self.mine, self.auto, self.others):
                c.hide()
            self.status.setText("Install a game in Steam, Lutris, Heroic or Faugus, then press F5.")
            self._buttons()

    def _icon(self, g) -> QIcon:
        pm = QPixmap(g.icon) if g.icon else QPixmap()
        if pm.isNull():
            # no artwork: the title's first letter on a colour of its own
            pm = QPixmap(72, 72)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor.fromHsv(sum(map(ord, g.title)) * 47 % 360, 120, 120))
            p.drawRoundedRect(0, 0, 72, 72, 14, 14)
            p.setPen(QColor(TEXT))
            font = p.font()
            font.setPixelSize(38)
            font.setBold(True)
            p.setFont(font)
            p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, g.title[:1].upper())
            p.end()
        return QIcon(pm.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _filter(self):
        text, which, shown = self.search.text().casefold(), self.which.currentData(), 0
        for i in range(self.list.count()):
            g = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            ok = text in g.title.casefold() and which in (None, g.launcher)
            self.list.item(i).setHidden(not ok)
            shown += ok
        self.count.setText(f"{shown} of {len(self.games)} games" if shown != len(self.games) else f"{shown} games")

    def _picked(self, item, before):
        if not item:
            return
        g = item.data(Qt.ItemDataRole.UserRole)
        if self.game and g.uid == self.game.uid:
            return
        if not self._may_leave():
            QTimer.singleShot(0, lambda: self.list.setCurrentItem(before))
            return
        self._open(g)

    def _may_leave(self) -> bool:
        if not self.dirty():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Unapplied changes")
        box.setText(f"Apply your changes to {self.game.title}?")
        yes = box.addButton("Apply", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            return self.apply()
        return box.clickedButton() is no

    def closeEvent(self, e):
        e.accept() if self._may_leave() else e.ignore()

    def reload(self):
        if self._may_leave():
            self.scan()

    def _open(self, g):
        self.game = g
        self.title.setText(g.title)
        menu = self.add.menu()
        menu.clear()
        for group in catalog.GROUPS:
            items = [v for v in catalog.for_launcher(g.launcher) if v.group == group]
            if items:
                sub = menu.addMenu(group)
                sub.setToolTipsVisible(True)
                for v in items:
                    a = sub.addAction(v.key.replace("&", "&&"))
                    a.setToolTip(v.help)
                    a.triggered.connect(lambda _=False, v=v: self.add_row(v.key, v.default, focus=True))
        menu.addSeparator()
        menu.addAction("Custom…").triggered.connect(lambda: self.add_row("", "", focus=True))
        if self._read():
            self.say("")
        self.scroll.verticalScrollBar().setValue(0)
        self.online = {"tier": {}, "lutris": [], "hits": [], "errors": [], "busy": True}
        self._refresh_info()
        self._fetch()

    def _read(self) -> bool:
        try:
            self.loaded = L.ADAPTERS[self.game.launcher].read(self.game)
            ok = True
        except Exception as e:  # noqa: BLE001 - shown in the window, and nothing can be saved
            self.loaded, ok = None, False
            self.say(f"Could not read {self.game.config}: {e}", RED)
        self.mine.setEnabled(ok)
        self.show_loaded()
        return ok

    # --- editor ---

    def show_loaded(self):
        self._show(self.loaded or L.Overrides())

    def _show(self, o: L.Overrides):
        self._filling = True
        locked = o.locked
        faugus_raw = bool(locked) and self.game.launcher == "faugus"
        self.rows.clear()
        clear(self.rowbox)
        for v in o.env:
            self._row(v)
        self.wrapper.setText(o.wrapper)
        self.args.setText(o.args)
        self.add.setVisible(not locked)
        self.wrapper.setVisible(not locked or faugus_raw)
        self.wrapper_label.setVisible(not locked or faugus_raw)
        self.wrapper_label.setText("Launch arguments" if faugus_raw else "Wrapper command")
        self.args_label.setText("Launch options" if locked and not faugus_raw else "Game arguments")
        text = "\n".join(t for t in (o.note, locked) if t)
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self._filling = False
        self._show_inherited(o)
        self._edited()

    def _show_inherited(self, o):
        lines, warnings, where = [], [], {}
        for k, v, src in o.inherited:
            where.setdefault(src, []).append((k, v))
        for src, pairs in where.items():
            lines.append(f"Also set by {src}: " + "  ".join(f"{k}={v}" for k, v in pairs))
            for k, values in L.duplicates(pairs):
                warnings.append(f"{k} is listed {len(values)} times there, so only the last one ({values[-1]}) takes effect. "
                             f"Use one entry instead: {k}={','.join(values)}" if catalog.BY_KEY.get(k) and catalog.BY_KEY[k].many
                             else f"{k} is listed more than once there; only {values[-1]} takes effect.")
        self.inherited.setText("\n".join(lines))
        self.inherited.setVisible(bool(lines))
        self.shadowed.setText("\n".join(warnings))
        self.shadowed.setVisible(bool(warnings))

    def _row(self, var):
        r = Row(var, self.game.launcher, self.proton.known)
        r.changed.connect(self._edited)
        r.removed.connect(self._remove)
        self.rows.append(r)
        self.rowbox.addWidget(r)
        return r

    def _remove(self, row):
        self.rows.remove(row)
        self.rowbox.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._edited()

    def add_row(self, key, value, focus=False):
        row = next((r for r in self.rows if key and r.key.text().strip() == key), None)
        if row is None:
            row = self._row(EnvVar(key, value))
        elif not focus:
            row.value.setCurrentText(value)
        if focus:
            QTimer.singleShot(0, lambda: (self.scroll.ensureWidgetVisible(row),
                                          (row.value if key else row.key).setFocus()) if row in self.rows else None)
        self._edited()

    def add_dlls(self, dlls: dict):
        now = self.current().get(L.DLL_KEY, "")
        self.add_row(L.DLL_KEY, lo.merge_dlls(now, dlls))

    def current(self) -> L.Overrides:
        o = L.Overrides(locked=self.loaded.locked if self.loaded else "")
        o.env = [v for r in self.rows if (v := r.get()).key or v.value]
        # Line breaks can't be typed here, but a Faugus wrapper may contain them
        same = self.loaded and self.wrapper.text() == self.loaded.wrapper.replace("\n", self._nl())
        o.wrapper = self.loaded.wrapper if same else self.wrapper.text().strip()
        same = self.loaded and self.args.text() == self.loaded.args.replace("\n", self._nl())
        o.args = self.loaded.args if same else self.args.text().strip()
        return o

    @staticmethod
    def _nl():
        return QLineEdit("\n").text()

    def dirty(self) -> bool:
        return bool(self.game and self.loaded and not self.current().same(self.loaded))

    def _edited(self):
        if self._filling or not self.game:
            return
        o = self.current()
        self.empty.setVisible(not self.rows and not o.locked)
        self.preview.setText(L.ADAPTERS[self.game.launcher].preview(self.game, o) or "(nothing set)")
        self._buttons()
        self._show_auto()

    def _buttons(self):
        d = self.dirty()
        self.save.setEnabled(d)
        self.revert.setEnabled(d)
        self.backups.setEnabled(bool(self.game))

    def say(self, text, color=MUTED):
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

    def apply(self) -> bool:
        if not self.dirty():
            return True
        o = self.current()
        dup = L.duplicates((v.key, v.value) for v in o.env)
        if dup:
            self.say(f"{dup[0][0]} is set twice. Only one can take effect, so remove or merge one.", RED)
            return False
        a = L.ADAPTERS[self.game.launcher]
        try:
            bak = a.write(self.game, self.loaded, o)
        except safeio.WriteError as e:
            self.say(str(e), RED)
            return False
        self._read()
        self.say(f"Saved to {a.label}." + (f" Backup: {bak.name}" if bak else ""), GREEN)
        return True

    def _fill_backups(self):
        menu = self.backups.menu()
        menu.clear()
        a = L.ADAPTERS[self.game.launcher]
        found = safeio.backups(self.game.config)
        for p in reversed(found[-15:]):
            try:
                o = a._load(self.game, p.read_bytes())
            except Exception:  # noqa: BLE001 - e.g. the game wasn't in the file yet
                continue
            stamp = p.name[len(self.game.config.name) + 1:]
            when = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}"
            text = a.preview(self.game, o) or "nothing set"
            menu.addAction(f"{when}   {text[:70]}".replace("&", "&&")).triggered.connect(lambda _=False, o=o, w=when: self._restore(o, w))
        if menu.isEmpty():
            menu.addAction("No backups yet. One is made before every change.").setEnabled(False)
        else:
            menu.addSeparator()
            menu.addAction("Brings back this game's settings only; press Apply to save them.").setEnabled(False)

    def _restore(self, o, when):
        if bool(o.locked) != bool(self.loaded and self.loaded.locked):
            self.say("That backup holds launch options in a different form. Restore it by hand: "
                     f"{self.game.config.parent}", AMBER)
            return
        o.inherited = self.loaded.inherited if self.loaded else []
        self._show(o)
        self.say(f"Settings from {when} loaded. Press Apply to save them.")

    # --- reference data and community ---

    @staticmethod
    def _load_reference():
        db, e1 = umu.load_database()
        fixes, e2 = umu.load_fixes()
        return db, fixes, umu.load_proton(), e1 or e2

    def _got_reference(self, result, err):
        if result:
            self.db, self.fixes, self.proton, err = result
            for g in self.games:
                settings.resolve(g, self.db)
            for r in self.rows:
                r.known = self.proton.known
                r._check()
        if err:
            self.say(f"Working offline: fix data could not be refreshed ({err}).", AMBER)
        if self.game:
            self._refresh_info()
            self._fetch()

    def _fetch(self):
        g, uid = self.game, self.game.uid
        appid, title = g.appid, g.title

        def work():
            out = {"tier": {}, "lutris": [], "hits": [], "errors": [], "busy": False, "found": ""}
            app = appid
            if not app:
                out["hits"], e = community.steam_search(title)
                out["errors"].append(e and f"Steam search: {e}")
                app = out["found"] = community.exact_match(title, out["hits"])
            if app:
                out["tier"], e = community.protondb(app)
                out["errors"].append(e and f"ProtonDB: {e}")
            out["lutris"], out["lutris_id"], e = community.lutris(title)
            out["errors"].append(e and f"Lutris: {e}")
            return out

        def done(out, err):
            if not self.game or self.game.uid != uid or self.game.appid != appid:
                return  # another game was opened, or its ID changed, in the meantime
            self.online = out or {**self.online, "busy": False, "errors": [err]}
            if self.online.get("found"):
                a = self.online["found"]
                g.appid, g.umu_id, g.appid_source = a, f"umu-{a}", "Steam search, same title"
            self._refresh_info()

        Job(work, done)

    def _refresh_info(self):
        g = self.game
        clear(self.chips)
        a = L.ADAPTERS[g.launcher]
        chips = [(a.label + ("" if g.flavor == "native" else f" ({g.flavor})"), str(g.config))]
        if g.launcher == "steam" and g.runner:
            chips.append((g.runner, "Compatibility tool chosen in Steam"))
        if g.appid:
            chips.append((f"AppID {g.appid}", f"Found by: {g.appid_source}"))
        if g.umu_id and g.launcher != "steam":
            chips.append((g.umu_id, f"Found by: {g.appid_source}"))
        for text, tip in chips:
            c = label(text, "chip")
            c.setToolTip(tip)
            self.chips.addWidget(c)
        if g.launcher != "steam":
            b = button("Change ID…" if g.appid else "Find Steam ID…", self.pick_appid,
                       tip="The Steam AppID links this game to fixes and ratings")
            self.chips.addWidget(b)
        self.chips.addStretch()
        self._show_auto()
        self._show_community()

    def pick_appid(self):
        g = self.game
        hits = self.online["hits"]
        if not hits:
            hits, _ = community.steam_search(g.title)
            self.online["hits"] = hits
        options = [f"{name}  ({a})" for a, name in hits] + ["None of these: clear the ID"]
        text, ok = QInputDialog.getItem(self, "Steam ID", f"Which Steam game is “{g.title}”?\nPick one, or type an AppID.", options, 0, True)
        if not ok or not self.game or self.game.uid != g.uid:
            return
        text = text.strip()
        appid = next((a for (a, _), o in zip(hits, options) if o.strip() == text), text if text.isdigit() else "")
        if not appid and text != options[-1]:
            self.say("An AppID is a number, like 1245620.", RED)
            return
        settings.set_appid(g.uid, appid)
        g.appid = g.umu_id = g.appid_source = ""
        settings.resolve(g, self.db)
        self.online = {**self.online, "tier": {}, "busy": True}
        self._refresh_info()
        self._fetch()

    def _line(self, box, text, name="", btn=None):
        h = QHBoxLayout()
        h.addWidget(label(text, name, wrap=True, selectable=True), 1)
        if btn:
            h.addWidget(btn, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(h)

    def _show_auto(self):
        box = self.auto_box
        clear(box)
        if not self.fixes and not self.proton.flags:
            self._line(box, "Loading fix data…", "muted")
            return
        editable = bool(self.loaded and not self.loaded.locked)
        r = umu.report(self.game, self.current(), self.fixes, self.proton)
        fix_id = lambda: self.add_row("GAMEID", r.set_gameid)  # noqa: E731
        if r.script:
            b = button(f"Set GAMEID={r.set_gameid}", fix_id, tip="Adds it to your variables; nothing is saved until you apply") \
                if r.set_gameid and editable else None
            self._line(box, r.reason, "muted" if r.applied else "warn", b)
            env = {i[1]: i[2] for i in r.items if i[0] == "env" and not i[3] and "‹" not in i[1] + i[2]}
            dlls = {i[1]: i[2] for i in r.items if i[0] == "dll" and not i[3] and "‹" not in i[1] + i[2]}
            for kind, k, v, cond in r.items:
                text = {"env": f"{k}={v or '(empty)'}", "unset": f"Clears {k}", "dll": f"{k}.dll → {self._how(v)}",
                        "exe": f"{k}.exe → {self._how(v)}", "other": k}[kind]
                self._line(box, text + ("   (only under some conditions)" if cond else ""), "mono")
            if not r.items:
                self._line(box, r.doc or "The script sets nothing EnvDeck recognises.", "mono")
            if not r.applied and not r.set_gameid and (env or dlls) and editable:
                self._line(box, "", "", button("Copy to my variables", lambda: self._take(env, dlls)))
        else:
            self._line(box, "No umu-protonfixes script is written for this game."
                       if self.game.appid or self.game.umu_id else "Set the Steam ID above to look for fixes.", "muted")
        if r.flags:
            b = button(f"Set GAMEID={r.set_gameid}", fix_id) if r.set_gameid and not r.script and editable else None
            self._line(box, f"Built into {self.proton.source}:" if r.flags_applied
                       else f"Built into {self.proton.source}, but only used when it knows the game's ID:", "muted", b)
            for flag, var in r.flags:
                self._line(box, flag + (f"   (same as {var}=1)" if var else ""), "mono")

    @staticmethod
    def _how(v):
        return {"": "disabled", "d": "disabled", "n": "native", "b": "built-in", "n,b": "native, then built-in",
                "b,n": "built-in, then native"}.get(v, v)

    def _take(self, env, dlls):
        for k, v in env.items():
            self.add_row(k, v)
        if dlls:
            self.add_dlls(dlls)
        self.say("Added to your variables. Press Apply to save.")

    def _show_community(self):
        box, o, g = self.others_box, self.online, self.game
        clear(box)
        editable = bool(self.loaded and not self.loaded.locked)
        if o["busy"]:
            self._line(box, "Looking up ratings and Lutris scripts…", "muted")
            return
        if g.appid:
            tier = o["tier"].get("tier")
            b = button("Open ProtonDB", lambda: webbrowser.open(f"https://www.protondb.com/app/{g.appid}"),
                       tip="Players' launch options are on the web page; ProtonDB has no public API for them")
            h = QHBoxLayout()
            if tier:
                t = label(tier.capitalize(), "h2")
                t.setStyleSheet(f"color: {TIERS.get(tier, SOFT)};")
                h.addWidget(t)
                h.addWidget(label(f"on ProtonDB, {o['tier'].get('total', 0)} reports, {o['tier'].get('confidence', '?')} confidence", "muted"), 1)
            else:
                h.addWidget(label("Not rated on ProtonDB yet.", "muted"), 1)
            h.addWidget(b)
            box.addLayout(h)
        other = o.get("lutris_id")
        if o["lutris"] and other and g.appid and other != g.appid:
            self._line(box, f"Lutris lists a different game under this title (AppID {other}), perhaps an older version. "
                            "These may not fit yours.", "warn")
        for s in o["lutris"]:
            b = button("Add these", lambda s=s: self._take(s.env, s.dlls), tip="Adds them to your variables; nothing is saved until you apply")
            b.setEnabled(editable and bool(s.env or s.dlls))
            self._line(box, f"Lutris script: {s.title}", "", b)
            for k, v in s.env.items():
                self._line(box, f"{k}={v}", "mono")
            for k, v in s.dlls.items():
                self._line(box, f"{k} → {self._how(v)}", "mono")
            for k, v in s.skipped.items():
                self._line(box, f"{k}={v}   (not added: depends on the script's own setup)", "muted")
        if not o["lutris"]:
            self._line(box, "Lutris has no variables for this title.", "muted")
        errors = [e for e in o["errors"] if e]
        if errors:
            self._line(box, "Offline or unavailable: " + "; ".join(errors), "warn")


def main() -> int:
    if "--version" in sys.argv:
        print(__version__)
        return 0
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication(sys.argv)
    app.setApplicationName("EnvDeck")
    app.setDesktopFileName("envdeck")
    icon = Path(__file__).with_name("envdeck.svg")
    app.setWindowIcon(QIcon(str(icon)))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    w = Window()
    w.show()
    return app.exec()
