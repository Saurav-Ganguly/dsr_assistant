# Handoff: BOQ rate check (branch `boq-check`)

Written 2026-08-06, updated the same day once the feature was wired in and driven
through a browser. Read this before touching anything.

Upload an .xlsx Bill of Quantities; the app finds the priced sheet, reads the line
items, and reports what it can verify and what it cannot. v1 (tag `v1`, on `main`)
answers that one item at a time through chat. This does a whole workbook at once.

## Read first, in this order

1. `docs/superpowers/specs/2026-08-06-boq-rate-check-design.md` — the full design.
   It is committed and approved. Do not redesign; implement it.
2. `README.md` — what v1 is and what data lives where.
3. This file.

## Where the work stands

The feature is built, wired in and driven end to end through a browser against both
sample workbooks. Four modules were drafted by an external coding agent (kimi via
opencode) against frozen interface contracts, then corrected:

| File | Status |
|---|---|
| `app/boq_parse.py` | Verified 7/7 on the corrected criteria below. |
| `app/boq_checks.py` | Zero findings on the clean DSR 2023 sample; one true positive on the culvert file (row 38, see below). |
| `app/boq_api.py` | Both endpoints driven by `scripts/test_boq_api.py`, which passes. |
| `web/boq.js` | Rendered and clicked through in Chromium in both themes. |

Wiring: `app/main.py` includes the router; `web/index.html` carries the two-tab
switcher (`#chatview` / `#boqview` / `#boqpane`), `window.showTab` and the
`/static/boq.js` tag. `openSource(code)` and `ask()` are index.html's and are called,
not redefined.

## Running it

```
uv run uvicorn app.main:app --port 8077
uv run --env PYTHONPATH=. python scripts/test_boq_api.py
```

The server runs **without** `--reload` because its watcher proved unreliable here, so
restart it after every Python or HTML edit.

## What is left

- **The edition evidence panel.** The spec says a file stating no edition should be
  offered evidence ("14 of 14 sampled rates match DSR 2023 exactly. Check rates as
  DSR 2023?"). What exists is a bare checkbox with no sampling behind it. The user is
  being asked to assert the edition rather than being shown why.
- **`total-mismatch` never runs.** `boq_api.check` calls `check_sheet(rows)` without a
  `stated_total`, so the footer TOTAL is never compared against the sum of amounts.
  Nothing parses the footer yet.
- **A code/description mismatch on a non-2023 file may just be renumbering.** Row 38
  of the culvert file is a genuine catch, but the message does not say that a DSR 2016
  file can legitimately number an item differently from DSR 2023.
- `_is_resolvable_code` exists three times: `boq_api.py`, `boq_checks.py`, `boq.js`.

## Corrected acceptance criteria

The original criteria handed to the coding agent contained **three errors of mine**.
Use the corrected set. Getting this wrong will send you chasing bugs that do not exist.

Samples:

```
../dsr/bridge_drawings/sample/ESTIMATE 2 Nos Culvert.xlsx
../dsr/quickboq_research/samples/sample_boq.xlsx
```

1. Culvert: `score_sheets` ranks `Abstract` first, above `SCHEDULE` and `New Abstract`.
2. Culvert: header is row 3; description column is 3 (its header cell is **blank** —
   200-odd spaces — so the column must be inferred, not matched by keyword).
3. Culvert: **34** PRICED/CONTINUATION rows, not 36. Rows 4-39 are 36 data rows, of
   which excel rows 11 and 17 are HEADING. Excel row 13 is CONTINUATION.
4. Culvert: the row at excel_row 36 yields code `"16.50"`, not `"16.5"`.
5. Culvert: edition is year 2016, index 18.0, rebate 9.5.
6. QuickBOQ: header row 5, unit column 4, qty column 5 — note **unit before qty**,
   the opposite of the culvert file. Map columns by keyword, never by position.
7. QuickBOQ: 14 priced rows and `detect_edition` returns **year None**. That file
   contains no mention of "DSR" or any year anywhere. Returning None is correct.
   Never guess a year that is not written in the file.

## Traps that will bite you

**Excel destroys DSR codes.** The code column is typed as numbers, so `16.50` is
stored as the float `16.5`. Those are different items: `16.50` is Glow studs at
Rs 206.30, `16.5` is a zero-rated heading. 154 schedule codes end in a trailing zero.
The cell's `number_format` is the only surviving record. `code_text()` in
`boq_parse.py` handles this correctly and is verified on seven cases —
**do not "simplify" it.**

**The schedule splits a description across two rows.** DSR `13.4.1` reads
`1:4 (1 cement: 4 coarse sand)`; "12 mm cement plaster" lives on parent row `13.4`.
BOQs write it out in full. `tools.get_item()` returns the combined description in the
`description` key, so the matcher reads that directly. Matching the child row alone
would flag all 14 clean rows as mismatches.

**A hidden sheet may belong to a different project.** `New Abstract` in the culvert
file is hidden, priced on DSR 2014, carries `#REF!` cells, and is for a different job
("8 nos. culvert" vs "02 Nos. existing culvert"). This is why the design has a
confirmation step showing the detected sheet and its name of work. Do not remove it.

**Editions.** The app holds DSR 2023 printed rates with **no indexation, by design**.
The culvert file is DSR 2016 x 1.18 cost index x 0.905 rebate (factor 1.0679 exactly).
Structural and arithmetic checks run on any edition; the rate comparison runs only on
DSR 2023. Never apply an index — verification needs the printed figure to check
against, not an adjusted one.

**An id selector outranks `[hidden]`.** `#boqview{display:flex}` beat the browser's
own `[hidden]{display:none}`, so the BOQ pane rendered on top of the conversation on
first load. `#boqview[hidden]{display:none}` is what fixes it, not inline styles.

**`/static` needs `Cache-Control: no-cache` too.** Without it the browser applies
heuristic freshness and keeps serving the previous `boq.js`, so an edited interface
silently runs the old build. `index()` already solved this for the page itself;
`RevalidatedStatics` in `main.py` now does the same for the scripts.

**Cross-sheet discrepancy, deliberately out of scope.** The culvert `Abstract` prices
item 9 at Rs 6,462.60 while `SCHEDULE` prices the same description, quantity and unit
at Rs 9,435.05. Real, and worth catching eventually. It needs sheet pairing and was
cut from this increment. See the spec's "Out of scope".

## What the external agent got wrong, so you can spot the pattern

Its first draft scored 1/7. Every failure came from one habit: **inventing constraints
the spec never stated.** It added `required = {"description", "qty", "rate"}` to header
detection, and the culvert `Abstract` has a blank description header — so five of six
columns matched and the sheet was rejected entirely, making `SCHEDULE` win the scoring.
That is exactly the wrong-sheet failure the design exists to prevent.

It also invented an `_ANALYSIS_ONLY_KEYWORDS` blocklist. Both were removed in round 2.

If you delegate further work, state the constraints exhaustively and check for added
rules that were not asked for. It followed explicit instructions well and filled
silence badly.

## Conventions (from CLAUDE.md, non-negotiable)

- `uv` only: `uv run xxx`, never bare `python`; `uv add xxx`, never `pip install`.
- No emojis anywhere, including strings, logs and UI text.
- Do not program defensively. No broad try/except, no speculative options or config
  knobs, no rules the spec did not ask for.
- Short modules, short functions, clear names. Docstrings where the purpose is not
  obvious; comment the WHY, not the WHAT, and sparingly.
- Identify root cause before fixing. Prove the problem first, then fix. One test at a
  time. No workarounds.
- Work incrementally and validate each increment before moving on.
