# Launch kit - Dangling

Everything you need to enter the Contextmaxxing Competition. Fill in the repo URL and your handle.

## X post

### Short (fits the classic 280 limit)

> Data rooms are audited doc by doc, so nobody notices Exhibit F was never delivered or a
> side letter quietly changed the price.
>
> Dangling reads the WHOLE room in one @subquadratic Savant request (4M ctx, no RAG) and
> returns every dangling ref, contradiction and orphan, with a quote.
>
> #BuiltWithSavant #contest

### Long version

> Every M&A data room has the same silent bugs: a reference to an exhibit that was never
> delivered, the same term defined twice with two different numbers, a side letter nobody
> references that moves US$750,000.
>
> Reviewers find them by hand, late and expensively. RAG bots cannot find the most important
> one at all, because the answer is an ABSENCE: a retriever always returns something.
>
> Dangling packs the entire room into one @subquadratic Savant request (4M-token context,
> structured JSON output) and returns every finding with file, section and verbatim quote.
> Follow-up questions reuse the cached corpus.
>
> On the sample room, the regex baseline catches 45% of the 11 planted issues. The rest need
> the whole corpus read together.
>
> Repo: https://github.com/par4987/dangling
> #BuiltWithSavant #contest

## 90-second demo script

| Time | On screen | Voice-over |
| --- | --- | --- |
| 0:00-0:08 | The data room folder | "This is one M&A data room: nine documents, one deal." |
| 0:08-0:20 | Scroll a contract with `Exhibit F` highlighted | "A reviewer reads them one at a time. A RAG bot can't answer the key question: does Exhibit F exist at all?" |
| 0:20-0:35 | `python -m dangling scan examples/data-room --html` and the stats line | "Dangling packs the whole room into a single SubQ Savant request. No chunking, no retrieval." |
| 0:35-1:05 | The HTML report, zoom on the side letter and the escrow finding | "Eleven issues, each with a severity and a verbatim quote: the escrow amount disagrees, the closing date disagrees, and this side letter is referenced by nothing while it cuts the price." |
| 1:05-1:20 | `python scripts/eval_findings.py --baseline examples/data-room` | "The regex baseline gets 45% of them. The semantic contradictions need the whole corpus at once." |
| 1:20-1:30 | Follow-up question answer + repo URL | "Then ask follow-ups over the same cached context. Built with Savant." |

## Screenshots to capture

1. The packed request stats (`9 documents, 14,937 chars, ~3,734 tokens - one request`).
2. The HTML report with at least one HIGH finding and its quote.
3. The baseline-vs-Savant table.
4. Terminal: the regex baseline score next to the Savant score.

## Entry form

**Project name:** Dangling

**Short description (up to 500 characters):**

> Dangling is a data room integrity auditor built on SubQ Savant's 4M-token context. It packs an
> entire data room - contracts, exhibits, schedules, side letters - into one request and returns
> dangling references, duplicate definitions, contradictions and orphan documents as structured
> findings with verbatim evidence. No chunking, no retrieval: proving that an exhibit is absent is
> impossible with top-k retrieval. Ships a sample room, a ground truth of 11 planted issues, an
> evaluator and a 41-test suite.

**Repo:** https://github.com/par4987/dangling

**X post:** <your post URL>
