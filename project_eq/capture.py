from math import ceil, floor

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


def encode(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError("无法编码截图")
    return bytes(data)


class Selection(QWidget):
    selected = Signal(QImage)
    dismissed = Signal()

    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setGeometry(screen.geometry())
        self.frame = screen.grabWindow(0).toImage()
        if self.frame.isNull():
            raise ValueError("无法捕获屏幕，请改用手动粘贴")
        self.start = None
        self.rect = QRect()
        self.setCursor(Qt.CursorShape.CrossCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawImage(self.rect_for_widget(), self.frame)
        painter.fillRect(self.rect_for_widget(), QColor(12, 20, 32, 100))
        if self.rect.isValid():
            painter.drawImage(self.rect, self.frame, self.pixel_rect(self.rect))
            painter.setPen(QPen(QColor("#81afff"), 2))
            painter.drawRect(self.rect)
        painter.fillRect(QRect(16, 16, 330, 36), QColor(15, 26, 42, 230))
        painter.setPen(QColor("white"))
        painter.drawText(QRect(28, 16, 300, 36), Qt.AlignmentFlag.AlignVCenter, "拖动选择聊天区域 · Esc 取消")

    def rect_for_widget(self):
        return super().rect()

    def pixel_rect(self, rect):
        return map_region(rect, self.size(), self.frame.size())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.rect = QRect(self.start, event.position().toPoint()).normalized().intersected(self.rect_for_widget())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.start is not None:
            self.mouseMoveEvent(event)
            self.start = None
            if self.rect.width() >= 12 and self.rect.height() >= 12:
                cropped = self.frame.copy(self.pixel_rect(self.rect))
                cropped.setDevicePixelRatio(1)
                self.selected.emit(cropped)
                self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.frame = QImage()
        self.dismissed.emit()
        super().closeEvent(event)


def map_region(rect, source, target):
    scale_x = target.width() / source.width()
    scale_y = target.height() / source.height()
    left, top = floor(rect.x() * scale_x), floor(rect.y() * scale_y)
    right, bottom = ceil((rect.right() + 1) * scale_x), ceil((rect.bottom() + 1) * scale_y)
    return QRect(left, top, right - left, bottom - top)


class Preview(QLabel):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.area = QRect()
        self.start = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(235)
        self.setToolTip("在图片上拖动，遮住不希望发送的信息")

    def set_image(self, image):
        self.image = image
        self.start = None
        self.update()

    def paintEvent(self, event):
        if self.image.isNull():
            return super().paintEvent(event)
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        self.area = QRect(QPoint((self.width() - size.width()) // 2, (self.height() - size.height()) // 2), size)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(self.area, self.image)

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        if not self.image.isNull() and event.button() == Qt.MouseButton.LeftButton and self.area.contains(pos):
            self.start = pos
            self.setCursor(Qt.CursorShape.CrossCursor)

    def mouseReleaseEvent(self, event):
        if self.start is None:
            return
        rect = QRect(self.start, event.position().toPoint()).normalized().intersected(self.area)
        self.start = None
        self.unsetCursor()
        if rect.isValid():
            mapped = map_region(rect.translated(-self.area.topLeft()), self.area.size(), self.image.size())
            painter = QPainter(self.image)
            painter.fillRect(mapped, QColor("black"))
            painter.end()
            self.update()
