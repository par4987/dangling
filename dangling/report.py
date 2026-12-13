"""Render a scan as Markdown, HTML or JSON."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .llm import Usage
from .pack import PackedCorpus

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_LABEL = {"high": "HIGH", "medium": "MEDIUM", "low": "LOW"}


@dataclass
class Report:
    room: str
    packed: PackedCorpus
    findings: list[dict[str, Any]]
    summary: dict[str, Any] = field(default_factory=dict)
    model: str = "subq-savant-1.4"
    effort: str = "high"
    mode: str = "savant"  # "savant" | "offline"
    usage: Usage | None = None
    elapsed_s: float | None = None
    baseline: list[dict[str, Any]] | None = None
    notes: list[str] = field(default_factory=list)
    answer: str | None = None
    generated_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))

    def sorted_findings(self) -> list[dict[str, Any]]:
        return sorted(
            self.findings,
            key=lambda f: (
                SEVERITY_ORDER.get(str(f.get("severity", "low")).lower(), 3),
                str(f.get("id", "")),
            ),
        )

    def counts(self) -> dict[str, int]:
        counts = {"high": 0, "medium": 0, "low": 0}
        for finding in self.findings:
            severity = str(finding.get("severity", "low")).lower()
            counts[severity] = counts.get(severity, 0) + 1
        return counts


_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were",
    "not", "but", "its", "has", "have", "been", "between", "into", "than",
    "documents", "document", "data", "room", "same", "two", "one", "other",
}


def _key_terms(finding: dict[str, Any]) -> set[str]:
    text = f"{finding.get('referenced_name', '')} {finding.get('title', '')}".lower()
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9.,]*", text)
        if len(token) > 2 and token not in _STOPWORDS
    }


def _overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Loose match between a Savant finding and a baseline finding."""
    left_terms, right_terms = _key_terms(left), _key_terms(right)
    if not left_terms or not right_terms:
        return False
    shared = left_terms & right_terms
    if len(shared) >= 2:
        return True
    return len(shared) / len(left_terms | right_terms) >= 0.3


def baseline_comparison(report: Report) -> dict[str, int] | None:
    if report.baseline is None:
        return None
    remaining = list(report.baseline)
    matched = 0
    for finding in report.findings:
        for index, candidate in enumerate(remaining):
            if _overlap(finding, candidate):
                remaining.pop(index)  # one-to-one: never count the same baseline item twice
                matched += 1
                break
    return {
        "baseline": len(report.baseline),
        "savant": len(report.findings),
        "matched": matched,
        "savant_only": len(report.findings) - matched,
        "baseline_only": len(remaining),
    }


def _md(value: Any) -> str:
    """Neutralise raw HTML from model output, keeping ordinary text readable."""
    return re.sub(r"<(?=[a-zA-Z/!])", "&lt;", str(value))


def _evidence_markdown(finding: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for item in finding.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        file = _md(item.get("file", ""))
        location = _md(str(item.get("location", "")).strip())
        quote = _md(str(item.get("quote", "")).strip().replace("\n", " "))
        if len(quote) > 600:
            quote = quote[:600] + " [...]"
        where = f"`{file}`" + (f" - {location}" if location else "")
        lines.append(f"- {where}")
        if quote:
            lines.append(f"  > {quote}")
    return lines


def _stats_markdown(report: Report) -> list[str]:
    packed = report.packed
    lines = [
        f"- Documents in context: **{len(packed.documents)}**"
        + (f" ({len(packed.omitted)} omitted)" if packed.omitted else "")
        + (f" ({len(packed.truncated)} truncated)" if packed.truncated else ""),
        f"- Context: **{packed.chars:,} chars**, ~{packed.est_tokens:,} tokens (estimated, chars/4)",
        f"- Model: `{report.model}` - reasoning effort `{report.effort}` - mode `{report.mode}`",
    ]
    if report.elapsed_s is not None:
        lines.append(f"- Wall time: {report.elapsed_s:,.1f}s")
    if report.usage is not None and report.usage.total_tokens:
        usage = report.usage
        lines.append(
            f"- Usage: {usage.prompt_tokens:,} input ({usage.cached_tokens:,} cached) - "
            f"{usage.completion_tokens:,} output (reasoning included) - "
            f"est. cost **${usage.cost_usd():.4f}**"
        )
    return lines


def render_markdown(report: Report) -> str:
    counts = report.counts()
    subtitle = (
        "one request, whole corpus, no retrieval"
        if report.mode != "offline" and report.usage is not None
        else (
            "offline heuristic baseline, no model call"
            if report.mode == "offline"
            else "findings imported; no model call in this run"
        )
    )
    lines = [
        f"# Dangling report - {report.room}",
        "",
        f"> Generated {report.generated_at} - {subtitle}.",
        "",
        "## Context",
        "",
        *_stats_markdown(report),
        "",
        "## Summary",
        "",
        "| Severity | Findings |",
        "| --- | ---: |",
        f"| High | {counts['high']} |",
        f"| Medium | {counts['medium']} |",
        f"| Low | {counts['low']} |",
        f"| **Total** | **{len(report.findings)}** |",
        "",
    ]
    if report.mode == "offline":
        lines += [
            "> **Offline mode.** No API key was configured, so this report contains only the",
            "> heuristic baseline. Run with `SUBQ_API_KEY` set to get the full audit.",
            "",
        ]
    if report.summary.get("notes"):
        lines += ["## Coverage notes", "", str(report.summary["notes"]), ""]

    lines += ["## Findings", ""]
    if not report.findings:
        lines += ["_No findings._", ""]
    for finding in report.sorted_findings():
        severity = str(finding.get("severity", "low")).lower()
        lines += [
            f"### {_md(finding.get('id', '?'))} - {SEVERITY_LABEL.get(severity, severity.upper())} - "
            f"{_md(finding.get('kind', 'other'))}",
            "",
            f"**{_md(finding.get('title', ''))}**",
            "",
            _md(str(finding.get("detail", "")).strip()),
            "",
        ]
        referenced = _md(str(finding.get("referenced_name", "")).strip())
        if referenced:
            kind = str(finding.get("kind", ""))
            if kind in {"dangling_reference", "missing_document"}:
                label = "Referenced but absent"
            elif kind in {"duplicate_definition", "undefined_term"}:
                label = "Term"
            else:
                label = "Subject"
            lines += [f"{label}: `{referenced}`", ""]
        evidence = _evidence_markdown(finding)
        if evidence:
            lines += evidence + [""]

    comparison = baseline_comparison(report)
    if comparison is not None:
        lines += [
            "## Baseline vs long-context audit",
            "",
            "| | Findings |",
            "| --- | ---: |",
            f"| Regex baseline | {comparison['baseline']} |",
            f"| Savant, whole room | {comparison['savant']} |",
            f"| Found by both | {comparison['matched']} |",
            f"| **Savant only** | **{comparison['savant_only']}** |",
            f"| Baseline only (possible false positives) | {comparison['baseline_only']} |",
            "",
            "The baseline can only see references and repeated definitions. Everything in the",
            "**Savant only** row needs the whole corpus read together.",
            "",
        ]

    if report.answer:
        lines += ["## Follow-up", "", report.answer, ""]

    if report.notes:
        lines += ["## Notes", ""] + [f"- {note}" for note in report.notes] + [""]

    lines += [
        "---",
        "",
        "Generated by [Dangling](README.md) - SubQ Savant 1.4, 4M-token context.",
        "",
    ]
    return "\n".join(lines)


def render_json(report: Report) -> str:
    payload = {
        "room": report.room,
        "generated_at": report.generated_at,
        "mode": report.mode,
        "model": report.model,
        "effort": report.effort,
        "corpus": report.packed.stats(),
        "fingerprint": report.packed.fingerprint,
        "usage": report.usage.as_dict() if report.usage else None,
        "est_cost_usd": round(report.usage.cost_usd(), 6) if report.usage else None,
        "elapsed_s": report.elapsed_s,
        "summary": report.summary,
        "findings": report.findings,
        "baseline": report.baseline,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_html(report: Report) -> str:
    counts = report.counts()
    cards: list[str] = []
    for finding in report.sorted_findings():
        severity = str(finding.get("severity", "low")).lower()
        evidence = "".join(
            f'<div class="ev"><div class="where">{html.escape(str(item.get("file", "")))}'
            f' <span>{html.escape(str(item.get("location", "")))}</span></div>'
            f'<blockquote>{html.escape(str(item.get("quote", "")))}</blockquote></div>'
            for item in (finding.get("evidence") or [])
            if isinstance(item, dict)
        )
        cards.append(
            f'<article class="card {html.escape(severity)}">'
            f'<header><span class="sev">{html.escape(severity.upper())}</span>'
            f'<span class="kind">{html.escape(str(finding.get("kind", "")))}</span>'
            f'<span class="id">{html.escape(str(finding.get("id", "")))}</span></header>'
            f'<h3>{html.escape(str(finding.get("title", "")))}</h3>'
            f'<p>{html.escape(str(finding.get("detail", "")))}</p>{evidence}</article>'
        )
    comparison = baseline_comparison(report)
    comparison_html = ""
    if comparison:
        comparison_html = (
            '<section class="compare"><h2>Baseline vs long-context audit</h2>'
            f'<p>Regex baseline: <b>{comparison["baseline"]}</b> &middot; '
            f'Savant, whole room: <b>{comparison["savant"]}</b> &middot; '
            f'Savant only: <b>{comparison["savant_only"]}</b></p></section>'
        )
    usage = ""
    if report.usage:
        usage = (
            f'{report.usage.prompt_tokens:,} input tokens '
            f'({report.usage.cached_tokens:,} cached) &middot; '
            f'{report.usage.completion_tokens:,} output &middot; '
            f'~${report.usage.cost_usd():.4f}'
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dangling - {html.escape(report.room)}</title>
<style>
:root {{ color-scheme: dark; --bg:#0d1117; --panel:#161b22; --line:#30363d; --fg:#e6edf3; --muted:#8b949e;
  --high:#f85149; --medium:#d29922; --low:#58a6ff; --accent:#3fb950; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:980px; margin:0 auto; padding:48px 24px 96px; }}
h1 {{ font-size:30px; margin:0 0 4px; letter-spacing:-.02em; }}
h2 {{ font-size:18px; margin:36px 0 12px; }}
.sub {{ color:var(--muted); margin:0 0 28px; }}
.stats {{ display:flex; flex-wrap:wrap; gap:10px; margin:18px 0 8px; }}
.pill {{ border:1px solid var(--line); background:var(--panel); border-radius:999px; padding:6px 12px; font-size:13px; color:var(--muted); }}
.pill b {{ color:var(--fg); }}
.pill.high b {{ color:var(--high); }} .pill.medium b {{ color:var(--medium); }} .pill.low b {{ color:var(--low); }}
.card {{ background:var(--panel); border:1px solid var(--line); border-left:4px solid var(--line); border-radius:10px; padding:16px 18px; margin:12px 0; }}
.card.high {{ border-left-color:var(--high); }} .card.medium {{ border-left-color:var(--medium); }} .card.low {{ border-left-color:var(--low); }}
.card header {{ display:flex; gap:10px; align-items:center; font-size:11px; letter-spacing:.08em; text-transform:uppercase; color:var(--muted); }}
.card .sev {{ font-weight:700; }} .card.high .sev {{ color:var(--high); }} .card.medium .sev {{ color:var(--medium); }} .card.low .sev {{ color:var(--low); }}
.card h3 {{ font-size:16px; margin:8px 0 6px; }}
.card p {{ margin:0 0 10px; color:#c9d1d9; }}
.ev {{ margin-top:10px; }} .where {{ font:12px ui-monospace,SFMono-Regular,Consolas,monospace; color:var(--accent); }}
.where span {{ color:var(--muted); }}
blockquote {{ margin:4px 0 0; padding:8px 12px; border-left:2px solid var(--line); background:#0b0f14; color:#c9d1d9; font-size:13px; white-space:pre-wrap; }}
.compare {{ margin-top:36px; border-top:1px solid var(--line); padding-top:8px; color:var(--muted); }}
.compare b {{ color:var(--fg); }}
footer {{ margin-top:48px; color:var(--muted); font-size:12px; }}
</style></head><body><main>
<h1>Dangling</h1>
<p class="sub">{html.escape(report.room)} &middot; data room integrity audit &middot; {html.escape(report.generated_at)}</p>
<div class="stats">
  <span class="pill">documents <b>{len(report.packed.documents)}</b></span>
  <span class="pill">context <b>{report.packed.est_tokens:,}</b> tokens (est.)</span>
  <span class="pill high">high <b>{counts['high']}</b></span>
  <span class="pill medium">medium <b>{counts['medium']}</b></span>
  <span class="pill low">low <b>{counts['low']}</b></span>
  <span class="pill">{html.escape(report.model)} &middot; effort <b>{html.escape(report.effort)}</b></span>
</div>
<p class="sub">{usage}</p>
{comparison_html}
<h2>Findings</h2>
{''.join(cards) if cards else '<p class="sub">No findings.</p>'}
<footer>One request &middot; whole corpus &middot; no chunking, no retrieval. Built with SubQ Savant 1.4.</footer>
</main></body></html>"""
