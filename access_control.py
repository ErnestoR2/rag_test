"""
access_control.py — Post-retrieval role-based access control (RBAC).

After the retrieval layer returns candidate chunks, this module filters them
based on the `visible_to` metadata field set during ingestion and the
requesting user's role.

Permission matrix:
  Role        | visible_to="all" | visible_to="hr" | visible_to="admin"
  ------------|------------------|-----------------|--------------------
  employee    |       YES        |       NO        |        NO
  manager     |       YES        |       NO        |        NO
  hr          |       YES        |       YES       |        NO
  admin       |       YES        |       YES       |        YES
"""

import logging

logger = logging.getLogger(__name__)

DENIAL_MESSAGE = "Access denied: insufficient permissions to view this content."

# Explicit permission table — clearer than a numeric hierarchy for audits
_PERMISSIONS: dict[str, set[str]] = {
    "employee": {"all"},
    "manager":  {"all"},
    "hr":       {"all", "hr"},
    "admin":    {"all", "hr", "admin"},
}

# Default to employee-level for unknown roles
_DEFAULT_ROLE = "employee"


def _allowed_visibility(role: str) -> set[str]:
    """Return the set of `visible_to` values this role may access."""
    return _PERMISSIONS.get(role.lower().strip(), _PERMISSIONS[_DEFAULT_ROLE])


def filter_chunks(
    chunks: list[dict],
    user_role: str,
) -> tuple[list[dict], str | None]:
    """
    Filter `chunks` to only those the `user_role` may see.

    Returns:
        (allowed_chunks, None)          — some chunks passed the filter
        ([], None)                       — retrieval returned nothing (caller handles)
        ([], DENIAL_MESSAGE)             — chunks exist but all are restricted
    """
    if not chunks:
        return [], None

    allowed_vis = _allowed_visibility(user_role)
    allowed: list[dict] = []
    denied_count = 0

    for chunk in chunks:
        visible_to = chunk.get("metadata", {}).get("visible_to", "all")
        if visible_to in allowed_vis:
            allowed.append(chunk)
        else:
            denied_count += 1
            logger.info(
                "RBAC: role='%s' denied chunk (requires visible_to='%s'): %.60s…",
                user_role,
                visible_to,
                chunk["content"],
            )

    # All retrieved chunks were restricted — surface a clear denial
    if not allowed and denied_count > 0:
        logger.warning(
            "RBAC: all %d retrieved chunks denied for role='%s'",
            denied_count,
            user_role,
        )
        return [], DENIAL_MESSAGE

    return allowed, None
