import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from project_eq.analysis import Transcript, show_transcript
from project_eq.config import Config, ModelProfile
from project_eq.memory import Store
from project_eq.privacy import redact
from project_eq.provider import MockProvider
from project_eq.replies import MODES, Result, instructions
from project_eq.service import fallback_allowed, prepare_request, run_request


def test_redaction():
    assert redact(" +8613800138000 a@b.com 44010119990101001X 6222 0200 0000 0016 ") == (
        " [手机号] [邮箱] [证件号] [长号码] "
    )


def test_config_and_secret_fields(tmp_path):
    for url in ("http://provider.example/v1", "https://user:secret@example.org/", "https://host/v1?api_key=x"):
        with pytest.raises(ValidationError):
            Config(base_url=url)
    cfg = Config(base_url="http://127.0.0.1:1234/v1/", protocol="Responses")
    assert cfg.base_url.endswith("/v1")
    db = Store(tmp_path / "data.db")
    db.save_config(cfg)
    assert db.config() == cfg
    assert "api_key" not in db.config().model_dump()


def test_model_profiles_migrate_and_preserve_default_and_fallback():
    legacy = Config.model_validate({
        "protocol": "Responses", "base_url": "https://primary.test/v1", "model": "primary-model",
    })
    assert len(legacy.profiles) == 1
    assert legacy.default_model_id == "default"

    backup = ModelProfile(id="backup", protocol="Mock", model="backup-model")
    config = Config.model_validate({
        **legacy.model_dump(), "profiles": [legacy.profiles[0].model_dump(), backup.model_dump()],
        "default_model_id": "backup", "fallback_enabled": True, "fallback_model_id": "default",
    })
    assert config.protocol == "Mock"
    assert config.model == "backup-model"
    assert config.for_model("default").model == "primary-model"
    assert config.fallback_enabled
    assert fallback_allowed(TimeoutError())
    assert not fallback_allowed(ValueError("invalid response"))


def test_memory_crud_search_and_isolation(tmp_path):
    db = Store(tmp_path / "data.db")
    a = db.save("甲", "沟通习惯", "先说重点")
    db.save("乙", "关系背景", "同学")
    db.save("甲", "沟通禁忌", "别突然打电话", a)
    assert db.list(contact="甲", query="电话")[0]["id"] == a
    assert db.list(contact="乙", query="电话") == []
    with pytest.raises(ValueError):
        db.save("甲", "不存在", "test")
    db.delete(a)
    assert db.list("甲") == []
    db.clear()
    assert db.list() == []


def test_concurrent_usage(tmp_path):
    db = Store(tmp_path / "store.db")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: db.add_usage("endpoint", "model", 2, 3), range(42)))
    assert db.usage() == [{"endpoint": "endpoint", "model": "model", "input": 84, "output": 126}]


def test_preview_has_exact_redacted_payload_and_only_explicit_memory(tmp_path):
    db = Store(tmp_path / "db.sqlite3")
    db.save("甲", "情感需求", "邮箱 a@b.com")
    db.save("乙", "关系背景", "不要混入")
    payload = json.loads(prepare_request(db, Config(), "甲", "对方：13800138000", "短一点", True))
    assert payload == {"聊天原文": "对方：[手机号]", "用户草稿或指令": "短一点",
                       "已确认记忆": [{"分类": "情感需求", "内容": "邮箱 [邮箱]"}]}
    assert not json.loads(prepare_request(db, Config(), "甲", "原文", "", False))["已确认记忆"]


@pytest.mark.parametrize("mode", MODES)
def test_mock_modes_have_three_valid_editable_outputs(mode):
    async def run():
        chunks = []
        response, usage = await MockProvider().run(instructions(mode), '{"用户草稿或指令":"这是草稿"}', Result, progress=chunks.append)
        assert len({item.text for item in response.replies}) == 3
        assert all(item.fit and item.risk for item in response.replies)
        assert response == Result.model_validate_json("".join(chunks))
        assert usage is None
    asyncio.run(run())


def test_mock_vision_and_test_connection(tmp_path):
    async def run():
        store = Store(tmp_path / "db.sqlite3")
        cfg = Config()
        transcript, _, _ = await run_request(store, cfg, "vision", "", "", None, lambda _: None)
        assert isinstance(transcript, Transcript)
        assert show_transcript(transcript).splitlines()[0].startswith("对方：")
        assert (await run_request(store, cfg, "test", "", "", None, lambda _: None))[0] == "Mock 已连接"
        assert store.list() == store.usage() == []
    asyncio.run(run())


def test_credentials_route_to_backend_per_url(monkeypatch):
    from project_eq.config import Credentials

    class FakeBackend:
        def __init__(self):
            self.entries = {}

        def get_password(self, service, url):
            return self.entries.get((service, url))

        def set_password(self, service, url, secret):
            self.entries[service, url] = secret

        def delete_password(self, service, url):
            del self.entries[service, url]

    backend = FakeBackend()
    monkeypatch.setattr(Credentials, "backend", lambda: backend)
    Credentials.save("https://a.test/v1", "example-secret")
    assert Credentials.read("https://a.test/v1") == "example-secret"
    assert Credentials.read("https://b.test/v1") == ""
    Credentials.remove("https://a.test/v1")
    assert Credentials.read("https://a.test/v1") == ""
