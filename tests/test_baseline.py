import unittest
from pathlib import Path

from dangling.baseline import run_baseline
from dangling.ingest import Document, load_documents

ROOM = Path(__file__).resolve().parent.parent / "examples" / "data-room"


class BaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.result = run_baseline(load_documents([ROOM]))
        cls.titles = " ".join(f["title"] for f in cls.result.findings).lower()

    def test_finds_dangling_exhibit(self) -> None:
        self.assertIn("exhibit f", self.titles)

    def test_finds_missing_schedule(self) -> None:
        self.assertIn("schedule 4.2", self.titles)

    def test_finds_dangling_section(self) -> None:
        self.assertIn("section 9.9", self.titles)

    def test_finds_duplicate_definition(self) -> None:
        self.assertIn('"purchase price"', self.titles)

    def test_cannot_see_semantic_contradictions(self) -> None:
        """Guard: the baseline stays heuristic, so the comparison is meaningful.

        If a regex ever starts finding cross-document contradictions, the
        README's baseline score is stale and the comparison worthless.
        """
        quotes = " ".join(
            evidence["quote"] for finding in self.result.findings for evidence in finding["evidence"]
        )
        self.assertNotIn("4,200,000", quotes)
        self.assertNotIn("18,400,000", quotes)
        self.assertNotIn("March 31", quotes)

    def test_link_targets_are_normalized(self) -> None:
        documents = [
            Document(
                "00-Index.md",
                "text",
                "- [A](docs/../01-A.md)\n- [B](01-A.md#section-2)\n![logo](logo.png)\n",
                80,
            ),
            Document("01-A.md", "text", "# A\n", 5),
        ]
        findings = run_baseline(documents).findings
        self.assertEqual([f for f in findings if f["kind"] == "missing_document"], [])

    def test_broken_link_is_still_reported(self) -> None:
        documents = [Document("00-Index.md", "text", "- [X](missing.md)\n", 20)]
        findings = run_baseline(documents).findings
        self.assertTrue(any(f["kind"] == "missing_document" for f in findings))

    def test_heading_at_offset_zero_is_located(self) -> None:
        documents = [Document("a.md", "text", "# Title\nSee Exhibit F.\n", 20)]
        findings = run_baseline(documents).findings
        self.assertEqual(findings[0]["evidence"][0]["location"], "Title")

    def test_every_finding_has_an_id_and_evidence(self) -> None:
        for finding in self.result.findings:
            self.assertTrue(finding["id"].startswith("B-"))
            self.assertTrue(finding["evidence"])


if __name__ == "__main__":
    unittest.main()
