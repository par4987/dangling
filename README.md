# Dangling

**A data room integrity auditor that reads the whole data room in one SubQ Savant request.**

Point it at a folder of contracts, schedules, exhibits and side letters. It returns every
dangling reference, duplicated definition, contradictory number and orphan document, each with
a severity and a verbatim quote. No chunking, no embeddings, no retrieval.

Built for [The Contextmaxxing Competition](https://subq.ai/contextmax) with **SubQ Savant 1.4**
(4M-token context).

---

## The problem

A data room is not a pile of independent documents. It is one system that only makes sense
together: a Purchase Agreement refers to `Exhibit F`, `Exhibit F` is a TSA that was never
delivered, the Escrow Agreement resolves claims under `Section 9.9` of a document that ends at
`Section 9.4`, the Purchase Price is defined twice with two different numbers, and a side
letter nobody references quietly reduces the price by US$750,000.

Reviewers find these by hand, late, and expensively. A retrieval pipeline cannot find them at
all, because the most important finding is an **absence**: the retriever always returns the
top-k chunks, so it can never tell you that the exhibit is missing. Proving absence requires
the whole corpus in front of you at once.

## Why long context is load-bearing

| The audit needs | With RAG / chunking | With one 4M-token request |
| --- | --- | --- |
| Prove `Exhibit F` does not exist | Impossible: the retriever returns *something* | Compare every reference against the manifest of what is present |
| Compare `Purchase Price` across 9 documents | Chunks are compared in isolation, definitions get lost | Every definition is in the same context |
| Notice a document nothing references | No query will ever retrieve it | The whole set is visible, so the orphan stands out |
| Follow a cross-reference chain A -> B -> C | Needs multi-hop retrieval, misses C | The chain is just text in context |

If this worked as well on a 128K model with retrieval, it would not be worth building. It does
not: the failure mode of retrieval here is silence, not noise.

## How SubQ Savant is used

1. **One request, whole corpus.** Every readable document is packed into a single Chat
   Completions call, ordered by path and wrapped in stable markers, preceded by a manifest that
   states exactly which documents are present. The manifest is what makes absence checkable.
2. **Structured outputs.** The response is constrained to a JSON Schema
   (`dangling/schema.py`): every finding is `{kind, severity, title, detail, referenced_name,
   evidence[{file, location, quote}]}`. The report is generated from that table, not from prose.
3. **Reasoning effort.** `high` by default, `low`/`max` available (`--effort`). Savant always
   reasons; the effort only changes how much.
4. **Prompt cache.** The packed corpus is byte-stable, and the fingerprint is sent as
   `prompt_cache_key` on every call. Follow-up questions resend the same prefix, so the corpus
   is billed at the cached input rate instead of the full input rate.
5. **Follow-up without losing context.** `dangling ask ROOM "which document controls the
   Closing Date?"` resends the corpus plus the earlier findings and answers from the same
   context, with no re-reading and no summary drift.
6. **Budget control.** `--budget` caps the context. Documents are packed in order; the last one
   is truncated with an explicit marker if needed, and anything else is reported as omitted.

## Quickstart

Requires Python 3.10+. **No hard dependencies** (the client is `urllib`; DOCX is read with
`zipfile`; PDF needs `pypdf` if you have PDFs).

```bash
git clone https://github.com/par4987/dangling && cd dangling
export SUBQ_API_KEY=...        # https://console.subq.ai (or put it in a .env file)

# Audit the sample data room (9 documents, deliberate inconsistencies)
python -m dangling scan examples/data-room --html --out out

# Ask a follow-up over the same room
python -m dangling ask examples/data-room "Which document controls the Closing Date, and why?"

# See exactly what would be sent, without spending a token
python -m dangling pack examples/data-room

# No API key? Run the heuristic baseline only
python -m dangling scan examples/data-room --offline
```

Outputs: `out/report.md`, `out/findings.json`, `out/report.html`.

## Commands

| Command | What it does |
| --- | --- |
| `dangling scan ROOM` | Full audit with Savant (or `--offline` for the regex baseline) |
| `dangling ask ROOM "question"` | Follow-up over the same corpus and findings |
| `dangling pack ROOM` | Print the manifest and stats; `--dump` writes the packed text |
| `dangling baseline ROOM` | Only the offline heuristic checks |

Useful flags for `scan`: `--effort low|high|max`, `--budget TOKENS`, `--max-tokens N`,
`--offline`, `--no-baseline`, `--html`, `--print`.

## The sample data room

`examples/data-room` is a fictional M&A data room (Project Halcón) with **11 deliberate
issues** of 6 kinds, plus **2 more that the first Savant audit found** and were verified by
hand, for **13 ground-truth items** documented in `examples/expected-findings.json`:

- `Exhibit F` (TSA), `Exhibit G` and `Schedule 4.2` referenced but absent
- `Section 9.9` referenced, but the Purchase Agreement ends at `Section 9.4`
- `Purchase Price` defined twice (US$42,000,000 vs US$41,500,000)
- `Escrow Amount` contradictory (US$5,000,000 vs US$4,200,000)
- `Closing Date` contradictory (March 15, 2027 vs March 31, 2027)
- `Key Employee` used but never defined
- a side letter nobody references that reduces the price by US$750,000
- FY2025 revenue contradictory (US$18,400,000 vs US$17,900,000)
- the Company's legal name and jurisdiction disagree (`Nebula Analytics, Inc.` vs `S.A.S.`)

### Score it

```bash
python scripts/eval_findings.py out/findings.json        # score a Savant scan
python scripts/eval_findings.py --baseline examples/data-room   # score the regex baseline
```

The evaluator matches each prediction against the ground truth by keyword groups, so each
ground-truth item can be matched once and duplicates count as false positives.

**Measured on the sample room** (one Savant request versus the regex baseline):

| | Regex baseline | SubQ Savant, whole room |
| --- | ---: | ---: |
| Ground-truth items | 13 | 13 |
| Predictions | 7 | 16 |
| Matched | 5 | 13 |
| Planted issues found | 5 / 11 | **11 / 11** |
| Found by audit (not planted) | 0 | **2** |
| **Recall** | **38.5%** | **100%** |
| **Precision** | **71.4%** | **81.2%** |

The Savant run: 16 findings (4 high, 8 medium, 4 low), 4,294 input tokens, 15,468 output
tokens (reasoning included), about US$0.008, 120.8 s, **one request**. Besides the 11 planted
issues it reported the Purchase Agreement tying the escrow to `Section 9.4` (Effect of
Termination, not indemnification) and the Side Letter relying on a September 28 letter that is
not in the room. Both were checked by hand and added to the ground truth with
`"source": "found-by-audit"`.

The baseline finds the references and the duplicated term. It misses every semantic
contradiction, the undefined term, and the orphan side letter, because none of those are
visible in a single document or to a regex. That gap is the project.

These are single-run numbers: indicative, not a benchmark. Run `scan` yourself and
`eval_findings.py` prints your own recall and precision.

At 100x the size the audit does not degrade. On a 409-document room generated by
`scripts/make_large_room.py` (~400k tokens, same ground truth), one request returned 18 findings
with all 13 ground-truth items matched: 100% recall, 72% precision, US$0.048. The extra findings
are further observations on the core documents (a term used but never defined, an empty
conditions section, a duplicate of the side-letter finding), not noise from the haystack.

## Architecture

```
dangling/
  ingest.py    data room -> Document(rel_path, kind, text)        (txt/md/csv/json/xml/docx/pdf)
  pack.py      Documents -> one long-context request + manifest   (stable prefix, budget, fingerprint)
  schema.py    JSON Schema for the structured output
  analyze.py   system prompt, scan(), ask()
  llm.py       minimal SubQ client (urllib, retries, usage, cost)
  baseline.py  the regex baseline the audit is measured against
  report.py    Markdown / HTML / JSON report
  cli.py       python -m dangling
examples/
  data-room/           the sample room (9 documents)
  expected-findings.json  ground truth for the 13 issues
scripts/
  eval_findings.py     precision / recall against the ground truth
  make_big_room.py     replicate the room to exercise 1M+ token packing offline
docs/
  launch.md            X post drafts, demo script and entry form text
tests/                 41 unit tests, no network
```

Flow: `ingest -> pack -> Savant (structured output) -> report`, with `baseline` running in
parallel for the comparison.

## Design notes

- **No hard dependencies.** The API is OpenAI-compatible, but the project ships its own tiny
  `urllib` client, so it runs anywhere Python runs. `pypdf` is optional for PDFs.
- **The manifest is part of the prompt.** It is the list of what exists; the model checks
  references against it. Without it, "missing" is just a guess.
- **Stable prefix, cache-friendly.** Documents are sorted by path and wrapped in fixed markers,
  so two runs on the same room share a byte-identical prefix and hit the prompt cache.
- **Estimates are labelled as estimates.** The API ships no tokenizer; the project uses
  chars/4 and says so everywhere. Costs use the published Savant 1.4 rates.
- **Evidence or it did not happen.** Every finding must carry a verbatim quote with a file and
  a location. The evaluator and a human reviewer can both check it.
- **Failures are visible.** Unreadable files are listed as skipped, omitted documents are
  warned about on stderr, and an empty model response raises instead of producing an empty
  report.

## Limits

- The heuristic baseline is a comparison point, not a product: it can produce false positives
  on section numbers.
- Long context is not free of errors: a single request can still miss something. The
  structured output and the ground-truth eval make misses measurable instead of invisible.
- `--budget` truncation can hide an issue in the truncated tail. The report records what was
  truncated.
- This is a review aid for a data room, not legal advice.

## License

MIT.
