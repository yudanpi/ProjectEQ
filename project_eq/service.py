import asyncio
import json
import sqlite3

from openai import APIConnectionError, APIStatusError

from .analysis import VISION_PROMPT, Transcript
from .config import Credentials
from .privacy import redact
from .provider import MockProvider, OpenAIProvider
from .replies import Result, Rewrite, instructions, rewrite_instructions


def prepare_request(store, config, contact, transcript, draft, include_memory):
    memories = []
    if include_memory and contact:
        memories = [
            {"分类": item["category"], "内容": item["content"]}
            for item in store.list(contact)
        ]
    data = {"聊天原文": transcript, "用户草稿或指令": draft, "已确认记忆": memories}
    return _serialize(data, config.redact)


def _serialize(data, enabled):
    if enabled:
        data["聊天原文"] = redact(data["聊天原文"])
        data["用户草稿或指令"] = redact(data["用户草稿或指令"])
        for item in data["已确认记忆"]:
            item["内容"] = redact(item["内容"])
    return json.dumps(data, ensure_ascii=False, indent=2)


def fallback_allowed(error):
    if isinstance(error, (TimeoutError, APIConnectionError)):
        return True
    return isinstance(error, APIStatusError) and error.status_code in {408, 429, 500, 502, 503, 504}


async def run_request(store, config, kind, data, mode, image, progress, candidate_key=""):
    if config.protocol == "Mock":
        provider = MockProvider()
    else:
        key = candidate_key or await asyncio.to_thread(Credentials.read, config.base_url)
        provider = OpenAIProvider(config, key)
    if kind == "vision":
        request = (VISION_PROMPT, "提取截图中的聊天内容。", Transcript)
    elif kind == "analyze":
        request = (instructions(mode), data, Result)
    elif kind == "rewrite":
        request = (rewrite_instructions(mode), data, Rewrite)
    elif kind == "test":
        request = ("只回复 OK。", "这是连接测试。", None)
    else:
        raise ValueError("未知请求")
    result, usage = await provider.run(*request, image=image, progress=progress)
    if usage:
        try:
            await asyncio.to_thread(store.add_usage, config.base_url, config.model, *usage)
        except (OSError, sqlite3.Error):
            return result, usage, "本次用量未能写入本地"
    return result, usage, ""
