"""Controls drawn for this app."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF, QStandardItem
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..options import RGB, hex_to_rgb, rgb_to_hex
from . import theme


def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    return widget


def button(text: str, role: str | None = None) -> QPushButton:
    widget = QPushButton(text)
    if role:
        widget.setProperty("role", role)
    return widget


def paint_checkerboard(painter: QPainter, area: QRect, cell: int, second: QColor) -> None:
    """Fill `area` with the pattern that image editors use to mean "nothing here"."""
    painter.save()
    painter.setClipRect(area)
    painter.fillRect(area, theme.color("check_a"))
    for row in range(area.height() // cell + 1):
        for column in range(row % 2, area.width() // cell + 1, 2):
            painter.fillRect(area.x() + column * cell, area.y() + row * cell, cell, cell, second)
    painter.restore()


class Combo(QComboBox):
    """A drop-down with group headings and a drawn arrow."""

    def __init__(self) -> None:
        super().__init__()
        self.setView(QListView())
        self.setMaxVisibleItems(16)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    def add_heading(self, text: str) -> None:
        item = QStandardItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.model().appendRow(item)

    def select(self, data) -> None:
        index = self.findData(data)
        if index >= 0:
            self.setCurrentIndex(index)

    def wheelEvent(self, event) -> None:
        event.ignore()  # scrolling the panel must not change settings by accident

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(theme.color("ink" if self.isEnabled() else "muted"), 1.6))
        x, y = self.width() - 18, self.height() / 2
        painter.drawPolyline(
            QPolygonF([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])
        )


class Check(QCheckBox):
    """A checkbox that reads clearly in both the light and the dark theme."""

    BOX = 18

    def sizeHint(self) -> QSize:
        width = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(self.BOX + 10 + width, max(24, self.fontMetrics().height() + 4))

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1, (self.height() - self.BOX) / 2, self.BOX, self.BOX)
        edge = theme.color("ink" if self.hasFocus() or self.isChecked() else "muted")
        painter.setPen(QPen(edge, 2 if self.hasFocus() else 1.2))
        painter.setBrush(theme.color("ink" if self.isChecked() else "field"))
        painter.drawRoundedRect(box, 3, 3)
        if self.isChecked():
            painter.setPen(QPen(theme.color("field"), 2))
            x, y = box.x(), box.y()
            painter.drawPolyline(
                QPolygonF([QPointF(x + 4, y + 9), QPointF(x + 8, y + 13), QPointF(x + 14, y + 5)])
            )
        painter.setPen(theme.color("ink" if self.isEnabled() else "muted"))
        painter.drawText(
            self.rect().adjusted(self.BOX + 9, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text()
        )


class _Segment(QAbstractButton):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 20, 34)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        text = theme.color("ink" if self.isEnabled() else "muted")
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color("ink"))
            painter.drawRoundedRect(area, 3, 3)
            text = theme.color("field")
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color("hover"))
            painter.drawRoundedRect(area, 3, 3)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(theme.color("accent" if self.isChecked() else "ink"), 1.5))
            painter.drawRoundedRect(area.adjusted(2, 2, -2, -2), 2, 2)
        painter.setPen(text)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class Segmented(QFrame):
    """A row of options where exactly one is on."""

    changed = Signal(str)

    def __init__(self, choices: dict[str, str]) -> None:
        super().__init__()
        self._group = QButtonGroup(self)
        self._buttons: dict[str, _Segment] = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(0)
        for key, text in choices.items():
            segment = _Segment(text)
            segment.setAccessibleName(text)
            segment.clicked.connect(lambda _checked=False, k=key: self.changed.emit(k))
            self._group.addButton(segment)
            self._buttons[key] = segment
            row.addWidget(segment, 1)

    def value(self) -> str:
        return next(
            (k for k, b in self._buttons.items() if b.isChecked()), next(iter(self._buttons))
        )

    def select(self, key: str) -> None:
        self._buttons.get(key, next(iter(self._buttons.values()))).setChecked(True)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(theme.color("line"))
        painter.setBrush(theme.color("field"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)


class _Swatch(QAbstractButton):
    """One color. `rgb` of None is the checkerboard, which means "stay transparent"."""

    def __init__(self, name: str, rgb: RGB | None) -> None:
        super().__init__()
        self.rgb = rgb
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setFixedSize(34, 34)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        area = self.rect().adjusted(4, 4, -4, -4)
        if self.rgb is None:
            painter.fillRect(area, QColor("#FFFFFF"))
            half = area.width() // 2
            grey = QColor("#A8A8A8")
            painter.fillRect(area.x() + half, area.y(), half, half, grey)
            painter.fillRect(area.x(), area.y() + half, half, half, grey)
        else:
            painter.fillRect(area, QColor(*self.rgb))
        painter.setPen(theme.color("muted"))
        painter.drawRect(area.adjusted(0, 0, -1, -1))
        if self.isChecked():
            painter.setPen(QPen(theme.color("ink"), 2))
            painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
        elif self.hasFocus() or self.underMouse():
            painter.setPen(QPen(theme.color("muted"), 1))
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))


class BackgroundPicker(QWidget):
    """Choose what clear areas become: still clear, or a solid color."""

    changed = Signal()

    PRESETS = (
        ("Keep transparent", None),
        ("White", (255, 255, 255)),
        ("Black", (0, 0, 0)),
        ("Grey", (128, 128, 128)),
        ("Green screen", (0, 177, 64)),
        ("Blue screen", (0, 71, 187)),
        ("Magenta", (255, 0, 255)),
    )

    def __init__(self) -> None:
        super().__init__()
        self._value: RGB | None = None
        self._swatches: list[_Swatch] = []
        self._group = QButtonGroup(self)
        swatches = QHBoxLayout()
        swatches.setSpacing(2)
        for name, rgb in self.PRESETS:
            swatch = _Swatch(name, rgb)
            swatch.clicked.connect(lambda _checked=False, value=rgb: self._choose(value))
            self._group.addButton(swatch)
            self._swatches.append(swatch)
            swatches.addWidget(swatch)
        self._own = _Swatch("Your color", None)
        self._own.clicked.connect(lambda: self._choose(self._own.rgb))
        self._group.addButton(self._own)
        swatches.addWidget(self._own)
        swatches.addStretch(1)

        self._code = QLineEdit()
        self._code.setPlaceholderText("#FFFFFF")
        self._code.setMaxLength(7)
        self._code.setAccessibleName("Color code")
        self._code.textEdited.connect(self._typed)
        self._code.editingFinished.connect(self._show)
        self._more = button("Pick a color…")
        self._more.clicked.connect(self._open_dialog)
        custom = QHBoxLayout()
        custom.setSpacing(8)
        custom.addWidget(self._code, 1)
        custom.addWidget(self._more, 1)

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addLayout(swatches)
        column.addLayout(custom)
        self._show()

    def value(self) -> RGB | None:
        return self._value

    def select(self, value: RGB | None) -> None:
        self._value = value
        self._show()

    def _choose(self, value: RGB | None) -> None:
        self.select(value)
        self.changed.emit()

    def _typed(self, text: str) -> None:
        rgb = hex_to_rgb(text)
        if rgb is not None and len(text.lstrip("#")) == 6:
            self._value = rgb
            self._show(keep_text=True)
            self.changed.emit()

    def _show(self, keep_text: bool = False) -> None:
        self._group.setExclusive(False)
        for swatch in self._swatches:
            swatch.setChecked(swatch.rgb == self._value)
        own = self._value is not None and self._value not in [rgb for _name, rgb in self.PRESETS]
        if own:
            self._own.rgb = self._value
        self._own.setChecked(own)
        self._own.setVisible(self._own.rgb is not None)
        self._own.update()
        self._group.setExclusive(True)
        if not keep_text:
            self._code.setText(rgb_to_hex(self._value) if self._value else "")

    def _open_dialog(self) -> None:
        start = QColor(*(self._value or (255, 255, 255)))
        chosen = QColorDialog.getColor(start, self, "Background color")
        if chosen.isValid():
            self._choose((chosen.red(), chosen.green(), chosen.blue()))


class DropZone(QWidget):
    """The empty state: a transparency checkerboard with one solid tile snapped to its grid."""

    CELL = 24

    def __init__(self) -> None:
        super().__init__()
        self._active = False
        self.tile = QFrame(self)
        self.tile.setObjectName("tile")
        title = label("Drop images, videos or folders here", wrap=True)
        title.setObjectName("tileTitle")
        self.add_files = button("Add files", "tile")
        self.add_folder = button("Add folder", "tile")
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.add_files)
        buttons.addWidget(self.add_folder)
        buttons.addStretch(1)
        column = QVBoxLayout(self.tile)
        column.setContentsMargins(24, 22, 24, 24)
        column.addWidget(title)
        column.addStretch(1)
        column.addLayout(buttons)

    def set_active(self, active: bool) -> None:
        """Light up the board while files are held over the window."""
        self._active = active
        self.update()

    def resizeEvent(self, _event) -> None:
        cell = self.CELL
        width, height = min(14, self.width() // cell - 2) * cell, 7 * cell
        x = (self.width() - width) // 2 // cell * cell
        y = (self.height() - height) // 2 // cell * cell
        self.tile.setGeometry(x, y, width, height)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        second = theme.color("accent" if self._active else "check_b")
        paint_checkerboard(painter, self.rect(), self.CELL, second)


class Preview(QWidget):
    """Shows the selected file the way it will come out, clear areas included."""

    def __init__(self) -> None:
        super().__init__()
        self._pixmap: QPixmap | None = None
        self._message = ""
        self._fill: RGB | None = None
        self.setMinimumHeight(140)

    def show_message(self, text: str) -> None:
        self._pixmap, self._message = None, text
        self.update()

    def show_image(self, image: QImage) -> None:
        self._pixmap, self._message = QPixmap.fromImage(image), ""
        self.update()

    def set_fill(self, fill: RGB | None) -> None:
        self._fill = fill
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.color("stage"))
        if self._pixmap is None:
            painter.setPen(theme.color("muted"))
            painter.drawText(
                self.rect().adjusted(20, 0, -20, 0),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._message,
            )
            return
        room = self.size() - QSize(40, 40)
        ratio = self.devicePixelRatioF()
        size = self._pixmap.size() / ratio
        if size.width() > room.width() or size.height() > room.height():
            size = size.scaled(room, Qt.AspectRatioMode.KeepAspectRatio)
        elif max(size.width(), size.height()) < 96:  # enlarge tiny icons enough to see
            size = size.scaled(QSize(96, 96), Qt.AspectRatioMode.KeepAspectRatio)
        size = size.expandedTo(QSize(1, 1))
        area = QRect(
            (self.width() - size.width()) // 2,
            (self.height() - size.height()) // 2,
            size.width(),
            size.height(),
        )
        if self._pixmap.hasAlpha():
            if self._fill is None:
                paint_checkerboard(painter, area, 10, theme.color("check_b"))
            else:
                painter.fillRect(area, QColor(*self._fill))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(area, self._pixmap)
