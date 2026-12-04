import asyncio
import base64
import json
from collections.abc import Callable
from typing import Protocol

import httpx
from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from pydantic import BaseModel

from .analysis import Transcript
from .config import Config
from .replies import REWRITE_GUIDANCE, Result, Rewrite


class Provider(Protocol):
    async def run(self, instruction: str, data: str, schema: type[BaseModel] | None,
                  image: bytes | None, progress: Callable[[str | None], None]):
        ...


class OpenAIProvider:
    def __init__(self, config: Config, key: str):
        if not key:
            raise ValueError("请在模型配置中保存 API Key")
        self.config = config
        self.key = key

    async def run(self, instruction, data, schema=None, image=None, progress=lambda _: None):
        if schema:
            instruction += "\n只返回合法 JSON 对象，遵循此 JSON Schema：\n"
            instruction += json.dumps(schema.model_json_schema(), ensure_ascii=False)
        image_url = "data:image/png;base64," + base64.b64encode(image).decode() if image else None
        async with asyncio.timeout(self.config.timeout):
            http = httpx.AsyncClient(follow_redirects=False, trust_env=False)
            async with AsyncOpenAI(
                api_key=self.key, base_url=self.config.base_url, timeout=self.config.timeout,
                max_retries=0, http_client=http,
            ) as client:
                for attempt in range(2):
                    try:
                        if self.config.protocol == "Responses":
                            raw, usage = await self.responses(client, instruction, data, image_url, progress)
                        else:
                            raw, usage = await self.chat(client, instruction, data, image_url, progress)
                        break
                    except (APIConnectionError, APIStatusError) as error:
                        if attempt or (isinstance(error, APIStatusError) and error.status_code not in {408, 429, 500, 502, 503, 504}):
                            raise
                        progress(None)
                        await asyncio.sleep(0.6)
        raw = raw.strip()
        if schema:
            if raw.startswith("```") and raw.endswith("```"):
                raw = raw.partition("\n")[2][:-3].strip()
            return schema.model_validate_json(raw), usage
        if not raw:
            raise ValueError("模型返回空结果")
        return raw, usage

    async def responses(self, client, instruction, data, image_url, progress):
        parts = [{"type": "input_text", "text": data}]
        if image_url:
            parts.append({"type": "input_image", "image_url": image_url, "detail": "high"})
        chunks = []
        usage = None
        completed = False
        stream = await client.responses.create(
            model=self.config.model, instructions=instruction, store=False, stream=True,
            input=[{"role": "user", "content": parts}],
        )
        async with stream:
            async for event in stream:
                if event.type == "response.output_text.delta":
                    chunks.append(event.delta)
                    progress(event.delta)
                elif event.type == "response.completed":
                    completed = True
                    reported = event.response.usage
                    if reported:
                        usage = (reported.input_tokens, reported.output_tokens)
                elif event.type in {"response.failed", "response.incomplete", "error"}:
                    raise ValueError("模型未完成生成")
        if not completed:
            raise ValueError("模型连接提前中断")
        return "".join(chunks), usage

    async def chat(self, client, instruction, data, image_url, progress):
        parts = [{"type": "text", "text": data}]
        if image_url:
            parts.append({"type": "image_url", "image_url": {"url": image_url}})
        messages = [
            {"role": "system", "content": instruction},
            {"role": "user", "content": parts if image_url else data},
        ]
        options = {"model": self.config.model, "messages": messages, "stream": True}
        try:
            stream = await client.chat.completions.create(**options, stream_options={"include_usage": True})
        except APIStatusError as error:
            if error.status_code not in {400, 422}:
                raise
            stream = await client.chat.completions.create(**options)
        chunks = []
        usage = None
        finish = None
        async with stream:
            async for event in stream:
                if event.usage:
                    usage = (event.usage.prompt_tokens, event.usage.completion_tokens)
                for choice in event.choices:
                    if choice.index != 0:
                        continue
                    if choice.finish_reason:
                        finish = choice.finish_reason
                    if choice.delta.content:
                        chunks.append(choice.delta.content)
                        progress(choice.delta.content)
        if finish != "stop":
            raise ValueError("模型未完整返回结果")
        return "".join(chunks), usage


class MockProvider:
    async def run(self, instruction, data, schema=None, image=None, progress=lambda _: None):
        if schema is Transcript:
            result = Transcript(messages=[
                {"speaker": "对方", "text": "今天有点烦，不太想说。"},
                {"speaker": "我", "text": "行，那我过会儿再找你。"},
            ])
        elif schema is Result:
            from .replies import MODES
            alternatives = {
                "理性分析": ("现在方便说说你最卡在哪吗？", "我可以帮你梳理一下，你想从哪说起？", "先放一会儿，等想聊了我们一起理。"),
                "幽默回复": ("那我先开启静音陪伴模式。", "我先在这儿蹲着，你想聊了戳我。", "先歇会儿，要不要换个轻松的话题？"),
                "矛盾化解": ("我刚才可能理解偏了，咱们慢慢说。", "我想弄明白你在意的是哪句话。", "要不先缓一会儿，等咱俩都自在点再说？"),
                "主动关心": ("今天还好吗？有空回我就行。", "要不要我晚点再来问问你？", "有什么我现在能搭把手的？"),
                "情绪安慰": ("听着就挺累的，你想说我就听。", "先缓一缓，我陪你待会儿。", "如果你想一个人待会儿也行，我晚点找你。"),
            }
            mode = next((name for name in MODES if f"回复模式：{name}。" in instruction), MODES[0])
            default = ("行，你想说的时候我在。", "要不要我晚点再找你？", "有啥我现在能帮你做的吗？")
            messages = alternatives.get(mode, default)
            if mode == "措辞润色":
                draft = json.loads(data).get("用户草稿或指令", "").strip()
                messages = (draft, f"我的意思是，{draft}", f"我想跟你说的是，{draft}") if draft else default
            result = Result(
                analysis={"emotions": ["演示：可能疲惫，也可能只是暂时不方便聊。"], "needs": ["演示：可先给空间，再询问需要安慰、帮助或陪伴。"], "facts": ["演示结果为示例数据。"], "hypotheses": ["可能想暂停对话，也可能想有人安静地陪着。"], "unknowns": ["原因和希望何时继续聊。"], "misunderstandings": ["一句短回复可能只是节省精力，也可能表达了希望独处。"]},
                replies=[
                    {"title": "先回应", "text": messages[0], "fit": "希望先回应对方时", "risk": "语气太短可能显得冷淡"},
                    {"title": "留个选项", "text": messages[1], "fit": "需要确认对方偏好时", "risk": "对方暂时不想回答时，可以等一会儿"},
                    {"title": "给个行动", "text": messages[2], "fit": "适合有具体下一步时", "risk": "对方可能只想聊聊"},
                ],
                memories=[{"category": "自定义规则", "content": "演示条目：对方暂时不想聊时，先留出空间。"}],
            )
        elif schema is Rewrite:
            text = json.loads(data)["当前回复"]
            rules = {
                "短一点": (("我想跟你说的是，", ""), ("我只是想说，", ""), ("的时候", "时")),
                "更口语": (("倘若", "要是"), ("如果你愿意的话", "你愿意的话"), ("稍后", "晚点")),
                "更直接": (("我想跟你说的是，", ""), ("我是想说，", ""), ("我想问一下，", "")),
            }
            for mode, guidance in REWRITE_GUIDANCE.items():
                if guidance in instruction:
                    for old, new in rules[mode]:
                        text = text.replace(old, new)
                    break
            result = Rewrite(text=text.strip() or json.loads(data)["当前回复"])
        else:
            result = "Mock 已连接"
        rendered = result.model_dump_json(indent=2) if isinstance(result, BaseModel) else result
        for start in range(0, len(rendered), 240):
            await asyncio.sleep(0.04)
            progress(rendered[start:start + 240])
        return result, None
