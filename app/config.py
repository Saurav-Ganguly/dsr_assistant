import os

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))

DSR_ROOT = os.path.abspath(os.path.join(ROOT, os.environ.get("DSR_ROOT", "../dsr")))

SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
PAGE_DB = os.path.join(ROOT, "data", "page_index.db")
CHROMA_DIR = os.path.join(ROOT, "data", "chroma")
COLLECTION = "dsr"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"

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
