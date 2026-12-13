import shutil
import unittest
import uuid
import zipfile
from pathlib import Path

from dangling.ingest import load_documents, room_stats

DOCX_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>First paragraph</w:t></w:r></w:p>
    <w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p>
  </w:body>
</w:document>"""

# The sandbox can write inside the workspace but not in the system temp folder.
TMP_ROOT = Path(__file__).resolve().parent / "_tmp"


class IngestTests(unittest.TestCase):
    def setUp(self) -> None:
        TMP_ROOT.mkdir(exist_ok=True)
        self.root = TMP_ROOT / f"case-{uuid.uuid4().hex[:8]}"
        self.root.mkdir()
        (self.root / "b.md").write_text("# B\n", encoding="utf-8")
        (self.root / "a.txt").write_text("alpha", encoding="utf-8")
        (self.root / "nested").mkdir()
        (self.root / "nested" / "c.md").write_text("nested", encoding="utf-8")
        (self.root / "binary.bin").write_bytes(b"\x00\x01\x02")
        with zipfile.ZipFile(self.root / "d.docx", "w") as archive:
            archive.writestr("word/document.xml", DOCX_XML)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_sorted_paths_include_nested(self) -> None:
        documents = load_documents([self.root])
        self.assertEqual(
            [d.rel_path for d in documents],
            ["a.txt", "b.md", "binary.bin", "d.docx", "nested/c.md"],
        )

    def test_docx_is_read_without_python_docx(self) -> None:
        documents = {d.rel_path: d for d in load_documents([self.root])}
        docx = documents["d.docx"]
        self.assertEqual(docx.kind, "docx")
        self.assertIn("First paragraph", docx.text)
        self.assertIn("Second paragraph", docx.text)

    def test_binary_file_is_skipped(self) -> None:
        documents = {d.rel_path: d for d in load_documents([self.root])}
        self.assertEqual(documents["binary.bin"].kind, "skipped")
        self.assertFalse(documents["binary.bin"].readable)

    def test_stats(self) -> None:
        stats = room_stats(load_documents([self.root]))
        self.assertEqual(stats["files"], 5)
        self.assertEqual(stats["readable"], 4)
        self.assertEqual(stats["skipped"], 1)

    def test_missing_path_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_documents([self.root / "does-not-exist"])

    def test_single_file(self) -> None:
        documents = load_documents([self.root / "a.txt"])
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0].text, "alpha")

    def test_non_utf8_text_is_decoded_with_a_note(self) -> None:
        (self.root / "latin.txt").write_bytes("Ana Beltrán".encode("cp1252"))
        documents = {d.rel_path: d for d in load_documents([self.root])}
        self.assertIn("Beltrán", documents["latin.txt"].text)
        self.assertIn("cp1252", documents["latin.txt"].note)

    def test_same_name_in_different_roots_is_not_deduped(self) -> None:
        other = TMP_ROOT / f"other-{uuid.uuid4().hex[:8]}"
        other.mkdir()
        try:
            (other / "a.txt").write_text("second alpha", encoding="utf-8")
            documents = load_documents([self.root, other])
            texts = sorted(d.text for d in documents if d.rel_path == "a.txt")
            self.assertEqual(texts, ["alpha", "second alpha"])
        finally:
            shutil.rmtree(other, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
