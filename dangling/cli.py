"""Command line interface: ``python -m dangling``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .analyze import ask, scan
from .baseline import run_baseline
from .ingest import Document, load_documents, room_stats
from .llm import SubQClient, SubQError, Usage, load_dotenv
from .pack import DEFAULT_MAX_TOKENS, PackedCorpus, pack_documents
from .report import Report, render_html, render_json, render_markdown

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_API = 3
EXIT_EMPTY = 4


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def _load_room(path: str, budget: int) -> tuple[list[Document], PackedCorpus]:
    documents = load_documents([path])
    stats = room_stats(documents)
    if not stats["readable"]:
        print(
            f"error: no readable documents in {path!r} "
            f"({stats['files']} files, {stats['skipped']} skipped)",
            file=sys.stderr,
        )
        raise SystemExit(EXIT_EMPTY)
    packed = pack_documents(documents, max_tokens=budget)
    for document in packed.omitted:
        print(
            f"[dangling] warning: {document.rel_path} omitted ({document.note or 'over budget'})",
            file=sys.stderr,
        )
    return documents, packed


def _header(packed: PackedCorpus, path: str) -> None:
    print(f"[dangling] room: {path}")
    stats = packed.stats()
    print(
        f"[dangling] {stats['documents']} documents, {packed.chars:,} chars, "
        f"~{packed.est_tokens:,} tokens (estimated) - fingerprint {packed.fingerprint}"
    )


def _write_outputs(report: Report, out_dir: Path, *, want_html: bool, want_print: bool) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    markdown = render_markdown(report)
    md_path = out_dir / "report.md"
    md_path.write_text(markdown, encoding="utf-8")
    written.append(md_path)
    json_path = out_dir / "findings.json"
    json_path.write_text(render_json(report), encoding="utf-8")
    written.append(json_path)
    if want_html:
        html_path = out_dir / "report.html"
        html_path.write_text(render_html(report), encoding="utf-8")
        written.append(html_path)
    if want_print:
        print(markdown)
    return written


def _usage_line(usage: Usage, elapsed: float | None) -> str:
    parts = [
        f"{usage.prompt_tokens:,} input ({usage.cached_tokens:,} cached)",
        f"{usage.completion_tokens:,} output",
        f"~${usage.cost_usd():.4f}",
    ]
    if elapsed is not None:
        parts.append(f"{elapsed:,.1f}s")
    return " - ".join(parts)


def cmd_scan(args: argparse.Namespace) -> int:
    documents, packed = _load_room(args.room, args.budget)
    _header(packed, args.room)
    baseline_result = None if args.no_baseline else run_baseline(documents)
    offline = args.offline or not os.environ.get("SUBQ_API_KEY")
    out_dir = Path(args.out)

    if offline:
        if not args.offline:
            print("[dangling] SUBQ_API_KEY is not set: running the offline baseline only", file=sys.stderr)
        findings = baseline_result.findings if baseline_result else []
        notes = list(baseline_result.notes) if baseline_result else []
        notes.append("Offline mode: heuristic baseline only, no model was called.")
        report = Report(
            room=Path(args.room).resolve().name,
            packed=packed,
            findings=findings,
            summary={"notes": "Heuristic baseline only."},
            mode="offline",
            notes=notes,
        )
        counts = report.counts()
        print(
            f"[dangling] offline baseline: {len(findings)} findings "
            f"({counts['high']} high, {counts['medium']} medium, {counts['low']} low)"
        )
    else:
        client = SubQClient(model=args.model)
        print(f"[dangling] sending one request to {client.model} (effort {args.effort})...")
        result = scan(client, packed, effort=args.effort, max_tokens=args.max_tokens)
        counts = result.counts()
        print(
            f"[dangling] {len(result.findings)} findings "
            f"({counts['high']} high, {counts['medium']} medium, {counts['low']} low) - "
            f"{_usage_line(result.usage, result.elapsed_s)}"
        )
        report = Report(
            room=Path(args.room).resolve().name,
            packed=packed,
            findings=result.findings,
            summary=result.summary,
            model=result.model,
            effort=result.effort,
            mode="savant",
            usage=result.usage,
            elapsed_s=result.elapsed_s,
            baseline=baseline_result.findings if baseline_result else None,
        )

    written = _write_outputs(report, out_dir, want_html=args.html, want_print=args.print)
    print("[dangling] wrote " + ", ".join(str(path) for path in written))
    return EXIT_OK


def cmd_ask(args: argparse.Namespace) -> int:
    documents, packed = _load_room(args.room, args.budget)
    _header(packed, args.room)
    prior: list[dict[str, Any]] | None = None
    if args.findings:
        payload = json.loads(Path(args.findings).read_text(encoding="utf-8"))
        prior = payload.get("findings", payload) if isinstance(payload, dict) else payload
    client = SubQClient(model=args.model)
    result = ask(
        client,
        packed,
        args.question,
        findings=prior,
        effort=args.effort,
        max_tokens=args.max_tokens,
    )
    print()
    print(result.answer)
    print()
    print(f"[dangling] {_usage_line(result.usage, result.elapsed_s)}")
    return EXIT_OK


def cmd_pack(args: argparse.Namespace) -> int:
    documents, packed = _load_room(args.room, args.budget)
    _header(packed, args.room)
    print()
    manifest_lines = packed.manifest.splitlines()
    if len(manifest_lines) > 40 and not args.full:
        print("\n".join(manifest_lines[:40]))
        print(f"... {len(manifest_lines) - 40} more manifest lines (use --full) ...")
    else:
        print(packed.manifest)
    if packed.omitted:
        print()
        print("Omitted:", ", ".join(d.rel_path for d in packed.omitted))
    if args.dump:
        Path(args.dump).write_text(packed.text, encoding="utf-8")
        print(f"[dangling] packed corpus written to {args.dump}")
    return EXIT_OK


def cmd_baseline(args: argparse.Namespace) -> int:
    documents = load_documents([args.room])
    _header(pack_documents(documents, max_tokens=args.budget), args.room)
    result = run_baseline(documents)
    if args.json:
        print(json.dumps({"findings": result.findings, "notes": result.notes}, indent=2, ensure_ascii=False))
        return EXIT_OK
    print()
    for finding in result.findings:
        print(f"{finding['id']} [{finding['severity']}] {finding['title']}")
        for item in finding.get("evidence", []):
            print(f"    {item['file']}: {item['quote'][:160]}")
    print()
    for note in result.notes:
        print(f"note: {note}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dangling",
        description=(
            "Data room integrity auditor. Reads an entire data room in one SubQ Savant "
            "request and reports dangling references, duplicate definitions and "
            "contradictions that only exist across documents."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(target: argparse.ArgumentParser) -> None:
        target.add_argument("room", help="Data room directory or a single file.")
        target.add_argument(
            "--budget",
            type=int,
            default=DEFAULT_MAX_TOKENS,
            help=f"Context budget in tokens (default {DEFAULT_MAX_TOKENS:,}).",
        )

    scan_parser = sub.add_parser("scan", help="Audit a data room with Savant (or offline).")
    common(scan_parser)
    scan_parser.add_argument("--out", default="out", help="Output directory (default: out).")
    scan_parser.add_argument("--effort", default="high", choices=["low", "high", "max"])
    scan_parser.add_argument("--max-tokens", type=int, default=32_000, help="Output cap (reasoning included).")
    scan_parser.add_argument("--model", default=None, help="Model id (default: subq-savant-1.4).")
    scan_parser.add_argument("--offline", action="store_true", help="Heuristic baseline only, no API call.")
    scan_parser.add_argument("--no-baseline", action="store_true", help="Skip the regex baseline comparison.")
    scan_parser.add_argument("--html", action="store_true", help="Also write report.html.")
    scan_parser.add_argument("--print", action="store_true", help="Print the Markdown report to stdout.")
    scan_parser.set_defaults(func=cmd_scan)

    ask_parser = sub.add_parser("ask", help="Ask a follow-up question over the same room.")
    common(ask_parser)
    ask_parser.add_argument("question", help="Question about the data room.")
    ask_parser.add_argument("--findings", default=None, help="findings.json from a previous scan.")
    ask_parser.add_argument("--effort", default="high", choices=["low", "high", "max"])
    ask_parser.add_argument("--max-tokens", type=int, default=8_000)
    ask_parser.add_argument("--model", default=None)
    ask_parser.set_defaults(func=cmd_ask)

    pack_parser = sub.add_parser("pack", help="Show what would be sent, without calling the API.")
    common(pack_parser)
    pack_parser.add_argument("--dump", default=None, help="Write the packed corpus to this file.")
    pack_parser.add_argument("--full", action="store_true", help="Print the complete manifest.")
    pack_parser.set_defaults(func=cmd_pack)

    baseline_parser = sub.add_parser("baseline", help="Run only the offline heuristic checks.")
    common(baseline_parser)
    baseline_parser.add_argument("--json", action="store_true", help="Print findings as JSON.")
    baseline_parser.set_defaults(func=cmd_baseline)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    load_dotenv()  # so --offline detection and the client see the same configuration
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SubQError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_API
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
