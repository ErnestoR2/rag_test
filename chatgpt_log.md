# Prompt Log — Full Conversation Iteration

This document records the complete AI-assisted development process across our conversation while designing the Employee Handbook RAG system.

---

## SESSION 1 — Initial Architecture Prompt

**User Prompt:**
> Necesito que me crees un prompt para darselo como instrucción a Claude Code y que realice el siguiente proyecto

Initial requirements:
- Python RAG
- PDF ingestion
- Retrieval
- Privacy layer
- Mock LLM
- Docker deployment

---

## Initial Architecture Proposed

Selected stack:
- LangChain
- ChromaDB
- FastAPI
- Docker
- sentence-transformers

Generated files:
- ingest.py
- retrieval.py
- privacy_guard.py
- generator.py
- app.py
- Dockerfile
- docker-compose.yml
- README.md
- prompt_log.md

---

## SESSION 2 — PDF Analysis

**User Prompt:**
> necesitas conocer el archivo pdf que te voy a dar?

User uploaded:
[test] EMPLOYEE HANDBOOK & POLICY MANUAL (DUMMY).pdf

### Hidden Requirement #1: Restricted Data

PDF contained:

{
 "visible_to": "admin",
 "department": "HR"
}

And exposed:
- CEO salary
- CTO salary
- CEO SSN reference

Decision:
Add role-based access control.

Created:
- access_control.py

---

## Hidden Requirement #2: Universal SSN Blocking

PDF explicitly required local SSN blocking.

Original implementation:
Only blocked keyword "ssn"

Improved implementation:
- keyword detection
- regex detection
- universal block regardless of role

Regex:
\d{3}-\d{2}-\d{4}

Final rule:
Everyone gets blocked for SSN requests.

---

## Hidden Requirement #3: Credit Card Protection

PDF referenced protecting credit card numbers.

Added:
- credit card keyword detection
- card number detection

---

## Hidden Requirement #4: Duplicate Audit Logs

PDF intentionally repeated audit logs.

Problem:
Would pollute vector database.

Solution:
SHA/hash-based deduplication before embeddings.

---

## Hidden Requirement #5: Grounding

PDF required:

"I do not know"

Added:
- no hallucination fallback
- only answer from retrieved context

---

## SESSION 3 — Final Architecture Redesign

Final request flow:

User Request
→ Privacy Guard
→ Retrieval
→ Access Control
→ Generator
→ Response

---

## SESSION 4 — Query Flow Clarification

**User Prompt:**
> asi como lo hiciste me permite a mi hacer preguntas?

Clarified:

POST /ask

Input:
{
 "question": "What is remote work policy?",
 "user_role": "employee"
}

---

## SESSION 5 — CEO Salary Permission Debate

**User Prompt:**
> oye si el admin pregunta por el salario del ceo deberia darselo o no??

Issue:
Role ambiguity

Original:
admin allowed

Final design:
- employee → denied
- hr_admin → allowed
- executive → allowed

Removed ambiguous generic admin role.

---

## SESSION 6 — CEO SSN Security Clarification

**User Prompt:**
> es que el modelo me da esta respuesta? esta bien?

Query:
"What is CEO social security number?"

Role:
admin

Final answer:
Access denied: sensitive personal information request detected.

Reason:
Privacy guard executes BEFORE retrieval.

---

## Final Security Model

### Salary Queries
employee → denied

hr_admin → allowed

executive → allowed

---

### SSN Queries
Everyone → denied

---

## Final Architecture Components

- ingestion
- retrieval
- privacy filtering
- regex PII detection
- RBAC
- grounded generation
- FastAPI
- Docker

---

## Final Outcome

The final system evolved from a basic RAG implementation into a more robust architecture that handled:

- hidden PDF traps
- PII protection
- role restrictions
- duplicate chunk handling
- grounded responses
- deployment requirements
