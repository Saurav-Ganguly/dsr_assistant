# BOQ rate check — design

Upload an .xlsx Bill of Quantities. The app finds the priced sheet, reads the line
items, and reports what it can verify and what it cannot. It never rewrites the
uploaded file and never invents a rate.

This is v2 of DSR Assistant. v1 answers "is this item as per DSR and is the rate
right?" one item at a time, through chat. This answers it for a whole workbook at once.

## What the samples proved

Two real workbooks shaped every decision below.

`dsr/bridge_drawings/sample/ESTIMATE 2 Nos Culvert.xlsx` — 15 sheets, 9 hidden, one
priced BOQ (`Abstract`, 36 line items), priced on DSR 2016.

`dsr/quickboq_research/samples/sample_boq.xlsx` — 2 sheets, 14 line items, DSR 2023.

### Excel silently destroys DSR codes

The code column is typed as numbers, so `16.50` is stored as the float `16.5`. Those
are different items:

| Typed | Stored | DSR 2023 |
|---|---|---|
| `16.50` | `16.5` | **16.50** Glow studs, each, Rs 206.30 · **16.5** water bound macadam, a zero-rated heading |
| `15.30` | `15.3` | **15.30** dismantling jack arch roofing, sqm, Rs 253.90 · **15.3** demolishing RCC, cum, Rs 3,551.25 |

154 codes in the schedule end in a trailing zero, so this is not a corner case. The
cell's `number_format` is the only surviving record of the trailing zero: cell `A36`
of `Abstract` holds `16.5` with format `0.00`.

The workbook also proves the error runs the other way. `Sheet3` labels the
"Demolishing R.C.C. work" item `(15.30)`, but that description is `15.3`. The code and
the description disagree, and only checking both catches it.

### The schedule splits a description across two rows

DSR `13.4.1` reads `1:4 (1 cement: 4 coarse sand)`; the words "12 mm cement plaster"
live on parent row `13.4`. A BOQ writes the description out in full. Matching against
the child `description` alone flags all 14 QuickBOQ rows as mismatches — a 100% false
positive rate. Match against `full_description`, which the database already stores as
parent + child.

### Column order is not stable

The culvert file is `Qty | Unit`; QuickBOQ is `Unit | Qty`. Map columns by header
keyword, never by position.

### A hidden sheet can belong to a different project

`New Abstract` is hidden, priced on DSR 2014, carries `#REF!` cells, and its name of
work is "Construction of 8 nos. culvert" — a different job from the visible
`Abstract`'s "02 Nos. existing culvert". Silently auditing it would produce a
confident, wrong result.

### Other traps present in the samples

Non-DSR codes `A/R` (analysis of rate) and `M/R` (market rate); composites
`15.60+ A/R` and `16.42+A/R`; parent heading rows with a code but no qty or rate
(`2.26`, `5.9`); priced rows with a blank code inheriting the heading above; header on
row 3 in one file and row 5 in the other; merged cells across headers; units written
`Cum`, `Cum.`, `Sqm.`, `Kg`, `Kg.`, `kg`, `MT`, `Per Job`, `Hours`; footer rows for
TOTAL, 1% contingencies, 1% labour cess, 1% third-party QC; float noise, with one
amount stored as `64004.99999999999`; and codes carrying a letter mid-string
(`5.22A.6`).

## Editions

The culvert estimate is priced on DSR 2016 x 1.18 cost index x 0.905 tender rebate —
factor 1.0679 exactly, verified across nine rows. DSR Assistant holds DSR 2023 printed
rates with no indexation, by design.

So the checks split. Structural and arithmetic checks run on any edition; the rate
comparison runs only when the workbook is DSR 2023. On a 2016 file the app says
plainly why it did not compare rates. It never applies an index itself: verification
needs the printed figure to check against, not an adjusted one.

## Architecture

Two new modules, matching the existing flat `app/` layout:

```
app/boq_parse.py    open the workbook, score sheets, find the header, map columns,
                    recover codes, extract and classify rows
app/boq_checks.py   the check rules, each a small function returning findings
```

Three endpoints in `main.py`, and one new tab in `web/index.html`.

No model is involved in the upload or check path. The LLM retrieves and drafts; this
feature is deterministic code end to end.

### Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/boq/inspect` | multipart upload; returns sheet candidates, proposed sheet, column mapping, detected edition, row counts |
| POST | `/api/boq/check` | takes the upload token plus any sheet or mapping override; returns every parsed row with its findings attached, plus the sheet-level findings |

Two endpoints, not three: the table needs the rows and the findings together, so one
response carries both.

The parsed workbook is held in a module-level dict keyed by an upload token, the same
way `main.py` already caches open PDFs in `_docs`. Single user, no persistence — the
existing design. A token is dropped when a new file is uploaded.

## Reading the workbook

### Sheet selection

Score each sheet on: a header row containing qty/unit/rate/amount labels, and the
count of rows carrying a numeric qty *and* a numeric rate *and* a text description.
Penalise hidden sheets and sheets containing `#REF!`.

The app proposes the winner with its score reason and the name of work it found. The
user confirms or picks another sheet from a dropdown. Showing the name of work is what
catches the `New Abstract` case.

### Header row

Scan the first 15 rows for one where three or more cells match these keyword sets:

| Column | Keywords |
|---|---|
| code | `dsr`, `code`, `item` |
| description | `description`, `particulars`, `item of work` |
| qty | `qty`, `quantity` |
| unit | `unit` |
| rate | `rate` |
| amount | `amount`, `cost` |

Merged cells read from the top-left of their range.

### Code recovery

```python
def code_text(cell):
    """The code as the estimator typed it, not as Excel stored it.

    16.50 is stored as the float 16.5, and 16.5 is a different item (a zero-rated
    heading, against Glow studs at Rs 206.30). The cell's number format is the only
    surviving record of the trailing zero.
    """
```

A string cell is taken as-is. A numeric cell is rendered through its `number_format`,
so `0.00` recovers `16.50`. When the format is `General` and both `x.N` and `x.N0`
exist in the schedule, the code is genuinely ambiguous: resolve by description and
state in the finding which reading was chosen and why.

### Row classification

Walk from the header until a stop row, matched on `TOTAL`, `GRAND TOTAL`, `Add ...%`,
or `Say Rs`. Each row is one of:

| Class | Shape |
|---|---|
| HEADING | code and description, no qty or rate |
| PRICED | qty and rate present |
| CONTINUATION | qty and rate but no code — inherits the heading above |
| NOTE | text only |
| UNPARSEABLE | error cells, or a shape that cannot be read |

### Edition detection

Regex the title rows and column headers for `DSR\s*20\d\d` and
`(\d+(\.\d+)?)\s*%\s*cost index`. The culvert file yields "DSR 2016, 18% index, less
9.5%" from its own column header text.

**Most files say nothing.** The QuickBOQ workbook contains no mention of "DSR" or any
year anywhere, yet all 14 of its rows match DSR 2023 rates to the paisa. Refusing to
check rates on a file like that would fail the commonest real case, so text detection
alone is not enough.

When no edition is stated, sample the rows whose codes resolve and compare them
against DSR 2023. Report the evidence and let the user decide:

> No edition stated in the file. 14 of 14 sampled rates match DSR 2023 exactly.
> Check rates as DSR 2023?

This is evidence offered for confirmation, never an assumption applied silently. If
few rows match, say so and leave rate checks off. The user can always set the edition
by hand.

## The checks

Each is a small function returning zero or more findings.

| # | Check | Runs on |
|---|---|---|
| 1 | Code is resolvable — `A/R`, `M/R`, composites and blanks are listed as *not checked, needs its own rate analysis* | all editions |
| 2 | Code exists in DSR 2023 | all editions |
| 3 | Code is a heading (rate 0) quoted as a priced item | all editions |
| 4 | Code is one of the 18 quarantined rows | all editions |
| 5 | Description matches the code's `full_description` | all editions |
| 6 | Unit matches, after normalising `Cum.` / `Sqm.` / `kg` | all editions |
| 7 | Rate matches the printed DSR rate, with variance % | DSR 2023 only |
| 8 | `amount == qty x rate` | all editions |

Sheet-level checks: duplicate codes; `TOTAL` against the sum of amounts; and the
footer percentages against their stated base.

Checks 1-6 and 8 run regardless of edition, which is what gives the feature teeth on
the 2016 culvert file.

Numeric comparisons use a relative tolerance, never equality — the QuickBOQ sheet
stores an amount as `64004.99999999999`.

Description matching compares the BOQ text against the item's `full_description` by
overlap of normalised significant words, ignoring case, punctuation and the filler
words that appear in nearly every DSR description (`providing`, `laying`, `including`,
`etc`, `all`, `work`, `position`, `complete`). The threshold is fixed by the samples:
all 14 QuickBOQ rows must pass, and a code swapped for a wrong one must fail.

## Interface

`<main>` keeps its two panes. The left pane's head grows a two-tab switcher,
`Conversation` and `BOQ check`. The right pane, the PDF viewer, is untouched and
shared by both tabs.

Tabs rather than a chat message, because a deterministic check rendered inside the
chat stream reads as model output, and the whole claim of this feature is that no
model touched it. A findings table is also a document to scan and revisit, not a turn
that scrolls away.

Flow: upload, then a confirmation panel showing sheet, column mapping, detected
edition and row count, then the findings table.

- Clicking a checked row opens the existing PDF pane with the item boxed on its
  schedule page.
- Clicking an unchecked row switches to the Conversation tab with the row's
  description in the input, where the search tools and PDF already work.

Summary line, for example: *36 rows — 27 checked, 9 need a rate analysis, 4 findings.*

## Errors

| Case | Behaviour |
|---|---|
| `.xls` upload | openpyxl cannot read it; say so plainly |
| `#REF!` / `#VALUE!` cells | row marked UNPARSEABLE and listed, never silently dropped |
| No sheet scores above threshold | say so, and offer the dropdown anyway |
| No header row found | say so, and let the user pick the header row |

## Testing

Two golden tests against the real files.

**Culvert** — `Abstract` is selected over `New Abstract`; 36 priced rows extracted;
`16.5` with format `0.00` resolves to `16.50`; edition detected as 2016 at factor
1.0679; rate checks suppressed; arithmetic checks run.

**QuickBOQ** — header found on row 5; `Unit | Qty` order mapped correctly; edition
detected as 2023; all 14 rows pass with **zero findings**.

A false-positive test matters as much as a true-positive one. A checker that cries
wolf on a clean file is worse than no checker.

## Out of scope

Deliberately excluded from this increment:

- **Cross-sheet consistency.** `Abstract` prices item 9 at Rs 6,462.60 while
  `SCHEDULE` prices the same description, qty and unit at Rs 9,435.05. A real
  discrepancy, but finding it needs sheet pairing.
- **Excel export.** The findings table first; a downloadable annotated workbook only
  once the checks are proven right.
- **Automatic description search for uncoded rows.** `A/R` means non-scheduled by
  definition, so searching the schedule for it mostly wastes time. Search stays
  on-demand, one row at a time, through the chat tab.
- **Cost-index arithmetic.** The app does not apply or verify an index. Rates are
  quoted exactly as printed.
