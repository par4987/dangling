import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from dangling.llm import SubQClient, SubQError, Usage


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers["Content-Length"])
        self.server.last_body = json.loads(self.rfile.read(length))  # type: ignore[attr-defined]
        self.server.last_auth = self.headers.get("Authorization")  # type: ignore[attr-defined]
        payload = {
            "model": "subq-savant-1.4",
            "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": 8},
            },
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


class LlmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_chat_roundtrip_sends_documented_fields(self) -> None:
        client = SubQClient(
            api_key="test-key", base_url=self.base_url, model="subq-savant-1.4", max_retries=0
        )
        result = client.chat(
            [{"role": "user", "content": "hello"}],
            response_format={"type": "json_schema"},
            reasoning_effort="max",
            max_tokens=100,
            cache_key="abc",
        )
        self.assertEqual(result.content, "hi")
        self.assertEqual(result.usage.cached_tokens, 8)
        self.assertEqual(result.usage.prompt_tokens, 10)
        body = self.server.last_body  # type: ignore[attr-defined]
        self.assertEqual(body["reasoning_effort"], "max")
        self.assertEqual(body["prompt_cache_key"], "abc")
        self.assertEqual(body["max_tokens"], 100)
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertEqual(self.server.last_auth, "Bearer test-key")  # type: ignore[attr-defined]

    def test_missing_api_key_raises(self) -> None:
        with mock.patch.dict(os.environ, {"SUBQ_API_KEY": ""}):
            with self.assertRaises(SubQError):
                SubQClient()

    def test_usage_cost(self) -> None:
        self.assertAlmostEqual(
            Usage(prompt_tokens=1_000_000, completion_tokens=1_000_000).cost_usd(), 0.6
        )
        self.assertAlmostEqual(
            Usage(prompt_tokens=1_000_000, cached_tokens=1_000_000).cost_usd(), 0.01
        )
        self.assertAlmostEqual(
            Usage(prompt_tokens=1_000_000, cached_tokens=1_000_000, completion_tokens=1_000_000).cost_usd(),
            0.51,
        )


if __name__ == "__main__":
    unittest.main()
