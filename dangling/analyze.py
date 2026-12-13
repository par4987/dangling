"""Prompts and the scan / follow-up calls against SubQ Savant."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from .llm import ChatResult, SubQClient, Usage
from .pack import PackedCorpus
from .schema import KINDS, SEVERITIES, chat_response_format

SYSTEM_PROMPT = """You are a data room integrity auditor. You receive the COMPLETE contents of a \
data room in a single context, preceded by a manifest of every document that is present.

Your job is to find internal inconsistencies that only become visible when all documents are \
read together. Audit for these classes:

1. dangling_reference - a document refers to an exhibit, schedule, section, annex or document \
that does not exist in the data room.
2. missing_document - the index/manifest lists a document that is not present, or a reference \
implies one that was never delivered.
3. duplicate_definition - the same defined term is defined more than once, especially with \
different values.
4. undefined_term - a capitalised term is used as if defined, but is never defined.
5. contradiction - two documents state different values for the same fact: amount, date, \
percentage, party name, revenue, number of shares.
6. orphan_document - a document is present but nothing references it, and it changes the deal.
7. other - anything else a reviewer must resolve before signing.

Rules:
- Only report what the text supports. Quote the exact sentence in `evidence.quote`, with the \
file path and the section/heading in `location`.
- To decide whether something is absent, compare the reference against the manifest. A \
reference to an item that no listed document contains is dangling, even if it sounds minor.
- Compare numbers exactly: 42,000,000 against 41,500,000 is a contradiction. Normalise \
formats (US$5,000,000 vs 5.0 million) before deciding.
- Check every pair of documents for the same fact: prices, escrow, dates, party names, \
percentages, revenue, defined terms.
- Do not report style, typos, missing signatures or boilerplate.
- If something is ambiguous, report it as severity low and say why it is ambiguous.
- Severity: high = changes money, liability or whether the deal can close; medium = needs \
resolution before signing; low = hygiene or ambiguity.
- Give each finding a stable id: D-001, D-002, ...
- Return at most 60 findings, most severe first."""

SCAN_TASK = """=== AUDIT TASK ===
Audit the data room above as one whole. Every document is in context; do not assume that \
something exists just because it is referenced, and do not assume that something is wrong just \
because two documents use different words for the same thing.

Work through it systematically:
1. Build the list of defined terms and where each is defined. Flag terms defined twice with \
different values, and terms used but never defined.
2. Collect every cross-reference (Exhibit, Schedule, Section, Annex, "attached hereto", \
"pursuant to") and check each target against the manifest.
3. Collect every hard fact - amounts, dates, party names, percentages - and group them by \
what they describe. Flag groups that disagree.
4. Look for documents that nothing references.
5. Return the findings as JSON that matches the provided schema."""


def scan_messages(packed: PackedCorpus) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"{packed.text}\n\n{SCAN_TASK}"},
    ]


def ask_messages(
    packed: PackedCorpus,
    question: str,
    findings: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    context = ""
    if findings:
        context = (
            "\n\nYour earlier findings for this data room, as JSON:\n"
            + json.dumps({"findings": findings}, ensure_ascii=False)
        )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": packed.text},
        {
            "role": "user",
            "content": (
                f"{context}\n\n=== QUESTION ===\n{question}\n\n"
                "Answer from the data room only. Quote the documents you rely on, with file "
                "and section. If the answer is not in the room, say which document would be "
                "needed."
            ),
        },
    ]


@dataclass
class ScanResult:
    findings: list[dict[str, Any]]
    summary: dict[str, Any]
    usage: Usage
    elapsed_s: float
    model: str
    effort: str
    raw: ChatResult | None = field(default=None, repr=False)

    def counts(self) -> dict[str, int]:
        counts = {"high": 0, "medium": 0, "low": 0}
        for finding in self.findings:
            severity = str(finding.get("severity", "low")).lower()
            counts[severity] = counts.get(severity, 0) + 1
        return counts


def _parse_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def scan(
    client: SubQClient,
    packed: PackedCorpus,
    *,
    effort: str = "high",
    max_tokens: int = 32_000,
) -> ScanResult:
    started = time.monotonic()
    result = client.chat(
        scan_messages(packed),
        response_format=chat_response_format(),
        reasoning_effort=effort,
        max_tokens=max_tokens,
        cache_key=f"dangling-{packed.fingerprint}",
    )
    elapsed = time.monotonic() - started
    if not result.content.strip():
        raise RuntimeError(
            f"Savant returned no content (finish_reason={result.finish_reason!r}); "
            "raise --max-tokens or lower --effort."
        )
    try:
        payload = _parse_json(result.content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"could not parse JSON from Savant (finish_reason={result.finish_reason!r}, "
            f"{len(result.content):,} chars returned). If the answer was truncated, "
            "raise --max-tokens."
        ) from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Savant returned JSON that is not an object")
    raw_findings = payload.get("findings")
    if not isinstance(raw_findings, list):
        raise RuntimeError("Savant returned JSON without a 'findings' array")
    findings = [f for f in raw_findings if isinstance(f, dict)]
    for index, finding in enumerate(findings, start=1):
        finding["id"] = str(finding.get("id") or f"D-{index:03d}")
        severity = str(finding.get("severity") or "medium").lower()
        finding["severity"] = severity if severity in SEVERITIES else "medium"
        kind = str(finding.get("kind") or "other")
        finding["kind"] = kind if kind in KINDS else "other"
        finding["title"] = str(finding.get("title") or "")
        finding["detail"] = str(finding.get("detail") or "")
        referenced = finding.get("referenced_name")
        finding["referenced_name"] = referenced if isinstance(referenced, str) else ""
        if not isinstance(finding.get("evidence"), list):
            finding["evidence"] = []
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    return ScanResult(
        findings=findings,
        summary=summary,
        usage=result.usage,
        elapsed_s=elapsed,
        model=result.model,
        effort=effort,
        raw=result,
    )


@dataclass
class AskResult:
    answer: str
    usage: Usage
    elapsed_s: float


def ask(
    client: SubQClient,
    packed: PackedCorpus,
    question: str,
    *,
    findings: list[dict[str, Any]] | None = None,
    effort: str = "high",
    max_tokens: int = 8_000,
) -> AskResult:
    started = time.monotonic()
    result = client.chat(
        ask_messages(packed, question, findings),
        reasoning_effort=effort,
        max_tokens=max_tokens,
        cache_key=f"dangling-{packed.fingerprint}",
    )
    return AskResult(answer=result.content, usage=result.usage, elapsed_s=time.monotonic() - started)
