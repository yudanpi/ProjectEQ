from ctypes.wintypes import MSG

from PySide6.QtCore import QAbstractNativeEventFilter

from .windows import parse_hotkey


class Hotkey(QAbstractNativeEventFilter):
    IDS = (0x4251, 0x4252)

    def __init__(self, desktop, callback):
        super().__init__()
        self.desktop = desktop
        self.callback = callback
        self.active_id = None
        self.hwnd = None
        self.codes = None

    def nativeEventFilter(self, event_type, message):
        if self.active_id is not None and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            event = MSG.from_address(int(message))
            if event.message == 0x0312 and event.wParam == self.active_id:
                self.callback()
                return True, 0
        return False, 0

    def set(self, handle, value):
        codes = parse_hotkey(value)
        if not self.desktop.available or (self.hwnd, self.codes) == (handle, codes):
            return
        new_id = self.IDS[1] if self.active_id == self.IDS[0] else self.IDS[0]
        if not self.desktop.register(handle, new_id, *codes):
            raise ValueError("快捷键注册失败，该组合可能已被占用")
        self.close()
        self.active_id, self.hwnd, self.codes = new_id, handle, codes

    def close(self):
        if self.active_id is not None:
            self.desktop.unregister(self.hwnd, self.active_id)
            self.active_id = self.hwnd = self.codes = None
