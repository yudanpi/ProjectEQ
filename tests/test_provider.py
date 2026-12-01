import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from project_eq.analysis import Transcript
from project_eq.config import Config
from project_eq.provider import OpenAIProvider


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.records.append((self.path, self.headers.get("Authorization"), payload))
            status, objects = self.server.responses.pop(0)
            self.send_response(status)
            self.send_header("Content-Type", "text/event-stream" if status == 200 else "application/json")
            self.end_headers()
            if status != 200:
                self.wfile.write(b'{"error":{"message":"simulated failure"}}')
                return
            for event in objects:
                if event.get("type"):
                    self.wfile.write(f'event: {event["type"]}\n'.encode())
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *args):
            return

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as instance:
        instance.responses = []
        instance.records = []
        instance.url = f"http://127.0.0.1:{instance.server_port}/v1"
        worker = threading.Thread(target=instance.serve_forever, daemon=True)
        worker.start()
        try:
            yield instance
        finally:
            instance.shutdown()
            worker.join()


def test_responses_stream_vision_payload_and_usage(server):
    raw = '{"messages":[{"speaker":"对方","text":"你好"}]}'
    server.responses = [(200, [
        {"type": "response.output_text.delta", "delta": raw[:14], "item_id": "item", "output_index": 0, "content_index": 0, "sequence_number": 1, "logprobs": []},
        {"type": "response.output_text.delta", "delta": raw[14:], "item_id": "item", "output_index": 0, "content_index": 0, "sequence_number": 2, "logprobs": []},
        {"type": "response.completed", "sequence_number": 3, "response": {
            "id": "resp_mock", "object": "response", "status": "completed", "output": [],
            "usage": {"input_tokens": 110, "output_tokens": 22, "total_tokens": 132,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
        }},
    ])]
    config = Config(protocol="Responses", base_url=server.url)
    chunks = []
    result, usage = asyncio.run(OpenAIProvider(config, "local-test").run("extract", "visible crop", Transcript, b"test-image", chunks.append))
    assert result.messages[0].text == "你好"
    assert usage == (110, 22)
    assert "".join(chunks) == raw
    path, auth, payload = server.records[0]
    assert auth == "Bearer local-test"
    assert path == "/v1/responses"
    assert payload["store"] is False and payload["stream"] is True
    assert payload["input"][0]["content"][1]["image_url"].startswith("data:image/png;base64,")


def completion(text):
    common = {"id": "test", "object": "chat.completion.chunk", "created": 1, "model": "test"}
    return [
        {**common, "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]},
        {**common, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
    ]


def test_chat_retries_and_falls_back_when_stream_options_unsupported(server):
    server.responses = [(429, []), (400, []), (200, completion("OK"))]
    config = Config(protocol="Chat Completions", base_url=server.url)
    chunks = []
    result, usage = asyncio.run(OpenAIProvider(config, "local-test").run("test", "hello", progress=chunks.append))
    assert result == "OK"
    assert usage is None
    assert chunks == [None, "OK"]
    assert [entry[0] for entry in server.records] == ["/v1/chat/completions"] * 3
    assert "stream_options" in server.records[1][2]
    assert "stream_options" not in server.records[2][2]


def test_partial_chat_stream_fails(server):
    server.responses = [(200, completion("partial")[:1])]
    config = Config(protocol="Chat Completions", base_url=server.url)
    with pytest.raises(ValueError, match="未完整返回"):
        asyncio.run(OpenAIProvider(config, "local-test").run("test", "hello"))


def test_total_timeout_covers_retry(server):
    server.responses = [(429, [])]
    config = Config(protocol="Chat Completions", base_url=server.url).model_copy(update={"timeout": 0.3})
    with pytest.raises(TimeoutError):
        asyncio.run(OpenAIProvider(config, "local-test").run("test", "hello"))
    assert len(server.records) == 1
