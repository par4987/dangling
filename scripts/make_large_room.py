#!/usr/bin/env python
"""Generate a large, varied synthetic M&A data room around the sample deal.

    python scripts/make_large_room.py --docs 400 --out examples/large-room

The sample room (examples/data-room) is the core deal and keeps its planted
issues; this script adds hundreds of plausible ancillary documents around it so
the same audit has to run over a much larger haystack. The ground truth stays
examples/expected-findings.json.
"""

import argparse
import random
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUYER = "Halcyon Systems, Inc."
TARGET = "Nebula Analytics, Inc."
SELLER = "Nebula Holdings, LLC"

VENDORS = [
    "Andean Retail Group", "Cloudspan, Inc.", "Meridian Legal LLP", "Quintero Audit S.R.L.",
    "First Meridian Bank, N.A.", "Cobalt Logistics S.A.", "Northwind Datacenters",
    "Pampa Software Factory", "Riva Insurance Brokers", "Helios Payroll Services",
]
COUNTRIES = ["Chile", "Argentina", "Uruguay", "Mexico", "Spain", "Brazil", "Peru", "Colombia"]
KINDS = ["Vendor Agreement", "Policy", "HR Record", "Correspondence", "Financial Document", "Technical Document"]
OBJECTS = ["handling unit", "delivery note", "inspection record", "stock transfer", "user account", "interface log", "batch record", "service level report", "invoice", "purchase order"]
EVENTS = ["closing", "termination", "final payment", "audit", "delivery", "acceptance"]
SYSTEMS = ["the ERP", "the warehouse system", "the payroll system", "the document repository"]

CLAUSES = [
    "{party} shall keep a written record of every {object} for at least {years} years after the {event}, and shall make it available to {other} within {days} business days of a written request.",
    "Neither {party} nor its affiliates may disclose the terms of this document to a third party without the prior written consent of {other}.",
    "{party} is responsible for the accuracy of the {object} it submits, and {other} may reject any submission that is incomplete or inconsistent with the records kept in {system}.",
    "Any change to the {object} requires a written change request approved by both {party} and {other}; verbal approvals have no effect.",
    "{party} shall notify {other} within {days} business days of becoming aware of any incident affecting the {object} or the security of the data processed under this document.",
    "The fees payable under this document are invoiced monthly in arrears and are due within {days} days of receipt of a valid invoice.",
    "{other} may audit {party}'s compliance with this document once per calendar year, during normal business hours and with {days} days' notice.",
    "{party} shall maintain insurance covering its obligations under this document with a reputable insurer, and shall provide evidence of cover on request.",
    "This document is governed by the laws of {country}, excluding its conflict-of-laws rules, and the courts of its capital have exclusive jurisdiction.",
    "If any provision of this document is held to be invalid, the remaining provisions remain in full force, and the parties shall replace the invalid provision by one that achieves the same purpose.",
    "{party} shall ensure that its personnel with access to the {object} are trained on data protection at least once every {years} years.",
    "{other} may suspend access to {system} if {party} fails to remedy a material breach within {days} days of written notice.",
]


def fill(rng, template, party, other):
    return template.format(
        party=party,
        other=other,
        object=rng.choice(OBJECTS),
        event=rng.choice(EVENTS),
        years=rng.choice([3, 5, 7, 10]),
        days=rng.choice([5, 10, 15, 30, 60]),
        system=rng.choice(SYSTEMS),
        country=rng.choice(COUNTRIES),
    )


def make_document(rng, index):
    kind = rng.choice(KINDS)
    vendor = rng.choice(VENDORS)
    party, other = (vendor, TARGET) if rng.random() < 0.5 else (TARGET, vendor)
    year = rng.choice([2022, 2023, 2024, 2025, 2026])
    title = f"{kind} - {vendor} - {index:04d}"
    lines = [
        f"# {title}",
        "",
        f"- Document ID: D-{index:04d}",
        f"- Date: {year}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d}",
        f"- Owner: {rng.choice(['Legal', 'Finance', 'Operations', 'HR', 'IT'])}",
        "",
        "## 1. Purpose",
        "",
        f"This document records the {kind.lower()} between {party} and {other} for {TARGET}.",
        "",
    ]
    for section in range(2, rng.randrange(8, 16)):
        lines += [
            f"## {section}. {rng.choice(['Obligations', 'Records', 'Security', 'Fees', 'Term and termination', 'Liability', 'Data protection', 'Audit rights', 'Governing law'])}",
            "",
        ]
        for _ in range(rng.randrange(1, 4)):
            lines += [fill(rng, rng.choice(CLAUSES), party, other), ""]
    name = f"{index:04d}-{kind.lower().replace(' ', '-')}.md"
    return f"{kind.split()[0].lower()}/{name}", "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=int, default=400)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(ROOT / "examples" / "large-room"))
    parser.add_argument("--core", default=str(ROOT / "examples" / "data-room"), help="Sample room to embed as the core deal.")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    core = Path(args.core)
    if core.is_dir():
        shutil.copytree(core, out, dirs_exist_ok=True)
    total = 0
    for index in range(1, args.docs + 1):
        relative, content = make_document(rng, index)
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        total += len(content)
    print(f"wrote {args.docs} documents, {total:,} chars (~{total // 4:,} tokens) to {out}")


if __name__ == "__main__":
    main()
