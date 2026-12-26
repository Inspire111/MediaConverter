"""The application window."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThreadPool, QUrl
from PySide6.QtGui import QDesktopServices, QFontMetrics, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..formats import FORMATS, IMAGE_FORMATS, IMAGE_INPUTS, VIDEO_FORMATS, VIDEO_INPUTS
from ..jobs import OUTPUT_FOLDER, Result, target_for
from ..options import WHITE, Options, Shrink, hex_to_rgb, readable_size, rgb_to_hex
from ..videos import MOTION_IMAGE
from . import theme
from .file_list import FileModel, FileTable
from .widgets import (
    BackgroundPicker,
    Check,
    Combo,
    DropZone,
    Preview,
    Segmented,
    button,
    label,
)
from .workers import ConvertThread, PreviewSignals, PreviewTask, ScanThread

KEEP = "keep"  # drop-down value for "leave these files alone"
UNITS = {"KB": 1000, "MB": 1000**2, "GB": 1000**3}


def plural(count: int, word: str) -> str:
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(theme.ASSETS / "icon.png")))
        self.setAcceptDrops(True)
        self.setMinimumSize(960, 560)
        self._fit_screen(1140, 780)

        self._store = settings or QSettings("MediaConverter", "MediaConverter")
        self._sources: list[Path] = []
        self._removed: set[Path] = set()
        self._output_dir: Path | None = None
        self._scan: ScanThread | None = None
        self._batch: ConvertThread | None = None
        self._batch_rows: list[int] = []
        self._finished = 0
        self._parts: dict[int, float] = {}
        self._result_folder: Path | None = None
        self._previewed: Path | None = None
        self._preview_signals = PreviewSignals()
        self._preview_signals.ready.connect(self._preview_ready)
        self._preview_pool = QThreadPool(self)
        self._preview_pool.setMaxThreadCount(1)

        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_left(), 1)
        row.addWidget(self._build_settings())
        self.setCentralWidget(body)

        self._restore()
        self._settings_changed()
        self._files_changed()

    # Building the window

    def _fit_screen(self, width: int, height: int) -> None:
        """Open centered and clear of the taskbar, even on a small laptop screen."""
        room = self.screen().availableGeometry()
        title_bar = 32
        self.resize(min(width, room.width()), min(height, room.height() - title_bar))
        self.move(
            room.x() + (room.width() - self.width()) // 2,
            room.y() + (room.height() - title_bar - self.height()) // 2,
        )

    def _build_left(self) -> QWidget:
        self.drop_zone = DropZone()
        self.drop_zone.add_files.clicked.connect(self._pick_files)
        self.drop_zone.add_folder.clicked.connect(self._pick_folder)

        self.add_files = button("Add files")
        self.add_files.clicked.connect(self._pick_files)
        self.add_folder = button("Add folder")
        self.add_folder.clicked.connect(self._pick_folder)
        self.subfolders = Check("Include subfolders")
        self.subfolders.setChecked(True)
        self.subfolders.toggled.connect(self._subfolders_toggled)
        self.count = label(role="hint")
        self.clear = button("Clear list", "quiet")
        self.clear.clicked.connect(self._clear)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 10, 12)
        bar.setSpacing(8)
        bar.addWidget(self.add_files)
        bar.addWidget(self.add_folder)
        bar.addSpacing(8)
        bar.addWidget(self.subfolders)
        bar.addStretch(1)
        bar.addWidget(self.count)
        bar.addWidget(self.clear)

        self.preview = Preview()
        self.caption = label(role="hint")
        self.caption.setContentsMargins(16, 6, 16, 8)
        top = QWidget()
        top_column = QVBoxLayout(top)
        top_column.setContentsMargins(0, 0, 0, 0)
        top_column.setSpacing(0)
        top_column.addWidget(self.preview, 1)
        top_column.addWidget(self.caption)

        self.model = FileModel()
        self.table = FileTable(self.model)
        self.table.selectionModel().currentRowChanged.connect(lambda *_: self._show_preview())
        self.table.remove_requested.connect(self._remove_selected)
        self.table.doubleClicked.connect(lambda index: self._reveal(index.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_menu)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setHandleWidth(1)
        split.setChildrenCollapsible(False)
        split.addWidget(top)
        split.addWidget(self.table)
        split.setSizes([330, 330])

        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addLayout(bar)
        column.addWidget(split, 1)

        self.pages = QStackedWidget()
        self.pages.setObjectName("left")
        self.pages.addWidget(self.drop_zone)
        self.pages.addWidget(page)
        return self.pages

    def _build_settings(self) -> QWidget:
        self.image_to = self._format_combo("Leave images as they are", IMAGE_FORMATS, VIDEO_FORMATS)
        self.video_to = self._format_combo("Leave videos as they are", VIDEO_FORMATS, IMAGE_FORMATS)
        self.clip_length = self._seconds(0.5, 600, 5)
        self.frame_at = self._seconds(0, 36000, 0)
        self.clip_row = self._field("Length of each clip", self.clip_length)
        self.frame_row = self._field("Take the frame at", self.frame_at)
        self.motion_hint = label(role="hint", wrap=True)
        self.background = BackgroundPicker()
        self.background.changed.connect(self._settings_changed)
        self.background_hint = label(role="hint", wrap=True)
        self.quality = Segmented({"small": "Smaller file", "balanced": "Balanced", "best": "Best"})
        self.quality.changed.connect(self._settings_changed)
        self.save_to = Combo()
        self.save_to.addItem(f"A “{OUTPUT_FOLDER}” folder", "beside")
        self.save_to.addItem("A folder I choose…", "chosen")
        self.save_to.activated.connect(self._save_to_changed)
        self.save_path = label(role="hint", wrap=True)
        self.if_exists = Combo()
        for text, key in (("Keep both", "rename"), ("Replace it", "replace"), ("Skip it", "skip")):
            self.if_exists.addItem(text, key)

        self.shrink_by = Segmented({"percent": "By percentage", "size": "To a file size"})
        self.shrink_by.changed.connect(self._settings_changed)
        self.percent = self._number(1, 95, 50, " %", 0)
        self.percent_row = self._field("Make each file smaller by", self.percent)
        self.max_size = self._number(0.1, 100000, 10, "", 1)
        self.unit = Combo()
        for unit in UNITS:
            self.unit.addItem(unit, unit)
        self.unit.setAccessibleName("Unit")
        self.unit.setFixedWidth(76)
        self.unit.select("MB")
        self.unit.currentIndexChanged.connect(self._settings_changed)
        self.size_row = self._field("Largest size", self.max_size)
        self.size_row.layout().addWidget(self.unit)
        self.percent.valueChanged.connect(self._settings_changed)
        self.max_size.valueChanged.connect(self._settings_changed)
        self.shrink_hint = label(role="hint", wrap=True)
        shrink_note = label(
            "Files keep their format where possible. Quality is lowered first, then the "
            "resolution. Formats that can't be shrunk are saved as WebP or MP4.",
            role="hint",
            wrap=True,
        )

        self.settings_body = QWidget()
        self.settings_body.setObjectName("settingsBody")
        column = QVBoxLayout(self.settings_body)
        column.setContentsMargins(20, 18, 20, 18)
        column.setSpacing(6)

        def page() -> QVBoxLayout:
            holder = QWidget()
            inner = QVBoxLayout(holder)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(6)
            column.addWidget(holder)
            return inner

        convert_page, shrink_page = page(), page()
        self.convert_page = convert_page.parentWidget()
        self.shrink_page = shrink_page.parentWidget()

        def section(title: str, *widgets: QWidget, into: QVBoxLayout = column) -> None:
            heading = label(title, "heading")
            heading.setBuddy(widgets[0])
            widgets[0].setAccessibleName(title)
            into.addWidget(heading)
            for widget in widgets:
                into.addWidget(widget)
            into.addSpacing(14)

        for title, *widgets in (
            ("Convert images to", self.image_to, self.clip_row),
            ("Convert videos to", self.video_to, self.frame_row, self.motion_hint),
            ("Transparent background", self.background, self.background_hint),
            ("Quality", self.quality),
        ):
            section(title, *widgets, into=convert_page)
        section(
            "Shrink",
            self.shrink_by,
            self.percent_row,
            self.size_row,
            self.shrink_hint,
            shrink_note,
            into=shrink_page,
        )
        section("Save to", self.save_to, self.save_path)
        section("If a file already exists", self.if_exists)
        column.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.settings_body)

        self.summary = label(wrap=True)
        self.summary.hide()
        self.open_folder = button("Open folder")
        self.open_folder.clicked.connect(self._open_results)
        self.open_folder.hide()
        self.convert = button("Convert", "primary")
        self.convert.clicked.connect(self._convert_or_stop)
        footer = QFrame()
        footer.setObjectName("footer")
        foot = QVBoxLayout(footer)
        foot.setContentsMargins(20, 12, 20, 20)
        foot.setSpacing(10)
        foot.addWidget(self.summary)
        foot.addWidget(self.open_folder)
        foot.addWidget(self.convert)

        panel = QFrame()
        panel.setObjectName("settings")
        panel.setFixedWidth(330)
        panel_column = QVBoxLayout(panel)
        panel_column.setContentsMargins(0, 0, 0, 0)
        panel_column.setSpacing(0)
        self.tabs = Segmented({"convert": "Convert", "shrink": "Shrink"})
        self.tabs.select("convert")
        self.tabs.changed.connect(self._tab_changed)
        tab_bar = QVBoxLayout()
        tab_bar.setContentsMargins(20, 14, 20, 0)
        tab_bar.addWidget(self.tabs)
        panel_column.addLayout(tab_bar)
        panel_column.addWidget(scroll, 1)
        panel_column.addWidget(footer)
        return panel

    def _format_combo(self, keep_text: str, first, second) -> Combo:
        combo = Combo()
        for formats in (first, second):
            combo.add_heading("Images" if formats is IMAGE_FORMATS else "Videos")
            for item in formats:
                combo.addItem(item.label, item.key)
        combo.add_heading("Don't convert")
        combo.addItem(keep_text, KEEP)
        combo.currentIndexChanged.connect(self._settings_changed)
        return combo

    def _seconds(self, low: float, high: float, value: float) -> QDoubleSpinBox:
        return self._number(low, high, value, " s", 1)

    def _number(
        self, low: float, high: float, value: float, suffix: str, decimals: int
    ) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(decimals)
        box.setSuffix(suffix)
        box.setValue(value)
        box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        box.setFixedWidth(90)
        return box

    def _field(self, text: str, widget: QWidget) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 2, 0, 0)
        name = label(text)
        name.setBuddy(widget)
        widget.setAccessibleName(text)
        row.addWidget(name, 1)
        row.addWidget(widget)
        return holder

    # Settings

    def _shrink(self) -> Shrink | None:
        if self.tabs.value() != "shrink":
            return None
        if self.shrink_by.value() == "percent":
            return Shrink(percent=self.percent.value())
        return Shrink(max_bytes=int(self.max_size.value() * UNITS[self.unit.currentData()]))

    def _tab_changed(self, *_args) -> None:
        if not self._batch:
            self.model.reset_status()
            self._hide_summary()
        self._settings_changed()

    def options(self) -> Options:
        def target(combo: Combo) -> str | None:
            return None if combo.currentData() == KEEP else combo.currentData()

        shrink = self._shrink()
        return Options(
            shrink=shrink,
            image_to=target(self.image_to),
            video_to=target(self.video_to),
            fill=None if shrink else self.background.value(),
            quality=self.quality.value(),
            still_seconds=self.clip_length.value(),
            frame_at=self.frame_at.value(),
            output_dir=self._output_dir if self.save_to.currentData() == "chosen" else None,
            if_exists=self.if_exists.currentData(),
        )

    def _restore(self) -> None:
        get = self._store.value
        self.image_to.select(get("image_to", "png"))
        self.video_to.select(get("video_to", "mp4"))
        for combo, fallback in ((self.image_to, "png"), (self.video_to, "mp4")):
            if combo.currentData() is None:
                combo.select(fallback)
        self.quality.select(get("quality", "balanced"))
        self.background.select(hex_to_rgb(get("fill", "") or ""))
        self.if_exists.select(get("if_exists", "rename"))
        self.subfolders.setChecked(get("subfolders", "yes") == "yes")
        self.tabs.select(get("tab", "convert"))
        self.shrink_by.select(get("shrink_by", "percent"))
        self.percent.setValue(float(get("shrink_percent", 50)))
        self.unit.select(get("shrink_unit", "MB"))
        self.max_size.setValue(float(get("shrink_size", 10)))
        folder = get("output_dir", "")
        if folder and Path(folder).is_dir():
            self._output_dir = Path(folder)
            self.save_to.select("chosen")

    def _remember(self) -> None:
        options = self.options()
        values = {
            "tab": self.tabs.value(),
            "shrink_by": self.shrink_by.value(),
            "shrink_percent": self.percent.value(),
            "shrink_unit": self.unit.currentData(),
            "shrink_size": self.max_size.value(),
            "image_to": self.image_to.currentData(),
            "video_to": self.video_to.currentData(),
            "quality": options.quality,
            "fill": rgb_to_hex(self.background.value()) if self.background.value() else "",
            "if_exists": options.if_exists,
            "subfolders": "yes" if self.subfolders.isChecked() else "no",
            "output_dir": str(options.output_dir or ""),
        }
        for key, value in values.items():
            self._store.setValue(key, value)

    def _settings_changed(self, *_args) -> None:
        options = self.options()
        self.convert_page.setVisible(options.shrink is None)
        self.shrink_page.setVisible(options.shrink is not None)
        self._update_shrink()
        image_format = FORMATS.get(options.image_to)
        video_format = FORMATS.get(options.video_to)
        self.clip_row.setVisible(bool(image_format and image_format.kind == "video"))
        still = bool(video_format and video_format.kind == "image" and not video_format.animated)
        self.frame_row.setVisible(still)
        motion = bool(video_format and video_format.kind == "image" and video_format.animated)
        self.motion_hint.setVisible(motion)
        if motion:
            fps, side = MOTION_IMAGE[options.quality]
            size = f"up to {side} px on the long side" if side else "at full size"
            self.motion_hint.setText(f"{fps} frames per second, {size}. Quality changes this.")
        self._update_background(options)
        self._update_save_path()
        self._update_button()

    def _update_shrink(self) -> None:
        by_percent = self.shrink_by.value() == "percent"
        self.percent_row.setVisible(by_percent)
        self.size_row.setVisible(not by_percent)
        shrink = self._shrink()
        row = self.table.currentIndex().row()
        if shrink is None or not 0 <= row < len(self.model.rows):
            self.shrink_hint.setText("Applies to every file in the list.")
            return
        size = self.model.rows[row].item.size
        limit = shrink.limit(size)
        if size <= limit:
            text = f"The selected file is {readable_size(size)}, already small enough."
        else:
            text = f"The selected file goes from {readable_size(size)} "
            text += f"to {readable_size(limit)} or less."
        self.shrink_hint.setText(text)

    def _selected_format(self, options: Options):
        row = self.table.currentIndex().row()
        if 0 <= row < len(self.model.rows):
            return FORMATS.get(target_for(self.model.rows[row].item, options))
        return FORMATS.get(options.image_to) or FORMATS.get(options.video_to)

    def _update_background(self, options: Options) -> None:
        chosen = [FORMATS[key] for key in (options.image_to, options.video_to) if key]
        opaque = [f.label.split(" (")[0] for f in chosen if not f.alpha]
        if options.fill is not None:
            text = f"Clear areas become {rgb_to_hex(options.fill)}."
        elif opaque:
            text = f"{' and '.join(dict.fromkeys(opaque))} can't be transparent, so clear areas "
            text += "become white there."
        else:
            text = "Clear areas stay clear."
        self.background_hint.setText(text)
        shown = self._selected_format(options)
        fill = options.fill
        if fill is None and shown is not None and not shown.alpha:
            fill = WHITE
        self.preview.set_fill(fill)

    def _save_to_changed(self) -> None:
        if self.save_to.currentData() == "chosen":
            start = str(self._output_dir or Path.home())
            folder = QFileDialog.getExistingDirectory(self, "Save converted files to", start)
            if folder:
                self._output_dir = Path(folder)
            elif self._output_dir is None:
                self.save_to.select("beside")
        self._update_save_path()

    def _update_save_path(self) -> None:
        if self.save_to.currentData() == "chosen" and self._output_dir is not None:
            text = str(self._output_dir)
            metrics = QFontMetrics(self.save_path.font())
            self.save_path.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, 280))
            self.save_path.setToolTip(text)
        else:
            self.save_path.setText("Made inside the folder you add, or next to single files.")
            self.save_path.setToolTip("")

    # Adding files

    def _pick_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(IMAGE_INPUTS | VIDEO_INPUTS))
        start = self._store.value("last_folder", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add files", start, f"Images and videos ({patterns});;All files (*)"
        )
        if files:
            self._store.setValue("last_folder", str(Path(files[0]).parent))
            self.add_sources([Path(f) for f in files])

    def _pick_folder(self) -> None:
        start = self._store.value("last_folder", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Add folder", start)
        if folder:
            self._store.setValue("last_folder", folder)
            self.add_sources([Path(folder)])

    def add_sources(self, paths: list[Path]) -> None:
        self._removed -= set(paths)
        self._sources += [p for p in paths if p not in self._sources]
        self._rescan()

    def _subfolders_toggled(self) -> None:
        if any(source.is_dir() for source in self._sources):
            self._rescan()

    def _rescan(self) -> None:
        if self._scan:
            self._scan.cancel.set()
            self._scan.found.disconnect()
            self._scan.counted.disconnect()
        output = self.options().output_dir
        scan = ScanThread(self._sources, self.subfolders.isChecked(), output, self)
        scan.counted.connect(lambda n: self.count.setText(f"Looking for files, {n:,} so far"))
        scan.found.connect(self._scan_done)
        scan.finished.connect(scan.deleteLater)
        self._scan = scan
        self.pages.setCurrentIndex(1)
        self.count.setText("Looking for files")
        self.convert.setEnabled(False)
        scan.start()

    def _scan_done(self, items) -> None:
        self._scan = None
        self._hide_summary()
        self.model.set_items([item for item in items if item.path not in self._removed])
        self._files_changed()
        if not self.model.rows and self._sources:
            self._sources.clear()
            self._show_summary("No images or videos found there.", error=True)

    def _files_changed(self) -> None:
        rows = self.model.rows
        self.pages.setCurrentIndex(1 if rows else 0)
        images = sum(row.item.kind == "image" for row in rows)
        videos = len(rows) - images
        parts = [plural(n, word) for n, word in ((images, "image"), (videos, "video")) if n]
        self.count.setText(", ".join(parts))
        self._update_button()
        if rows and not self.table.currentIndex().isValid():
            self.table.selectRow(0)

    def _remove_selected(self) -> None:
        if self._batch:
            return
        chosen = self.table.selected_rows()
        if not chosen:
            return
        gone = {self.model.rows[i].item.path for i in chosen}
        self._removed |= gone
        self._sources = [s for s in self._sources if s not in gone]
        self._previewed = None
        self.model.set_items([r.item for r in self.model.rows if r.item.path not in gone])
        self._files_changed()
        if self.model.rows:
            self.table.selectRow(min(chosen[0], len(self.model.rows) - 1))

    def _clear(self) -> None:
        self._sources.clear()
        self._removed.clear()
        self._previewed = None
        self.model.set_items([])
        self._hide_summary()
        self._files_changed()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and not self._batch:
            event.acceptProposedAction()
            self.drop_zone.set_active(True)

    def dragLeaveEvent(self, _event) -> None:
        self.drop_zone.set_active(False)

    def dropEvent(self, event) -> None:
        self.drop_zone.set_active(False)
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_sources(paths)

    # Looking at one file

    def _show_preview(self) -> None:
        self._update_background(self.options())
        self._update_shrink()
        index = self.table.currentIndex().row()
        if not 0 <= index < len(self.model.rows):
            return
        item = self.model.rows[index].item
        if item.path == self._previewed:
            return
        self._previewed = item.path
        self.caption.setText(item.path.name)
        self.preview.show_message("Loading preview")
        self._preview_pool.clear()  # skip previews the user has already scrolled past
        self._preview_pool.start(PreviewTask(item, self._preview_signals))

    def _preview_ready(self, path: Path, image, text: str) -> None:
        if path != self._previewed:
            return
        if image is None:
            self.preview.show_message(text)
        else:
            self.preview.show_image(image)
            self.caption.setText(f"{path.name}, {text}")

    def _open_menu(self, position) -> None:
        index = self.table.indexAt(position).row()
        if index < 0:
            return
        row = self.model.rows[index]
        menu = QMenu(self)
        open_result = menu.addAction("Open new file")
        open_result.setEnabled(bool(row.output and row.output.exists()))
        show = menu.addAction("Show in folder")
        remove = menu.addAction("Remove from list")
        remove.setEnabled(self._batch is None)
        chosen = menu.exec(self.table.viewport().mapToGlobal(position))
        if chosen is open_result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(row.output)))
        elif chosen is show:
            self._reveal(index)
        elif chosen is remove:
            self._remove_selected()

    def _reveal(self, index: int) -> None:
        row = self.model.rows[index]
        folder = (row.output or row.item.path).parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # Converting

    def _update_button(self) -> None:
        if self._batch:
            return
        options = self.options()
        count = sum(target_for(row.item, options) is not None for row in self.model.rows)
        verb = "Shrink" if options.shrink else "Convert"
        self.convert.setText(f"{verb} {plural(count, 'file')}" if count else verb)
        self.convert.setEnabled(count > 0 and self._scan is None)

    def _convert_or_stop(self) -> None:
        if self._batch:
            self.convert.setText("Stopping")
            self.convert.setEnabled(False)
            self._batch.cancel.set()
            return
        self.start_conversion()

    def start_conversion(self) -> None:
        options = self.options()
        if options.output_dir and not options.output_dir.is_dir():
            self._show_summary(
                "The folder to save to no longer exists. Choose another.", error=True
            )
            return
        self._remember()
        self.model.reset_status()
        rows = self.model.rows
        self._batch_rows = [i for i, r in enumerate(rows) if target_for(r.item, options)]
        self._finished, self._parts, self._result_folder = 0, {}, None
        batch = ConvertThread([rows[i].item for i in self._batch_rows], options, self)
        batch.progressed.connect(self._item_progress)
        batch.finished_item.connect(self._item_done)
        batch.finished.connect(self._batch_done)
        self._batch = batch
        self._set_busy(True)
        self._working = "Shrinking" if options.shrink else "Converting"
        self._done_word = "shrunk" if options.shrink else "converted"
        self._show_summary(f"{self._working} 1 of {len(self._batch_rows):,}")
        batch.start()

    def _set_busy(self, busy: bool) -> None:
        self.settings_body.setEnabled(not busy)
        self.tabs.setEnabled(not busy)
        for widget in (self.add_files, self.add_folder, self.subfolders, self.clear):
            widget.setEnabled(not busy)
        self.convert.setProperty("role", None if busy else "primary")
        self.convert.style().polish(self.convert)
        self.convert.setEnabled(True)
        if busy:
            self.convert.setText("Stop")

    def _item_progress(self, position: int, part: float) -> None:
        self.model.set_progress(self._batch_rows[position], part)

    def _item_done(self, position: int, result: Result) -> None:
        index = self._batch_rows[position]
        self.model.set_result(index, result)
        self._finished += 1
        total = len(self._batch_rows)
        if self._finished < total and not self._batch.cancel.is_set():
            self._show_summary(f"{self._working} {self._finished + 1:,} of {total:,}")
        if result.output and self._result_folder is None:
            item = self.model.rows[index].item
            chosen = self.options().output_dir
            self._result_folder = chosen or (item.root or item.path.parent) / OUTPUT_FOLDER

    def _batch_done(self) -> None:
        self._batch.deleteLater()
        self._batch = None
        self._set_busy(False)
        statuses = [self.model.rows[i].status for i in self._batch_rows]
        done, failed = statuses.count("done"), statuses.count("failed")
        parts = [f"{plural(done, 'file')} {self._done_word}"]
        if failed:
            parts.append(f"{failed:,} failed (the Status column says why)")
        if "skipped" in statuses:
            parts.append(f"{statuses.count('skipped'):,} skipped")
        if "stopped" in statuses:
            parts.append(f"{statuses.count('stopped'):,} not {self._done_word}")
        self._show_summary(", ".join(parts) + ".", error=failed > 0)
        self.open_folder.setVisible(self._result_folder is not None)
        self._update_button()
        QApplication.alert(self)

    def _open_results(self) -> None:
        if self._result_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._result_folder)))

    def _show_summary(self, text: str, error: bool = False) -> None:
        self.summary.setText(text)
        self.summary.setProperty("role", "error" if error else None)
        self.summary.style().polish(self.summary)
        self.summary.show()
        self.open_folder.hide()

    def _hide_summary(self) -> None:
        self.summary.hide()
        self.open_folder.hide()

    def closeEvent(self, event) -> None:
        self._remember()
        for thread in (self._scan, self._batch):
            if thread:
                thread.cancel.set()
                thread.wait(5000)
        self._preview_pool.clear()
        self._preview_pool.waitForDone(3000)
        event.accept()
