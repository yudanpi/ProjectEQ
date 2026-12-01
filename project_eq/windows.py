import ctypes as C
import re
import sys
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import PureWindowsPath


def api(library, name, result, *args):
    function = getattr(library, name)
    function.argtypes = args
    function.restype = result
    return function


@dataclass(frozen=True)
class Target:
    hwnd: int
    executable: str

    @property
    def app(self):
        return {
            "wechat.exe": "微信", "weixin.exe": "微信",
            "qq.exe": "QQ", "tim.exe": "TIM", "wxwork.exe": "企业微信",
        }.get(self.executable.casefold(), "")


class Desktop:
    def __init__(self):
        self.available = sys.platform == "win32"
        if not self.available:
            return
        user = C.WinDLL("user32", use_last_error=True)
        kernel = C.WinDLL("kernel32", use_last_error=True)
        self.foreground = api(user, "GetForegroundWindow", W.HWND)
        self.pid = api(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
        self.open_process = api(kernel, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        self.path = api(kernel, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))
        self.close = api(kernel, "CloseHandle", W.BOOL, W.HANDLE)
        self.register = api(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
        self.unregister = api(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)
        self.send_input = api(user, "SendInput", W.UINT, W.UINT, C.POINTER(Input), C.c_int)
        self.key_state = api(user, "GetAsyncKeyState", C.c_short, C.c_int)

    def active(self):
        if not self.available:
            return None
        handle = self.foreground()
        pid = W.DWORD()
        if not handle or not self.pid(handle, C.byref(pid)):
            return None
        process = self.open_process(0x1000, False, pid)
        name = ""
        if process:
            try:
                buffer = C.create_unicode_buffer(2048)
                length = W.DWORD(len(buffer))
                if self.path(process, 0, buffer, C.byref(length)):
                    name = PureWindowsPath(buffer.value).name
            finally:
                self.close(process)
        return Target(handle, name)

    def paste(self, target, text):
        from PySide6.QtWidgets import QApplication

        if not self.available or not target or not target.app or self.active() != target:
            raise ValueError("焦点已离开原聊天窗口，已取消填入")
        if any(self.key_state(code) & 0x8000 for code in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
            raise ValueError("请松开修饰键后重试")
        if QApplication.clipboard().text() != text:
            raise ValueError("剪贴板已改变，已取消填入")
        events = (Input * 4)(*(Input(type=1, keyboard=Keyboard(key, 0, flags, 0, 0))
                               for key, flags in ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2))))
        if self.active() != target:
            raise ValueError("目标窗口已变化，已取消填入")
        if self.send_input(len(events), events, C.sizeof(Input)) != len(events):
            raise ValueError("Windows 未完成粘贴，请手动粘贴")

    def blur(self, hwnd, enabled):
        if not self.available:
            return False
        dwm = C.WinDLL("dwmapi")
        blur = api(dwm, "DwmSetWindowAttribute", C.c_long, W.HWND, W.DWORD, C.c_void_p, W.DWORD)
        corner = C.c_int(2)
        blur(hwnd, 33, C.byref(corner), C.sizeof(corner))
        backdrop = C.c_int(3 if enabled else 1)
        result = blur(hwnd, 38, C.byref(backdrop), C.sizeof(backdrop))
        if result != 0 or not enabled:
            return False
        extend = api(dwm, "DwmExtendFrameIntoClientArea", C.c_long, W.HWND, C.POINTER(C.c_int))
        margins = (C.c_int * 4)(-1, -1, -1, -1)
        return extend(hwnd, margins) == 0


class Keyboard(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class Mouse(C.Structure):
    _fields_ = [("x", W.LONG), ("y", W.LONG), ("data", W.DWORD),
                ("flags", W.DWORD), ("time", W.DWORD), ("extra", C.c_size_t)]


class InputData(C.Union):
    _fields_ = [("keyboard", Keyboard), ("mouse", Mouse)]


class Input(C.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", W.DWORD), ("data", InputData)]


def parse_hotkey(value):
    parts = [part.strip().upper() for part in value.split("+")]
    keys = {"ALT": 1, "CTRL": 2, "SHIFT": 4, "WIN": 8}
    modifiers, key = parts[:-1], parts[-1]
    if not modifiers or len(set(modifiers)) != len(modifiers) or any(item not in keys for item in modifiers):
        raise ValueError("快捷键需要一个或多个 Ctrl、Alt、Shift、Win 修饰键")
    if re.fullmatch(r"[A-Z0-9]", key):
        code = ord(key)
    elif re.fullmatch(r"F(?:[1-9]|1[0-9]|2[0-4])", key) and key != "F12":
        code = 0x6F + int(key[1:])
    else:
        raise ValueError("主键须为字母、数字或 F1–F24（F12 除外）")
    return sum(keys[item] for item in modifiers) | 0x4000, code
