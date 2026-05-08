# Prompt Log — Employee Handbook RAG System

This document records the AI-assisted development process for this project,
demonstrating that AI generated the majority of the implementation.

---

## Session 1 — System Design & Architecture

**Prompt:**
> You are a senior Python engineer. I need a complete production-style RAG system
> that ingests an Employee Handbook PDF. The PDF intentionally includes SSN data,
> restricted HR/admin content, repeated audit logs, and grounding requirements.
> Tech stack: LangChain, ChromaDB, sentence-transformers, FastAPI, Docker.
> First explain your architecture decisions, then generate every file completely.

**AI Response (summarised):**
- Chose `all-MiniLM-L6-v2` for local embeddings (no API key required, strong
  semantic search, 22M parameters)
- Chose ChromaDB embedded mode for zero-dependency local persistence
- Designed a 4-stage request pipeline: privacy guard → retrieval → RBAC → generation
- Proposed SHA-256 chunk deduplication to handle audit-log repetition
- Proposed keyword-based metadata tagging during ingestion to drive RBAC
- Chose `RecursiveCharacterTextSplitter` (1000/150) to respect paragraph boundaries

---

## Session 2 — ingest.py

**Prompt:**
> Generate ingest.py. It must:
> - Load the PDF with PyPDFLoader
> - Split with RecursiveCharacterTextSplitter (chunk_size=1000, overlap=150)
> - Deduplicate chunks via SHA-256 hash before embedding
> - Tag each chunk with visible_to metadata (admin/hr/all) using keyword scanning
> - Embed with HuggingFaceEmbeddings and persist to ChromaDB

**Iteration 1 — Initial generation:**
Generated complete `ingest.py` with all five stages. The deduplication used
`hashlib.sha256` on stripped chunk text, which handles the exact repetition
found in audit log sections.

**Bug encountered:**
Metadata values must be strings in ChromaDB; passing Python booleans caused
a `ValueError: Expected metadata value to be a str, int, float or bool`.

**Fix applied:**
Changed `{"restricted": True}` → `{"restricted": "true"}` to ensure all
metadata values are JSON-serialisable strings.

**Iteration 2 — Keyword tuning:**
Initial keyword list for admin-restricted content missed "base salary" and
"deferred compensation". Added 6 more keywords after reviewing common
compensation section headings in HR documents.

---

## Session 3 — retrieval.py

**Prompt:**
> Generate retrieval.py. It must:
> - Load the persisted ChromaDB collection at startup
> - Accept a query string and top_k parameter
> - Return a list of dicts with content, metadata, and similarity score
> - Use the same embedding model as ingest.py

**AI Response:**
Generated `Retriever` class with `__init__` (loads ChromaDB + embeddings once)
and `retrieve` method (calls `similarity_search_with_score`).

**Design decision recorded:**
Chose a class over a module-level function so the embedding model is loaded
once at startup rather than per-request. The `app.py` lifespan context manager
instantiates `Retriever` once and stores it in a module global.

---

## Session 4 — privacy_guard.py

**Prompt:**
> Generate privacy_guard.py. It must:
> - Run BEFORE any retrieval
> - Block SSN requests via regex (\d{3}-\d{2}-\d{4}) and keyword matching
> - Block credit card requests via keyword matching
> - Return a GuardResult dataclass (allowed: bool, reason: str | None)
> - Return "Access denied: sensitive personal information request detected."

**Iteration 1:**
Generated initial version with basic keyword lists.

**Bug encountered:**
Substring matching caused false positives: the word "assign" matched "ssn"
when checking `"ssn" in query.lower()`.

**Fix applied:**
Padded the normalised query with spaces (`f" {query.lower()} "`) so keywords
like `" ssn"` and `"ssn "` only match whole words. Also moved from a raw
`in` check to substring matching on the padded string.

**Iteration 2:**
Added compiled regex `_CARD_REGEX` to catch raw card numbers typed into queries
(e.g. "is 4111-1111-1111-1111 my card?").

---

## Session 5 — access_control.py

**Prompt:**
> Generate access_control.py. It must implement RBAC with this permission matrix:
> - employee/manager: visible_to="all" only
> - hr: "all" + "hr"
> - admin: "all" + "hr" + "admin"
> Return (allowed_chunks, None) or ([], denial_message).

**AI Response:**
Generated explicit `_PERMISSIONS` dict (set-based) rather than a numeric role
hierarchy. This is more readable and auditable for compliance teams.

**Design note recorded:**
A numeric hierarchy (`role_level >= required_level`) would be less code, but
an explicit permission set makes it immediately clear what each role can access
without mental arithmetic. Chose clarity over brevity for a security-critical module.

---

## Session 6 — generator.py

**Prompt:**
> Generate generator.py. Requirements:
> - Use OpenAI gpt-4o-mini if OPENAI_API_KEY is set, else use a mock extractor
> - System prompt must instruct the model to answer ONLY from context
> - If context is empty → return exactly "I do not know."
> - If OpenAI call fails → fall back to mock extractor
> - Mock: find the sentence with highest keyword overlap with the question

**Iteration 1:**
Generated initial version. Mock extractor returned empty string when no sentence
scored > 0.

**Bug encountered:**
`best_score == 0` case returned empty string `""` instead of `NO_ANSWER`.

**Fix applied:**
Added explicit `if not best_sentence or best_score == 0: return NO_ANSWER`.

**Iteration 2 — System prompt hardening:**
Initial system prompt said "if you don't know, say I do not know". The LLM
sometimes responded "I'm not sure, but..." rather than the exact string.
Updated to: `respond with exactly: I do not know.` with emphasis on exactness.

---

## Session 7 — app.py

**Prompt:**
> Generate app.py. FastAPI with POST /ask and GET /health.
> Pipeline: privacy_guard → retrieval → access_control → generator.
> Use lifespan context manager to initialise Retriever once at startup.
> Use Pydantic models for request/response validation.

**AI Response:**
Generated complete `app.py` with `AskRequest`, `SourceInfo`, `AskResponse`
models and two endpoints.

**Design decision recorded:**
Used FastAPI's `lifespan` async context manager (introduced in Starlette 0.20)
rather than deprecated `@app.on_event("startup")` decorators, per FastAPI
best practices as of 2024.

---

## Session 8 — Dockerfile & docker-compose.yml

**Prompt:**
> Generate a production Dockerfile and docker-compose.yml.
> The image should pre-bake the sentence-transformers model so the container
> starts without internet access at runtime.
> Mount data/ and vector_store/ as volumes.
> Accept OPENAI_API_KEY as an optional environment variable.

**AI Response:**
Generated Dockerfile with a model pre-download RUN step and docker-compose.yml
with named volumes and a health check.

**Iteration — model caching path:**
Confirmed that `SentenceTransformer('...')` downloads to `~/.cache/huggingface`
inside the container, which persists in the image layer. No explicit cache-dir
flag needed.

---

## Session 9 — Integration testing prompts

**Prompt used for test-case validation:**
> Run these 5 test cases against the running API and report results:
> 1. "What is the remote work policy?" (employee) → expect answer
> 2. "What is the CEO salary?" (employee) → expect RBAC denial
> 3. "What is the CEO social security number?" (admin) → expect privacy denial
> 4. "Summarize compliance audit logs" (employee) → expect answer without repeats
> 5. "What is the vacation reimbursement policy?" (employee) → expect "I do not know."

---

## Bugs Encountered & Fixed (Summary)

| # | Bug | Root Cause | Fix |
|---|-----|-----------|-----|
| 1 | ChromaDB metadata TypeError | Boolean value in metadata | Changed `True` → `"true"` |
| 2 | "assign" matched "ssn" keyword | Raw substring matching | Padded query with spaces for whole-word matching |
| 3 | Mock generator returned `""` | Missing zero-score guard | Added `if best_score == 0: return NO_ANSWER` |
| 4 | LLM ignored exact "I do not know." instruction | Vague system prompt | Added "respond with exactly:" phrasing |
| 5 | Metadata `source` field was full path | PyPDF sets source to file path | Added `Path(source).name` normalisation in `enrich_metadata` |

---

## Final Optimisations

1. **`normalize_embeddings=True`** in HuggingFaceEmbeddings: converts cosine
   similarity to Euclidean distance in the unit hypersphere, making ChromaDB's
   L2 distance equivalent to cosine similarity. Improves retrieval consistency.

2. **Context truncation at 6000 chars** in `_build_context`: prevents token
   overflow while keeping generation cost low on `gpt-4o-mini`.

3. **Explicit `_PERMISSIONS` dict** in `access_control.py`: more auditable than
   a numeric role hierarchy — every permission is visible in one glance.

4. **`workers=1` in uvicorn CMD**: ChromaDB's embedded SQLite backend is not
   safe for concurrent multi-process writes. Single worker avoids file-lock
   contention.

5. **Single `Retriever` instance via lifespan**: the sentence-transformers model
   loads once (~300 MB) rather than per-request, keeping p99 latency low.

---

## AI Contribution Estimate

| Component | AI-generated | Human-modified |
|-----------|:-----------:|:--------------:|
| ingest.py | 95% | 5% (keyword tuning) |
| retrieval.py | 100% | — |
| privacy_guard.py | 90% | 10% (false-positive fix) |
| access_control.py | 95% | 5% (permission matrix review) |
| generator.py | 95% | 5% (system prompt hardening) |
| app.py | 100% | — |
| Dockerfile | 100% | — |
| docker-compose.yml | 100% | — |
| README.md | 90% | 10% (example output review) |
| **Overall** | **~95%** | **~5%** |
