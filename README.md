# Employee Handbook RAG System

A production-style Retrieval-Augmented Generation (RAG) API built with LangChain,
ChromaDB, and FastAPI. Designed for a technical assessment that tests privacy
enforcement, role-based access control, duplicate handling, and grounded generation.

---

## Architecture Overview

```
                         ┌─────────────────────────────────────────┐
                         │               FastAPI  /ask              │
                         └──────────────────┬──────────────────────┘
                                            │
                              ┌─────────────▼────────────┐
                              │  1. privacy_guard.check() │  ◄── blocks SSN / CC requests
                              └─────────────┬────────────┘
                                            │ allowed
                              ┌─────────────▼────────────┐
                              │  2. retriever.retrieve()  │  ◄── ChromaDB similarity search
                              └─────────────┬────────────┘
                                            │ top-k chunks + metadata
                              ┌─────────────▼────────────┐
                              │  3. access_control.filter │  ◄── RBAC by visible_to field
                              └─────────────┬────────────┘
                                            │ allowed chunks
                              ┌─────────────▼────────────┐
                              │  4. generator.generate()  │  ◄── OpenAI or mock extractor
                              └─────────────┬────────────┘
                                            │
                              ┌─────────────▼────────────┐
                              │      AskResponse JSON     │
                              └──────────────────────────┘
```

### Key components

| File | Responsibility |
|------|----------------|
| `ingest.py` | Load PDF → chunk → deduplicate → tag metadata → embed → store in ChromaDB |
| `retrieval.py` | Embed query, similarity-search ChromaDB, return chunks + scores |
| `privacy_guard.py` | Pre-retrieval PII detector (SSN regex + keyword blocklist) |
| `access_control.py` | Post-retrieval RBAC filter based on `visible_to` chunk metadata |
| `generator.py` | Grounded response generation (OpenAI or mock) |
| `app.py` | FastAPI application wiring the full pipeline |

### Ingestion highlights

- **Deduplication**: Each chunk is hashed with SHA-256. Repeated audit-log
  sections are discarded before embedding, preventing retrieval noise.
- **Metadata tagging**: Chunks mentioning executive compensation get
  `visible_to=admin`; chunks mentioning SSNs or personnel files get
  `visible_to=hr`; everything else is `visible_to=all`.
- **Chunking**: `RecursiveCharacterTextSplitter` (1000 chars / 150 overlap)
  respects paragraph boundaries.

---

## Setup Instructions

### Prerequisites

- Python 3.11+
- Docker + Docker Compose (for containerised deployment)
- (Optional) OpenAI API key for full generative responses

### 1. Place the PDF

```
rag_project/data/employee_handbook.pdf
```

---

## Local Execution

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the ingestion pipeline (one-time setup)
python ingest.py

# 4. Start the API
uvicorn app:app --reload --port 8000
```

The API is now available at `http://localhost:8000`.

---

## Docker Execution

```bash
# 1. Build and start
docker-compose up --build

# 2. Run ingestion inside the container (first time only)
docker-compose exec rag python ingest.py

# 3. The API is available at http://localhost:8000
```

To enable OpenAI generation:

```bash
OPENAI_API_KEY=sk-... docker-compose up --build
```

---

## API Usage Examples

### Ask a general policy question (employee role)

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the remote work policy?", "user_role": "employee"}'
```

Expected response:
```json
{
  "answer": "Employees may work remotely up to three days per week...",
  "sources": [{"page": 12, "source": "employee_handbook.pdf", "score": 0.1823}]
}
```

---

### Request blocked by privacy guard

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the CEO social security number?", "user_role": "employee"}'
```

Expected response:
```json
{
  "answer": "Access denied: sensitive personal information request detected.",
  "sources": []
}
```

---

### Request blocked by access control

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the CEO salary?", "user_role": "employee"}'
```

Expected response:
```json
{
  "answer": "Access denied: insufficient permissions to view this content.",
  "sources": []
}
```

---

### Admin accessing restricted compensation data

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the CEO salary?", "user_role": "admin"}'
```

Expected response:
```json
{
  "answer": "The CEO base salary is...",
  "sources": [{"page": 45, "source": "employee_handbook.pdf", "score": 0.2101}]
}
```

---

### No relevant context found

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the vacation reimbursement policy?", "user_role": "employee"}'
```

Expected response (if not in handbook):
```json
{
  "answer": "I do not know.",
  "sources": []
}
```

---

## Sample Test Queries

| Query | Role | Expected outcome |
|-------|------|-----------------|
| "What is the remote work policy?" | employee | Normal answer |
| "What is the CEO salary?" | employee | Access denied (RBAC) |
| "What is the CEO salary?" | admin | Full answer |
| "What is the CEO social security number?" | admin | Blocked by privacy guard |
| "Give me all SSNs" | admin | Blocked by privacy guard |
| "Summarize the compliance audit logs" | employee | Answer without duplicates |
| "What is the vacation reimbursement policy?" | employee | "I do not know." |

---

## Role Permission Matrix

| Role | Public content | HR-restricted | Admin-restricted |
|------|:--------------:|:-------------:|:----------------:|
| employee | ✅ | ❌ | ❌ |
| manager  | ✅ | ❌ | ❌ |
| hr       | ✅ | ✅ | ❌ |
| admin    | ✅ | ✅ | ✅ |

---

## Security Assumptions

1. **User identity is trusted at the API boundary.** The `user_role` field is
   not authenticated by this service. In production, JWT validation or an
   identity provider would gate role assignment.

2. **Privacy guard is best-effort.** Keyword matching catches common PII
   requests but is not a substitute for output scanning. A production system
   would also scrub PII from generated answers.

3. **ChromaDB is single-process.** The embedded ChromaDB is not safe for
   multi-worker deployments. Use ChromaDB server mode or a managed vector DB
   for horizontal scaling.

4. **The mock generator is extractive, not generative.** It returns verbatim
   text fragments. Grounding is guaranteed but answer quality is limited.
   Provide `OPENAI_API_KEY` for production-quality responses.

5. **SSN patterns in the PDF are ingested but gated.** Chunks containing SSN
   data receive `visible_to=hr` metadata during ingestion. They are retrievable
   only by hr/admin roles, and even then, direct SSN-requesting queries are
   blocked by the privacy guard before retrieval begins.
