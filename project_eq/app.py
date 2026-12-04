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
    QFrame,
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
from .config import Config, Credentials, ModelProfile
from .hotkey import Hotkey
from .memory import Store
from .privacy import redact
from .replies import MODES, REWRITE_GUIDANCE
from .service import fallback_allowed, prepare_request, run_request
from .style import apply_style, setup_font
from .tasks import Tasks
from .widgets import (
    DragRegion,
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
        self.setMinimumSize(590, 550)
        self.resize(770, 720)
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
        self.pending_fallback = None
        self.preparing = False
        self.request_context = 0
        self.memory_generation = 0
        self.settings_busy = False
        self.paste_generation = 0
        self.quitting = False
        self.last_usage = ""
        self.stream_buffer = []
        self.model_profiles = []
        self.editing_profile_id = ""
        self.model_dirty = False
        self.populating_models = False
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
        outer.setContentsMargins(20, 13, 20, 10)
        outer.setSpacing(10)

        self.drag_region = DragRegion(self)
        heading = QHBoxLayout(self.drag_region)
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(9)
        title = label("Project EQ", "title")
        self.provider_badge = label("Mock", "badge")
        for item in (title, self.provider_badge):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            heading.addWidget(item)
        heading.addStretch()
        self.pin = button("置顶", self.toggle_top)
        self.pin.setObjectName("windowButton")
        self.pin.setToolTip("保持窗口置顶")
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        hide = button("—", self.hide_panel)
        hide.setObjectName("windowButton")
        hide.setToolTip("隐藏到托盘 · Esc")
        close = button("×", self.quit)
        close.setObjectName("closeButton")
        close.setToolTip("退出 Project EQ")
        header = row(outer, self.drag_region, self.pin, hide, close)
        header.setSpacing(3)
        header.setStretch(0, 1)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        nav_bar = QWidget()
        nav_bar.setObjectName("navBar")
        bar = QHBoxLayout(nav_bar)
        bar.setContentsMargins(3, 3, 3, 3)
        bar.setSpacing(2)
        for index, name in enumerate(("聊天", "分析与回复", "联系人记忆", "模型配置", "设置")):
            item = button(name, lambda checked=False, i=index: self.navigate(i))
            item.setObjectName("navButton")
            item.setCheckable(True)
            self.nav.addButton(item, index)
            bar.addWidget(item, 1)
        outer.addWidget(nav_bar)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.build_context(page(self.stack))
        self.build_results(page(self.stack))
        self.build_memory(page(self.stack))
        self.build_model(page(self.stack))
        self.build_settings(page(self.stack))
        self.fallback_panel = QWidget()
        fallback_row = QHBoxLayout(self.fallback_panel)
        fallback_row.setContentsMargins(0, 0, 0, 0)
        self.fallback_note = label("", "note", True)
        self.fallback_send = button("发送给备用模型", lambda: self.finish_fallback(True))
        self.fallback_cancel = button("取消", lambda: self.finish_fallback(False))
        fallback_row.addWidget(self.fallback_note, 1)
        fallback_row.addWidget(self.fallback_send)
        fallback_row.addWidget(self.fallback_cancel)
        outer.addWidget(self.fallback_panel)
        self.fallback_panel.hide()
        self.status_label = label("正在启动", "note", True)
        self.cancel_button = button("取消生成", self.cancel_request)
        self.cancel_button.setObjectName("ghost")
        self.cancel_button.hide()
        footer = row(outer, self.status_label, self.cancel_button, QSizeGrip(self))
        footer.setStretch(0, 1)
        self.navigate(0)
        QShortcut(QKeySequence("Escape"), self, activated=self.hide_panel)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.analyze)

    def build_context(self, layout):
        container = QFrame()
        container.setObjectName("chatCard")
        column = QVBoxLayout(container)
        column.setContentsMargins(20, 18, 20, 18)
        column.setSpacing(12)
        layout.addWidget(container, 1)

        heading = QHBoxLayout()
        heading.setSpacing(12)
        title_column = QVBoxLayout()
        title_column.setSpacing(5)
        title_column.addWidget(label("聊天内容", "section"))
        self.source = label("", "note", True)
        title_column.addWidget(self.source)
        heading.addLayout(title_column, 1)
        capture = button("截取聊天区域", self.capture)
        capture.setObjectName("secondary")
        heading.addWidget(capture, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(heading)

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
        self.transcript.setObjectName("transcript")
        self.transcript.setPlaceholderText("粘贴聊天记录，建议用「我：」「对方：」标记发言")
        self.transcript.setMinimumHeight(170)
        self.transcript.setAccessibleName("聊天记录")
        column.addWidget(self.transcript, 1)

        example = button("载入示例", self.example)
        example.setObjectName("ghost")
        redact = button("脱敏文本", self.redact_text)
        redact.setObjectName("ghost")
        clear = button("清空", self.clear_session)
        clear.setObjectName("ghost")
        row(column, example, redact, None, clear)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        column.addWidget(divider)
        column.addWidget(label("回复设置", "section"))

        fields = QHBoxLayout()
        fields.setSpacing(14)
        contact_field = QVBoxLayout()
        contact_field.setSpacing(6)
        contact_field.addWidget(label("联系人别名", "fieldLabel"))
        self.contact = QLineEdit()
        self.contact.setPlaceholderText("选填，用于匹配联系人记忆")
        self.contact.setAccessibleName("联系人别名")
        contact_field.addWidget(self.contact)
        fields.addLayout(contact_field, 3)

        mode_field = QVBoxLayout()
        mode_field.setSpacing(6)
        mode_field.addWidget(label("回复语气", "fieldLabel"))
        self.mode = combo(MODES)
        self.mode.setAccessibleName("回复模式")
        self.mode.currentTextChanged.connect(self.mode_changed)
        mode_field.addWidget(self.mode)
        fields.addLayout(mode_field, 2)
        column.addLayout(fields)

        self.draft_toggle = button("＋ 添加草稿或指令", self.set_draft_visible)
        self.draft_toggle.setObjectName("ghost")
        self.draft_toggle.setCheckable(True)
        self.draft_container = QWidget()
        draft_layout = QVBoxLayout(self.draft_container)
        draft_layout.setContentsMargins(0, 0, 0, 0)
        self.draft = QPlainTextEdit()
        self.draft.setPlaceholderText("可填写自己的草稿、回复语气或自定义指令。")
        self.draft.setFixedHeight(78)
        self.draft.setAccessibleName("草稿或指令")
        draft_layout.addWidget(self.draft)
        column.addWidget(self.draft_container)
        self.draft_container.hide()

        self.include_memory = QCheckBox("使用联系人记忆")
        self.request_model = combo([])
        self.request_model.setObjectName("modelPicker")
        self.request_model.setAccessibleName("本次调用模型")
        self.request_model.setToolTip("仅更改本次生成使用的模型")
        self.request_model.currentIndexChanged.connect(lambda _: self.update_screenshot_destination())
        self.request_model.setMaximumWidth(155)
        generate = button("分析并生成", self.analyze, True)
        generate.setMinimumWidth(124)
        generate.setToolTip("分析聊天并生成回复 · Ctrl+Enter")
        row(column, self.include_memory, self.draft_toggle, None, self.request_model, generate)

    def set_draft_visible(self, visible):
        self.draft_container.setVisible(visible)
        self.draft_toggle.setChecked(visible)
        self.draft_toggle.setText("− 收起草稿或指令" if visible else "＋ 添加草稿或指令")
        if visible:
            self.draft.setFocus()

    def mode_changed(self, mode):
        if mode in {"措辞润色", "自定义指令"}:
            self.set_draft_visible(True)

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
        column = card(layout)
        column.setContentsMargins(18, 14, 18, 14)
        column.setSpacing(7)
        title_row = row(column, label("模型服务", "section"), None)
        self.model_state = label("未测试", "badge")
        title_row.insertWidget(2, self.model_state)

        self.default_model = combo([])
        self.default_model.setAccessibleName("默认模型")
        self.default_model.currentIndexChanged.connect(self.default_changed)
        new_model = button("新建模型", self.new_model)
        new_model.setObjectName("secondary")
        delete_model = button("删除", self.delete_model)
        delete_model.setObjectName("ghost")
        default_row = row(column, label("优先使用", "fieldLabel"), self.default_model, new_model, delete_model)
        default_row.setStretch(1, 1)

        self.fallback_toggle = QCheckBox("失败时尝试备用模型")
        self.fallback_toggle.toggled.connect(self.fallback_toggled)
        self.fallback_model = combo([])
        self.fallback_model.setAccessibleName("备用模型")
        self.fallback_model.setMinimumWidth(240)
        self.fallback_model.currentIndexChanged.connect(self.mark_model_dirty)
        fallback_row = row(column, self.fallback_toggle, self.fallback_model, None)
        fallback_row.setStretch(2, 1)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        column.addWidget(divider)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(6)
        self.protocol = combo(["Mock", "Responses", "Chat Completions"])
        self.protocol.currentTextChanged.connect(self.mark_model_dirty)
        self.model = QLineEdit()
        self.model.textChanged.connect(self.mark_model_dirty)
        form.addWidget(label("接口协议", "fieldLabel"), 0, 0)
        form.addWidget(label("模型", "fieldLabel"), 0, 1)
        form.addWidget(self.protocol, 1, 0)
        form.addWidget(self.model, 1, 1)
        form.setColumnStretch(0, 2)
        form.setColumnStretch(1, 3)
        column.addLayout(form)

        column.addWidget(label("Base URL", "fieldLabel"))
        self.base_url = QLineEdit()
        self.base_url.textChanged.connect(self.mark_model_dirty)
        column.addWidget(self.base_url)
        column.addWidget(label("API Key", "fieldLabel"))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("留空则沿用该地址已保存的本机凭据")
        self.api_key.textChanged.connect(self.mark_model_dirty)
        self.show_key = button("显示", self.toggle_key_visibility)
        self.show_key.setObjectName("ghost")
        self.show_key.setCheckable(True)
        key_row = row(column, self.api_key, self.show_key)
        key_row.setStretch(0, 1)

        self.advanced_toggle = button("高级设置  ⌄", self.set_advanced_visible)
        self.advanced_toggle.setObjectName("ghost")
        self.advanced_toggle.setCheckable(True)
        row(column, self.advanced_toggle, None, label("凭据仅存本机 · 按 Base URL 隔离", "note"))
        self.advanced_container = QWidget()
        advanced = QHBoxLayout(self.advanced_container)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.addWidget(label("总超时", "fieldLabel"))
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 240)
        self.timeout.setSuffix(" 秒")
        self.timeout.valueChanged.connect(self.mark_model_dirty)
        advanced.addWidget(self.timeout)
        self.vision = QCheckBox("支持截图识别（视觉）")
        self.vision.toggled.connect(self.mark_model_dirty)
        advanced.addWidget(self.vision)
        advanced.addStretch()
        column.addWidget(self.advanced_container)
        self.advanced_container.hide()

        credentials = button("删除已存凭据", self.remove_key)
        credentials.setObjectName("danger")
        test = button("测试连接", self.test_model)
        test.setToolTip("连接测试只发送固定测试文本")
        self.model_save = button("保存设置", self.save_model, True)
        row(column, credentials, None, test, self.model_save)

        usage_col = card(layout)
        refresh = button("刷新", self.refresh_usage)
        refresh.setObjectName("ghost")
        row(usage_col, label("Token 用量", "section"), None, refresh)
        self.usage_label = label("暂无统计，取决于服务商是否返回用量", "note", True)
        usage_col.addWidget(self.usage_label)
        metrics = QHBoxLayout()
        metrics.setSpacing(28)
        self.usage_values = {}
        for key, title in (("input", "输入 Token"), ("output", "输出 Token"), ("total", "合计")):
            metric = QVBoxLayout()
            metric.setSpacing(3)
            metric.addWidget(label(title, "fieldLabel"))
            value = label("—", "metric")
            self.usage_values[key] = value
            metric.addWidget(value)
            metrics.addLayout(metric)
        metrics.addStretch()
        usage_col.addLayout(metrics)
        layout.addStretch()

    def set_advanced_visible(self, visible):
        self.advanced_container.setVisible(visible)
        self.advanced_toggle.setChecked(visible)
        self.advanced_toggle.setText("高级设置  ⌃" if visible else "高级设置  ⌄")

    def toggle_key_visibility(self, visible):
        self.api_key.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        self.show_key.setText("隐藏" if visible else "显示")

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
        cfg = self.selected_model_config() if self.request_model.count() else self.config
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
        self.set_draft_visible(False)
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
        if self.pending_fallback is not None:
            self.status("请先处理备用模型提示")
            return False
        if self.active_request is not None or self.preparing:
            self.status("已有请求正在处理")
            return False
        return True

    def recognize(self):
        if not self.can_request() or not self.preview_panel.isVisible() or self.preview.image.isNull():
            return
        config = self.selected_model_config()
        if not config.vision:
            self.status("该模型未开启视觉能力，请更换模型或在高级设置中开启")
            return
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
        cfg, contact, include = self.selected_model_config(), self.contact.text().strip(), self.include_memory.isChecked()
        target = self.target

        def prepared(data):
            self.preparing = False
            if generation != self.request_context:
                return
            self.start_request(cfg, "analyze", data, mode, contact, target=target)

        def failed(error):
            self.preparing = False
            if generation == self.request_context:
                self.status(explain(error))

        self.disk("正在准备请求…", lambda: prepare_request(self.store, cfg, contact, transcript, draft, include), prepared, failed)

    def fallback_for(self, cfg, kind):
        if kind not in {"analyze", "vision"} or not self.config.fallback_enabled:
            return None
        fallback = self.config.for_model(self.config.fallback_model_id)
        same_model = (
            fallback.protocol == cfg.protocol and fallback.base_url == cfg.base_url
            and fallback.model == cfg.model
        )
        if same_model or (kind == "vision" and not fallback.vision):
            return None
        return fallback

    def start_request(self, cfg, kind, data="", mode="", contact="", image=None, candidate_key="",
                      target=None, allow_fallback=True, fallback_from="", on_rewrite=None):
        if fallback_from:
            status = f"正在连接备用模型 {cfg.model}…"
        else:
            status = "正在连接模型…" if cfg.protocol != "Mock" else "正在运行 Mock…"
        if kind == "rewrite":
            status = f"正在改写… · {mode}"
        self.status(status)
        if kind == "test":
            self.model_state.setText("正在测试")
        self.stream.clear()
        if kind == "analyze":
            self.stream_status.setText(status)
            self.stream.hide()
            self.navigate(1)
            self.stream_frame.show()
            self.stack.currentWidget().verticalScrollBar().setValue(0)
        self.cancel_button.setVisible(kind != "analyze")
        emitted = False

        async def run(progress):
            def tracked(delta):
                nonlocal emitted
                if delta:
                    emitted = True
                progress(delta)

            payload = await asyncio.to_thread(encode, image) if image is not None and cfg.protocol != "Mock" else None
            return await run_request(self.store, cfg, kind, data, mode, payload, tracked, candidate_key)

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
                if fallback_from:
                    self.status(f"{self.status_label.text()} · 已使用备用模型 {cfg.model}")
            elif kind == "analyze":
                self.render_result(result, mode, contact, cfg, target, fallback_from)
                self.status("已生成三种回复，可编辑后复制")
            elif kind == "rewrite":
                on_rewrite(result.text)
            else:
                self.model_state.setText("连接正常")
                self.status("连接测试通过")
            if usage:
                self.last_usage = f"本次输入 {usage[0]:,} · 输出 {usage[1]:,}"
                if kind == "test":
                    self.refresh_usage()
                self.status(f"{self.status_label.text()} · {self.last_usage}")
            if warning:
                self.status(f"{self.status_label.text()} · {warning}")

        def fail(error):
            fallback = self.fallback_for(cfg, kind) if allow_fallback and not emitted and fallback_allowed(error) else None
            self.end_request()
            if fallback:
                def send_to_fallback():
                    self.start_request(
                        fallback, kind, data, mode, contact, image, target=target,
                        allow_fallback=False, fallback_from=cfg.model,
                    )

                if fallback.protocol == "Mock":
                    send_to_fallback()
                else:
                    self.pending_fallback = send_to_fallback
                    payload_name = "本次提交的已遮盖截图" if kind == "vision" else "本次分析内容"
                    self.fallback_note.setText(
                        f"主模型未完成。可将{payload_name}发送给 {fallback.model} · {fallback.base_url}"
                    )
                    self.fallback_panel.show()
                    self.status("等待是否使用备用模型")
                return
            if kind == "test":
                self.model_state.setText("测试失败")
            message = explain(error)
            self.status(f"主模型与备用模型均未完成 · {message}" if fallback_from else message)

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
        self.finish_fallback(False)
        if self.active_request is not None:
            job = self.active_request
            self.callbacks.pop(job, None)
            self.end_request()
            self.tasks.cancel(job)
            self.status("已取消生成")

    def finish_fallback(self, send):
        pending = self.pending_fallback
        if pending is None:
            return
        self.pending_fallback = None
        self.fallback_panel.hide()
        self.fallback_note.clear()
        if send:
            pending()
        else:
            self.status("已取消备用模型发送")

    def render_result(self, result, mode, contact, config, target, fallback_from=""):
        clear_layout(self.results)
        context = f"{mode} · {contact or '未选择联系人'} · {config.model}"
        if config.protocol == "Mock":
            context += " · Mock 演示"
        if fallback_from:
            context += f" · 已从 {fallback_from} 切换"
        self.result_context.setText(context)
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
            rewrite_buttons = [
                button(action, lambda _=False, e=editor, a=action: self.rewrite_reply(e, config, a))
                for action in REWRITE_GUIDANCE
            ]
            undo = button("撤销", editor.undo)
            undo.hide()
            editor.undoAvailable.connect(undo.setVisible)
            row(column, *rewrite_buttons, undo, None)
            column.addWidget(label(f"适用 · {reply.fit}\n风险 · {reply.risk}", "note", True))
            insert = button("填入输入框", lambda _=False, e=editor: self.fill(e.toPlainText(), target))
            insert.setEnabled(bool(target and target.app))
            row(column, button("复制", lambda _=False, e=editor: self.copy(e.toPlainText())), insert, None)
        if result.memories:
            column = card(self.results, "记忆更新建议")
            for item in result.memories:
                row(column, label(f"{item.category} · {item.content}", wrap=True),
                    button("审核并保存", lambda _=False, i=item: self.save_suggestion(contact, i)))

    def rewrite_reply(self, editor, config, action):
        if not self.can_request() or QApplication.activeModalWidget():
            return
        original = editor.toPlainText()
        if not original.strip():
            self.status("请先填写要改写的回复")
            return
        if len(original) > 50000:
            self.status("回复过长，请缩短到 5 万字以内")
            return
        revision = editor.document().revision()
        payload = redact(original) if config.protocol != "Mock" and config.redact else original
        data = json.dumps({"当前回复": payload}, ensure_ascii=False, indent=2)
        def apply_rewrite(text):
            if editor.document().revision() != revision:
                self.status("这条回复已手动编辑，已保留你的修改")
                return
            if text == original.strip():
                self.status("当前回复已符合要求" if config.protocol != "Mock" else "Mock 演示未改动当前回复")
                return
            cursor = editor.textCursor()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(text)
            self.status("已改写选中的回复，可撤销")

        self.start_request(config, "rewrite", data, action, on_rewrite=apply_rewrite)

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
        values = [
            f'{item["model"]} · {item["endpoint"]}  |  输入 {item["input"]:,} · 输出 {item["output"]:,}'
            for item in items
        ]
        self.usage_label.setText("\n".join(values) if values else "暂无统计，取决于服务商是否返回用量")
        received = sum(item["input"] for item in items)
        sent = sum(item["output"] for item in items)
        self.usage_values["input"].setText(f"{received:,}" if items else "—")
        self.usage_values["output"].setText(f"{sent:,}" if items else "—")
        self.usage_values["total"].setText(f"{received + sent:,}" if items else "—")

    def mark_model_dirty(self, *_):
        if not self.populating_models:
            self.model_dirty = True
            self.model_state.setText("未测试")

    def working_profile(self, profile_id):
        return next((item for item in self.model_profiles if item.id == profile_id), None)

    def rebuild_model_combos(self, selected_id):
        previous = self.populating_models
        self.populating_models = True
        try:
            self.default_model.clear()
            for profile in self.model_profiles:
                self.default_model.addItem(profile.display_name, profile.id)
            index = self.default_model.findData(selected_id)
            self.default_model.setCurrentIndex(max(0, index))
            self.refresh_fallback_choices()
        finally:
            self.populating_models = previous

    def refresh_fallback_choices(self):
        previous = self.populating_models
        self.populating_models = True
        try:
            selected = self.fallback_model.currentData() or self.config.fallback_model_id
            default_id = self.default_model.currentData()
            self.fallback_model.clear()
            for profile in self.model_profiles:
                if profile.id != default_id:
                    self.fallback_model.addItem(profile.display_name, profile.id)
            index = self.fallback_model.findData(selected)
            self.fallback_model.setCurrentIndex(max(0, index))
            available = self.fallback_model.count() > 0
            self.fallback_toggle.setEnabled(available)
            if not available:
                self.fallback_toggle.setChecked(False)
            self.fallback_model.setEnabled(available)
            self.fallback_model.setVisible(available and self.fallback_toggle.isChecked())
        finally:
            self.populating_models = previous

    def load_profile(self, profile_id):
        profile = self.working_profile(profile_id)
        if not profile:
            return
        previous = self.populating_models
        self.populating_models = True
        try:
            self.editing_profile_id = profile.id
            index = self.default_model.findData(profile.id)
            self.default_model.setCurrentIndex(index)
            self.protocol.setCurrentText(profile.protocol)
            self.base_url.setText(profile.base_url)
            self.model.setText(profile.model)
            self.timeout.setValue(profile.timeout)
            self.vision.setChecked(profile.vision)
            self.api_key.clear()
            self.show_key.setChecked(False)
            self.toggle_key_visibility(False)
            self.refresh_fallback_choices()
        finally:
            self.populating_models = previous
        self.model_dirty = False

    def default_changed(self, index):
        if self.populating_models:
            return
        profile_id = self.default_model.itemData(index)
        if not profile_id or profile_id == self.editing_profile_id:
            return
        if self.model_dirty and not confirm(
            self, "切换模型", "当前模型配置尚未保存，切换后将放弃这些修改，是否继续？",
        ):
            previous = self.populating_models
            self.populating_models = True
            self.default_model.setCurrentIndex(self.default_model.findData(self.editing_profile_id))
            self.populating_models = previous
            return
        self.load_profile(profile_id)
        self.status("保存设置后，将默认使用该模型")

    def new_model(self):
        if self.model_dirty and not confirm(
            self, "新建模型", "当前模型配置尚未保存，继续新建将放弃这些修改，是否继续？",
        ):
            return
        profile = ModelProfile()
        self.model_profiles.append(profile)
        self.rebuild_model_combos(profile.id)
        self.load_profile(profile.id)
        self.model_dirty = True
        self.model_state.setText("未测试")
        self.model.setFocus()
        self.status("填写新模型信息，然后保存设置")

    def delete_model(self):
        profile = self.working_profile(self.editing_profile_id)
        if not profile:
            return
        if len(self.model_profiles) == 1:
            self.status("至少保留一个模型")
            return
        if not confirm(self, "删除模型", f"删除 {profile.display_name}？已保存的系统凭据不会自动删除。"):
            return
        self.model_profiles = [item for item in self.model_profiles if item.id != profile.id]
        selected = self.model_profiles[0].id
        self.rebuild_model_combos(selected)
        self.load_profile(selected)
        self.model_dirty = True
        self.status("模型已移除，保存设置后生效")

    def fallback_toggled(self, checked):
        self.fallback_model.setVisible(checked and self.fallback_model.count() > 0)
        self.mark_model_dirty()

    def refresh_request_models(self):
        selected = self.request_model.currentData()
        available = {profile.id for profile in self.config.profiles}
        if selected not in available:
            selected = self.config.default_model_id
        self.request_model.clear()
        for profile in self.config.profiles:
            name = "Mock · 本地演示" if profile.protocol == "Mock" else profile.model
            self.request_model.addItem(name, profile.id)
            self.request_model.setItemData(self.request_model.count() - 1, profile.display_name, Qt.ItemDataRole.ToolTipRole)
        index = self.request_model.findData(selected)
        self.request_model.setCurrentIndex(max(0, index))
        self.request_model.setEnabled(len(self.config.profiles) > 1)

    def selected_model_config(self):
        return self.config.for_model(self.request_model.currentData())

    def populate_settings(self):
        cfg = self.config
        self.model_profiles = [profile.model_copy(deep=True) for profile in cfg.profiles]
        self.rebuild_model_combos(cfg.default_model_id)
        self.load_profile(cfg.default_model_id)
        self.fallback_toggle.setChecked(cfg.fallback_enabled)
        index = self.fallback_model.findData(cfg.fallback_model_id)
        if index >= 0:
            previous = self.populating_models
            self.populating_models = True
            self.fallback_model.setCurrentIndex(index)
            self.populating_models = previous
        self.fallback_model.setVisible(cfg.fallback_enabled and self.fallback_model.count() > 0)
        self.refresh_request_models()
        self.hotkey_field.setText(cfg.hotkey)
        self.theme.setCurrentText(cfg.theme)
        self.top.setChecked(cfg.top)
        self.snap.setChecked(cfg.snap)
        self.redact.setChecked(cfg.redact)
        self.provider_badge.setText(cfg.protocol)
        self.update_screenshot_destination()
        self.model_dirty = False

    def model_values(self):
        try:
            edited = ModelProfile(
                id=self.editing_profile_id, protocol=self.protocol.currentText(),
                base_url=self.base_url.text(), model=self.model.text(),
                timeout=self.timeout.value(), vision=self.vision.isChecked(),
            )
            profiles = [edited if item.id == edited.id else item for item in self.model_profiles]
            if not any(item.id == edited.id for item in profiles):
                profiles.append(edited)
            default_id = self.default_model.currentData() or edited.id
            fallback_id = self.fallback_model.currentData() if self.fallback_toggle.isChecked() else ""
            return Config.model_validate({
                **self.config.model_dump(), "protocol": edited.protocol, "base_url": edited.base_url,
                "model": edited.model, "timeout": edited.timeout, "vision": edited.vision,
                "profiles": [item.model_dump() for item in profiles], "default_model_id": default_id,
                "fallback_enabled": self.fallback_toggle.isChecked(), "fallback_model_id": fallback_id or "",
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
            if model:
                self.request_model.setCurrentIndex(self.request_model.findData(config.default_model_id))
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
        "\n\n• 点击「分析并生成」会向所选在线模型发送聊天、草稿和本次勾选的联系人记忆。点击快捷改写只会发送当前一条回复。文本自动脱敏仅覆盖部分常见格式，截图请手动遮盖。"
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
