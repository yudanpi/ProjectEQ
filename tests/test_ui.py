import json
from unittest.mock import Mock

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton

from project_eq.capture import encode, map_region


def wait_for(predicate):
    for _ in range(250):
        if predicate():
            return
        QTest.qWait(10)
    assert predicate()


def test_mock_end_to_end(window, app, monkeypatch, tmp_path):
    window.contact.setText("测试联系人")
    window.example()
    window.analyze()
    wait_for(lambda: window.active_request is not None)
    wait_for(lambda: window.active_request is None)
    assert "Mock 演示" in window.result_context.text()
    assert window.store.list() == []
    edits = [item for item in window.findChildren(QPlainTextEdit) if item.accessibleName().startswith("回复建议")]
    assert len(edits) == 3
    edits[0].setPlainText("我改完的句子")
    first = edits[0].parentWidget()
    next(item for item in first.findChildren(QPushButton) if item.text() == "复制").click()
    assert app.clipboard().text() == "我改完的句子"

    monkeypatch.setattr("project_eq.app.edit_memory", lambda parent, data, locked: None)
    save = next(item for item in window.findChildren(QPushButton) if item.text() == "审核并保存")
    save.click()
    assert window.store.list() == []
    monkeypatch.setattr("project_eq.app.edit_memory", lambda parent, data, locked:
                        (data["contact"], data["category"], data["content"]))
    save.click()
    wait_for(lambda: window.memory_list.count() == 1)
    path = tmp_path / "export.json"
    monkeypatch.setattr("project_eq.app.QFileDialog.getSaveFileName", lambda *args: (str(path), "JSON"))
    window.export_memory()
    wait_for(lambda: path.exists() and not window.callbacks)
    assert json.loads(path.read_text())[0]["contact"] == "测试联系人"

    window.clear_session()
    assert not window.transcript.toPlainText()
    assert not window.preview_panel.isVisible()
    assert window.results.count() == 0
    assert window.memory_list.count() == 1


def test_cancel_and_no_stale_result(window):
    window.example()
    window.analyze()
    wait_for(lambda: window.active_request is not None)
    window.cancel_request()
    wait_for(lambda: not window.tasks.pending)
    assert window.results.count() == 0
    assert window.status_label.text() == "已取消生成"


def test_consent_prevents_real_dispatch(window, monkeypatch):
    window.config = window.config.model_copy(update={"protocol": "Responses"})
    window.transcript.setPlainText("对方：13800138000")
    send = Mock()
    authorize = Mock(return_value=False)
    monkeypatch.setattr(window, "start_request", send)
    monkeypatch.setattr("project_eq.app.approve", authorize)
    window.analyze()
    wait_for(lambda: authorize.called)
    send.assert_not_called()
    assert "[手机号]" in authorize.call_args.args[-1]
    assert "13800138000" not in authorize.call_args.args[-1]

    authorize.return_value = True
    window.analyze()
    wait_for(lambda: send.called)
    assert authorize.call_args.args[-1] == send.call_args.args[2]


def test_image_mask_dpi_and_mock_vision(window):
    assert map_region(QRect(3, 3, 2, 2), QSize(6, 6), QSize(9, 9)) == QRect(4, 4, 4, 4)
    image = QImage(160, 100, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    window.set_image(image)
    QTest.qWait(30)
    preview = window.preview
    rect = preview.area
    QTest.mousePress(preview, Qt.MouseButton.LeftButton, pos=rect.center() - QPoint(10, 10))
    QTest.mouseRelease(preview, Qt.MouseButton.LeftButton, pos=rect.center() + QPoint(10, 10))
    png = encode(preview.image)
    masked = QImage.fromData(png)
    assert masked.pixelColor(80, 50) == QColor("black")
    assert masked.pixelColor(0, 0) == QColor("white")
    window.recognize()
    wait_for(lambda: window.active_request is None)
    assert window.transcript.toPlainText().startswith("对方：")


def test_screenshot_consent_before_external_dispatch(window, monkeypatch):
    window.config = window.config.model_copy(update={"protocol": "Responses"})
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(QColor("black"))
    window.set_image(image)
    dispatch = Mock()
    monkeypatch.setattr(window, "start_request", dispatch)

    assert window.recognize_button.text() == "发送并识别"
    assert window.config.base_url in window.screenshot_destination.text()
    dispatch.assert_not_called()
    monkeypatch.setattr("project_eq.app.confirm", Mock(side_effect=AssertionError("Unexpected screenshot dialog")))
    window.recognize_button.click()
    approved = dispatch.call_args.kwargs["image"]
    assert approved.pixelColor(5, 5) == QColor("black")
    image.fill(QColor("white"))
    assert approved.pixelColor(5, 5) == QColor("black")


def test_usage_agreement_remembers_acceptance(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from project_eq.app import ensure_usage_agreement

    path = str(tmp_path / "preferences.ini")
    settings = QSettings(path, QSettings.Format.IniFormat)
    prompt = Mock(side_effect=[False, True])
    monkeypatch.setattr("project_eq.app.show_usage_agreement", prompt)

    assert not ensure_usage_agreement(settings)
    assert ensure_usage_agreement(settings)
    assert ensure_usage_agreement(QSettings(path, QSettings.Format.IniFormat))
    assert prompt.call_count == 2


def test_confirmation_dialog_defaults_to_cancel(window, app):
    from PySide6.QtCore import QTimer

    from project_eq.widgets import confirm

    observed = []

    def inspect(select):
        dialog = app.activeModalWidget()
        observed.append(dialog.defaultButton().text())
        next(button for button in dialog.buttons() if button.text() == select).click()

    QTimer.singleShot(0, lambda: inspect("取消"))
    assert not confirm(window, "授权", "摄取预览后才确认")
    QTimer.singleShot(0, lambda: inspect("确认"))
    assert confirm(window, "授权", "摄取预览后才确认")
    assert observed == ["取消", "取消"]


def test_drag_from_title_and_empty_header_when_native_move_is_unavailable(window, app, monkeypatch):
    native = Mock(return_value=False)
    monkeypatch.setattr(window.windowHandle(), "startSystemMove", native)
    window.config = window.config.model_copy(update={"snap": False})
    window.move(120, 100)
    QTest.qWait(20)
    handle = window.drag_region
    title = handle.findChild(QLabel, "title")
    for spot in (title.geometry().center(), QPoint(handle.width() - 24, handle.height() // 2)):
        displacement = QPoint(65, 37)
        previous = window.pos()
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=spot)
        QTest.mouseMove(handle, pos=spot + displacement)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=spot)
        assert window.pos() == previous + displacement
        assert handle.offset is None
    assert native.call_count == 2
    assert app.widgetAt(handle.mapToGlobal(title.geometry().center())) is handle
