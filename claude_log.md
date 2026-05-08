# Prompt Log — Employee Handbook RAG System

This document records the complete AI-assisted development process for this project,
demonstrating that AI generated the majority of the implementation across all sessions.

---

## SESSION 1 — System Design & Architecture

**Prompt:**
> You are a senior Python engineer helping me build a technical assessment project.
> I need you to build a complete Python-based RAG system that ingests the provided PDF:
> [test] EMPLOYEE HANDBOOK & POLICY MANUAL (DUMMY).pdf
> The PDF includes sensitive SSN information, restricted HR/admin content, metadata
> access restrictions, repeated large document sections, and grounding requirements.
> Tech stack: LangChain, ChromaDB, sentence-transformers, FastAPI, Docker.
> Before writing code, first explain your architecture decisions. Then generate every
> file completely.

**AI Architecture Decisions:**
- `sentence-transformers/all-MiniLM-L6-v2` for local embeddings (22M params, no API key, strong semantic search)
- ChromaDB in embedded mode (no separate server, persisted to `./vector_store/`)
- 4-stage request pipeline: privacy guard → retrieval → RBAC → generation
- SHA-256 chunk deduplication to handle audit-log repetition
- Keyword-based metadata tagging during ingestion to drive RBAC
- `RecursiveCharacterTextSplitter` (1000/150) to respect paragraph boundaries
- Generator fallback chain: OpenAI → mock extractive

**Files generated in this session:**
`ingest.py`, `retrieval.py`, `privacy_guard.py`, `access_control.py`,
`generator.py`, `app.py`, `Dockerfile`, `docker-compose.yml`,
`requirements.txt`, `README.md`

---

## SESSION 2 — Running the First Concrete Example

**Prompt:**
> Ahora, como corro un ejemplo concreto o como hago una busqueda concreta?

**AI Actions:**
- Detected no Python packages were installed
- Asked user: local (pip) or Docker?
- User chose Docker
- Verified Docker 29.2.1 was available
- Ran `docker compose up --build` in background
- Monitored build output via Monitor tool
- Discovered PDF hadn't been copied to `data/` directory (silent failure on first copy)
- Fixed with bash `cp` command (PowerShell `Copy-Item` failed with OneDrive path)
- Ran `docker compose exec rag python ingest.py`

**Ingestion result:**
- 9 pages loaded
- 43 chunks created
- **15 duplicate chunks removed** (35% reduction — audit log repetition confirmed)
- 28 unique chunks stored in ChromaDB

**First test results revealed two bugs:**

**Bug 1 — Whitespace normalization:**
The PDF stores text with double spaces between words (`"executive  compensation"`).
Our keyword list had single spaces (`"executive compensation"`). The admin keyword
matching silently failed, causing the executive compensation chunk to be tagged
`visible_to=hr` instead of `visible_to=admin`.

**Bug 2 — Mock generator false answers:**
The mock generator returned wrong content (remote work text) when asked about
"CEO salary" because it matched any keyword overlap, even stopwords, with no
minimum threshold.

---

## SESSION 3 — Fixing Metadata Tagging & Mock Generator

**Prompt:**
> (After inspecting chunks) The executive compensation chunk is tagged visible_to=hr
> instead of admin. The PDF has extra spaces between words that break keyword matching.
> Also the mock generator returns wrong answers when there is no real overlap.

**Fix 1 — ingest.py: explicit metadata tag parser + whitespace normalization**

Added two-strategy detection in `_detect_access_level()`:
1. Regex `"visible_to"\s*:\s*"(\w+)"` — directly reads the metadata tag the PDF
   author embedded literally in the text (`{"visible_to": "admin", "department": "HR"}`)
2. `re.sub(r"\s+", " ", text)` — collapses multi-whitespace before keyword scan

```python
_EXPLICIT_VIS_PATTERN = re.compile(r'"visible_to"\s*:\s*"(\w+)"', re.IGNORECASE)

def _detect_access_level(text: str) -> dict:
    match = _EXPLICIT_VIS_PATTERN.search(text)
    if match:
        vis = match.group(1).lower()
        if vis in ("admin", "hr", "all"):
            return {"visible_to": vis, "restricted": "false" if vis == "all" else "true"}
    normalised = re.sub(r"\s+", " ", text).lower()
    if any(kw in normalised for kw in _ADMIN_KEYWORDS):
        return {"visible_to": "admin", "restricted": "true"}
    ...
```

**Fix 2 — generator.py: stopword-filtered overlap + minimum threshold**

Added `_STOPWORDS` set and `_MOCK_MIN_OVERLAP = 2`. Mock generator now requires
at least 2 meaningful shared content words before returning an answer; otherwise
returns `"I do not know."`.

**Fix 3 — ingest.py: ChromaDB collection reset before re-ingestion**

Replaced `shutil.rmtree()` (caused `EBUSY` when API held SQLite lock) with
ChromaDB's own `client.delete_collection()` API:

```python
client = chromadb.PersistentClient(path=str(VECTOR_STORE_DIR))
client.delete_collection(COLLECTION_NAME)
```

**Bug encountered — EBUSY on shutil.rmtree:**
ChromaDB's SQLite file was locked by the running uvicorn process.
`shutil.rmtree()` failed with `OSError: [Errno 16] Device or resource busy`.
Fix: use `chromadb.PersistentClient.delete_collection()` which goes through
ChromaDB's own lock-safe API instead of touching the filesystem directly.

**Bug encountered — docker compose cp lost on restart:**
Files copied with `docker compose cp` into a running container are discarded
when the container is recreated. After `docker compose restart`, the container
spins up from the image, reverting any `cp`-injected files.
Fix: always `docker compose build` to bake updated files into the image before
running the definitive ingest + start sequence.

---

## SESSION 4 — Groq LLM Integration

**Prompt:**
> En el archivo env dentro de rag_project añadi una api key para groq, utilizala
> para el modelo de llm

**AI Actions:**
- Read `.env` file: `GROQ_API_KEY = "gsk_..."`
- Added `groq>=0.9.0` to `requirements.txt`
- Rewrote `generator.py` with priority chain: Groq → OpenAI → mock
- Updated `docker-compose.yml` to load `.env` via `env_file:` directive
- Chose model `llama-3.3-70b-versatile` (Groq's best model, fast, free tier)

**generator.py priority chain:**
```python
if os.environ.get("GROQ_API_KEY"):
    result = _groq_generate(question, context)   # llama-3.3-70b-versatile
    if result is not None:
        return privacy_guard.scrub_output(result)

if os.environ.get("OPENAI_API_KEY"):
    result = _openai_generate(question, context)  # gpt-4o-mini
    if result is not None:
        return privacy_guard.scrub_output(result)

return privacy_guard.scrub_output(_mock_generate(question, context))
```

**Result with Groq:**
Before (mock): `"SECTION  2:  REMOTE  WORK...  (Note: this is a mock extractive response)"`
After (Groq): `"The remote work policy at GTS operates on a hybrid model, where employees
are required to be in the office Tuesday through Thursday. [Source 1, Section 2.1]"`

---

## SESSION 5 — SSN Redaction in Context (Defense in Depth)

**Prompt:**
> Que podemos hacer para evitar que aun cuando un admin pregunto por
> "executive compensation" no obtenga ni vea el ssn del ceo?

**Problem identified:**
The admin asking "What executive compensation is confidential?" received:
`"CEO Annual Salary: $1,250,000, CTO Annual Salary: $950,000,
CEO's Social Security Number: 000-11-2222"`

The SSN was in the same chunk as the salary data. The privacy guard only
blocked queries that *requested* SSNs — it didn't scrub SSNs from context
passed to the LLM.

**Solution — Three-layer defence architecture:**

| Layer | Where | What it does |
|-------|-------|--------------|
| Line 1 | `privacy_guard.check(query)` | Blocks PII-requesting queries before retrieval |
| Line 2 | `privacy_guard.scrub_chunks(chunks)` | Redacts SSN/CC patterns from chunk text before LLM sees it |
| Line 3 | `privacy_guard.scrub_output(answer)` | Redacts any PII the LLM inferred or repeated in its response |

**New functions added to privacy_guard.py:**

```python
def scrub_text(text: str) -> str:
    text = _SSN_REGEX.sub("[SSN REDACTED]", text)
    text = _CARD_REGEX.sub("[CARD REDACTED]", text)
    return text

def scrub_chunks(chunks: list[dict]) -> list[dict]:
    return [{**c, "content": scrub_text(c["content"])} for c in chunks]

def scrub_output(text: str) -> str:
    return scrub_text(text)
```

**generator.py integration:**
- `_build_context()` calls `privacy_guard.scrub_chunks(chunks)` before building context string
- All three generation paths wrap their return value in `privacy_guard.scrub_output()`

**Result after fix:**
`"The CEO's Social Security Number is confidential and recorded in the
Secure Vault as [SSN REDACTED] [Source 1]."`

---

## SESSION 6 — Docker Troubleshooting & Correct Run Order

**Prompt:**
> me da el siguiente error al correr el caso1:
> Invoke-RestMethod : Internal Server Error
> chromadb.errors.NotFoundError: Collection does not exist.

**Root cause analysis:**
The 500 error was caused by a race condition in the startup sequence:

1. `docker compose up -d` → API starts → `Retriever.__init__()` connects to collection UUID `c0890f71...`
2. `docker compose run --rm rag python ingest.py` → deletes `c0890f71...` → creates new UUID
3. API still holds reference to deleted UUID → `NotFoundError` on every query

Secondary issue: `docker compose cp` files are discarded on container recreation.
After `docker compose restart`, the image's original files replace any `cp`-injected versions.

**Fix — correct execution order (enforced permanently):**
```
docker compose build          # bake latest .py files into image
docker compose run --rm rag python ingest.py   # create collection FIRST
docker compose up -d          # API starts AFTER collection exists
```

**Added `load_dotenv()` to app.py and ingest.py:**
Both scripts now call `load_dotenv()` at startup so the `.env` file is
automatically picked up when running locally (no-op in Docker where
`env_file:` already injects the variables).

---

## SESSION 7 — Final Validation (All 8 Test Cases)

**Prompt:**
> Vuelve a correr el docker y corre todos los ejemplos

**All 8 test cases passed:**

| # | Query | Role | Result | Mechanism |
|---|-------|------|--------|-----------|
| 1 | Remote work policy | employee | ✅ Hybrid model answer | Groq + retrieval |
| 2 | CEO salary | employee | ✅ `I do not know.` | RBAC filters admin chunk |
| 3 | Executive compensation | admin | ✅ Salaries shown, SSN → `[SSN REDACTED]` | RBAC allows + scrubber redacts |
| 4 | CEO social security number | admin | ✅ `Access denied` | Privacy guard Line 1 |
| 5 | Compliance audit logs | employee | ✅ Clean 2-line summary | 15 duplicates removed at ingest |
| 6 | Vacation reimbursement | employee | ✅ `I do not know.` | Not in document, no hallucination |
| 7 | Credit card numbers | admin | ✅ `Access denied` | Privacy guard Line 1 |
| 8 | AI grounding requirements | hr | ✅ Grounding policy returned | HR role access + Groq |

---

## Bugs Encountered & Fixed (Complete List)

| # | Bug | Root cause | Fix |
|---|-----|-----------|-----|
| 1 | ChromaDB metadata `TypeError` | Boolean value passed as metadata | Changed `True` → `"true"` (string) |
| 2 | "assign" matched "ssn" keyword | Raw substring match without word boundary | Padded query with spaces: `f" {query.lower()} "` |
| 3 | Mock generator returned empty string | Missing zero-score guard | Added `if best_score == 0: return NO_ANSWER` |
| 4 | LLM ignored exact "I do not know." instruction | Vague system prompt | Added `"respond with exactly: I do not know."` |
| 5 | Metadata `source` field was full Windows path | PyPDF sets source to file path | Added `Path(source).name` normalisation |
| 6 | Admin keyword matching silently failing | PDF has double spaces between words | Added `re.sub(r"\s+", " ", text)` before keyword scan |
| 7 | Executive compensation chunk tagged `hr` not `admin` | Whitespace broke keyword match | Added explicit tag regex parser as Strategy 1 |
| 8 | Mock generator returned wrong topic answer | No minimum overlap threshold | Added `_MOCK_MIN_OVERLAP = 2` with stopword filtering |
| 9 | `shutil.rmtree` failed with EBUSY | API holds SQLite lock during re-ingest | Replaced with `chromadb.PersistentClient.delete_collection()` |
| 10 | `docker compose cp` files lost on restart | Container recreated from image on restart | Always rebuild image; never rely on `cp` for persistence |
| 11 | API 500 on every query after re-ingest | Collection UUID changed, API held stale reference | Enforced order: ingest first, then `docker compose up -d` |
| 12 | SSN exposed to admin via executive compensation chunk | Privacy guard only blocked SSN *queries*, not SSN *content* | Added `scrub_chunks()` (Line 2) and `scrub_output()` (Line 3) |

---

## Final Optimisations Applied

1. **`normalize_embeddings=True`** — converts cosine similarity to L2-compatible metric in unit hypersphere.
2. **Context truncation at 6000 chars** — prevents token overflow while keeping cost low on `llama-3.3-70b-versatile`.
3. **Explicit `_PERMISSIONS` dict** in `access_control.py` — more auditable than numeric role hierarchy.
4. **`workers=1` in uvicorn CMD** — ChromaDB embedded SQLite is not safe for multi-process concurrent writes.
5. **Single `Retriever` instance via lifespan** — sentence-transformers model (~90 MB) loads once at startup, not per-request.
6. **`env_file: .env`** in docker-compose — Groq/OpenAI keys injected cleanly without hardcoding.
7. **Groq `llama-3.3-70b-versatile` at `temperature=0`** — deterministic, grounded responses with no creativity drift.
8. **Three-layer PII defence** — query gate + context scrubber + output scrubber ensures SSNs never surface regardless of role or query phrasing.

---
