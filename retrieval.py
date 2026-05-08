"""
retrieval.py — Vector-store retrieval layer.

Loads the persisted ChromaDB collection and returns the top-k most
semantically similar chunks for a given query, along with their metadata
and similarity scores.
"""

import logging
from pathlib import Path

from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings

logger = logging.getLogger(__name__)

VECTOR_STORE_DIR = Path("vector_store")
COLLECTION_NAME = "employee_handbook"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_TOP_K = 5


class Retriever:
    """
    Thin wrapper around ChromaDB that exposes a single `retrieve` method.
    Instantiated once at application startup (see lifespan in app.py) and
    reused across requests.
    """

    def __init__(self) -> None:
        logger.info("Initialising embeddings (%s)", EMBEDDING_MODEL)
        embeddings = HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        self._db = Chroma(
            collection_name=COLLECTION_NAME,
            embedding_function=embeddings,
            persist_directory=str(VECTOR_STORE_DIR),
        )
        logger.info("Retriever connected to ChromaDB collection '%s'", COLLECTION_NAME)

    def retrieve(self, query: str, top_k: int = DEFAULT_TOP_K) -> list[dict]:
        """
        Embed `query` and return the `top_k` nearest chunks from ChromaDB.

        Each returned dict contains:
          - content   : str   — the raw chunk text
          - metadata  : dict  — page number, source, visible_to, restricted
          - score     : float — cosine distance (lower = more similar)
        """
        if not query.strip():
            return []

        results = self._db.similarity_search_with_score(query, k=top_k)

        chunks = [
            {
                "content": doc.page_content,
                "metadata": doc.metadata,
                "score": float(score),
            }
            for doc, score in results
        ]

        logger.debug("Retrieved %d chunks (query: %.60s…)", len(chunks), query)
        return chunks
