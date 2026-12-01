import sys
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

DEFAULT_URL = "https://api.openai.com/v1"


class Config(BaseModel):
    protocol: str = "Mock"
    base_url: str = DEFAULT_URL
    model: str = "gpt-4.1-mini"
    timeout: int = Field(default=45, ge=5, le=240)
    theme: str = "跟随系统"
    hotkey: str = "Ctrl+Alt+G"
    top: bool = True
    snap: bool = True
    redact: bool = True

    @field_validator("protocol")
    @classmethod
    def check_protocol(cls, value):
        if value not in {"Mock", "Responses", "Chat Completions"}:
            raise ValueError("未知接口类型")
        return value

    @field_validator("base_url")
    @classmethod
    def check_url(cls, value):
        value = value.strip().rstrip("/")
        url = urlsplit(value)
        if (url.scheme != "https" and not (
            url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
        )) or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Base URL 须为 HTTPS，HTTP 仅限本机回环地址")
        return value

    @field_validator("model")
    @classmethod
    def check_model(cls, value):
        if not value.strip():
            raise ValueError("模型不能为空")
        return value.strip()


class Credentials:
    @staticmethod
    def backend():
        if sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring
            return WinVaultKeyring()
        import keyring
        backend = keyring.get_keyring()
        if type(backend).__module__.startswith(("keyring.backends.SecretService", "keyring.backends.macOS")):
            return backend
        raise RuntimeError("当前系统没有可用的安全凭据存储")

    @classmethod
    def read(cls, url):
        return cls.backend().get_password("Project EQ", url) or ""

    @classmethod
    def save(cls, url, secret):
        cls.backend().set_password("Project EQ", url, secret)

    @classmethod
    def remove(cls, url):
        backend = cls.backend()
        if backend.get_password("Project EQ", url):
            backend.delete_password("Project EQ", url)
