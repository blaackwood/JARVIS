"""Non-destructive review and explicit resolution of conflicting memory writes."""
from __future__ import annotations

import json

from memory.memory_manager import (
    find_memory_conflict_candidates,
    list_memory_conflicts,
    resolve_memory_conflict,
)


def review_memory_conflicts(parameters: dict, player=None, speak=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "list").strip().lower()
    try:
        if action == "list":
            result = list_memory_conflicts(limit=params.get("limit", 20))
        elif action == "scan":
            result = find_memory_conflict_candidates(
                scan_limit=params.get("scan_limit", 250)
            )
        elif action in {"accept_new", "keep_existing", "dismiss"}:
            conflict_id = str(params.get("conflict_id") or "").strip()
            if not conflict_id:
                return "CONFLICT_ID_REQUIRED: provide the review id from the conflict list."
            result = resolve_memory_conflict(
                conflict_id,
                action,
                expected_existing_value=params.get("expected_existing_value"),
            )
        else:
            return "INVALID_ACTION: use list, scan, accept_new, keep_existing or dismiss."
        return json.dumps(result, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        return f"MEMORY_CONFLICT_REVIEW_FAILED: {exc}"


TOOL = {
    "name": "review_memory_conflicts",
    "description": (
        "Review conflicting or potentially contradictory personal-memory facts. "
        "Use action=list for rejected proposals awaiting a decision, or action=scan "
        "to inspect differing values stored under the same identity attribute across "
        "categories. Both actions are read-only. Use accept_new ONLY after the user "
        "explicitly says the proposed value should replace the stored value. Use "
        "keep_existing or dismiss only after the user has made that choice. Never "
        "choose which value is true based on recency, source rank or model inference. "
        "The resolver checks that the stored value has not changed since the conflict "
        "was recorded; stale proposals are not applied."
    ),
    "brief": "Audit memory conflicts without overwriting facts; resolve only after the user's explicit choice.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["list", "scan", "accept_new", "keep_existing", "dismiss"],
            },
            "conflict_id": {
                "type": "STRING",
                "description": "Exact conflict review id returned by action=list.",
            },
            "expected_existing_value": {
                "type": "STRING",
                "description": "Optional exact value shown to the user; protects against stale UI decisions.",
            },
            "limit": {
                "type": "INTEGER",
                "description": "Maximum pending conflicts to return; 1 to 100.",
            },
            "scan_limit": {
                "type": "INTEGER",
                "description": "Maximum identity-attribute entries to compare; defaults to 250.",
            },
        },
        "required": ["action"],
    },
    "handler": review_memory_conflicts,
    "tier": "core",
}
