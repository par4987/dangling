import json
import unittest

from dangling.ingest import Document
from dangling.llm import Usage
from dangling.pack import pack_documents
from dangling.report import Report, baseline_comparison, render_html, render_json, render_markdown

FINDING = {
    "id": "D-001",
    "kind": "contradiction",
    "severity": "high",
    "title": "Escrow Amount differs between documents",
    "detail": "US$5,000,000 versus US$4,200,000.",
    "referenced_name": "",
    "evidence": [{"file": "a.md", "location": "Section 2", "quote": "US$5,000,000"}],
}


class ReportTests(unittest.TestCase):
    def make(self, **kwargs) -> Report:
        packed = pack_documents([Document("a.md", "text", "US$5,000,000", 14)])
        defaults = dict(
            room="test room",
            packed=packed,
            findings=[FINDING],
            usage=Usage(prompt_tokens=1000, completion_tokens=50),
        )
        defaults.update(kwargs)
        return Report(**defaults)

    def test_markdown_contains_finding_and_evidence(self) -> None:
        markdown = render_markdown(self.make())
        self.assertIn("HIGH", markdown)
        self.assertIn("Escrow Amount differs between documents", markdown)
        self.assertIn("US$5,000,000", markdown)
        self.assertIn("Section 2", markdown)

    def test_markdown_offline_notice(self) -> None:
        markdown = render_markdown(self.make(mode="offline", usage=None))
        self.assertIn("Offline mode", markdown)

    def test_baseline_comparison_section(self) -> None:
        report = self.make(
            baseline=[{"id": "B-001", "title": "Escrow differs", "detail": "", "referenced_name": ""}]
        )
        markdown = render_markdown(report)
        self.assertIn("Baseline vs long-context audit", markdown)
        comparison = baseline_comparison(report)
        self.assertEqual(comparison["matched"], 1)
        self.assertGreaterEqual(comparison["baseline_only"], 0)

    def test_baseline_comparison_is_one_to_one(self) -> None:
        duplicate = dict(FINDING)
        report = self.make(
            baseline=[{"id": "B-001", "title": "Escrow differs", "referenced_name": ""}],
            findings=[FINDING, duplicate],
        )
        comparison = baseline_comparison(report)
        self.assertEqual(comparison["matched"], 1)
        self.assertEqual(comparison["baseline_only"], 0)
        self.assertEqual(comparison["savant_only"], 1)

    def test_markdown_neutralises_model_html(self) -> None:
        finding = dict(FINDING, title="<script>alert(1)</script>", detail="5 < 10 still readable")
        packed = pack_documents([Document("a.md", "text", "x", 1)])
        markdown = render_markdown(Report(room="r", packed=packed, findings=[finding]))
        self.assertNotIn("<script>", markdown)
        self.assertIn("&lt;script>", markdown)
        self.assertIn("5 < 10", markdown)

    def test_json_is_valid_and_roundtrips(self) -> None:
        payload = json.loads(render_json(self.make()))
        self.assertEqual(payload["findings"][0]["id"], "D-001")
        self.assertEqual(payload["corpus"]["documents"], 1)

    def test_html_escapes_model_output(self) -> None:
        finding = dict(FINDING, title="<script>alert(1)</script>")
        packed = pack_documents([Document("a.md", "text", "x", 1)])
        rendered = render_html(Report(room="r", packed=packed, findings=[finding]))
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)


if __name__ == "__main__":
    unittest.main()
