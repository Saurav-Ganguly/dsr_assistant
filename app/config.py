import os

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))

DSR_ROOT = os.path.abspath(os.path.join(ROOT, os.environ.get("DSR_ROOT", "../dsr")))

SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
PAGE_DB = os.path.join(ROOT, "data", "page_index.db")
CHROMA_DIR = os.path.join(ROOT, "data", "chroma")
COLLECTION = "dsr"
WEB_DIR = os.path.join(ROOT, "web")
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

PDFS = {
    "civil": {
        1: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_1_Civil.pdf"),
        2: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_2_Civil.pdf"),
    },
    "enm": {
        1: os.path.join(DSR_ROOT, "dsr", "electrical", "dsr_e&m_2025.pdf"),
    },
    "hort": {
        1: os.path.join(
            DSR_ROOT,
            "dsr",
            "horticulture and landscaping",
            "DSR_DAR_&_Specifications_Horticulture_Landscaping_2025.pdf",
        ),
    },
}

OLLAMA_API_KEY = os.environ.get("OLLAMA_API_KEY", "")
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "https://ollama.com/v1")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:31b")


def missing_requirements():
    """Every configured path that is absent or empty, plus any unset secret."""
    missing = []

    if not OLLAMA_API_KEY:
        missing.append("OLLAMA_API_KEY is not set")

    for name, path in (
        ("SRC_DB", SRC_DB),
        ("PAGE_DB", PAGE_DB),
    ):
        # An empty file is not a missing one, and saying so sends the operator
        # looking for a file that is sitting right there. A half-finished copy
        # and an absent mount need different fixes.
        if not os.path.exists(path):
            missing.append(f"{name} not found: {path}")
        elif os.path.getsize(path) == 0:
            missing.append(f"{name} is empty: {path}")

    if not _has_collection(CHROMA_DIR, COLLECTION):
        missing.append(
            f"CHROMA_DIR missing collection '{COLLECTION}': {CHROMA_DIR}"
        )

    for trade, volumes in PDFS.items():
        for volume, path in volumes.items():
            if not os.path.exists(path):
                missing.append(
                    f"PDF missing for trade '{trade}' volume {volume}: {path}"
                )

    if not os.path.isdir(WEB_DIR):
        missing.append(f"WEB_DIR not found: {WEB_DIR}")
    elif not os.path.exists(os.path.join(WEB_DIR, "index.html")):
        missing.append(f"index.html not found in WEB_DIR: {WEB_DIR}")

    return missing


def _has_collection(chroma_dir, name):
    """True when a Chroma persistent store contains the named collection."""
    if not os.path.isdir(chroma_dir):
        return False
    # Config is imported by nearly every module; chromadb is slow to import and
    # is only needed for this one check. Same reason boq_parse defers tools.
    import chromadb

    try:
        client = chromadb.PersistentClient(path=chroma_dir)
        client.get_collection(name)
        return True
    except chromadb.errors.NotFoundError:
        return False
