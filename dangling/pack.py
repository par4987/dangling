"""Pack an entire data room into one long-context request.

The layout is deliberately stable: documents are ordered by path and each one
is wrapped in fixed markers. That keeps the prefix byte-identical between a
scan and every follow-up question, so Savant's prompt cache can serve the
corpus at the cached input rate instead of re-billing it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace

from .ingest import Document

# No tokenizer is shipped with the API; chars/4 is a documented estimate.
APPROX_CHARS_PER_TOKEN = 4
DEFAULT_MAX_TOKENS = 3_800_000
MIN_TRUNCATE_CHARS = 4_000


def estimate_tokens(text: str) -> int:
    """Rough token estimate (see APPROX_CHARS_PER_TOKEN)."""
    return max(1, round(len(text) / APPROX_CHARS_PER_TOKEN))


@dataclass
class PackedCorpus:
    text: str
    manifest: str
    documents: list[Document]
    omitted: list[Document]
    truncated: list[Document]
    est_tokens: int
    chars: int
    fingerprint: str

    def stats(self) -> dict[str, int]:
        return {
            "documents": len(self.documents),
            "omitted": len(self.omitted),
            "truncated": len(self.truncated),
            "chars": self.chars,
            "est_tokens": self.est_tokens,
        }


def _manifest(documents: list[Document]) -> str:
    total = sum(d.chars for d in documents)
    lines = [
        f"DATA ROOM MANIFEST - {len(documents)} documents in the data room, {total:,} chars total",
        "",
    ]
    for index, document in enumerate(documents, start=1):
        note = f"  [{document.note}]" if document.note else ""
        lines.append(
            f"  DOC-{index:03d}  {document.rel_path:<52} {document.chars:>9,} chars{note}"
        )
    lines += [
        "",
        "Every document present in the data room is listed above. A document, exhibit,",
        "schedule or section that is referenced but not listed here is ABSENT from the",
        "data room - that is exactly what this audit is looking for.",
    ]
    return "\n".join(lines)


def _render_document(document: Document, doc_id: str) -> str:
    header = f"<<< {doc_id} | {document.rel_path} | {document.chars:,} chars >>>"
    return f"{header}\n{document.text.strip()}\n<<< END {doc_id} >>>"


def _not_included(documents: list[Document]) -> str:
    """Name everything that exists but is not in the context, so it is not judged absent."""
    if not documents:
        return ""
    lines = [
        "NOT INCLUDED IN THIS CONTEXT (these exist in the data room; do NOT treat them as absent):"
    ]
    for document in documents:
        lines.append(f"  - {document.rel_path}  ({document.note or 'over budget'})")
    return "\n".join(lines)


def pack_documents(
    documents: list[Document],
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> PackedCorpus:
    """Pack readable documents up to a token budget, preserving order."""
    budget_chars = max_tokens * APPROX_CHARS_PER_TOKEN
    readable = [d for d in documents if d.readable]
    skipped = [d for d in documents if not d.readable]
    manifest = _manifest(readable)
    # Reserve the worst case for the "not included" notice so the budget holds.
    reserve = len(_not_included(readable + skipped)) + 4
    remaining = budget_chars - len(manifest) - reserve
    if remaining <= 0:
        raise ValueError(
            f"budget of {max_tokens:,} tokens is too small for the manifest alone"
        )

    included: list[Document] = []
    omitted: list[Document] = []
    truncated: list[Document] = []
    parts: list[str] = []

    for document in readable:
        doc_id = f"DOC-{len(included) + len(omitted) + len(truncated) + 1:03d}"
        block = _render_document(document, doc_id)
        if len(block) <= remaining:
            parts.append(block)
            included.append(document)
            remaining -= len(block) + 2  # separator
            continue
        if remaining >= MIN_TRUNCATE_CHARS and not truncated:
            keep = remaining - 400
            cut = document.text[:keep]
            shortened = replace(
                document,
                text=cut
                + f"\n\n[... TRUNCATED by dangling: {document.chars - keep:,} chars omitted ...]",
            )
            parts.append(_render_document(shortened, doc_id))
            truncated.append(document)
            remaining = 0
            continue
        omitted.append(document)

    omitted_all = omitted + skipped
    notice = _not_included(omitted_all)
    body = "\n\n".join(parts)
    text = manifest + "\n\n" + (notice + "\n\n" if notice else "") + body
    fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return PackedCorpus(
        text=text,
        manifest=manifest,
        documents=included + truncated,
        omitted=omitted_all,
        truncated=truncated,
        est_tokens=estimate_tokens(text),
        chars=len(text),
        fingerprint=fingerprint,
    )
