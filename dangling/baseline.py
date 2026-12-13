"""Offline heuristic checks: the baseline Dangling is measured against.

A regex can find a reference to an exhibit that no document contains, a term
defined twice, or a broken index link. It cannot know that two documents
disagree about the price, that a side letter changes the deal, or that a
document is referenced by nothing. That gap is exactly what the long-context
pass is for, and the report shows both side by side.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .ingest import Document

EXHIBIT_REF_RE = re.compile(r"\bExhibit\s+([A-Z])\b")
SCHEDULE_REF_RE = re.compile(r"\bSchedule\s+([0-9]+(?:\.[0-9]+)*(?:\([a-z]\))?)")
SECTION_REF_RE = re.compile(r"\bSection\s+([0-9]+(?:\.[0-9]+)+)")
DEFINED_RE = re.compile(
    r"[\"\u201c]([A-Z][^\"\u201d\n]{1,60})[\"\u201d]\s*(?:means|shall mean|has the meaning)"
)
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
EXHIBIT_TITLE_RE = re.compile(r"^#{1,6}\s*Exhibit\s+([A-Z])\b", re.MULTILINE | re.IGNORECASE)
SCHEDULE_TITLE_RE = re.compile(r"^#{1,6}\s*Schedule\s+([0-9.]+)", re.MULTILINE | re.IGNORECASE)
NUM_HEADING_RE = re.compile(r"^#{1,6}\s*(\d+(?:\.\d+)+)\b", re.MULTILINE)


def _line_at(text: str, index: int) -> str:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    if end == -1:
        end = len(text)
    return text[start:end].strip()[:400]


def _heading_before(text: str, index: int) -> str:
    head = text.rfind("\n#", 0, index)
    if head == -1:
        if not text.startswith("#"):
            return ""
        end = text.find("\n")
        return text[: end if end != -1 else len(text)].strip().lstrip("#").strip()
    end = text.find("\n", head + 1)
    return text[head + 1 : end if end != -1 else len(text)].strip().lstrip("#").strip()


@dataclass
class BaselineResult:
    findings: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _finding(
    kind: str,
    severity: str,
    title: str,
    detail: str,
    *,
    referenced_name: str = "",
    evidence: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "severity": severity,
        "title": title,
        "detail": detail,
        "referenced_name": referenced_name,
        "evidence": evidence or [],
        "source": "baseline",
    }


def run_baseline(documents: list[Document]) -> BaselineResult:
    readable = [d for d in documents if d.readable]
    result = BaselineResult()

    exhibits: dict[str, str] = {}
    schedules: dict[str, str] = {}
    sections: dict[str, set[str]] = defaultdict(set)
    for doc in readable:
        for match in EXHIBIT_TITLE_RE.finditer(doc.text):
            exhibits.setdefault(match.group(1).upper(), doc.rel_path)
        for match in SCHEDULE_TITLE_RE.finditer(doc.text):
            schedules.setdefault(match.group(1), doc.rel_path)
        for match in NUM_HEADING_RE.finditer(doc.text):
            sections[match.group(1)].add(doc.rel_path)

    seen: set[tuple[str, str]] = set()

    def add_once(key: tuple[str, str], finding: dict[str, Any]) -> None:
        if key not in seen:
            seen.add(key)
            result.findings.append(finding)

    for doc in readable:
        for match in EXHIBIT_REF_RE.finditer(doc.text):
            letter = match.group(1).upper()
            if letter in exhibits:
                continue
            add_once(
                ("exhibit", letter),
                _finding(
                    "dangling_reference",
                    "medium",
                    f"Exhibit {letter} is referenced but no document in the room is Exhibit {letter}",
                    "A cross-reference points at an exhibit that was never delivered. "
                    "The referenced obligation cannot be reviewed.",
                    referenced_name=f"Exhibit {letter}",
                    evidence=[
                        {
                            "file": doc.rel_path,
                            "location": _heading_before(doc.text, match.start()),
                            "quote": _line_at(doc.text, match.start()),
                        }
                    ],
                ),
            )
        for match in SCHEDULE_REF_RE.finditer(doc.text):
            number = match.group(1)
            if number in schedules:
                continue
            add_once(
                ("schedule", number),
                _finding(
                    "dangling_reference",
                    "low",
                    f"Schedule {number} is referenced but not present",
                    "Schedule references are matched against schedule headings; a schedule "
                    "embedded in another document may be a false positive.",
                    referenced_name=f"Schedule {number}",
                    evidence=[
                        {
                            "file": doc.rel_path,
                            "location": _heading_before(doc.text, match.start()),
                            "quote": _line_at(doc.text, match.start()),
                        }
                    ],
                ),
            )
        for match in SECTION_REF_RE.finditer(doc.text):
            number = match.group(1)
            if number in sections:
                continue
            add_once(
                ("section", number),
                _finding(
                    "dangling_reference",
                    "low",
                    f"Section {number} is referenced but no document has a Section {number} heading",
                    "Section numbers are matched across the whole room; numbering can restart "
                    "per document, so treat this as a candidate.",
                    referenced_name=f"Section {number}",
                    evidence=[
                        {
                            "file": doc.rel_path,
                            "location": _heading_before(doc.text, match.start()),
                            "quote": _line_at(doc.text, match.start()),
                        }
                    ],
                ),
            )

    definitions: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for doc in readable:
        for match in DEFINED_RE.finditer(doc.text):
            term = match.group(1).strip()
            definitions[term].append(
                (doc.rel_path, _heading_before(doc.text, match.start()), _line_at(doc.text, match.start()))
            )
    for term, entries in definitions.items():
        files = {file for file, _, _ in entries}
        if len(files) < 2:
            continue
        evidence = [
            {"file": file, "location": location, "quote": quote}
            for file, location, quote in entries
        ]
        add_once(
            ("definition", term),
            _finding(
                "duplicate_definition",
                "medium",
                f'"{term}" is defined in {len(files)} documents',
                "The same term is defined more than once. If the definitions differ, the "
                "documents disagree about a core term of the deal.",
                referenced_name=term,
                evidence=evidence,
            ),
        )

    known = {d.rel_path for d in documents}
    for doc in readable:
        base = Path(doc.rel_path).parent
        for match in LINK_RE.finditer(doc.text):
            if match.start() > 0 and doc.text[match.start() - 1] == "!":
                continue  # image embed, not a document
            target = match.group(2).strip()
            if target.startswith(("http://", "https://", "#", "mailto:", "data:")):
                continue
            target = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not target:
                continue  # pure in-page anchor
            resolved = posixpath.normpath((base / target).as_posix())
            if resolved in known:
                continue
            add_once(
                ("link", resolved),
                _finding(
                    "missing_document",
                    "medium",
                    f"Index links to {target}, which is not in the data room",
                    "A document listed in the index is missing. Anyone relying on the index "
                    "will believe it was delivered.",
                    referenced_name=match.group(1),
                    evidence=[
                        {
                            "file": doc.rel_path,
                            "location": _heading_before(doc.text, match.start()),
                            "quote": _line_at(doc.text, match.start()),
                        }
                    ],
                ),
            )

    for index, finding in enumerate(result.findings, start=1):
        finding["id"] = f"B-{index:03d}"

    result.notes = [
        "Heuristic pass only: regex over headings, definitions and links.",
        "It cannot see contradictions in amounts, dates or party names, orphan documents, "
        "or a document that changes the deal without being referenced.",
        "Section and schedule matches are cross-document, so they can be false positives.",
    ]
    return result
