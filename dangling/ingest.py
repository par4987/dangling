"""Read a data room from disk into plain text.

No hard third-party dependencies:

* text formats are read with the standard library;
* ``.docx`` is unpacked with :mod:`zipfile` + :mod:`xml.etree`;
* ``.pdf`` uses ``pypdf`` when it is installed and is skipped with a note when
  it is not.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator
from xml.etree import ElementTree as ET

TEXT_SUFFIXES = {
    ".md", ".markdown", ".txt", ".text", ".csv", ".tsv", ".json", ".jsonl",
    ".xml", ".html", ".htm", ".yaml", ".yml", ".log", ".ini", ".rst",
}
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".dangling", ".idea", ".vscode", ".mypy_cache", ".pytest_cache",
}
MAX_FILE_BYTES = 25 * 1024 * 1024

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass(frozen=True)
class Document:
    """One file from the data room, already decoded to text."""

    rel_path: str
    kind: str  # "text" | "docx" | "pdf" | "skipped"
    text: str
    n_bytes: int
    note: str = ""

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def name(self) -> str:
        return Path(self.rel_path).name

    @property
    def readable(self) -> bool:
        return self.kind != "skipped" and bool(self.text.strip())


def _docx_text(path: Path) -> str:
    """Extract paragraph text from a Word file without python-docx."""
    with zipfile.ZipFile(path) as zf:
        try:
            xml = zf.read("word/document.xml")
        except KeyError as exc:  # not a Word processing document
            raise ValueError("missing word/document.xml") from exc
    root = ET.fromstring(xml)
    lines: list[str] = []
    for para in root.iter(_W + "p"):
        line = "".join(node.text or "" for node in para.iter(_W + "t")).strip()
        lines.append(line)
    text = "\n".join(lines)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore import-not-found
    except ImportError as exc:
        raise RuntimeError("pypdf is not installed (pip install pypdf)") from exc
    reader = PdfReader(str(path))
    pages: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        pages.append(f"--- page {number} ---\n{page.extract_text() or ''}")
    return "\n".join(pages).strip()


def iter_files(root: Path) -> Iterator[Path]:
    """Yield the files of a data room in a stable, case-insensitive order."""
    entries = sorted(
        (p for p in root.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(root).as_posix().lower(),
    )
    for path in entries:
        relative = path.relative_to(root)
        if any(part in SKIP_DIRS for part in relative.parts[:-1]):
            continue
        if path.name.startswith("."):
            continue
        yield path


def read_document(path: Path, root: Path) -> Document:
    """Read one file, never raising: unreadable files become ``skipped``."""
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        rel = path.name
    suffix = path.suffix.lower()
    try:
        n_bytes = path.stat().st_size
    except OSError as exc:
        return Document(rel, "skipped", "", 0, f"could not stat: {exc}")
    if n_bytes > MAX_FILE_BYTES:
        return Document(rel, "skipped", "", n_bytes, f"too large ({n_bytes:,} bytes)")
    try:
        if suffix == ".docx":
            text = _docx_text(path)
            return Document(rel, "docx", text, n_bytes, "" if text.strip() else "no extractable text")
        if suffix == ".pdf":
            text = _pdf_text(path)
            return Document(rel, "pdf", text, n_bytes, "" if text.strip() else "no extractable text")
        if suffix in TEXT_SUFFIXES or suffix == "":
            raw = path.read_bytes()
            if b"\x00" in raw[:4096]:
                return Document(rel, "skipped", "", n_bytes, "binary file")
            try:
                return Document(rel, "text", raw.decode("utf-8-sig"), n_bytes)
            except UnicodeDecodeError:
                try:
                    text = raw.decode("cp1252")
                    note = "decoded as cp1252 (not UTF-8)"
                except UnicodeDecodeError:
                    text = raw.decode("latin-1")
                    note = "decoded as latin-1 (not UTF-8)"
                return Document(rel, "text", text, n_bytes, note)
        return Document(rel, "skipped", "", n_bytes, f"unsupported format ({suffix})")
    except Exception as exc:  # noqa: BLE001 - a bad file must not kill the scan
        return Document(rel, "skipped", "", n_bytes, f"could not read: {exc}")


def load_documents(targets: Iterable[str | Path]) -> list[Document]:
    """Load files and/or directories, de-duplicated by absolute path."""
    documents: list[Document] = []
    seen: set[str] = set()
    for target in targets:
        path = Path(target).expanduser()
        if path.is_dir():
            root = path
            for file in iter_files(root):
                key = str(file.resolve())
                if key not in seen:
                    seen.add(key)
                    documents.append(read_document(file, root))
        elif path.is_file():
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                documents.append(read_document(path, path.parent))
        else:
            raise FileNotFoundError(f"no such file or directory: {path}")
    documents.sort(key=lambda d: d.rel_path.lower())
    return documents


def room_stats(documents: list[Document]) -> dict[str, int]:
    readable = [d for d in documents if d.readable]
    return {
        "files": len(documents),
        "readable": len(readable),
        "skipped": len(documents) - len(readable),
        "chars": sum(d.chars for d in readable),
    }
