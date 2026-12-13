import json
import unittest

from dangling.analyze import ask, scan
from dangling.ingest import Document
from dangling.llm import ChatResult, Usage
from dangling.pack import pack_documents

PAYLOAD = {
    "findings": [
        {
            "kind": "contradiction",
            "severity": "high",
            "title": "Escrow Amount differs between documents",
            "detail": "US$5,000,000 in the Purchase Agreement, US$4,200,000 in the Escrow Agreement.",
            "referenced_name": "",
            "evidence": [
                {"file": "a.md", "location": "Section 2", "quote": 'the "Escrow Amount" of US$5,000,000'}
            ],
        }
    ],
    "summary": {"documents_reviewed": 1, "high": 1, "medium": 0, "low": 0, "notes": ""},
}


class FakeClient:
    def __init__(self, content: str):
        self.content = content
        self.calls: list[dict] = []

    def chat(self, messages, **kwargs) -> ChatResult:
        self.calls.append({"messages": messages, "kwargs": kwargs})
        return ChatResult(
            content=self.content,
            usage=Usage(prompt_tokens=1200, completion_tokens=80, cached_tokens=0),
            model="fake-model",
        )


class AnalyzeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.packed = pack_documents(
            [Document("a.md", "text", 'the "Escrow Amount" of US$5,000,000', 40)]
        )

    def test_scan_parses_and_fills_defaults(self) -> None:
        client = FakeClient(json.dumps(PAYLOAD))
        result = scan(client, self.packed)
        self.assertEqual(len(result.findings), 1)
        self.assertEqual(result.findings[0]["id"], "D-001")
        self.assertEqual(result.findings[0]["referenced_name"], "")
        self.assertEqual(result.usage.prompt_tokens, 1200)
        self.assertEqual(result.counts()["high"], 1)

    def test_scan_passes_structured_output_and_cache_key(self) -> None:
        client = FakeClient(json.dumps(PAYLOAD))
        scan(client, self.packed, effort="max")
        kwargs = client.calls[0]["kwargs"]
        self.assertEqual(kwargs["response_format"]["type"], "json_schema")
        self.assertTrue(kwargs["response_format"]["json_schema"]["strict"])
        self.assertEqual(kwargs["reasoning_effort"], "max")
        self.assertEqual(kwargs["cache_key"], f"dangling-{self.packed.fingerprint}")

    def test_scan_accepts_fenced_json(self) -> None:
        client = FakeClient("```json\n" + json.dumps(PAYLOAD) + "\n```")
        self.assertEqual(len(scan(client, self.packed).findings), 1)

    def test_scan_rejects_empty_content(self) -> None:
        with self.assertRaises(RuntimeError):
            scan(FakeClient(""), self.packed)

    def test_scan_normalises_unknown_values(self) -> None:
        payload = {
            "findings": [
                {
                    "severity": "critical",
                    "kind": "made_up",
                    "title": None,
                    "referenced_name": None,
                    "evidence": "not a list",
                }
            ]
        }
        result = scan(FakeClient(json.dumps(payload)), self.packed)
        finding = result.findings[0]
        self.assertEqual(finding["severity"], "medium")
        self.assertEqual(finding["kind"], "other")
        self.assertEqual(finding["title"], "")
        self.assertEqual(finding["referenced_name"], "")
        self.assertEqual(finding["evidence"], [])

    def test_scan_rejects_unparseable_json(self) -> None:
        with self.assertRaises(RuntimeError) as caught:
            scan(FakeClient("this is not json"), self.packed)
        self.assertIn("max-tokens", str(caught.exception))

    def test_scan_rejects_missing_findings_array(self) -> None:
        for payload in ('{"findings": null}', '{"findings": "abc"}', "{}"):
            with self.assertRaises(RuntimeError):
                scan(FakeClient(payload), self.packed)

    def test_ask_resends_corpus_and_prior_findings(self) -> None:
        client = FakeClient("Because Section 2 says so.")
        result = ask(client, self.packed, "Why?", findings=[{"id": "D-001"}])
        self.assertIn("Because", result.answer)
        messages = client.calls[0]["messages"]
        self.assertEqual(messages[1]["content"], self.packed.text)
        self.assertIn("D-001", messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
