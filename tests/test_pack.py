import unittest

from dangling.ingest import Document
from dangling.pack import estimate_tokens, pack_documents


def doc(path: str, text: str, kind: str = "text") -> Document:
    return Document(path, kind, text, len(text))


class PackTests(unittest.TestCase):
    def test_all_documents_in_manifest_and_order(self) -> None:
        packed = pack_documents([doc("a.md", "first"), doc("b.md", "second")], max_tokens=1000)
        self.assertIn("DOC-001", packed.text)
        self.assertIn("DOC-002", packed.text)
        self.assertIn("a.md", packed.manifest)
        self.assertLess(
            packed.text.index("<<< DOC-001 | a.md"),
            packed.text.index("<<< DOC-002 | b.md"),
        )
        self.assertEqual(len(packed.documents), 2)

    def test_fingerprint_is_stable_and_content_addressed(self) -> None:
        documents = [doc("a.md", "first")]
        self.assertEqual(
            pack_documents(documents).fingerprint, pack_documents(documents).fingerprint
        )
        changed = pack_documents([doc("a.md", "changed")]).fingerprint
        self.assertNotEqual(pack_documents(documents).fingerprint, changed)

    def test_tiny_budget_omits_or_truncates_but_never_exceeds(self) -> None:
        documents = [doc("a.md", "x" * 40_000), doc("b.md", "y" * 40_000)]
        packed = pack_documents(documents, max_tokens=1_500)
        self.assertLessEqual(packed.chars, 1_500 * 4)
        self.assertEqual(len(packed.documents) + len(packed.omitted), 2)
        self.assertTrue(packed.omitted or packed.truncated)

    def test_first_document_is_truncated_with_marker(self) -> None:
        packed = pack_documents([doc("big.md", "z" * 100_000)], max_tokens=1_500)
        self.assertEqual(len(packed.truncated), 1)
        self.assertIn("TRUNCATED", packed.text)

    def test_unreadable_documents_are_announced_not_silently_dropped(self) -> None:
        packed = pack_documents(
            [Document("bin.pdf", "skipped", "", 10, "pypdf is not installed")], max_tokens=1000
        )
        self.assertEqual(packed.documents, [])
        self.assertEqual(len(packed.omitted), 1)
        self.assertIn("NOT INCLUDED IN THIS CONTEXT", packed.text)
        self.assertIn("bin.pdf", packed.text)
        self.assertIn("pypdf is not installed", packed.text)

    def test_budget_omission_is_announced_to_the_model(self) -> None:
        packed = pack_documents(
            [doc("a.md", "a" * 1000), doc("huge.md", "h" * 40_000)], max_tokens=1_200
        )
        self.assertEqual([d.rel_path for d in packed.documents], ["a.md"])
        self.assertEqual([d.rel_path for d in packed.omitted], ["huge.md"])
        self.assertIn("huge.md", packed.text)  # in the notice, not as a document block
        self.assertNotIn("h" * 100, packed.text)
        self.assertIn("do NOT treat them as absent", packed.text)
        self.assertLessEqual(packed.chars, 1_200 * 4)

    def test_estimate_tokens(self) -> None:
        self.assertEqual(estimate_tokens("a" * 400), 100)


if __name__ == "__main__":
    unittest.main()
