# Open issues for v3

Everything here was measured, not remembered. Where something is suspected rather than
proven it says so. Ordered by what would hurt most in front of a user.

Deployed instance for reproduction: https://dsr-cag.fly.dev

## A. Answers that are wrong or overconfident

### A1. It prices a different material than the one asked for, and still prints a total

Prompt: *"wardrobe of 4ft wide and 3 ft height and 18 inch thicness made of 18 mm
commercial ply both side laminated, how much cost including everything"*

The answer priced `9.169` - **19 mm BWP grade marine ply, IS 710** - against a request for
**18 mm commercial ply**. Marine ply is a materially costlier grade. The substitution was
disclosed in prose and then contradicted by a bold single figure, *Total Estimated Cost:
Rs. 10,840.92*.

It is not even the closest item. `9.157.2` (pre-laminated MDF, **Rs 1,874.70/sqm**) was in
the model's own search results - 28% cheaper and nearer the specification.

A quoted rate for a material the user did not ask for is the most expensive kind of wrong
answer this app can produce, because it looks right.

**Direction:** when no scheduled item matches the stated specification, say so and offer
the candidates with their differences priced. Never fold a substitution into a total.

### A2. The carcass rate is applied to the shutters

The same answer put *Front Shutters: 1 x (1.2192 x 0.9144)* into the area and priced the
whole 4.1806 sqm at `9.169`.

The schedule has a dedicated shutter item: **`9.168`, Rs 2,829.25/sqm**, *"cupboard shutter
with 19 mm thick one side decorative and other side balancing lamination"*. The model cites
`9.168` in its own footnote, but only for hardware.

Carcass and shutter are different items at different rates. This is a costing error, not a
presentation one.

### A3. "Including everything" is answered as if it were complete

The prompt asked for cost including everything. Hardware, hinges, handles and edge banding
are excluded. That exclusion is a footnote under a bold total.

**Direction:** either enumerate what a complete build needs and price each line, or state
plainly at the top that the figure is partial.

### A4. A rounded intermediate is multiplied into the total

Area was rounded to `4.1806` before multiplying, giving **Rs 10,840.92**. Unrounded
(`4.1806368`) gives **Rs 10,841.02**.

Ten paise here, but the method is wrong and scales: intermediates should carry full
precision and only the presented figure should round.

## B. The trust indicators themselves

### B1. The uncomputed-figure guard misfires on "19 mm"

The wardrobe answer ends with:

```
Not computed by a tool: rs 19 - these figures were written by the model, not read from
the schedule or calculated. Check them before use.
```

There is no "Rs 19" in the answer. The guard is reading **"19 mm"** as a rupee figure.

This is worse than a cosmetic bug. A trust indicator that cries wolf teaches users to
ignore it, which disarms it on the day it is right.

**Two further mechanisms, isolated against `_figures` and `_unverified` directly rather
than inferred from the answers they spoiled:**

A **year followed by a comma** reads as a thousands-separated figure. `"Source: CPWD
Civil DSR 2023, item 6.4.1"` flags `2023,` because `\d[\d,]*` swallows the comma. Every
answer that cites its schedule by year is exposed to this, which is nearly all of them.

A **short decimal in a tool result truncates a legitimate rupee figure.** `all_codes`
harvests anything matching `\b\d+(?:\.\d+)+[A-Za-z]?\b` from the tool JSON, and
`_unverified` then strips each as a literal substring. A quantity like `5.50` in an
analysis turns the answer's `Rs 9,675.50` into `Rs 9,67`, which matches no tool number
and is reported as uncomputed:

```
_unverified('The rate is Rs 9,675.50 per cum.', {9675.50}, {'5.50'})  -> ['Rs 9,67']
_unverified('The rate is Rs 9,675.50 per cum.', {9675.50}, {'75.50'}) -> ['Rs 9,6']
```

So the guard is most likely to cry wolf on the rate-analysis answers, where short
decimals are everywhere. The stripping should match on code boundaries rather than as a
bare substring, and the figure pattern should not treat a trailing comma as part of a
number.

### B2. Startup validation confirms the API key is set, not that it works

`config.missing_requirements()` checks `OPENAI_KEY` is non-empty. A wrong, expired or
revoked key passes startup cleanly and fails on the first question.

Proven harmless on the current deployment - the live key works from Fly's IP, verified by a
real query - but the gap is real for any future redeploy or key rotation.

**Direction:** a cheap authenticated call at startup, or a readiness field on `/api/health`
that reports the last upstream result.

### B3. Without reasoning, the model does arithmetic in its head

Measured against the live deployment on gpt-5.6-luna. Asked whether Rs 9,500 per cum is
right for item 4.1.2, the answer says the quote is **"Rs 1,159.15/cum higher"** than the
printed Civil rate. The figure is arithmetically correct - 9,500 minus 8,340.85 - but the
trace carries exactly one tool call, `check_rate`. `compute` was never called, and the
system prompt says to use it for every total and every percentage, even when the sum
looks easy.

The uncomputed-figure guard caught it and named it, which is the guard doing precisely
its job. Worth recording because it is a behaviour change rather than a bug: the gpt-5.6
family cannot use function tools and reasoning together on `/v1/chat/completions`, so the
model runs at `reasoning_effort: "none"` and reaches for mental arithmetic more readily
than one that plans. Do not answer this with prompt iteration on a handful of examples -
measure it across the question set first, or move the loop to `/v1/responses` and get
reasoning back.

## C. Retrieval and conversation behaviour

### C1. A bare one-word query never reaches the index

Typing `ply` alone produces a clarifying question **with no tool call at all** - the model
decides the word is ambiguous and asks instead of looking.

The index would have answered it. Measured: FTS `MATCH 'ply'` returns 20 rows,
`retrieval.search("ply")` returns `9.7.3.1`, `9.7.3.2`, `9.7.4.1` at the top.

Asking rather than guessing is right. Asking rather than *looking* is not - it reads as "the
tool does not know" when the tool does.

**Direction:** search first, then offer the clarification alongside what was found.

### C2. A true caveat reads as a refusal

`is ply available in DSR?` answers *"Yes, plywood is available... but it is not listed as a
single 'ply' item."* Both halves are true, and the second is easy to skim as a denial. This
was reported as the app saying ply is not in the DSR.

Worth noting for context, since it is the origin of the report: **93% of "ply" occurrences
in the civil volumes are inside other words** - applying 151, supplying 117, supply 73,
against ply 25 and plywood 14. A Ctrl+F in the PDF looks far richer than the schedule is.

## D. Truth-preserving seams (from the productisation plan)

These are cheap now with three schedules and expensive at thirty.

### D1. Citations hardcode the word "DSR"

`trades.py:39` builds `f"{self.authority} DSR {self.edition} {self.label}"`. A Maharashtra
schedule renders as "Maharashtra PWD **DSR** 2024 Civil"; Rajasthan publishes a BSR. This
generates false statements automatically on the first state added.

### D2. BOQ checking is pinned to CPWD civil 2023 in four places, and fails silently

- `boq_checks.py:131` `if edition.year != 2023:` - missing-code check returns early
- `boq_checks.py:217` `if edition.year != 2023:` - rate check returns early
- `boq_checks.py:139`, `:234` - message text says "DSR 2023" literally
- `boq_checks.py:366` `tools.get_item(row.code, trade=trades.DEFAULT)` - always civil

The README documents the pin to civil. It does not document the pin to the **year**. A 2025
estimate is checked against nothing and reports a clean summary.

### D3. The DSR code shape is CPWD-specific and lives in the parser

`boq_parse.py:86` `_DSR_CODE_SHAPE_RE` encodes `N.N.N`. State schedules number differently.
It belongs on `Trade`.

### D4. Search has no scope

Today: search every book, refuse when a code is ambiguous. That works at three books and 661
colliding codes. It inverts at scale, and several states adopt CPWD DSR verbatim
(Puducherry PWD formally applies it), so identical codes will exist across many schedules
with different effective rates.

**Direction:** authority/state comes from the account or a picker; search is scoped by
default; ambiguity refusal fires only within a scope. Build the seam while there are three
keys.

### D5. No standing test that a check cannot be skipped silently

This app's characteristic bug, now seen five times: the blank stat bar swallowed by
`.catch(() => {})`; the ambiguity retry loop that returned no answer; the `!= 2023` early
returns; a BOQ PDF whose title sits outside any table so the edition is lost; and B1 above.

**Direction:** any gate that disables a check must surface as a visible "not checked,
because X". Enforce by test.

## E. Deployment and cost

### E1. The upload cache is single-process, unbounded, and blocks scaling

`boq_api.py:30` - an in-process dict, self-described as "single-user, in-memory, no expiry".
With two machines, `/check` lands on the instance that does not hold the token and 404s.
`boq_api.py:185` stores the live `openpyxl` Workbook, so every upload holds a parsed
workbook in RAM for the life of the process.

The CAG instance is deployed with `--ha=false` for exactly this reason. That is a
workaround, not a fix.

### E2. The image is 3.31 GB, and image size is the idle cost floor

CPU-only torch unpacks to roughly 1.5 GB of that. Fly bills stopped machines for rootfs at
$0.15/GB per 30 days, so every GB is a permanent monthly charge.

**Direction:** ONNX-quantise `bge-small` (reported reductions around 10x). Gate it on a
proven same-top-k result, because the 9,183 vectors in Chroma were embedded with torch and a
numerical drift would silently degrade search.

### E3. Page images are rendered at request time from 330 MB of baked PDFs

Pre-rendering the roughly 9,183 code images once and serving them from R2 (zero egress)
would remove PyMuPDF and 330 MB from the runtime. Also relevant because egress from India is
Fly's expensive tier at $0.12/GB.

### E4. Contradictory cache directives in the Dockerfile

`ENV UV_NO_CACHE=1` and `RUN --mount=type=cache,target=/root/.cache/uv` cancel each other.
The image is correct; rebuilds are slower than they need to be. Pick one.

## F. Coverage and correctness of the data

### F1. E&M page coverage is 56.2%

Civil is 92%, horticulture 100%. A missing citation undoes the "every figure shown on its
source page" claim in one screen, so this is a live demo risk.

### F2. The culvert Abstract vs SCHEDULE discrepancy is unresolved

Rs 1,07,008 difference, carried from v2. Still needs a design decision on which the check
should treat as authoritative.

### F3. Some items carry a zero rate and an empty unit

Observed: `8.28`, *"Providing and fixing plywood 4 mm thick, one side decorative veneer"*,
rate `0.0`, unit empty, while `8.28.1` beneath it carries Rs 1,946.25/sqm.

Suspected to be a heading row of the same kind already handled by `is_header_row` for
`5.9.14`. **Unverified** - confirm it is flagged as a header and cannot be quoted as a rate.

## G. Not built yet

### G1. Scanned and text-layer PDF intake for BOQ

Architecture settled by a probe on 2026-08-09: stitch PyMuPDF tables into an in-memory
`openpyxl` Workbook and the existing pipeline runs unmodified. Proven on an 11-page BOQ - 14
of 14 codes found in the schedule, extracted amounts summing exactly to the document's own
printed total of Rs 66,17,713.55.

Three defects found and unfixed:

- naive stitching swallows the 6-column rate-analysis tables on pages 4-11 and fabricates 13
  priced rows
- the edition year is lost, because the title sits outside any table - so every rate check
  would go quiet
- the total carries no `TOTAL` label, so the total-vs-sum check does not fire

OCR route for scanned PDFs is undecided.

### G2. The CAG instance has no CAG-specific UI

What is deployed is the general app. Phase 3 of the productisation plan.

### G3. BOQ upload is untested on the deployed instance

Works locally, code unchanged, but no workbook has been put through
https://dsr-cag.fly.dev. Do this before demoing that tab.

## H. What this session showed about priorities

The wardrobe prompt is the **Archonism** use case, not the CAG one - a contractor pricing a
job from dimensions rather than an auditor checking a bill. The app did unit conversion,
item retrieval, area take-off, costing and citation in a single pass.

That is more capability than the productisation plan credited it with, where BOQ creation
sits at Phase 6 behind auth and billing. The gap is not intelligence. It is discipline:
material matching (A1), correct item per component (A2), completeness (A3), and a guard that
does not misfire (B1).

Fixing A and B is what turns this from a demo into something a contractor would pay for.
