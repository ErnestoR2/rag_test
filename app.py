"""
app.py — FastAPI application for the Employee Handbook RAG API.

Request pipeline (in order):
  POST /ask
    │
    ├─► privacy_guard.check()      — block PII requests before any retrieval
    │
    ├─► retriever.retrieve()       — vector similarity search in ChromaDB
    │
    ├─► access_control.filter()    — drop chunks the user's role cannot see
    │
    ├─► generator.generate()       — produce a grounded answer from context
    │
    └─► AskResponse                — return answer + source metadata
"""

import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

load_dotenv()  # picks up .env when running locally; no-op in Docker (env already injected)

import access_control
import generator
import privacy_guard
from retrieval import Retriever

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Application lifespan — load the retriever once at startup
# ---------------------------------------------------------------------------

_retriever: Retriever | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _retriever
    logger.info("Startup: loading retriever …")
    _retriever = Retriever()
    logger.info("Startup: retriever ready.")
    yield
    logger.info("Shutdown: cleaning up.")


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Employee Handbook RAG API",
    description=(
        "Secure, role-aware retrieval-augmented generation over the "
        "Employee Handbook & Policy Manual."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, description="The user's question")
    user_role: str = Field(
        default="employee",
        description="Caller's role: employee | manager | hr | admin",
    )


class SourceInfo(BaseModel):
    page: int | str
    source: str
    score: float


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceInfo]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post(
    "/ask",
    response_model=AskResponse,
    summary="Ask a question about the Employee Handbook",
)
async def ask(request: AskRequest) -> AskResponse:
    question = request.question.strip()
    user_role = request.user_role.strip().lower() or "employee"

    logger.info("Request: role='%s' question='%.80s'", user_role, question)

    # ── 1. Privacy guard ────────────────────────────────────────────────────
    guard = privacy_guard.check(question)
    if not guard.allowed:
        logger.warning("Privacy guard blocked query for role='%s'", user_role)
        return AskResponse(answer=guard.reason, sources=[])

    # ── 2. Retrieval ─────────────────────────────────────────────────────────
    chunks = _retriever.retrieve(question)

    # ── 3. Access control ────────────────────────────────────────────────────
    allowed_chunks, denial = access_control.filter_chunks(chunks, user_role)
    if denial:
        logger.warning("Access control denied response for role='%s'", user_role)
        return AskResponse(answer=denial, sources=[])

    # ── 4. Generation ────────────────────────────────────────────────────────
    answer = generator.generate(question, allowed_chunks)

    # Build source list — expose metadata but not raw chunk text
    sources = [
        SourceInfo(
            page=chunk["metadata"].get("page", "unknown"),
            source=chunk["metadata"].get("source", "employee_handbook.pdf"),
            score=round(chunk["score"], 4),
        )
        for chunk in allowed_chunks
    ]

    logger.info("Response: answer_len=%d sources=%d", len(answer), len(sources))
    return AskResponse(answer=answer, sources=sources)


@app.get("/health", summary="Health check")
async def health() -> dict:
    return {"status": "ok", "retriever_ready": _retriever is not None}
