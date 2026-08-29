"""HTTP surface: one streaming chat endpoint, plus the source-page renderer.

The page endpoint is what makes an answer checkable. Given an item code it renders
that page of the CPWD PDF and stamps the item's own row, so a rate on screen can be
read back off the published schedule without leaving the app.
"""

import io
import os
import re
from contextlib import asynccontextmanager

import fitz
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, boq_api, config, retrieval, store, tools, trades


@asynccontextmanager
async def lifespan(app):
    missing = config.missing_requirements()
    if missing:
        raise RuntimeError("Deployment incomplete:\n" + "\n".join(missing))
    yield


app = FastAPI(title="DSR Assistant", lifespan=lifespan)
app.include_router(boq_api.router)

WEB_DIR = config.WEB_DIR

HIGHLIGHT = (0.98, 0.72, 0.10)
_docs = {}


def _doc(trade, volume):
    key = (trade, volume)
    if key not in _docs:
        path = config.PDFS.get(trade, {}).get(volume)
        if not path or not os.path.exists(path):
            raise HTTPException(404, f"Volume {volume} not available for {trade}")
        _docs[key] = fitz.open(path)
    return _docs[key]


_printed_pages = {}


def _printed_page(trade, volume, index):
    """The page number printed in the page footer.

    The position of a page in the PDF and the number printed on it are neither equal
    nor a fixed distance apart: volume 1 page 246 of the file is page 118 of the book,
    volume 2 page 12 is page 200. Someone checking a rate against the published
    schedule is holding the book, so the number on the paper is the one that helps.
    """
    key = (trade, volume, index)
    if key not in _printed_pages:
        page = _doc(trade, volume)[index]
        height = page.rect.height
        footer = fitz.Rect(0, height * 0.94, page.rect.width, height)
        found = re.findall(r"\b\d{1,4}\b", page.get_textbox(footer))
        _printed_pages[key] = int(found[0]) if found else None
    return _printed_pages[key]


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[Message]
    model: str | None = None


def _resolved_item(code, trade=None):
    """Resolve trade for a code, returning the item or an error response."""
    item = tools.get_item(code, trade=trade)
    if item.get("ambiguous"):
        return None, JSONResponse(status_code=409, content=item)
    if item.get("error"):
        raise HTTPException(404, item["error"])
    return item, None


@app.get("/api/health")
def health():
    counts = tools.usable_analyses()
    return {
        "model": config.OLLAMA_MODEL,
        "trades": [
            {
                "trade": key,
                "label": t.label,
                "edition": t.edition,
                "items": tools.item_count(key),
                "rate_analyses": counts.get(key, 0),
            }
            for key, t in trades.TRADES.items()
        ],
        "quarantined": len(retrieval.quarantined()),
        "key_configured": bool(config.OLLAMA_API_KEY),
    }


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """Server-sent events: tokens, tool activity, and the codes that were cited."""
    history = [{"role": m.role, "content": m.content} for m in req.messages]

    async def stream():
        async for event in agent.run(history, model=req.model):
            yield event

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/item/{code}")
def item(code: str, trade: str | None = None):
    result = tools.get_item(code, trade=trade)
    if result.get("ambiguous"):
        return JSONResponse(status_code=409, content=result)
    if result.get("error"):
        raise HTTPException(404, result["error"])
    return result


@app.get("/api/analysis/{code}")
def analysis(code: str, trade: str | None = None):
    return tools.get_rate_analysis(code, trade=trade)


@app.get("/api/source/{code}")
def source(code: str, trade: str | None = None):
    """Where an item lives in the published PDF, and where to draw the marker."""
    item, error = _resolved_item(code, trade=trade)
    if error:
        return error
    page = store.page_for(code, trade=item["trade"])
    if not page:
        raise HTTPException(404, f"No source page located for {code}")
    x0, y0, x1, y1 = page["rect"]
    w, h = page["page_size"]
    try:
        printed = _printed_page(page["trade"], page["volume"], page["page"])
    except HTTPException:
        printed = None  # the volumes are optional; the rest of the answer still stands
    trade_obj = trades.TRADES[page["trade"]]
    return {
        "code": code,
        "trade": page["trade"],
        "trade_label": trade_obj.label,
        "edition": trade_obj.edition,
        "volume": page["volume"],
        "page": page["page"],
        "pdf_page": page["page"] + 1,
        "printed_page": printed,
        "aspect": round(w / h, 5),
        "highlight": {
            "left": x0 / w, "top": y0 / h,
            "width": (x1 - x0) / w, "height": (y1 - y0) / h,
        },
    }


@app.get("/api/page/{code}.png")
def page_png(code: str, trade: str | None = None, dpi: int = 130, mark: bool = True):
    """Render the item's source page with its row highlighted."""
    item, error = _resolved_item(code, trade=trade)
    if error:
        return error
    page = store.page_for(code, trade=item["trade"])
    if not page:
        raise HTTPException(404, f"No source page located for {code}")

    doc = _doc(page["trade"], page["volume"])
    if not mark:
        data = doc[page["page"]].get_pixmap(dpi=dpi).tobytes("png")
    else:
        # draw_rect appends to the page content stream, and the source document is
        # cached between requests, so drawing on it directly stacks a new rectangle
        # on every call. Copy the single page out and mark the copy instead.
        scratch = fitz.open()
        scratch.insert_pdf(doc, from_page=page["page"], to_page=page["page"])
        pg = scratch[0]
        pg.draw_rect(
            fitz.Rect(*page["rect"]), color=HIGHLIGHT, fill=HIGHLIGHT,
            fill_opacity=0.22, width=1.4, overlay=True,
        )
        data = pg.get_pixmap(dpi=dpi).tobytes("png")
        scratch.close()

    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/")
def index():
    # FileResponse sends only Last-Modified and an ETag. With no Cache-Control the
    # browser is free to apply heuristic freshness and serve the page from cache
    # without revalidating, so an edited interface keeps showing the old build.
    # no-cache still allows the cache, but forces the ETag check first.
    return FileResponse(
        os.path.join(WEB_DIR, "index.html"),
        headers={"Cache-Control": "no-cache"},
    )


class RevalidatedStatics(StaticFiles):
    """Static files that must be revalidated, for the reason given on index() above.

    Without this an edited boq.js keeps being served from the browser cache and the
    interface silently runs the previous build.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", RevalidatedStatics(directory=WEB_DIR), name="static")
