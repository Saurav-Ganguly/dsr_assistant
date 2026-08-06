# DSR Audit Assistant

Agentic RAG over the CPWD Delhi Schedule of Rates 2023 (Civil). Ask in plain English;
every rate the assistant quotes opens the published PDF page beside it with that item's
row boxed, so the figure can be checked against the book.

Built to answer an audit question directly: *for a given BOQ, are the items as per DSR
and are the proper rates applied?* The point of the design is that the answer, the item
code, and the source page are all on screen at once — a rate you cannot trace is a rate
you cannot use in an audit paragraph.

```
you: 9 inch thick brick wall in superstructure, 45 cum at Rs 9,800

  search_dsr  brick work one brick thick superstructure  ->  6.4.1 ...
  check_rate  6.4.1 at 9800                              ->  DSR Rs 9,344.35, +4.87%
  compute     9344.35*45                                 ->  420495.75

  6.4.1  Brick work with common burnt clay F.P.S. (non modular) bricks ...
  DSR 2023 rate Rs 9,344.35 per cum. Correct amount Rs 4,20,495.75.
  [6.4.1] -> Vol 1, page 246, row highlighted
```

## What is in the repo, and what is not

The code is here. The data is not, and cannot be:

| | Size | Why it is not in git |
|---|---|---|
| `DSR_Vol_1_Civil.pdf` | 131 MB | Over GitHub's 100 MB per-file limit |
| `DSR_Vol_2_Civil.pdf` | 101 MB | Over GitHub's 100 MB per-file limit |
| `dsr_civil.db` | 22 MB | Extracted from the CPWD publication; belongs to the `dsr` project |
| `data/chroma` | 35 MB | Derived — rebuild in minutes |
| `data/page_index.db` | 360 KB | Derived — and useless without the PDFs it points into |

So a clone is code plus the four build scripts. Point `DSR_ROOT` at a checkout of the
`dsr` project that holds the PDFs and the extracted SQLite, run the scripts once, and
the app is whole.

## Setup

```
cp .env.example .env          # add your Ollama Cloud key
uv sync
```

`.env`:

| Key | Meaning |
|---|---|
| `OLLAMA_API_KEY` | Ollama Cloud key. Chat only — search never calls out. |
| `OLLAMA_BASE_URL` | `https://ollama.com/v1` |
| `OLLAMA_MODEL` | `gemma4:31b` |
| `DSR_ROOT` | Path to the `dsr` project. Expects `data/dsr_civil.db` and `dsr/civil/DSR_Vol_{1,2}_Civil.pdf`. |

## Build the indexes

Once, in this order. The first run downloads the embedding model (~130 MB).

```
uv run python scripts/build_page_index.py    # locate every item in the source PDFs
uv run python scripts/build_quarantine.py    # flag rows whose rate is not a rate
uv run python scripts/build_vectors.py       # local embeddings
uv run python scripts/verify_page_index.py   # check the rectangles are right
```

## Run

```
uv run uvicorn app.main:app --port 8077
```

Open http://127.0.0.1:8077

## How it works

The model chooses what to look up and how to explain it. It never supplies a number:
every rate comes from a tool result, and every total from the `compute` tool.

| Tool | Purpose |
|---|---|
| `search_dsr` | hybrid search: local embeddings fused with FTS5 bm25 |
| `get_item` | exact code lookup with children and source page |
| `get_rate_analysis` | the DAR recipe: labour, material and carriage inputs |
| `browse_chapter` / `list_chapters` | coverage rather than ranking |
| `check_rate` | compare a BOQ rate and unit against the schedule |
| `compute` | deterministic arithmetic |
| `convert_units` | length, area and volume conversion from a table, not from memory |

**Retrieval** is reciprocal-rank fusion of dense and lexical results. Semantic alone
ranks the chapter-1 carriage entry "Bricks" above real masonry; lexical alone misses
"stop water leaking from terrace". Query tokens are split at digit/letter boundaries so
a user typing `12mm` matches the schedule's `12 mm`, and the conjunctive pass runs before
the disjunctive one so common words like "cement" do not dominate the ranking.

The fused ranking is then reweighted by **what work is being asked about**, because
text similarity cannot see the three distinctions that decide whether a BOQ rate is
right. Repairs to plaster outranked new plaster on every text signal; a foundation
item outranked the superstructure item for a wall; a 7 cm partition ranked beside a
one brick wall. So an item is demoted when its sub-head, its position relative to
plinth, or the thickness it is priced for contradicts the query, and "Extra for ..."
add-on rows are demoted unless an extra was asked for.

**Verification.** Every figure in an answer is checked against the numbers the tools
actually returned, and any that the model produced on its own is named under the
answer. This is not decoration: in testing the model converted feet to metres with a
factor of 3.048, then silently moved the decimal point to make the total look right.
A number that cannot be traced is the whole thing this app exists to prevent.

**Citation** relies on `data/page_index.db`, built by scanning both volumes for each item
code in the code column. Where a code appears twice, the page carrying the item's rate
wins, which separates the rate schedule from the cement-consumption appendix that repeats
every code. 3,897 of 4,192 items are located; on a 400-item sample the code falls inside
the stored rectangle 100% of the time and the rate 94.5%.

The pane cites the number **printed on the page**, not the page's position in the file.
The two are neither equal nor a fixed distance apart: item 6.4.1 is on the 246th page
of volume 1, which the book calls page 118, while 13.4.1 is the 12th page of volume 2
and page 200 of the schedule. Someone verifying a rate has the bound volume open, so
the printed number is the one that helps; the PDF index is shown after it in brackets.

### Layout

```
app/
  main.py       FastAPI: SSE chat, /api/source/{code}, /api/page/{code}.png
  agent.py      the tool-calling loop, the system prompt, the figure check
  tools.py      the eight tools, their schemas, and the dispatcher
  retrieval.py  RRF over Chroma and FTS5, work-context reranking, quarantine filter
  units.py      the conversion table
  store.py      lazy handles to the databases and the embedder
web/index.html  the whole interface: chat left, source PDF right
scripts/        the four one-time index builders
```

## Data notes

- Embeddings are local (`bge-small-en-v1.5`), so search needs no API key. Only the chat
  model is remote.
- The rate is stored in metadata and deliberately kept out of the embedded text: numbers
  carry no retrievable meaning, and a rate revision would otherwise force a re-embed.
- 18 priced rows are quarantined and never returned. Twelve carry composite codes such as
  `6.9 & 6.10` that exist nowhere in the schedule; six are real codes found only on a
  cement-consumption page. In both cases the stored "rate" is quintals of cement per unit
  (brickwork at 1.28), not rupees. See `scripts/build_quarantine.py`.
- Rates are quoted exactly as printed in DSR 2023. No indexation or escalation is applied,
  by design: an auditor needs the printed figure to verify against, not an adjusted one.
- 1,967 of the 2,800 extracted rate analyses are served. The rest are withheld because
  they do not reconcile with the item they are filed against: either the recipe's unit
  disagrees with the schedule's, or its base cost is nowhere near the printed rate once
  the per-10 or per-100 basis in the unit string is divided out. 13.4.1 is 12 mm plaster
  at Rs 357.35 per sqm, but the recipe stored under it is priced per cum and contains
  20 mm stone aggregate and a vibrator. `get_rate_analysis` reports these as unavailable
  rather than showing another item's ingredients.

## Known limits

- Civil only. The E&M and Horticulture schedules are extracted but not wired up.
- 295 items have no located page; the assistant still answers but the pane says so.
- Parent rows priced at 0 are headings and are excluded from search.
- Single user, no persistence: the conversation lives in the browser tab.
