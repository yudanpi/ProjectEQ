from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionComboBox,
    QVBoxLayout,
    QWidget,
)

from .memory import CATEGORIES


class DragRegion(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.drag_window = window
        self.offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("按住鼠标左键拖动窗口")

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)

        self.offset = None
        self.drag_window.snap_animation.stop()
        handle = self.drag_window.windowHandle()
        if handle is None or not handle.startSystemMove():
            self.offset = event.globalPosition().toPoint() - self.drag_window.pos()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.drag_window.move(event.globalPosition().toPoint() - self.offset)
            event.accept()
        else:
            self.offset = None
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.offset = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)


def label(text="", role=None, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setObjectName(role)
    widget.setWordWrap(wrap)
    return widget


def button(text, slot, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(slot)
    if primary:
        widget.setObjectName("primary")
    return widget


class FlatComboBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        arrow = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self
        )
        center = QPointF(arrow.center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.palette().color(QPalette.ColorRole.WindowText), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([
            center + QPointF(-4, -2), center + QPointF(0, 2), center + QPointF(4, -2),
        ]))


def combo(values):
    widget = FlatComboBox()
    widget.addItems(values)
    return widget


def row(layout, *widgets):
    line = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            line.addStretch()
        else:
            line.addWidget(widget)
    layout.addLayout(line)
    return line


def card(layout, title=""):
    frame = QFrame()
    frame.setObjectName("card")
    column = QVBoxLayout(frame)
    column.setContentsMargins(15, 13, 15, 13)
    column.setSpacing(9)
    if title:
        column.addWidget(label(title, "section"))
    layout.addWidget(frame)
    return column


def page(stack):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    widget = QWidget()
    widget.setObjectName("page")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(2, 3, 9, 3)
    layout.setSpacing(12)
    scroll.setWidget(widget)
    stack.addWidget(scroll)
    return layout


def confirm(parent, title, message):
    dialog = QMessageBox(QMessageBox.Icon.Question, title, message, parent=parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    accept = dialog.addButton("确认", QMessageBox.ButtonRole.AcceptRole)
    cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    dialog.exec()
    return dialog.clickedButton() == accept


def approve(parent, endpoint, description, payload):
    dialog = QDialog(parent)
    dialog.setWindowTitle("授权发送给模型")
    dialog.resize(580, 445)
    layout = QVBoxLayout(dialog)
    layout.addWidget(label(endpoint, "section", True))
    layout.addWidget(label(description + "\n请尊重聊天对象的隐私，仅授权发送必要内容。", "note", True))
    preview = QPlainTextEdit(payload)
    preview.setReadOnly(True)
    layout.addWidget(preview)
    controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    allow = controls.addButton("授权这一次", QDialogButtonBox.ButtonRole.AcceptRole)
    controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    controls.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
    allow.setAutoDefault(False)
    controls.accepted.connect(dialog.accept)
    controls.rejected.connect(dialog.reject)
    layout.addWidget(controls)
    return dialog.exec() == QDialog.DialogCode.Accepted


def edit_memory(parent, data, locked_contact=False):
    dialog = QDialog(parent)
    dialog.resize(480, 320)
    dialog.setWindowTitle("联系人记忆")
    form = QFormLayout(dialog)
    contact = QLineEdit(data.get("contact", ""))
    contact.setReadOnly(locked_contact)
    category = combo(CATEGORIES)
    category.setCurrentText(data.get("category", CATEGORIES[0]))
    content = QPlainTextEdit(data.get("content", ""))
    error = label("", "note")
    form.addRow("联系人", contact)
    form.addRow("类别", category)
    form.addRow("内容", content)
    form.addRow(error)
    controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    controls.button(QDialogButtonBox.StandardButton.Save).setText("确认保存")
    controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    form.addRow(controls)

    def save():
        if contact.text().strip() and content.toPlainText().strip():
            dialog.accept()
        else:
            error.setText("请填写联系人和内容。")

    controls.accepted.connect(save)
    controls.rejected.connect(dialog.reject)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return contact.text(), category.currentText(), content.toPlainText()


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget:
            widget.hide()
            widget.deleteLater()
        elif item.layout():
            clear_layout(item.layout())
