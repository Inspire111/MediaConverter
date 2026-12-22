"""The list of files and how far along each one is."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QTableView

from ..jobs import Item, Result
from . import theme

NAME, FOLDER, SIZE, STATUS = range(4)
TITLES = ("File", "Folder", "Size", "Status")


@dataclass
class Row:
    item: Item
    status: str = "ready"  # ready, working, or a Result status
    progress: float = 0.0
    message: str = ""
    output: Path | None = None

    @property
    def text(self) -> str:
        if self.status == "ready":
            return "Ready"
        if self.status == "working":
            return f"{self.progress:.0%}" if self.progress > 0 else "Starting"
        if self.status == "done":
            return f"Done, {self.message}" if self.message else "Done"
        if self.status == "stopped":
            return "Stopped"
        return self.message or self.status.capitalize()


def readable_size(size: int) -> str:
    if size < 1000:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB"):
        value /= 1000
        if value < 1000 or unit == "GB":
            return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}"
    return ""


class FileModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Row] = []

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(TITLES)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return TITLES[section]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == NAME:
                return row.item.path.name
            if column == FOLDER:
                folder = row.item.folder.as_posix()
                name = row.item.root.name if row.item.root else row.item.path.parent.name
                return name if folder == "." else f"{name}/{folder}"
            if column == SIZE:
                return readable_size(row.item.size)
            return row.text
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.text if column == STATUS else str(row.item.path)
        if role == Qt.ItemDataRole.ForegroundRole:
            if column == STATUS and row.status == "failed":
                return theme.color("error")
            if column in (FOLDER, SIZE) or (column == STATUS and row.status != "done"):
                return theme.color("muted")
        return None

    def set_items(self, items: list[Item]) -> None:
        """Replace the list, keeping the status of files that were already in it."""
        known = {row.item.path: row for row in self.rows}
        self.beginResetModel()
        self.rows = []
        for item in items:
            row = known.get(item.path)
            self.rows.append(
                Row(item, row.status, row.progress, row.message, row.output) if row else Row(item)
            )
        self.endResetModel()

    def set_progress(self, index: int, part: float) -> None:
        row = self.rows[index]
        row.status, row.progress = "working", part
        self._changed(index)

    def set_result(self, index: int, result: Result) -> None:
        row = self.rows[index]
        row.status, row.message, row.output = result.status, result.message, result.output
        self._changed(index)

    def reset_status(self) -> None:
        for row in self.rows:
            row.status, row.progress, row.message, row.output = "ready", 0.0, "", None
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, STATUS))

    def _changed(self, index: int) -> None:
        cell = self.index(index, STATUS)
        self.dataChanged.emit(cell, cell)


class _StatusDelegate(QStyledItemDelegate):
    """Draws a progress bar along the bottom edge of the file being converted."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.textElideMode = Qt.TextElideMode.ElideRight

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        row = index.model().rows[index.row()]
        if row.status == "working":
            track = QRect(
                option.rect.x() + 16, option.rect.bottom() - 4, option.rect.width() - 32, 3
            )
            painter.fillRect(track, theme.color("hover"))
            track.setWidth(round(track.width() * row.progress))
            painter.fillRect(track, theme.color("accent"))


class FileTable(QTableView):
    remove_requested = Signal()

    def __init__(self, model: FileModel) -> None:
        super().__init__()
        self.setModel(model)
        self.setItemDelegateForColumn(STATUS, _StatusDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabKeyNavigation(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(34)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(70)
        header.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Stretch)
        for column in (FOLDER, SIZE, STATUS):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)

    def resizeEvent(self, event) -> None:
        """Share the width so that file names stay readable in a small window."""
        width = self.viewport().width()
        self.setColumnHidden(SIZE, width < 700)
        self.setColumnWidth(SIZE, 92)
        self.setColumnWidth(FOLDER, int(width * 0.23))
        self.setColumnWidth(STATUS, int(width * 0.31))
        super().resizeEvent(event)

    def selected_rows(self) -> list[int]:
        return sorted(index.row() for index in self.selectionModel().selectedRows())

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_requested.emit()
        else:
            super().keyPressEvent(event)
