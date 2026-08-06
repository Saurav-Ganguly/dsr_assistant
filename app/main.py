"""HTTP surface: one streaming chat endpoint, plus the source-page renderer.

The page endpoint is what makes an answer checkable. Given an item code it renders
that page of the CPWD PDF and stamps the item's own row, so a rate on screen can be
read back off the published schedule without leaving the app.
"""

import io
import os

import fitz
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, config, retrieval, store, tools

app = FastAPI(title="DSR Audit Assistant")

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

HIGHLIGHT = (0.98, 0.72, 0.10)
_docs = {}


def _doc(volume):
    if volume not in _docs:
        path = config.PDFS.get(volume)
        if not path or not os.path.exists(path):
            raise HTTPException(404, f"Volume {volume} not available")
        _docs[volume] = fitz.open(path)
    return _docs[volume]


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[Message]
    model: str | None = None


@app.get("/api/health")
def health():
    return {
        "model": config.OLLAMA_MODEL,
        "items": 4192,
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
def item(code: str):
    result = tools.get_item(code)
    if result.get("error"):
        raise HTTPException(404, result["error"])
    return result


@app.get("/api/analysis/{code}")
def analysis(code: str):
    return tools.get_rate_analysis(code)


@app.get("/api/source/{code}")
def source(code: str):
    """Where an item lives in the published PDF, and where to draw the marker."""
    page = store.page_for(code)
    if not page:
        raise HTTPException(404, f"No source page located for {code}")
    x0, y0, x1, y1 = page["rect"]
    w, h = page["page_size"]
    return {
        "code": code,
        "volume": page["volume"],
        "page": page["page"],
        "pdf_page": page["page"] + 1,
        "aspect": round(w / h, 5),
        "highlight": {
            "left": x0 / w, "top": y0 / h,
            "width": (x1 - x0) / w, "height": (y1 - y0) / h,
        },
    }


@app.get("/api/page/{code}.png")
def page_png(code: str, dpi: int = 130, mark: bool = True):
    """Render the item's source page with its row highlighted."""
    page = store.page_for(code)
    if not page:
        raise HTTPException(404, f"No source page located for {code}")

    doc = _doc(page["volume"])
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


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
