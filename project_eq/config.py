import sys
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_URL = "https://api.openai.com/v1"


def valid_protocol(value):
    if value not in {"Mock", "Responses", "Chat Completions"}:
        raise ValueError("未知接口类型")
    return value


def valid_url(value):
    value = value.strip().rstrip("/")
    url = urlsplit(value)
    if (url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
    )) or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Base URL 须为 HTTPS，HTTP 仅限本机回环地址")
    return value


def valid_model(value):
    if not value.strip():
        raise ValueError("模型不能为空")
    return value.strip()


class ModelProfile(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    protocol: str = "Responses"
    base_url: str = DEFAULT_URL
    model: str = "gpt-4.1-mini"
    timeout: int = Field(default=45, ge=5, le=240)
    vision: bool = True

    @field_validator("protocol")
    @classmethod
    def check_protocol(cls, value):
        return valid_protocol(value)

    @field_validator("base_url")
    @classmethod
    def check_url(cls, value):
        return valid_url(value)

    @field_validator("model")
    @classmethod
    def check_model(cls, value):
        return valid_model(value)

    @property
    def host(self):
        return urlsplit(self.base_url).hostname or self.base_url

    @property
    def display_name(self):
        return "Mock · 本地演示" if self.protocol == "Mock" else f"{self.model} · {self.host}"


class Config(BaseModel):
    protocol: str = "Mock"
    base_url: str = DEFAULT_URL
    model: str = "gpt-4.1-mini"
    timeout: int = Field(default=45, ge=5, le=240)
    vision: bool = True
    theme: str = "跟随系统"
    hotkey: str = "Ctrl+Alt+G"
    top: bool = True
    snap: bool = True
    redact: bool = True
    profiles: list[ModelProfile] = Field(default_factory=list)
    default_model_id: str = "default"
    fallback_enabled: bool = False
    fallback_model_id: str = ""

    @field_validator("protocol")
    @classmethod
    def check_protocol(cls, value):
        return valid_protocol(value)

    @field_validator("base_url")
    @classmethod
    def check_url(cls, value):
        return valid_url(value)

    @field_validator("model")
    @classmethod
    def check_model(cls, value):
        return valid_model(value)

    @model_validator(mode="after")
    def migrate_and_sync_models(self):
        profiles = list(self.profiles)
        if not profiles:
            profiles = [ModelProfile(
                id=self.default_model_id or "default", protocol=self.protocol,
                base_url=self.base_url, model=self.model, timeout=self.timeout, vision=self.vision,
            )]
        default = next((item for item in profiles if item.id == self.default_model_id), profiles[0])
        self.profiles = profiles
        self.default_model_id = default.id
        self.protocol = default.protocol
        self.base_url = default.base_url
        self.model = default.model
        self.timeout = default.timeout
        self.vision = default.vision
        fallback = next((item for item in profiles if item.id == self.fallback_model_id), None)
        if len(profiles) < 2 or fallback is None or fallback.id == default.id:
            self.fallback_enabled = False
            self.fallback_model_id = ""
        return self

    def model_profile(self, profile_id=""):
        profile_id = profile_id or self.default_model_id
        profile = next((item for item in self.profiles if item.id == profile_id), None)
        if profile:
            return profile
        return ModelProfile(
            id=self.default_model_id, protocol=self.protocol, base_url=self.base_url,
            model=self.model, timeout=self.timeout, vision=self.vision,
        )

    def for_model(self, profile_id=""):
        if not profile_id or profile_id == self.default_model_id:
            return self
        profile = self.model_profile(profile_id)
        return self.model_copy(update={
            "protocol": profile.protocol, "base_url": profile.base_url, "model": profile.model,
            "timeout": profile.timeout, "vision": profile.vision,
        })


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
