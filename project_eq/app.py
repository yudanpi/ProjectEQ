import asyncio
import json
import sqlite3
import sys
from concurrent.futures import CancelledError
from pathlib import Path

from openai import APIConnectionError, APIStatusError
from pydantic import ValidationError
from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QSettings,
    QStandardPaths,
    Qt,
    QTimer,
)
from PySide6.QtGui import QCursor, QIcon, QImage, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizeGrip,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .analysis import show_transcript
from .capture import Preview, Selection, encode
from .config import Config, Credentials
from .hotkey import Hotkey
from .memory import Store
from .privacy import redact
from .replies import MODES
from .service import prepare_request, run_request
from .style import apply_style, setup_font
from .tasks import Tasks
from .widgets import (
    DragRegion,
    approve,
    button,
    card,
    clear_layout,
    combo,
    confirm,
    edit_memory,
    label,
    page,
    row,
)
from .windows import Desktop, parse_hotkey


def explain(error):
    if isinstance(error, CancelledError):
        return "已取消"
    if isinstance(error, TimeoutError):
        return "请求超时，可重试或调整超时设置"
    if isinstance(error, APIStatusError):
        return f"模型服务返回 HTTP {error.status_code}。请检查接口、模型及凭据。"
    if isinstance(error, APIConnectionError):
        return "无法连接模型服务，请检查网络与 Base URL"
    if isinstance(error, ValidationError):
        return "输入配置或模型输出格式不符合要求，请检查配置或重新生成"
    if isinstance(error, sqlite3.Error):
        return "本地数据库操作失败"
    if isinstance(error, OSError):
        return "本地文件操作失败"
    if type(error) in {ValueError, RuntimeError}:
        return str(error)
    return f"操作失败（{type(error).__name__}）"


class Window(QWidget):
    def __init__(self, data_path):
        super().__init__()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Project EQ · 情感协处理器")
        self.setMinimumSize(590, 535)
        self.resize(770, 755)
        self.desktop = Desktop()
        self.hotkey = Hotkey(self.desktop, self.wake)
        QApplication.instance().installNativeEventFilter(self.hotkey)
        self.config = Config()
        self.tasks = Tasks()
        self.callbacks = {}
        self.tasks.done.connect(self.finished)
        self.tasks.progress.connect(self.stream_delta)
        self.target = self.desktop.active()
        self.selection = None
        self.capture_pending = False
        self.active_request = None
        self.preparing = False
        self.request_context = 0
        self.memory_generation = 0
        self.settings_busy = False
        self.paste_generation = 0
        self.quitting = False
        self.last_usage = ""
        self.stream_buffer = []
        self.stream_timer = QTimer(self)
        self.stream_timer.setSingleShot(True)
        self.stream_timer.setInterval(36)
        self.stream_timer.timeout.connect(self.flush_stream)
        self.animation = None
        self.snap_animation = QPropertyAnimation(self, b"pos", self)
        self.snap_animation.setDuration(180)
        self.snap_animation.setEasingCurve(QEasingCurve.Type.OutBack)
        self.build()
        self.setup_tray()
        self.apply_style()
        self.show_panel()
        self.disk("正在打开本地数据库", lambda: self.load(data_path), self.loaded)

    def load(self, data_path):
        store = Store(data_path)
        return store, store.config()

    def loaded(self, result):
        self.store, self.config = result
        self.populate_settings()
        self.refresh_memory()
        self.update_source()
        if not self.apply_window():
            return
        self.status("Mock 模式 · 可使用示例开始" if self.config.protocol == "Mock" else "就绪")

    def build(self):
        outer_frame = QVBoxLayout(self)
        outer_frame.setContentsMargins(0, 0, 0, 0)
        self.surface = QWidget()
        self.surface.setObjectName("surface")
        outer_frame.addWidget(self.surface)
        outer = QVBoxLayout(self.surface)
        outer.setContentsMargins(16, 13, 16, 13)
        outer.setSpacing(10)
        self.drag_region = DragRegion(self)
        heading = QHBoxLayout(self.drag_region)
        heading.setContentsMargins(0, 0, 0, 0)
        title = label("Project EQ", "title")
        self.provider_badge = label("Mock", "note")
        for item in (title, self.provider_badge):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            heading.addWidget(item)
        heading.addStretch()
        self.pin = button("置顶", self.toggle_top)
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        header = row(outer, self.drag_region, self.pin, button("隐藏", self.hide_panel), button("退出", self.quit))
        header.setStretch(0, 1)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        bar = QHBoxLayout()
        for index, name in enumerate(("聊天", "分析与回复", "联系人记忆", "模型配置", "设置")):
            item = button(name, lambda checked=False, i=index: self.navigate(i))
            item.setCheckable(True)
            self.nav.addButton(item, index)
            bar.addWidget(item)
        outer.addLayout(bar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.build_context(page(self.stack))
        self.build_results(page(self.stack))
        self.build_memory(page(self.stack))
        self.build_model(page(self.stack))
        self.build_settings(page(self.stack))
        self.status_label = label("正在启动", "note", True)
        self.cancel_button = button("取消生成", self.cancel_request)
        self.cancel_button.hide()
        footer = row(outer, self.status_label, self.cancel_button, QSizeGrip(self))
        footer.setStretch(0, 1)
        self.navigate(0)
        QShortcut(QKeySequence("Escape"), self, activated=self.hide_panel)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.analyze)

    def build_context(self, layout):
        column = card(layout, "聊天上下文")
        self.source = label("", "note", True)
        column.addWidget(self.source)
        row(column, button("截取聊天区域", self.capture), button("载入示例", self.example), None, button("清空本次", self.clear_session))
        self.preview_panel = QWidget()
        preview_layout = QVBoxLayout(self.preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview()
        preview_layout.addWidget(self.preview)
        preview_layout.addWidget(label("在预览上拖动可遮盖头像、昵称及敏感文字。", "note", True))
        self.screenshot_destination = label("", "note", True)
        preview_layout.addWidget(self.screenshot_destination)
        self.recognize_button = button("识别截图", self.recognize, True)
        row(preview_layout, self.recognize_button, button("移除截图", self.remove_image), None)
        column.addWidget(self.preview_panel)
        self.preview_panel.hide()
        self.transcript = QPlainTextEdit()
        self.transcript.setPlaceholderText("粘贴聊天记录，建议用「我：」「对方：」标记发言")
        self.transcript.setMinimumHeight(130)
        self.transcript.setAccessibleName("聊天记录")
        column.addWidget(self.transcript)
        row(column, button("脱敏聊天文本", self.redact_text), None)
        options = card(layout, "回复设置")
        self.contact = QLineEdit()
        self.contact.setPlaceholderText("可选，填写联系人别名")
        self.contact.setAccessibleName("联系人别名")
        self.include_memory = QCheckBox("本次使用该联系人记忆")
        row(options, self.contact, self.include_memory)
        self.mode = combo(MODES)
        self.mode.setAccessibleName("回复模式")
        self.draft = QPlainTextEdit()
        self.draft.setPlaceholderText("可选。可填写自己的草稿、回复语气或自定义指令。")
        self.draft.setFixedHeight(78)
        self.draft.setAccessibleName("草稿或指令")
        options.addWidget(self.draft)
        row(options, self.mode, None, button("分析并生成", self.analyze, True))
        layout.addStretch()

    def build_results(self, layout):
        stream_card = card(layout, "生成进度")
        self.stream_status = label("", "note", True)
        stream_card.addWidget(self.stream_status)
        progress = QProgressBar()
        progress.setAccessibleName("生成进度")
        progress.setRange(0, 0)
        progress.setTextVisible(False)
        progress.setMinimumHeight(10)
        progress_row = row(stream_card, progress, button("取消生成", self.cancel_request))
        progress_row.setStretch(0, 1)
        self.stream = QPlainTextEdit()
        self.stream.setReadOnly(True)
        self.stream.setMaximumHeight(128)
        self.stream.document().setMaximumBlockCount(180)
        stream_card.addWidget(self.stream)
        self.stream_frame = self.stream.parentWidget()
        self.stream.hide()
        self.stream_frame.hide()
        self.result_context = label("生成后可在这里查看分析和三种回复。", "note", True)
        row(layout, self.result_context, None, button("重新生成", self.analyze))
        self.results = QVBoxLayout()
        layout.addLayout(self.results)
        layout.addStretch()

    def build_memory(self, layout):
        column = card(layout, "联系人记忆")
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索联系人、分类或内容")
        self.memory_timer = QTimer(self)
        self.memory_timer.setSingleShot(True)
        self.memory_timer.setInterval(220)
        self.memory_timer.timeout.connect(self.refresh_memory)
        self.search.textChanged.connect(lambda: self.memory_timer.start())
        column.addWidget(self.search)
        self.memory_list = QListWidget()
        self.memory_list.setMinimumHeight(230)
        self.memory_list.itemDoubleClicked.connect(lambda _: self.memory_edit())
        column.addWidget(self.memory_list)
        row(column, button("添加", self.memory_add, True), button("编辑", self.memory_edit),
            button("删除", self.memory_delete), None, button("导出搜索结果", self.export_memory))
        layout.addStretch()

    def build_model(self, layout):
        column = card(layout, "AI 模型配置")
        form = QFormLayout()
        self.protocol = combo(["Mock", "Responses", "Chat Completions"])
        self.base_url = QLineEdit()
        self.model = QLineEdit()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("留空沿用该地址已保存的凭据")
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 240)
        self.timeout.setSuffix(" 秒")
        for title, widget in (
            ("接口", self.protocol), ("Base URL", self.base_url), ("模型", self.model),
            ("API Key", self.api_key), ("总超时", self.timeout),
        ):
            form.addRow(title, widget)
        column.addLayout(form)
        column.addWidget(label("本地凭据按 Base URL 隔离。连接测试仅发送固定测试文本。", "note", True))
        self.model_save = button("保存模型", self.save_model, True)
        row(column, self.model_save, button("测试连接", self.test_model), None, button("删除该地址凭据", self.remove_key))
        usage_col = card(layout, "Token 用量")
        self.usage_label = label("暂无统计", "note", True)
        usage_col.addWidget(self.usage_label)
        row(usage_col, button("刷新用量", self.refresh_usage), None)
        layout.addStretch()

    def build_settings(self, layout):
        column = card(layout, "系统设置")
        form = QFormLayout()
        self.hotkey_field = QLineEdit("Ctrl+Alt+G")
        self.theme = combo(["跟随系统", "浅色", "深色"])
        self.top = QCheckBox("悬浮窗口置顶")
        self.snap = QCheckBox("拖动后贴近屏幕边缘")
        self.redact = QCheckBox("发送分析请求前自动脱敏文本")
        form.addRow("全局唤醒键", self.hotkey_field)
        form.addRow("外观", self.theme)
        form.addRow("", self.top)
        form.addRow("", self.snap)
        form.addRow("", self.redact)
        column.addLayout(form)
        column.addWidget(label("Windows 支持系统级快捷键，可用 Ctrl、Alt、Shift、Win 搭配字母、数字或功能键。", "note", True))
        row(column, button("保存系统设置", self.save_system, True), None)
        data = card(layout, "使用协议与本地数据")
        row(data, button("查看使用协议", lambda: show_usage_agreement(self)), None)
        row(data, button("清空本次会话", self.clear_session),
            button("清空本地记忆和统计", self.clear_database), None)
        layout.addStretch()

    def setup_tray(self):
        icon = self.style_icon()
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip("Project EQ")
        self.tray_menu = QMenu(self)
        self.tray_menu.addAction("打开 Project EQ", self.wake)
        self.tray_menu.addAction("退出", self.quit)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self.tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def style_icon(self):
        icon = QIcon(str(Path(__file__).with_name("assets") / "project-eq.ico"))
        if not icon.isNull():
            return icon
        return QApplication.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation)

    def tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.wake()

    def navigate(self, index):
        self.stack.setCurrentIndex(index)
        self.nav.button(index).setChecked(True)
        self.cancel_button.setVisible(
            self.active_request is not None and (index != 1 or self.stream_frame.isHidden())
        )
        if index == 3 and hasattr(self, "store"):
            self.refresh_usage()

    def status(self, message):
        self.status_label.setText(message)

    def submit(self, factory, callback, fail=None):
        job = self.tasks.submit(factory)
        self.callbacks[job] = (callback, fail)
        return job

    def disk(self, pending, function, callback, fail=None):
        if pending:
            self.status(pending)
        return self.submit(lambda _: asyncio.to_thread(function), callback, fail)

    def finished(self, job, value, error):
        self.tasks.pending.pop(job, None)
        callback, fail = self.callbacks.pop(job, (None, None))
        if self.quitting:
            return
        if error:
            if fail:
                fail(error)
            else:
                self.status(explain(error))
        elif callback:
            callback(value)

    def apply_style(self):
        hint = QApplication.styleHints().colorScheme()
        dark = self.config.theme == "深色" or (self.config.theme == "跟随系统" and hint == Qt.ColorScheme.Dark)
        glass = self.desktop.blur(int(self.winId()), self.config.top)
        apply_style(self, dark, glass)

    def apply_window(self):
        visible = self.isVisible()
        if bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) != self.config.top:
            self.hotkey.close()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.config.top)
            if visible:
                self.show()
        self.pin.setChecked(self.config.top)
        self.apply_style()
        try:
            self.hotkey.set(int(self.winId()), self.config.hotkey)
        except ValueError as error:
            self.status(str(error))
            return False
        return True

    def show_panel(self):
        if self.isMinimized():
            self.showNormal()
        elif not self.isVisible():
            self.show()
            if self.desktop.available:
                if self.animation:
                    self.animation.stop()
                    self.animation.deleteLater()
                self.animation = QPropertyAnimation(self, b"windowOpacity", self)
                self.animation.setDuration(200)
                self.animation.setStartValue(0.15)
                self.animation.setEndValue(1.0)
                self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
                self.animation.start()
        if QApplication.platformName() != "offscreen":
            self.raise_()
        self.activateWindow()

    def wake(self):
        if self.quitting or self.capture_pending or self.selection is not None or QApplication.activeModalWidget():
            return
        if self.isActiveWindow():
            self.hide_panel()
            return
        self.target = self.desktop.active()
        self.paste_generation += 1
        self.update_source()
        self.show_panel()

    def update_source(self):
        if self.target and self.target.app:
            note = f"已识别来源 · {self.target.app}"
        elif self.desktop.available:
            note = "未识别聊天应用。可框选屏幕区域或粘贴文本。"
        else:
            note = "当前环境支持手动粘贴。截图取决于桌面权限。"
        self.source.setText(note)

    def hide_panel(self):
        if (self.desktop.available and self.hotkey.active_id is not None) or self.tray.isVisible():
            self.hide()
        else:
            self.showMinimized()

    def moveEvent(self, event):
        super().moveEvent(event)
        if not hasattr(self, "snap_timer"):
            self.snap_timer = QTimer(self)
            self.snap_timer.setSingleShot(True)
            self.snap_timer.timeout.connect(self.snap_to_screen)
        self.snap_timer.start(170)

    def snap_to_screen(self):
        if not self.config.snap or not self.isVisible() or self.snap_animation.state() == QPropertyAnimation.State.Running:
            return
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self.snap_timer.start(170)
            return
        screen = self.screen().availableGeometry()
        rect = self.frameGeometry()
        x, y = rect.x(), rect.y()
        if abs(rect.left() - screen.left()) < 22:
            x = screen.left()
        elif abs(rect.right() - screen.right()) < 22:
            x = screen.right() - rect.width() + 1
        if abs(rect.top() - screen.top()) < 22:
            y = screen.top()
        elif abs(rect.bottom() - screen.bottom()) < 22:
            y = screen.bottom() - rect.height() + 1
        if (x, y) != (rect.x(), rect.y()):
            self.snap_animation.setStartValue(self.pos())
            self.snap_animation.setEndValue(QPoint(x, y))
            self.snap_animation.start()

    def capture(self):
        if self.capture_pending or self.selection is not None or self.active_request is not None or self.preparing:
            return
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        self.capture_pending = True
        self.hide()
        QTimer.singleShot(240, lambda: self.open_selection(screen))

    def open_selection(self, screen):
        self.capture_pending = False
        if self.quitting:
            return
        try:
            self.selection = Selection(screen)
        except (ValueError, RuntimeError) as error:
            self.show_panel()
            self.status(explain(error))
            return
        self.selection.selected.connect(self.set_image)
        self.selection.dismissed.connect(self.close_selection)
        self.selection.show()
        self.selection.raise_()
        self.selection.activateWindow()

    def set_image(self, image):
        self.preview.set_image(image)
        self.update_screenshot_destination()
        self.preview_panel.show()
        self.status("检查截图，遮盖敏感信息后可识别")

    def update_screenshot_destination(self):
        cfg = self.config
        is_mock = cfg.protocol == "Mock"
        self.recognize_button.setText("识别截图" if is_mock else "发送并识别")
        self.screenshot_destination.setText(
            "Mock 模式在本机模拟识别。" if is_mock
            else f"点击「发送并识别」会将当前遮盖后的截图发送至：{cfg.base_url}"
        )

    def close_selection(self):
        self.selection = None
        self.show_panel()

    def remove_image(self):
        self.preview.set_image(QImage())
        self.preview_panel.hide()

    def example(self):
        self.transcript.setPlainText("对方：今天有点烦，不太想说。\n我：行，那我过会儿再找你。\n对方：你其实可以就陪我待会儿。")

    def redact_text(self):
        self.transcript.setPlainText(redact(self.transcript.toPlainText()))
        self.draft.setPlainText(redact(self.draft.toPlainText()))
        self.status("已检查常见敏感号码及邮箱，请复核文本")

    def clear_session(self):
        self.request_context += 1
        self.cancel_request()
        self.paste_generation += 1
        self.transcript.clear()
        self.contact.clear()
        self.include_memory.setChecked(False)
        self.draft.clear()
        self.remove_image()
        self.stream.clear()
        self.stream_frame.hide()
        clear_layout(self.results)
        self.result_context.setText("生成后可在这里查看分析和三种回复。")
        self.status("已清空本次会话")

    def can_request(self):
        if not hasattr(self, "store"):
            self.status("本地数据库尚未就绪")
            return False
        if self.active_request is not None or self.preparing:
            self.status("已有请求正在处理")
            return False
        return True

    def recognize(self):
        if not self.can_request() or not self.preview_panel.isVisible() or self.preview.image.isNull():
            return
        config = self.config
        image = self.preview.image.copy()
        self.start_request(config, "vision", image=image)

    def analyze(self):
        if not self.can_request() or QApplication.activeModalWidget():
            return
        transcript, draft = self.transcript.toPlainText().strip(), self.draft.toPlainText().strip()
        mode = self.mode.currentText()
        if not transcript and not draft:
            self.status("请先粘贴或识别聊天，或填写待修改的草稿")
            return
        if mode in {"措辞润色", "自定义指令"} and not draft:
            self.status("请填写草稿或自定义指令")
            return
        if len(transcript) + len(draft) > 50000:
            self.status("上下文过长，请缩短到 5 万字以内")
            return
        self.preparing = True
        generation = self.request_context
        cfg, contact, include = self.config, self.contact.text().strip(), self.include_memory.isChecked()
        target = self.target

        def prepared(data):
            self.preparing = False
            if generation != self.request_context:
                return
            if cfg.protocol != "Mock" and not approve(self, cfg.base_url, f"模型 {cfg.model} · {mode}", data):
                self.status("已取消发送")
                return
            self.start_request(cfg, "analyze", data, mode, contact, target=target)

        def failed(error):
            self.preparing = False
            if generation == self.request_context:
                self.status(explain(error))

        self.disk("正在准备发送预览", lambda: prepare_request(self.store, cfg, contact, transcript, draft, include), prepared, failed)

    def start_request(self, cfg, kind, data="", mode="", contact="", image=None, candidate_key="", target=None):
        status = "正在连接模型…" if cfg.protocol != "Mock" else "正在运行 Mock…"
        self.status(status)
        self.stream.clear()
        if kind == "analyze":
            self.stream_status.setText(status)
            self.stream.hide()
            self.navigate(1)
            self.stream_frame.show()
            self.stack.currentWidget().verticalScrollBar().setValue(0)
        self.cancel_button.setVisible(kind != "analyze")

        async def run(progress):
            payload = await asyncio.to_thread(encode, image) if image is not None and cfg.protocol != "Mock" else None
            return await run_request(self.store, cfg, kind, data, mode, payload, progress, candidate_key)

        def done(value):
            self.end_request()
            result, usage, warning = value
            if kind == "vision":
                transcript = show_transcript(result)
                if transcript and (not self.transcript.toPlainText().strip() or confirm(
                    self, "替换聊天文本", "将使用识别出的文本替换当前聊天内容，是否继续？",
                )):
                    self.transcript.setPlainText(transcript)
                    self.navigate(0)
                self.status("请核对识别结果和发言者" if transcript else "未识别到聊天内容")
            elif kind == "analyze":
                self.render_result(result, mode, contact, cfg.protocol == "Mock", target)
                self.status("已生成三种回复，可编辑后复制")
            else:
                self.status("连接测试通过")
            if usage:
                self.last_usage = f"本次输入 {usage[0]} · 输出 {usage[1]}"
                if kind == "test":
                    self.refresh_usage()
                self.status(f"{self.status_label.text()} · {self.last_usage}")
            if warning:
                self.status(f"{self.status_label.text()} · {warning}")

        def fail(error):
            self.end_request()
            self.status(explain(error))

        self.active_request = self.submit(run, done, fail)

    def stream_delta(self, job, delta):
        if job != self.active_request or self.stream_frame.isHidden():
            return
        if delta is None:
            self.stream_buffer.clear()
            self.stream.clear()
            self.stream.hide()
            self.stream_status.setText("正在重试…")
            self.status("正在重试…")
        elif delta:
            if self.stream.isHidden():
                self.stream_status.setText("正在生成回复…")
                self.status("正在生成回复…")
                self.stream.show()
            self.stream_buffer.append(delta)
            if not self.stream_timer.isActive():
                self.stream_timer.start()

    def flush_stream(self):
        if self.stream_buffer:
            self.stream.moveCursor(QTextCursor.MoveOperation.End)
            self.stream.insertPlainText("".join(self.stream_buffer))
            self.stream.ensureCursorVisible()
            self.stream_buffer.clear()

    def end_request(self):
        self.stream_timer.stop()
        self.stream_buffer.clear()
        self.active_request = None
        self.cancel_button.hide()
        self.stream.clear()
        self.stream_frame.hide()

    def cancel_request(self):
        if self.active_request is not None:
            job = self.active_request
            self.callbacks.pop(job, None)
            self.end_request()
            self.tasks.cancel(job)
            self.status("已取消生成")

    def render_result(self, result, mode, contact, is_mock, target):
        clear_layout(self.results)
        self.result_context.setText(f"{mode} · {contact or '未选择联系人'}" + (" · Mock 演示" if is_mock else ""))
        analysis = card(self.results, "情绪与沟通分析")
        assessment = result.analysis
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        analysis.addLayout(grid)
        for index, (heading, entries) in enumerate((
            ("可能的情绪", assessment.emotions), ("可能需要", assessment.needs),
            ("可见事实", assessment.facts), ("合理推测", assessment.hypotheses),
            ("未知信息", assessment.unknowns), ("歧义与误解", assessment.misunderstandings),
        )):
            if entries:
                cell = QVBoxLayout()
                cell.setSpacing(4)
                cell.addWidget(label(heading, "section"))
                cell.addWidget(label("\n".join("• " + entry for entry in entries), wrap=True))
                cell.addStretch()
                grid.addLayout(cell, index // 2, index % 2)
        for index, reply in enumerate(result.replies, 1):
            column = card(self.results, reply.title)
            editor = QPlainTextEdit(reply.text)
            editor.setAccessibleName(f"回复建议 {index}")
            editor.setFixedHeight(84)
            column.addWidget(editor)
            column.addWidget(label(f"适用 · {reply.fit}\n风险 · {reply.risk}", "note", True))
            insert = button("填入输入框", lambda _=False, e=editor: self.fill(e.toPlainText(), target))
            insert.setEnabled(bool(target and target.app))
            row(column, button("复制", lambda _=False, e=editor: self.copy(e.toPlainText())), insert, None)
        if result.memories:
            column = card(self.results, "记忆更新建议")
            for item in result.memories:
                row(column, label(f"{item.category} · {item.content}", wrap=True),
                    button("审核并保存", lambda _=False, i=item: self.save_suggestion(contact, i)))

    def copy(self, text):
        if not text.strip():
            self.status("回复为空")
            return
        QApplication.clipboard().setText(text)
        self.status("已复制")

    def fill(self, text, target):
        if not text.strip():
            self.status("回复为空")
            return
        if not target or not target.app or target != self.target:
            self.status("请先从原聊天窗口唤醒，或复制后手动粘贴")
            return
        if not confirm(self, "填入聊天输入框",
                       f"将覆盖剪贴板。确认后请在 4 秒内点击原 {target.app} 聊天的输入框。"
                       "\n程序只执行 Ctrl+V，请确认当前聊天对象和输入焦点。"
                       "\n\n" + text):
            return
        self.paste_generation += 1
        generation = self.paste_generation
        QApplication.clipboard().setText(text)
        self.hide_panel()

        def paste():
            if generation != self.paste_generation or self.quitting:
                return
            try:
                self.desktop.paste(target, text)
            except ValueError as error:
                self.show_panel()
                self.status(explain(error))
            else:
                self.status("已执行粘贴，请在聊天窗口检查草稿")

        QTimer.singleShot(4000, paste)

    def refresh_memory(self):
        if not hasattr(self, "store"):
            return
        query = self.search.text().strip()
        self.memory_generation += 1
        generation = self.memory_generation

        def done(items):
            if generation != self.memory_generation:
                return
            from PySide6.QtWidgets import QListWidgetItem
            self.memory_list.clear()
            for item in items:
                name = f'{item["contact"]}  ·  {item["category"]}  ·  {item["content"]}'
                entry = QListWidgetItem(name.replace("\n", " ")[:240])
                entry.setData(Qt.ItemDataRole.UserRole, item)
                self.memory_list.addItem(entry)

        self.disk("", lambda: self.store.list(query=query), done)

    def memory_add(self):
        self.change_memory({"contact": self.contact.text().strip()})

    def current_memory(self):
        item = self.memory_list.currentItem()
        if item:
            return item.data(Qt.ItemDataRole.UserRole)
        self.status("请先选中一条记忆")

    def memory_edit(self):
        data = self.current_memory()
        if data:
            self.change_memory(data)

    def save_suggestion(self, contact, item):
        self.change_memory({"contact": contact, **item.model_dump()}, bool(contact))

    def change_memory(self, data, locked=False):
        if not hasattr(self, "store"):
            return
        values = edit_memory(self, data, locked)
        if values:
            self.disk("正在保存记忆", lambda: self.store.save(*values, data.get("id")),
                      lambda _: self.memory_changed("记忆已保存"))

    def memory_delete(self):
        data = self.current_memory()
        if data and confirm(self, "删除记忆", "确认删除选中的记忆？"):
            self.disk("正在删除记忆", lambda: self.store.delete(data["id"]),
                      lambda _: self.memory_changed("已删除记忆"))

    def memory_changed(self, status):
        self.status(status)
        self.refresh_memory()

    def export_memory(self):
        if not hasattr(self, "store"):
            return
        filename, _ = QFileDialog.getSaveFileName(self, "导出记忆搜索结果", "ProjectEQ-memories.json", "JSON (*.json)")
        if filename:
            query = self.search.text().strip()

            def write():
                Path(filename).write_text(json.dumps(self.store.list(query=query), ensure_ascii=False, indent=2), encoding="utf-8")

            self.disk("正在导出", write, lambda _: self.status("已导出记忆搜索结果"))

    def clear_database(self):
        if not hasattr(self, "store") or not self.can_request():
            return
        if confirm(self, "清空本地数据", "永久删除所有联系人记忆及本地 Token 用量统计？"):
            self.disk("正在清空", self.store.clear, lambda _: self.database_cleared())

    def database_cleared(self):
        self.last_usage = ""
        self.refresh_usage()
        self.memory_changed("已清空联系人记忆及统计")

    def refresh_usage(self):
        if hasattr(self, "store"):
            self.disk("", self.store.usage, self.render_usage)

    def render_usage(self, items):
        values = [f'{item["model"]} · {item["endpoint"]}\n输入 {item["input"]} · 输出 {item["output"]}' for item in items]
        self.usage_label.setText("\n\n".join(values) if values else "暂无统计，取决于服务商是否返回用量")

    def populate_settings(self):
        cfg = self.config
        self.protocol.setCurrentText(cfg.protocol)
        self.base_url.setText(cfg.base_url)
        self.model.setText(cfg.model)
        self.timeout.setValue(cfg.timeout)
        self.hotkey_field.setText(cfg.hotkey)
        self.theme.setCurrentText(cfg.theme)
        self.top.setChecked(cfg.top)
        self.snap.setChecked(cfg.snap)
        self.redact.setChecked(cfg.redact)
        self.provider_badge.setText(cfg.protocol)
        self.update_screenshot_destination()

    def model_values(self):
        try:
            return Config.model_validate({
                **self.config.model_dump(), "protocol": self.protocol.currentText(),
                "base_url": self.base_url.text(), "model": self.model.text(), "timeout": self.timeout.value(),
            })
        except ValidationError as error:
            self.status(error.errors(include_input=False, include_context=False)[0]["msg"])
            return None

    def save_model(self):
        cfg = self.model_values()
        if cfg and self.can_save():
            self.persist_config(cfg, self.api_key.text().strip(), model=True)

    def test_model(self):
        if not self.can_request():
            return
        cfg = self.model_values()
        if cfg:
            self.start_request(cfg, "test", candidate_key=self.api_key.text().strip())

    def remove_key(self):
        if not self.can_save():
            return
        cfg = self.model_values()
        if cfg and confirm(self, "删除凭据", f"移除 {cfg.base_url} 对应的系统凭据？"):
            self.disk("正在移除凭据", lambda: Credentials.remove(cfg.base_url), lambda _: self.key_removed())

    def key_removed(self):
        self.api_key.clear()
        self.status("该地址的已存凭据已移除")

    def can_save(self):
        return hasattr(self, "store") and not self.settings_busy

    def toggle_top(self, checked):
        if self.can_save():
            self.persist_config(self.config.model_copy(update={"top": checked}))
        else:
            self.pin.setChecked(self.config.top)

    def save_system(self):
        if not self.can_save():
            return
        hotkey = self.hotkey_field.text().strip()
        try:
            parse_hotkey(hotkey)
            self.hotkey.set(int(self.winId()), hotkey)
        except ValueError as error:
            self.status(str(error))
            return
        cfg = self.config.model_copy(update={
            "hotkey": hotkey, "theme": self.theme.currentText(), "top": self.top.isChecked(),
            "snap": self.snap.isChecked(), "redact": self.redact.isChecked(),
        })
        self.persist_config(cfg)

    def persist_config(self, config, key="", model=False):
        self.settings_busy = True

        def save():
            if key and model:
                Credentials.save(config.base_url, key)
            self.store.save_config(config)

        def done(_):
            self.settings_busy = False
            self.config = config
            if model:
                self.api_key.clear()
            self.populate_settings()
            if self.apply_window():
                self.status("设置已保存")

        def fail(error):
            self.settings_busy = False
            self.pin.setChecked(self.config.top)
            self.status(explain(error))
            self.apply_window()

        self.disk("正在保存设置", save, done, fail)

    def closeEvent(self, event):
        if self.quitting:
            super().closeEvent(event)
        else:
            event.ignore()
            self.hide_panel()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.hotkey.close()
        self.cancel_request()
        self.tasks.close()
        self.tray.hide()
        QApplication.quit()


def show_usage_agreement(parent=None, *, prompt=False):
    dialog = QMessageBox(parent)
    dialog.setWindowTitle("Project EQ 使用协议")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(
        "Project EQ 用于辅助阅读聊天和起草回复。模型生成的内容可能有误，请核对后再使用。"
    )
    dialog.setInformativeText(
        "• 截取的图片先在本机预览。使用真实模型时，点击「发送并识别」会将遮盖后的截图发送到预览中显示的地址。"
        "\n\n• 分析聊天时，你可以在发送前查看将提交的文本和所选联系人记忆。文本自动脱敏仅覆盖部分常见格式，截图请手动遮盖。"
        "\n\n• 请只提交你有权使用的内容。模型服务商处理收到的数据时适用其自身规则。Mock 模式在本机运行。"
        "\n\n• 联系人记忆和用量统计保存在本机，可在设置里清理。导出的文件由你保管。"
    )
    if prompt:
        accept = dialog.addButton("同意并继续", QMessageBox.ButtonRole.AcceptRole)
        decline = dialog.addButton("不同意并退出", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(decline)
        dialog.setEscapeButton(decline)
        dialog.exec()
        return dialog.clickedButton() == accept
    dialog.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
    dialog.exec()


def ensure_usage_agreement(settings):
    key = "usage_agreement/accepted_version"
    version = "1"
    if settings.value(key) == version:
        return True
    if not show_usage_agreement(prompt=True):
        return False
    settings.setValue(key, version)
    settings.sync()
    return True


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ProjectEQ")
    app.setQuitOnLastWindowClosed(False)
    setup_font(app)
    directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    if not ensure_usage_agreement(QSettings(str(directory / "preferences.ini"), QSettings.Format.IniFormat)):
        return 0
    window = Window(directory / "project-eq.sqlite3")
    app.styleHints().colorSchemeChanged.connect(lambda _: window.apply_style())
    return app.exec()
