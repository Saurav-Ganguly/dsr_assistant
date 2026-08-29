# Productisation and deployment plan

One engine, two products. `archonism.*` sells DSR search and BOQ *creation* to
contractors, with a Flutter client and paid API access. A separate CAG-facing instance,
its own URL and its own UI, does BOQ *checking*. Same core, two deployments.

Everything measured here was measured on this machine on 2026-08-09. Costs are
estimates and labelled as such. Where something is assumed rather than proven, it says
so.

## What we are actually deploying

| Artifact | Size | Nature |
|---|---|---|
| Chroma vectors | 124 MB | read-only |
| `dsr_civil.db` | 22 MB | read-only |
| `page_index.db` | 748 KB | read-only |
| Source PDFs | 314 MB | read-only, rendered per request |
| torch + sentence-transformers | ~2-3 GB in image | runtime |

Two facts drive the whole design.

**All reference data is read-only.** A published schedule never changes; that is already
the registry rule in `app/trades.py` — a revised edition is a new key, never an edit.
Read-only data belongs *in the image*, not on a persistent volume. That removes volumes,
removes state, and makes horizontal scaling free.

**The vector count is trivial and the byte count is not.** 9,183 vectors is 0.2% of
Chroma's practical ceiling. The raw float data is 9,183 x 384 x 4 = 14 MB; the other
110 MB is documents, metadata and index. We will never outgrow Chroma on capacity. We
outgrow it on disk, at roughly 10-12 schedules. Do not migrate to Qdrant or pgvector to
solve a problem we do not have.

## Phase 0 - decisions that gate the commercial track

None of these block the CAG track. Run them in parallel.

**0.1 CPWD reproduction permission - held, scope to be confirmed.** The DSR copyright
page prohibits reproduction "in any form or by any means ... including any information
storage and retrieval system, without permission, in writing, from the Director General,
CPWD". This app is exactly that, and the page-image citation is the most reproductive
part of it.

Permission is held through an architect on the team. One thing to confirm from the
document itself, because two different rights are easily conflated: CPWD grants *use*
broadly - the DSR "may be used by other Govt. departments, PSUs, private bodies &
individuals also at their own discretion" - and every practising architect has that.
*Reproduction* is the restricted one. Confirm the permission is written, covers
reproduction rather than use, and extends to a company selling API access to third
parties rather than to a single practice. Licences are normally granted to a named
person for a named purpose.

Covers CPWD only. See Phase 8 for state schedules.

**0.2 Conduct-rule structure.** CCS (Conduct) Rules bar a serving officer from trade or
business without prior sanction, and selling rate tooling to contractors whose bills the
department audits is a direct conflict on its face. Resolve the structure before billing
exists.

**0.3 Price the LLM.** Inference is Ollama cloud `gemma4:31b` - one vendor, per request,
no fallback. At contractor volume this will exceed hosting by a wide margin and an
outage there takes the product down. Measure cost per query, then put a second provider
behind a config flag.

## Phase 1 - truth-preserving seams

Cheap today with three schedules, expensive at thirty. None of these require any
decision from Phase 0.

**1.1 `doc_type` on `Trade`.** `trades.py:39` hardcodes the word DSR into every
citation: `f"{self.authority} DSR {self.edition} {self.label}"`. Maharashtra renders as
"Maharashtra PWD DSR 2024 Civil"; Rajasthan publishes a BSR. This generates false
statements automatically the day a state is added, which is the one thing the project
refuses to do.

**1.2 Hoist the pinned edition out of `boq_checks.py`.** BOQ checking is hardwired to
CPWD civil 2023 in four places:

- `boq_checks.py:131` `if edition.year != 2023:` - missing-code check returns early
- `boq_checks.py:217` `if edition.year != 2023:` - rate check returns early
- `boq_checks.py:139`, `:234` - message text says "DSR 2023" literally
- `boq_checks.py:366` `tools.get_item(row.code, trade=trades.DEFAULT)` - always civil

The README documents the pin to civil. It does not document the pin to the *year*. Feed
it a 2025 estimate and every check returns early, zero findings are reported, and the
summary reads clean.

**1.3 Code shape into the registry.** `boq_parse.py:86` `_DSR_CODE_SHAPE_RE` encodes
CPWD's `N.N.N` numbering. State schedules number differently. It belongs on `Trade`.

**1.4 Scope-first search.** Today: search every book, refuse when a code is ambiguous.
That works at three books and 661 colliding codes, where the refusal reads as judgment.
It inverts at scale, and worse than arithmetic suggests: some states adopt CPWD DSR
verbatim (Puducherry PWD formally applies it for civil and E&M), so identical codes will
exist across many schedules with different effective rates. The refusal would fire on
nearly every lookup, and rank fusion tuned across 3 lexical rankings will bury the
answer across 25.

Authority/state comes from the account or an explicit picker; search is scoped to it by
default; ambiguity refusal fires only *within* a scope, which is the rare case it was
designed for. Build the seam now even with one authority.

**1.5 No check may be skipped silently.** This is the project's characteristic bug and
it has now appeared three times: the blank stat bar swallowed by `.catch(() => {})`, the
ambiguity retry loop that produced no answer, and the `!= 2023` early returns above. A
PDF probe on 2026-08-09 found a fourth in waiting - a BOQ PDF whose title sits outside
any table, so edition detection returns `year=None` and every rate check would go quiet.

Standing rule, enforced by test: any gate that disables a check must surface as a
visible "not checked, because X". Never as a silent pass.

## Phase 2 - make it deployable

**2.1 Pre-render page images to R2.** `/api/page/{code}.png` renders a highlighted page
with PyMuPDF on demand, which is why 314 MB of books must be present at runtime. Render
all ~9,183 code images once at build time and serve them from Cloudflare R2 - zero
egress fees, roughly 1-2 GB stored at about $0.03/month (estimate). PyMuPDF and the
books then leave the runtime entirely.

**2.2 ONNX-quantise the embedder.** `retrieval.py:196` calls
`store.embedder().encode(...)`, so torch ships in the image. Sentence Transformers
supports ONNX and OpenVINO backends natively; reported reductions are roughly 10x, with
published cases going from 7-8 GB images to under 600 MB. Confirm the CPU-only torch
wheel too - the default install pulls CUDA packages we never use. Keeping the model
in-process (rather than calling an embedding API) preserves the option of running the
CAG instance with no outbound internet.

Target: image under 1 GB, no volume attached.

**2.3 Fix the upload cache.** `boq_api.py:30` is an in-process dict, self-described as
"single-user, in-memory, no expiry". Two consequences: with two instances, `/check`
lands on the instance that does not hold the token and 404s; and `boq_api.py:185` stores
the live `openpyxl` Workbook, so every upload holds a parsed workbook in RAM forever.
Move to Redis or Postgres with a TTL, keyed by token. This is a hard blocker on running
more than one instance.

**2.4 Dockerfile.** Read-only data baked in, config by environment, secrets never in the
image. One image, two deployments.

## Phase 3 - split into core and clients

Extract the core package; `web/` becomes one of several clients. The API surface is
already `/api/*`, so this is mostly moving files and deciding what each product mounts.

- CAG deployment: BOQ checking, its own UI
- Archonism deployment: search and BOQ creation, its own UI

Feature availability is a deployment concern, not a fork.

## Phase 4 - deploy the CAG instance first

Lowest risk of the two: no billing, no multi-tenancy, small traffic, and it is the one
with a deadline.

**Fly.io, Mumbai (`bom`).** The deciding factor is the region - users are Indian, and
neither Render nor Railway has an India region, so every request would cross an ocean
twice. Fly is Docker-native so a fat ML image is normal, bills per second so a quiet
instance costs almost nothing, and running two apps from one Dockerfile makes the
product split a config difference.

Estimated monthly, launch traffic:

| Item | Est. |
|---|---|
| Archonism API, 2 GB RAM, always on | $10-12 |
| CAG instance, low traffic | $3-5 |
| Postgres (Neon/Supabase low tier) | $0-19 |
| R2 page images | ~$0.05 |
| Dedicated IPv4 x2 | $4 |
| **Total** | **~$20-40** |

Hosting is not the bill to worry about. See 0.3.

## Phase 5 - commercial foundation

Postgres is the only writable state: accounts, saved BOQs, API keys, usage. Razorpay for
payments - UPI-native, and Stripe India is awkward for this shape. API keys, quotas and
rate limits are part of the product, not an afterthought, because paid API access is a
stated deliverable.

## Phase 6 - BOQ creation

A different product, not a bigger feature. Checking is read-only, one file in and one
report out. Creation means projects, drafts, revisions, collaborators, Excel and PDF
export, quantity takeoff, templates - a genuine multi-tenant application.

It is also where the business is. Search is commoditisable; anyone can wrap the same
books. A contractor with 200 saved BOQs does not leave. Creation is the moat, search is
the demo. It also inverts the dependency risk in 0.3: creation is mostly CRUD, so every
BOQ built in the editor rather than answered by the model is margin retained.

Sequence it earlier than it feels like it deserves.

## Phase 7 - Flutter client

Quick lookup on site. Build it against an API already proven by two web clients.

## Phase 8 - multi-state

The registry absorbs this by design. The rate limiter is not engineering - each state
schedule is a separate publication with a separate copyright holder and separate terms,
so Phase 0.1 repeats per state. Adding Maharashtra is a week of code and possibly a
quarter of correspondence.

Plan around that: go deep on CPWD (creation, mobile, API) before going wide on states.

Watch for the disk crossover at 10-12 schedules, where reference data must come off the
image - shared read-only volume, fetch-at-boot from R2, or per-authority services. Keep
`build_vectors.py` per-key so that split stays cheap.

## Carried forward from v2

Still open, unchanged by this plan:

- Scanned and text-layer PDF intake for BOQ. Probed 2026-08-09 and the architecture is
  settled: stitch PyMuPDF tables into an in-memory `openpyxl` Workbook and the existing
  pipeline runs unmodified - proven on an 11-page BOQ, 14 of 14 codes found in the
  schedule, extracted amounts summing to the document's own printed total. Three defects
  found and unfixed: naive stitching swallows the 6-column rate-analysis tables on pages
  4-11, the edition year is lost because the title sits outside any table, and the total
  carries no `TOTAL` label. OCR route for scanned PDFs is undecided.
- The culvert Abstract vs SCHEDULE discrepancy of Rs 1,07,008.
- E&M page coverage at 56.2% - a live demo risk, since a missing citation undoes the
  "always cited" claim in one screen.
- The 22-slide deck in `cag_101/design/deck/`, paused 2026-08-06.
- `dsr_assistant` remote is public and its committed docs quote a real departmental
  estimate by name of work, with rates and defects. Unpushed by design. Resolve before
  any showcase draws attention to the repository.
