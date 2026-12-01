import ctypes
from ctypes.wintypes import MSG
from unittest.mock import Mock

import pytest

from project_eq.hotkey import Hotkey
from project_eq.windows import Desktop, Input, Target, parse_hotkey


@pytest.mark.parametrize("value, expected", [
    ("Ctrl+Alt+G", (0x4003, ord("G"))), ("WIN+Shift+F24", (0x400C, 0x87)),
    ("Ctrl+A", (0x4002, ord("A"))),
])
def test_hotkey_parser(value, expected):
    assert parse_hotkey(value) == expected


@pytest.mark.parametrize("value", ["G", "Ctrl+Alt+", "Ctrl+Ctrl+G", "Ctrl+F12", "Ctrl+F25", "Ctrl+é"])
def test_hotkey_invalid(value):
    with pytest.raises(ValueError):
        parse_hotkey(value)


def test_native_event_and_hotkey_conflict():
    desktop = Mock(available=True)
    desktop.register.side_effect = [True, False, True]
    wake = Mock()
    hotkey = Hotkey(desktop, wake)
    hotkey.set(100, "Ctrl+Alt+G")
    previous = hotkey.active_id
    event = MSG()
    event.message = 0x0312
    event.wParam = previous
    assert hotkey.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(event)) == (True, 0)
    wake.assert_called_once()
    with pytest.raises(ValueError):
        hotkey.set(100, "Ctrl+Alt+T")
    assert hotkey.active_id == previous
    desktop.unregister.assert_not_called()
    hotkey.set(100, "Ctrl+Alt+T")
    desktop.unregister.assert_called_once_with(100, previous)
    assert hotkey.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(event)) == (False, 0)


def test_paste_only_ctrl_v_with_matching_focus_and_clipboard(app):
    desktop = Desktop.__new__(Desktop)
    desktop.available = True
    desktop.active = Mock(return_value=Target(42, "Weixin.exe"))
    desktop.key_state = Mock(return_value=0)

    def send(n, events, size):
        assert size == ctypes.sizeof(Input)
        assert [(event.keyboard.vk, event.keyboard.flags) for event in events] == [
            (0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2),
        ]
        return n

    desktop.send_input = Mock(side_effect=send)
    app.clipboard().setText("草稿\n第二行")
    desktop.paste(Target(42, "Weixin.exe"), "草稿\n第二行")
    desktop.send_input.assert_called_once()
    for target, text in [(Target(43, "Weixin.exe"), "草稿\n第二行"), (Target(42, "Weixin.exe"), "过时草稿"),
                         (Target(42, "browser.exe"), "草稿\n第二行")]:
        with pytest.raises(ValueError):
            desktop.paste(target, text)
    desktop.key_state.return_value = 0x8000
    with pytest.raises(ValueError):
        desktop.paste(Target(42, "Weixin.exe"), "草稿\n第二行")
    desktop.send_input.assert_called_once()


@pytest.mark.parametrize("exe, name", [("WeChat.exe", "微信"), ("Weixin.exe", "微信"),
                                      ("QQ.exe", "QQ"), ("TIM.exe", "TIM"), ("wxwork.exe", "企业微信"),
                                      ("unknown.exe", "")])
def test_desktop_app_detection(exe, name):
    assert Target(42, exe).app == name
