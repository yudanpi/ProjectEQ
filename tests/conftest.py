import os

import pytest
from PySide6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication(["pytest"])


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest

    from project_eq.app import Window
    from project_eq.windows import Desktop

    desktop = Desktop.__new__(Desktop)
    desktop.available = False
    monkeypatch.setattr('project_eq.app.Desktop', lambda: desktop)
    widget = Window(tmp_path / "test.sqlite3")
    for _ in range(150):
        if hasattr(widget, "store"):
            break
        QTest.qWait(10)
    assert hasattr(widget, "store")
    yield widget
    app.removeNativeEventFilter(widget.hotkey)
    widget.cancel_request()
    widget.tasks.close()
    widget.tasks.worker.join(2)
    widget.quitting = True
    widget.close()
    widget.deleteLater()
    app.processEvents()
