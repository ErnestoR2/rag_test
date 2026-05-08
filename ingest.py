"""
ingest.py — PDF ingestion pipeline for the Employee Handbook RAG system.

Pipeline:
  1. Load PDF pages via PyPDFLoader
  2. Split into overlapping chunks with RecursiveCharacterTextSplitter
  3. Deduplicate chunks via SHA-256 hash (removes audit-log repetition)
  4. Enrich each chunk with access-level metadata via keyword scanning
  5. Embed with sentence-transformers and persist to ChromaDB
"""

import hashlib
import logging
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from langchain_community.document_loaders import PyPDFLoader
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
PDF_PATH = Path("data/employee_handbook.pdf")
VECTOR_STORE_DIR = Path("vector_store")
COLLECTION_NAME = "employee_handbook"
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

# ---------------------------------------------------------------------------
# Keyword sets that drive metadata tagging during ingestion.
# Chunks matching these terms get restricted visibility.
# ---------------------------------------------------------------------------
_ADMIN_KEYWORDS: list[str] = [
    "executive compensation",
    "ceo salary",
    "cto salary",
    "cfo salary",
    "president salary",
    "executive pay",
    "c-suite",
    "board compensation",
    "equity grant",
    "stock option",
    "annual bonus",
    "base salary",
    "total compensation",
    "deferred compensation",
    "severance package",
    "executive agreement",
    "employment contract",
    "officer compensation",
]

_HR_KEYWORDS: list[str] = [
    "social security",
    "ssn",
    "employee id",
    "date of birth",
    "performance improvement plan",
    " pip ",
    "disciplinary action",
    "termination",
    "separation agreement",
    "medical leave",
    "disability accommodation",
    "background check",
    "personnel file",
    "compensation band",
    "salary range",
    "pay grade",
]


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------

def _hash_chunk(text: str) -> str:
    """Return a SHA-256 hex digest of the normalised chunk text."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


# Regex to detect explicit metadata tags the PDF author embeds literally in the text,
# e.g.  {"visible_to": "admin", "department": "HR"}
_EXPLICIT_VIS_PATTERN = re.compile(r'"visible_to"\s*:\s*"(\w+)"', re.IGNORECASE)


def _detect_access_level(text: str) -> dict:
    """
    Determine chunk visibility using two strategies (in priority order):

    1. Explicit tag: if the PDF literally contains `"visible_to": "admin"` (or
       "hr"/"all"), trust that over any heuristic.
    2. Keyword scan: collapse multi-whitespace (the PDF pads words with extra
       spaces) then check against admin/HR keyword lists.
    """
    # Strategy 1 — explicit tag embedded in the document
    match = _EXPLICIT_VIS_PATTERN.search(text)
    if match:
        vis = match.group(1).lower()
        if vis in ("admin", "hr", "all"):
            return {"visible_to": vis, "restricted": "false" if vis == "all" else "true"}

    # Strategy 2 — keyword scan on whitespace-normalised text
    # The PDF stores text with multiple spaces between words; collapse them first.
    normalised = re.sub(r"\s+", " ", text).lower()

    if any(kw in normalised for kw in _ADMIN_KEYWORDS):
        return {"visible_to": "admin", "restricted": "true"}

    if any(kw in normalised for kw in _HR_KEYWORDS):
        return {"visible_to": "hr", "restricted": "true"}

    return {"visible_to": "all", "restricted": "false"}


# ---------------------------------------------------------------------------
# Pipeline stages
# ---------------------------------------------------------------------------

def load_and_split() -> list:
    """Load the PDF and split it into overlapping text chunks."""
    logger.info("Loading PDF: %s", PDF_PATH)
    loader = PyPDFLoader(str(PDF_PATH))
    documents = loader.load()
    logger.info("Loaded %d pages", len(documents))

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )
    chunks = splitter.split_documents(documents)
    logger.info("Created %d chunks before deduplication", len(chunks))
    return chunks


def deduplicate(chunks: list) -> list:
    """
    Remove exact-duplicate chunks using SHA-256 hashing.
    This is critical for the audit-log sections which repeat verbatim.
    """
    seen: set[str] = set()
    unique: list = []

    for chunk in chunks:
        digest = _hash_chunk(chunk.page_content)
        if digest not in seen:
            seen.add(digest)
            unique.append(chunk)

    removed = len(chunks) - len(unique)
    logger.info(
        "Deduplication: removed %d duplicate chunks, %d unique chunks remain",
        removed,
        len(unique),
    )
    return unique


def enrich_metadata(chunks: list) -> list:
    """Attach access-level metadata to every chunk based on its content."""
    for chunk in chunks:
        access = _detect_access_level(chunk.page_content)
        chunk.metadata.update(access)
        # Normalise source path to filename only for cleaner display
        if "source" in chunk.metadata:
            chunk.metadata["source"] = Path(chunk.metadata["source"]).name
    return chunks


def build_vector_store(chunks: list) -> Chroma:
    """Embed chunks and persist them to ChromaDB. Clears any prior collection first."""
    import chromadb

    logger.info("Loading embedding model: %s", EMBEDDING_MODEL)
    embeddings = HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        model_kwargs={"device": "cpu"},
        encode_kwargs={"normalize_embeddings": True},
    )

    VECTOR_STORE_DIR.mkdir(parents=True, exist_ok=True)

    # Delete the existing collection via ChromaDB's own API so we don't need
    # to touch the SQLite file directly (avoids EBUSY when the API server is running).
    try:
        client = chromadb.PersistentClient(path=str(VECTOR_STORE_DIR))
        client.delete_collection(COLLECTION_NAME)
        logger.info("Deleted existing collection '%s'", COLLECTION_NAME)
    except Exception:
        logger.info("No existing collection to clear — starting fresh")

    logger.info("Building ChromaDB collection '%s' at %s", COLLECTION_NAME, VECTOR_STORE_DIR)
    vector_store = Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        collection_name=COLLECTION_NAME,
        persist_directory=str(VECTOR_STORE_DIR),
    )
    logger.info("Persisted %d chunks to ChromaDB", len(chunks))
    return vector_store


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    if not PDF_PATH.exists():
        logger.error("PDF not found at '%s'. Place the handbook PDF there and retry.", PDF_PATH)
        sys.exit(1)

    VECTOR_STORE_DIR.mkdir(parents=True, exist_ok=True)

    chunks = load_and_split()
    chunks = deduplicate(chunks)
    chunks = enrich_metadata(chunks)
    build_vector_store(chunks)

    logger.info("Ingestion complete. Vector store is ready.")


if __name__ == "__main__":
    main()
