#!/usr/bin/env python
"""Score a findings file against examples/expected-findings.json.

Usage:
    python scripts/eval_findings.py out/findings.json
    python scripts/eval_findings.py --baseline examples/data-room
    python scripts/eval_findings.py out/findings.json --truth examples/expected-findings.json

A prediction matches a ground-truth item when every group in the item's
``match`` list is satisfied by the prediction text (title + detail +
referenced_name + evidence quotes). Each ground-truth item can be matched once,
so duplicate predictions count as false positives - which is the point when
comparing a regex baseline against the long-context audit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def finding_text(finding: dict) -> str:
    parts = [
        str(finding.get("title", "")),
        str(finding.get("detail", "")),
        str(finding.get("referenced_name", "")),
    ]
    for evidence in finding.get("evidence") or []:
        if isinstance(evidence, dict):
            parts.append(str(evidence.get("quote", "")))
    return normalize(" ".join(parts))


def matches(text: str, groups: list[list[str]]) -> int:
    """Number of satisfied groups, or -1 when at least one group is missing."""
    satisfied = 0
    for group in groups:
        if any(alternative.lower() in text for alternative in group):
            satisfied += 1
        else:
            return -1
    return satisfied


def load_predictions(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return payload.get("findings", [])
    return payload


def baseline_predictions(room: Path) -> list[dict]:
    from dangling.baseline import run_baseline
    from dangling.ingest import load_documents

    return run_baseline(load_documents([room])).findings


def evaluate(predictions: list[dict], truth: list[dict]) -> dict:
    matched: dict[str, dict] = {}
    false_positives: list[dict] = []
    for prediction in predictions:
        text = finding_text(prediction)
        best_id, best_score = None, -1
        for item in truth:
            if item["id"] in matched:
                continue
            score = matches(text, item["match"])
            if score > best_score:
                best_id, best_score = item["id"], score
        if best_id is None:
            false_positives.append(prediction)
        else:
            matched[best_id] = prediction
    recall = len(matched) / len(truth) if truth else 0.0
    precision = len(matched) / len(predictions) if predictions else 0.0
    return {
        "matched": matched,
        "false_positives": false_positives,
        "missed": [item for item in truth if item["id"] not in matched],
        "recall": recall,
        "precision": precision,
        "predictions": len(predictions),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("findings", nargs="?", help="findings.json produced by a scan")
    parser.add_argument("--baseline", metavar="ROOM", help="Score the offline regex baseline instead.")
    parser.add_argument("--truth", default=str(ROOT / "examples" / "expected-findings.json"))
    args = parser.parse_args(argv)

    if not args.findings and not args.baseline:
        parser.error("pass a findings file or --baseline ROOM")
    truth_payload = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    truth = truth_payload["findings"]
    if args.baseline:
        predictions = baseline_predictions(Path(args.baseline))
        label = f"regex baseline on {args.baseline}"
    else:
        predictions = load_predictions(Path(args.findings))
        label = str(args.findings)

    result = evaluate(predictions, truth)
    planted = [item for item in truth if item.get("source", "planted") == "planted"]
    planted_found = [item for item in planted if item["id"] in result["matched"]]
    print(f"# {label}")
    print(f"ground truth {len(truth)}  predictions {result['predictions']}  "
          f"matched {len(result['matched'])}")
    print(f"planted issues found {len(planted_found)}/{len(planted)}  "
          f"(+ {len(result['matched']) - len(planted_found)} found by audit)")
    print(f"recall    {result['recall']:.1%}")
    print(f"precision {result['precision']:.1%}")
    print()
    print("## FOUND")
    for item in truth:
        if item["id"] in result["matched"]:
            prediction = result["matched"][item["id"]]
            print(f"  {item['id']}  {item['title']}")
            print(f"         <- {prediction.get('id', '?')} {prediction.get('title', '')}")
    print()
    print("## MISSED")
    for item in result["missed"]:
        print(f"  {item['id']}  {item['title']}")
    print()
    print("## FALSE POSITIVES")
    for prediction in result["false_positives"]:
        print(f"  {prediction.get('id', '?')}  {prediction.get('title', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
