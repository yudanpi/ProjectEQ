import json
from unittest.mock import Mock

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton

from project_eq.capture import encode, map_region
from project_eq.config import Config, ModelProfile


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


def test_reply_preferences_disclosure(window):
    assert window.draft_container.isHidden()
    window.draft_toggle.click()
    assert not window.draft_container.isHidden()
    assert window.draft_toggle.isChecked()

    window.set_draft_visible(False)
    window.mode.setCurrentText("自定义指令")
    assert not window.draft_container.isHidden()
    window.clear_session()
    assert window.draft_container.isHidden()
    assert not window.draft.toPlainText()


def test_quick_rewrite_changes_only_one_reply_and_can_be_undone(window, monkeypatch):
    from project_eq.replies import Rewrite
    from project_eq.service import run_request as original_run

    window.example()
    window.analyze()
    wait_for(lambda: window.results.count() > 0 and window.active_request is None)
    editors = [
        widget for widget in window.findChildren(QPlainTextEdit)
        if widget.accessibleName().startswith("回复建议")
    ]
    first = editors[0]
    first.setPlainText("因为今天时间不太合适，我们找个别的时间吧。")
    original = [editor.toPlainText() for editor in editors]
    requests = []

    async def rewrite_request(store, cfg, kind, data, mode, *args):
        if kind != "rewrite":
            return await original_run(store, cfg, kind, data, mode, *args)
        requests.append((json.loads(data), mode))
        return Rewrite(text="今天不太方便，改天吧。"), None, ""

    monkeypatch.setattr("project_eq.app.run_request", rewrite_request)
    buttons = first.parentWidget().findChildren(QPushButton)
    next(button for button in buttons if button.text() == "短一点").click()
    wait_for(lambda: window.active_request is None)
    assert requests == [({"当前回复": original[0]}, "短一点")]
    assert [editor.toPlainText() for editor in editors] == ["今天不太方便，改天吧。", *original[1:]]
    next(button for button in buttons if button.text() == "撤销").click()
    assert [editor.toPlainText() for editor in editors] == original


def test_rewrite_dispatches_directly_and_protects_manual_edits(window, monkeypatch):
    from project_eq.replies import Rewrite

    cfg = Config(protocol="Responses", model="test-model")
    editor = QPlainTextEdit("电话是 13800138000", window)
    submit = Mock()
    start = window.start_request
    dispatch = Mock(wraps=start)
    submit.return_value = 77
    monkeypatch.setattr(window, "start_request", dispatch)
    monkeypatch.setattr(window, "submit", submit)

    window.rewrite_reply(editor, cfg, "更直接")
    submit.assert_called_once()
    assert json.loads(dispatch.call_args.args[2]) == {"当前回复": "电话是 [手机号]"}
    editor.setPlainText("改写等待期间手动编辑")
    submit.call_args.args[1]((Rewrite(text="不要覆盖"), None, ""))
    assert editor.toPlainText() == "改写等待期间手动编辑"
    assert window.active_request is None


def test_multiple_models_default_and_single_request_override(window):
    primary = window.config.model_profile()
    secondary = ModelProfile(id="secondary", protocol="Mock", model="secondary-mock")
    window.config = Config.model_validate({
        **window.config.model_dump(), "profiles": [primary.model_dump(), secondary.model_dump()],
        "default_model_id": primary.id,
    })
    window.populate_settings()
    assert window.request_model.count() == 2
    assert window.request_model.isEnabled()

    window.request_model.setCurrentIndex(window.request_model.findData("secondary"))
    assert window.selected_model_config().model == "secondary-mock"
    assert window.config.default_model_id == primary.id

    window.default_model.setCurrentIndex(window.default_model.findData("secondary"))
    values = window.model_values()
    assert values.default_model_id == "secondary"
    assert values.model == "secondary-mock"
    assert len(values.profiles) == 2


def test_usage_summary_aggregates_all_models(window):
    window.render_usage([
        {"model": "a", "endpoint": "https://a.test", "input": 1000, "output": 20},
        {"model": "b", "endpoint": "https://b.test", "input": 2000, "output": 30},
    ])
    assert window.usage_values["input"].text() == "3,000"
    assert window.usage_values["output"].text() == "50"
    assert window.usage_values["total"].text() == "3,050"


def test_fallback_uses_backup_and_reports_actual_model(window, monkeypatch):
    from project_eq.service import run_request as real_run_request

    primary = ModelProfile(
        id="primary", protocol="Responses", base_url="https://primary.test/v1", model="primary-model",
    )
    backup = ModelProfile(id="backup", protocol="Mock", model="backup-model")
    window.config = Config.model_validate({
        **window.config.model_dump(), "profiles": [primary.model_dump(), backup.model_dump()],
        "default_model_id": "primary", "fallback_enabled": True, "fallback_model_id": "backup",
    })
    window.populate_settings()
    calls = []

    async def fake_run(store, config, kind, data, mode, image, progress, candidate_key=""):
        calls.append(config.model)
        if config.protocol == "Responses":
            raise TimeoutError()
        return await real_run_request(store, config, kind, data, mode, image, progress, candidate_key)

    monkeypatch.setattr("project_eq.app.run_request", fake_run)
    assert window.fallback_for(window.config, "analyze") is not None
    window.start_request(window.config, "analyze", "{}", "自然回复")
    for _ in range(250):
        if "已从 primary-model 切换" in window.result_context.text():
            break
        QTest.qWait(10)
    assert "已从 primary-model 切换" in window.result_context.text(), (
        calls, window.status_label.text(), window.result_context.text(),
    )
    assert calls == ["primary-model", "backup-model"]
    assert "backup-model" in window.result_context.text()


def test_external_fallback_uses_inline_action(window, monkeypatch, app):
    primary = ModelProfile(
        id="primary", protocol="Responses", base_url="https://primary.test/v1", model="primary-model",
    )
    backup = ModelProfile(
        id="backup", protocol="Responses", base_url="https://backup.test/v1", model="backup-model",
    )
    window.config = Config.model_validate({
        **window.config.model_dump(), "profiles": [primary.model_dump(), backup.model_dump()],
        "default_model_id": "primary", "fallback_enabled": True, "fallback_model_id": "backup",
    })
    window.populate_settings()
    calls = []
    async def fail_primary(store, cfg, kind, data, *args):
        calls.append((cfg.model, data))
        raise TimeoutError()

    monkeypatch.setattr("project_eq.app.run_request", fail_primary)
    assert window.fallback_for(window.config, "analyze") is not None
    window.start_request(window.config, "analyze", "private payload", "自然回复")
    wait_for(lambda: window.fallback_panel.isVisible())
    assert app.activeModalWidget() is None
    assert "https://backup.test/v1" in window.fallback_note.text()
    assert calls == [("primary-model", "private payload")]
    window.fallback_cancel.click()
    assert window.status_label.text() == "已取消备用模型发送"
    assert window.fallback_panel.isHidden()

    window.start_request(window.config, "analyze", "private payload", "自然回复")
    wait_for(lambda: window.fallback_panel.isVisible())
    window.fallback_send.click()
    wait_for(lambda: window.active_request is None)
    assert calls[-1] == ("backup-model", "private payload")


def test_cancel_and_no_stale_result(window):
    window.example()
    window.analyze()
    wait_for(lambda: window.active_request is not None)
    window.cancel_request()
    wait_for(lambda: not window.tasks.pending)
    assert window.results.count() == 0
    assert window.status_label.text() == "已取消生成"


def test_analysis_dispatches_redacted_data_directly(window, monkeypatch):
    window.config = window.config.model_copy(update={"protocol": "Responses"})
    window.transcript.setPlainText("对方：13800138000")
    send = Mock()
    monkeypatch.setattr(window, "start_request", send)
    window.analyze()
    wait_for(lambda: send.called)
    assert "[手机号]" in send.call_args.args[2]
    assert "13800138000" not in send.call_args.args[2]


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
