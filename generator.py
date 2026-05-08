"""
generator.py — Grounded response generation.

Generation priority:
  1. Groq  — if GROQ_API_KEY is set  (fast, free tier, llama-3.3-70b-versatile)
  2. OpenAI — if OPENAI_API_KEY is set (fallback)
  3. Mock  — extractive sentence selector when no API key is available

All paths:
  - Answer ONLY from the provided context (grounded, no hallucination).
  - Return exactly "I do not know." when context is empty or no relevant
    sentence can be found.
"""

import logging
import os

import privacy_guard

logger = logging.getLogger(__name__)

NO_ANSWER = "I do not know."
_MAX_CONTEXT_CHARS = 6000
GROQ_MODEL = "llama-3.3-70b-versatile"

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "to", "of", "in", "for",
    "on", "with", "at", "by", "from", "as", "into", "through", "what",
    "how", "when", "where", "who", "which", "that", "this", "it", "its",
    "and", "or", "but", "not", "no", "so", "if", "about", "any", "all",
}
_MOCK_MIN_OVERLAP = 2


# ---------------------------------------------------------------------------
# Context assembly
# ---------------------------------------------------------------------------

def _build_context(chunks: list[dict]) -> str:
    # Line 2 defence: scrub PII from chunk text before the LLM ever sees it.
    chunks = privacy_guard.scrub_chunks(chunks)

    parts: list[str] = []
    total = 0
    for i, chunk in enumerate(chunks, start=1):
        text = chunk["content"].strip()
        if not text:
            continue
        if total + len(text) > _MAX_CONTEXT_CHARS:
            break
        parts.append(f"[Source {i}]\n{text}")
        total += len(text)
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# System prompt (shared by Groq and OpenAI)
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a helpful, precise HR assistant for Global Tech Solutions.
Answer the employee's question using ONLY the information provided in the context sections below.

Rules:
- If the context does not contain enough information to answer, respond with exactly: I do not know.
- Do not speculate, infer, or use knowledge outside the provided context.
- Be concise and direct.
- Cite [Source N] references where relevant.

Context:
{context}"""


# ---------------------------------------------------------------------------
# Groq generator
# ---------------------------------------------------------------------------

def _groq_generate(question: str, context: str) -> str:
    try:
        from groq import Groq

        client = Groq(api_key=os.environ["GROQ_API_KEY"])
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT.format(context=context)},
                {"role": "user", "content": question},
            ],
            temperature=0.0,
            max_tokens=512,
        )
        answer = response.choices[0].message.content.strip()
        return answer if answer else NO_ANSWER

    except Exception as exc:
        logger.error("Groq generation failed (%s), trying fallback", exc)
        return None  # signal to try next provider


# ---------------------------------------------------------------------------
# OpenAI generator (fallback)
# ---------------------------------------------------------------------------

def _openai_generate(question: str, context: str) -> str:
    try:
        from openai import OpenAI

        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT.format(context=context)},
                {"role": "user", "content": question},
            ],
            temperature=0.0,
            max_tokens=512,
        )
        answer = response.choices[0].message.content.strip()
        return answer if answer else NO_ANSWER

    except Exception as exc:
        logger.error("OpenAI generation failed (%s), falling back to mock", exc)
        return None


# ---------------------------------------------------------------------------
# Mock extractive generator (last resort)
# ---------------------------------------------------------------------------

def _mock_generate(question: str, context: str) -> str:
    question_tokens = {
        t for t in question.lower().split()
        if t not in _STOPWORDS and len(t) > 2
    }
    best_sentence = ""
    best_score = 0

    for sentence in context.replace("\n", " ").split(". "):
        sentence = sentence.strip()
        if len(sentence) < 30:
            continue
        sentence_tokens = {
            t for t in sentence.lower().split()
            if t not in _STOPWORDS and len(t) > 2
        }
        overlap = len(question_tokens & sentence_tokens)
        if overlap > best_score:
            best_score = overlap
            best_sentence = sentence

    if not best_sentence or best_score < _MOCK_MIN_OVERLAP:
        return NO_ANSWER

    return (
        f"{best_sentence}.\n\n"
        "(Note: mock extractive response — set GROQ_API_KEY for full generation.)"
    )


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def generate(question: str, chunks: list[dict]) -> str:
    """
    Produce a grounded answer from retrieved context chunks.
    Returns NO_ANSWER when chunks is empty — never hallucinates.
    """
    if not chunks:
        return NO_ANSWER

    context = _build_context(chunks)
    if not context.strip():
        return NO_ANSWER

    # Priority 1: Groq
    if os.environ.get("GROQ_API_KEY"):
        logger.info("Generator: using Groq (%s)", GROQ_MODEL)
        result = _groq_generate(question, context)
        if result is not None:
            # Line 3 defence: scrub any PII the LLM may have inferred or repeated.
            return privacy_guard.scrub_output(result)

    # Priority 2: OpenAI
    if os.environ.get("OPENAI_API_KEY"):
        logger.info("Generator: using OpenAI (gpt-4o-mini)")
        result = _openai_generate(question, context)
        if result is not None:
            return privacy_guard.scrub_output(result)

    # Priority 3: mock
    logger.info("Generator: using mock extractor")
    return privacy_guard.scrub_output(_mock_generate(question, context))
