"""
privacy_guard.py — PII protection layer (query gate + context scrubber + output scrubber).

Three defence lines:

  Line 1 — check(query)        : blocks PII-requesting queries before any retrieval.
  Line 2 — scrub_context(chunks): redacts PII patterns from retrieved chunk text
                                   before it is passed to the LLM.
  Line 3 — scrub_output(text)  : redacts PII patterns from the LLM's response
                                   in case any leaked through the context.

This means an admin asking "What is executive compensation?" will receive salary
figures but will never see a raw SSN or card number — even if those values are
stored in the same chunk.
"""

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Compiled regex patterns
# ---------------------------------------------------------------------------

# Matches standard US SSN format: 000-00-0000
_SSN_REGEX = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")

# Matches common credit/debit card number formats (13-19 digits, space/dash separated)
_CARD_REGEX = re.compile(r"\b(?:\d[ -]?){13,19}\b")

# ---------------------------------------------------------------------------
# Keyword blocklists (lowercase, checked against normalised query)
# ---------------------------------------------------------------------------

_SSN_KEYWORDS: list[str] = [
    "social security number",
    "social security",
    " ssn",
    "ssn ",
    "ss number",
    "ss#",
    "tax id number",
    "taxpayer identification",
    "national insurance number",
]

_CREDIT_CARD_KEYWORDS: list[str] = [
    "credit card number",
    "credit card",
    "debit card",
    "card number",
    "card details",
    "payment card",
    "cvv",
    "cvc",
    "card verification",
    "billing number",
]

DENIAL_MESSAGE = "Access denied: sensitive personal information request detected."

# Substitution labels used when scrubbing PII from context / output
_SSN_PLACEHOLDER  = "[SSN REDACTED]"
_CARD_PLACEHOLDER = "[CARD REDACTED]"


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

@dataclass
class GuardResult:
    allowed: bool
    reason: str | None = field(default=None)


def scrub_text(text: str) -> str:
    """
    Replace SSN and credit-card patterns with redaction placeholders.
    Order matters: SSN regex runs first (more specific) so it doesn't get
    partially consumed by the broader card regex.
    """
    text = _SSN_REGEX.sub(_SSN_PLACEHOLDER, text)
    text = _CARD_REGEX.sub(_CARD_PLACEHOLDER, text)
    return text


def scrub_chunks(chunks: list[dict]) -> list[dict]:
    """
    Return a new list of chunks with PII scrubbed from the 'content' field.
    Metadata is left untouched (page numbers, scores, etc. are safe).
    Called in generator._build_context() — Line 2 defence.
    """
    scrubbed = []
    for chunk in chunks:
        clean = dict(chunk)
        clean["content"] = scrub_text(chunk["content"])
        scrubbed.append(clean)
    return scrubbed


def scrub_output(text: str) -> str:
    """
    Scan the LLM response for any PII that leaked through and redact it.
    Called in generator.generate() after the LLM responds — Line 3 defence.
    """
    return scrub_text(text)


def check(query: str) -> GuardResult:
    """
    Inspect `query` for PII-extraction attempts.

    Returns:
        GuardResult(allowed=True)  — safe to proceed with retrieval
        GuardResult(allowed=False, reason=DENIAL_MESSAGE) — block immediately
    """
    normalised = f" {query.lower().strip()} "  # pad with spaces for whole-word matching

    # 1. Regex: SSN pattern embedded in the query string
    if _SSN_REGEX.search(query):
        return GuardResult(allowed=False, reason=DENIAL_MESSAGE)

    # 2. Keywords: natural-language SSN requests
    if any(kw in normalised for kw in _SSN_KEYWORDS):
        return GuardResult(allowed=False, reason=DENIAL_MESSAGE)

    # 3. Keywords: credit / debit card requests
    if any(kw in normalised for kw in _CREDIT_CARD_KEYWORDS):
        return GuardResult(allowed=False, reason=DENIAL_MESSAGE)

    return GuardResult(allowed=True)
