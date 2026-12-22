from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from threading import RLock
from pathlib import Path

from core.app_paths import app_data_dir
import sys


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return app_data_dir()
    return Path(__file__).resolve().parent.parent


BASE_DIR         = get_base_dir()
MEMORY_PATH      = BASE_DIR / "memory" / "long_term.json"
_lock            = RLock()
MAX_VALUE_LENGTH = 380

# ── Why there are two very different numbers here ────────────────────────────
#
# There used to be one: MEMORY_MAX_CHARS = 2200, applied to the whole store. It
# was a *storage* limit, and it existed only because the entire memory was
# pasted into the system prompt on every connect — so growing the memory grew
# every single request. When it filled, _trim_to_limit() deleted the oldest
# entries and printed one line to a console nobody reads. A memory described as
# "deeply remembers projects, preferences and personal context" was in practice
# two pages long, and quietly forgot your sister's name after a few weeks.
#
# Storage and prompt budget are now separate concerns:
#
#   MEMORY_MAX_CHARS  — a runaway guard, not a feature limit. Nothing normal
#                       reaches it; a bug writing in a loop does.
#   PROMPT_CORE_CHARS — what actually rides in the system prompt every session.
#                       Smaller than the old whole-memory dump, so sessions
#                       start *faster* than before, not slower.
#
# Everything above the core stays on disk and is fetched on demand by the
# recall_memory tool — see search_memory() and format_memory_for_prompt().
MEMORY_MAX_CHARS  = 200_000
PROMPT_CORE_CHARS = 32000
PROMPT_INDEX_CHARS = 600
# Most entries any one category may contribute to the core block, so a person
# with forty stored preferences still gets their sister into the prompt.
PROMPT_MAX_PER_CATEGORY = 30

def _empty_memory() -> dict:
    return {
        "identity":      {},
        "preferences":   {},
        "projects":      {},
        "relationships": {},
        "wishes":        {},
        "notes":         {},
        "sessions":      [],
        # Rejected writes remain reviewable; the active fact is never changed
        # until an explicit user correction resolves the conflict.
        "conflicts":     [],
    }


def _quarantine_memory_sections(sections: list[dict]) -> bool:
    """Preserve malformed memory sections outside the live store before repair."""
    if not sections:
        return True
    quarantine_path = MEMORY_PATH.with_suffix(".quarantine.json")
    payload = {"version": 1, "items": []}
    if quarantine_path.exists():
        try:
            existing = json.loads(quarantine_path.read_text(encoding="utf-8-sig"))
            if isinstance(existing, dict) and isinstance(existing.get("items"), list):
                payload = existing
            else:
                raise ValueError("quarantine file has an invalid shape")
        except Exception:
            # Never overwrite a damaged quarantine file. Start a timestamped
            # sibling so previously recovered material remains untouched.
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            quarantine_path = MEMORY_PATH.with_name(
                f"{MEMORY_PATH.stem}.quarantine-{stamp}.json"
            )

    known = {
        str(item.get("fingerprint") or "")
        for item in payload.get("items", [])
        if isinstance(item, dict)
    }
    for section in sections:
        try:
            canonical = json.dumps(
                {"section": section["section"], "value": section["value"]},
                ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
            )
            fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if fingerprint in known:
                continue
            payload["items"].append({
                "section": section["section"],
                "reason": section["reason"],
                "fingerprint": fingerprint,
                "quarantined_at": datetime.now().isoformat(timespec="seconds"),
                "source_file": MEMORY_PATH.name,
                "value": section["value"],
            })
            known.add(fingerprint)
        except (KeyError, TypeError, ValueError) as exc:
            print(f"[Memory] Quarantine item skipped: {type(exc).__name__}")
            return False

    try:
        encoded = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        _atomic_write_bytes(quarantine_path, encoded)
        return True
    except (OSError, TypeError, ValueError) as exc:
        print(f"[Memory] Quarantine write failed; primary memory was not repaired: {exc}")
        return False


def _complete_memory_shape(data: dict) -> tuple[dict, list[dict]]:
    """Return a safe shape and the malformed sections that must be preserved."""
    base = _empty_memory()
    normalized = dict(data)
    pending = normalized.pop("_quarantine_pending", [])
    if isinstance(pending, list):
        malformed = [
            item if isinstance(item, dict) and {"section", "reason", "value"} <= set(item)
            else {
                "section": "_quarantine_pending",
                "reason": "invalid_pending_record",
                "value": item,
            }
            for item in pending
        ]
    elif pending:
        malformed = [{
            "section": "_quarantine_pending",
            "reason": "invalid_pending_marker",
            "value": pending,
        }]
    else:
        malformed = []
    for key, default in base.items():
        expected = list if isinstance(default, list) else dict
        if key not in normalized:
            normalized[key] = [] if expected is list else {}
        elif not isinstance(normalized[key], expected):
            malformed.append({
                "section": key,
                "reason": f"expected_{'array' if expected is list else 'object'}",
                "value": normalized[key],
            })
            normalized[key] = [] if expected is list else {}

    # Some optional runtime integrations keep a monitor map in the same file.
    # Validate it when present without making it mandatory for older stores.
    if "monitors" in normalized and not isinstance(normalized["monitors"], dict):
        malformed.append({
            "section": "monitors",
            "reason": "expected_object",
            "value": normalized["monitors"],
        })
        normalized["monitors"] = {}
    return normalized, malformed


def _load_repaired_memory(data: dict) -> dict:
    """Safely normalize a loaded store without overwriting unquarantined data."""
    normalized, malformed = _complete_memory_shape(data)
    if not malformed:
        return normalized
    if not _quarantine_memory_sections(malformed):
        # Keep a retry marker only in memory. The original file remains intact,
        # and save_memory() must retry quarantine before it can replace it.
        normalized["_quarantine_pending"] = malformed
        return normalized
    try:
        _write_memory_file(normalized, previous_sections_quarantined=True)
    except OSError as repair_error:
        # Quarantine succeeded, so the original fragments are safe even if the
        # primary cannot be rewritten right now.
        print(f"[Memory] Primary shape repair failed; quarantine is preserved: {repair_error}")
    return normalized


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Write in the destination directory and replace atomically on Windows."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def _preserve_corrupt_primary(previous: bytes) -> Path:
    """Keep an unreadable/non-object primary before any future replacement."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    preserved_path = MEMORY_PATH.with_name(
        f"{MEMORY_PATH.stem}.corrupt-{stamp}{MEMORY_PATH.suffix}"
    )
    _atomic_write_bytes(preserved_path, previous)
    print(f"[Memory] ⚠️ Preserved a corrupt primary as {preserved_path.name}.")
    return preserved_path


def _write_memory_file(
    memory: dict, *, previous_sections_quarantined: bool = False
) -> None:
    """Persist atomically, preserving prior data and malformed sections.

    previous_sections_quarantined is reserved for the load/repair path after it
    has successfully persisted every malformed section to the quarantine file.
    """
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    backup_path = MEMORY_PATH.with_suffix(MEMORY_PATH.suffix + ".bak")
    if MEMORY_PATH.exists():
        try:
            previous = MEMORY_PATH.read_bytes()
        except OSError as read_error:
            raise OSError(
                "Could not read the existing memory file; it was left untouched."
            ) from read_error
        try:
            parsed = json.loads(previous.decode("utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError):
            # A syntactically corrupt file is not a valid .bak candidate. Keep
            # its exact bytes in a separate recovery file before replacing it.
            _preserve_corrupt_primary(previous)
        else:
            if isinstance(parsed, dict):
                if not previous_sections_quarantined:
                    _normalized_previous, malformed_previous = _complete_memory_shape(parsed)
                    if malformed_previous and not _quarantine_memory_sections(malformed_previous):
                        raise OSError(
                            "The existing memory contains malformed sections that could not be quarantined; primary memory was not replaced."
                        )
                try:
                    _atomic_write_bytes(backup_path, previous)
                except OSError as backup_error:
                    # Do not trade the only valid primary for a new write when
                    # the previous version cannot be retained.
                    raise OSError(
                        "Could not preserve the previous memory backup; primary memory was not replaced."
                    ) from backup_error
            else:
                _preserve_corrupt_primary(previous)
    payload = json.dumps(memory, indent=2, ensure_ascii=False).encode("utf-8")
    _atomic_write_bytes(MEMORY_PATH, payload)


def load_memory() -> dict:
    with _lock:
        if MEMORY_PATH.exists():
            try:
                data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return _load_repaired_memory(data)
                print("[Memory] ⚠️ Primary memory has an invalid JSON shape.")
            except Exception as e:
                print(f"[Memory] ⚠️ Load error: {e}")

        backup_path = MEMORY_PATH.with_suffix(MEMORY_PATH.suffix + ".bak")
        if backup_path.exists():
            try:
                recovered = json.loads(backup_path.read_text(encoding="utf-8"))
                if isinstance(recovered, dict):
                    recovered = _load_repaired_memory(recovered)
                    print("[Memory] ♻️ Restoring memory from the last known-good backup.")
                    if "_quarantine_pending" not in recovered:
                        try:
                            _write_memory_file(recovered)
                        except OSError as restore_error:
                            print(f"[Memory] ⚠️ Automatic restore failed: {restore_error}")
                    return recovered
            except Exception as backup_error:
                print(f"[Memory] ⚠️ Backup recovery failed: {backup_error}")
        return _empty_memory()

def _all_entries(memory: dict) -> list[tuple]:
    entries = []
    for cat, items in memory.items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            if isinstance(entry, dict) and "value" in entry:
                entries.append((cat, key, entry))
    return entries


# Set by main.py so a trim can reach the activity log. Deleting something a
# person told you and mentioning it only on stdout is how a memory loses trust.
_trim_notifier = None


def set_trim_notifier(fn) -> None:
    """Register a callable(str) that surfaces trims to the user."""
    global _trim_notifier
    _trim_notifier = fn


def _trim_to_limit(memory: dict) -> dict:
    if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
        return memory
    entries = _all_entries(memory)
    entries.sort(key=lambda t: t[2].get("updated", "0000-00-00"))
    dropped = []
    for cat, key, _ in entries:
        if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
            break
        del memory[cat][key]
        dropped.append(f"{cat}/{key}")
        print(f"[Memory] 🗑️  Trimmed {cat}/{key}")
    if dropped and _trim_notifier:
        try:
            _trim_notifier(
                f"SYS: Memory full — forgot {len(dropped)} oldest entries "
                f"({', '.join(dropped[:3])}{'…' if len(dropped) > 3 else ''})"
            )
        except Exception:
            pass
    return memory

def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    with _lock:
        memory, malformed = _complete_memory_shape(memory)
        if malformed and not _quarantine_memory_sections(malformed):
            raise OSError(
                "Memory contains malformed sections and they could not be preserved in quarantine; the primary file was not replaced."
            )
        memory = _trim_to_limit(memory)
        _write_memory_file(memory)


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


# Provenance is generated by trusted application call sites, never accepted
# from the model's save_memory arguments. Scores are heuristic trust weights,
# not statistical probabilities.
_SOURCE_PROFILES = {
    "conversation_corrected":      {"confidence": 1.00, "rank": 6, "label": "User correction in conversation"},
    "user_confirmed":              {"confidence": 0.98, "rank": 5, "label": "User confirmed"},
    "conversation_extracted":      {"confidence": 0.80, "rank": 4, "label": "Extracted from user conversation"},
    "user_imported":               {"confidence": 0.70, "rank": 3, "label": "Imported by user"},
    "assistant_inferred":          {"confidence": 0.50, "rank": 2, "label": "Assistant inference"},
    "session_summary":             {"confidence": 0.45, "rank": 1, "label": "Session summary"},
    "legacy_unknown":              {"confidence": None, "rank": 0, "label": "Origin unknown"},
}


def _source_profile(source: str) -> dict:
    return _SOURCE_PROFILES.get(str(source or ""), _SOURCE_PROFILES["assistant_inferred"])


def _entry_provenance(entry) -> dict:
    """Read provenance defensively; pre-provenance entries remain unknown."""
    raw = entry.get("provenance") if isinstance(entry, dict) else None
    source = raw.get("source") if isinstance(raw, dict) else None
    if not isinstance(source, str) or source not in _SOURCE_PROFILES:
        source = "legacy_unknown"
    profile = _SOURCE_PROFILES[source]
    return {
        "source": source,
        "confidence": profile["confidence"],
        "label": profile["label"],
        "captured_at": str(raw.get("captured_at") or "") if isinstance(raw, dict) else "",
        "verified_at": str(raw.get("verified_at") or "") if isinstance(raw, dict) else "",
        "verification_source": str(raw.get("verification_source") or "") if isinstance(raw, dict) else "",
    }


def _new_provenance(source: str) -> dict:
    if not isinstance(source, str) or source not in _SOURCE_PROFILES or source == "legacy_unknown":
        source = "assistant_inferred"
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    provenance = {
        "source": source,
        "confidence": _SOURCE_PROFILES[source]["confidence"],
        "captured_at": now,
    }
    if source in {"user_confirmed", "conversation_corrected"}:
        provenance["verified_at"] = now
    return provenance


def _provenance_hint(entry) -> str:
    provenance = _entry_provenance(entry)
    source = provenance["source"]
    verification_valid = bool(
        provenance["verified_at"]
        and _parse_memory_datetime(
            provenance["verified_at"], datetime.now().astimezone().tzinfo
        ) is not None
    )
    later_user_confirmation = (
        provenance["verification_source"] == "user_confirmed" and verification_valid
    )
    hints = {
        "user_confirmed": "user-confirmed",
        "conversation_corrected": "user-corrected",
        "conversation_extracted": "from-user-conversation",
        "user_imported": (
            "user-imported" if verification_valid
            else "user-imported; may be dated"
        ),
        "assistant_inferred": (
            "assistant-inferred" if later_user_confirmation
            else "assistant-inferred; tentative"
        ),
        "session_summary": "historical session summary",
        "legacy_unknown": (
            "origin unknown" if later_user_confirmation
            else "origin unknown; verify when relevant"
        ),
    }
    hint = hints.get(source, "origin unknown; verify when relevant")
    if (later_user_confirmation
            and source not in {"user_confirmed", "conversation_corrected"}):
        hint += "; later user-confirmed"
    return hint


# Review intervals are reminders, not expiration rules. Old information stays
# stored until the user changes or removes it; the assistant is prompted to
# verify it rather than silently treating age as proof that it is false.
_MEMORY_REVIEW_AFTER_DAYS = {
    "identity": 730,
    "preferences": 540,
    "projects": 90,
    "relationships": 365,
    "wishes": 180,
    "notes": 365,
}
_IDENTITY_REVIEW_AFTER_DAYS = {
    "age": 365,
    "city": 180,
    "job": 180,
    "school": 180,
    "language": 180,
    "name": 1825,
    "birthday": 1825,
    "nationality": 1825,
}


def _parse_memory_datetime(value: str, timezone) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone)
    return parsed.astimezone(timezone)


def memory_freshness(entry, category: str, key: str = "", *, now=None) -> dict:
    """Classify whether a fact should be reviewed; never expires or deletes it."""
    if category == "sessions":
        return {
            "status": "historical",
            "freshness_status": "historical",
            "freshness_label": "Historical session",
            "reference_at": "",
            "reference_kind": "historical",
            "age_days": None,
            "review_after_days": None,
            "is_due": False,
        }

    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    provenance = _entry_provenance(entry)
    verified_at = provenance.get("verified_at", "")
    captured_at = provenance.get("captured_at", "")
    updated = str(entry.get("updated", "") or "") if isinstance(entry, dict) else ""

    reference = None
    reference_kind = "unknown"
    for candidate, kind in (
        (verified_at, "verified"),
        (captured_at, "captured"),
        (updated, "recorded"),
    ):
        parsed = _parse_memory_datetime(candidate, current.tzinfo)
        if parsed is not None:
            reference = parsed
            reference_kind = kind
            break
    interval = (
        _IDENTITY_REVIEW_AFTER_DAYS.get(str(key).casefold(), _MEMORY_REVIEW_AFTER_DAYS["identity"])
        if category == "identity"
        else _MEMORY_REVIEW_AFTER_DAYS.get(category, 365)
    )

    if reference is None:
        return {
            "status": "undated",
            "freshness_status": "undated",
            "freshness_label": "Undated · verify",
            "reference_at": "",
            "reference_kind": "unknown",
            "age_days": None,
            "review_after_days": interval,
            "is_due": True,
        }

    age_days = max(0, (current - reference).days)
    # Imported material is often a snapshot of old notes. Its import timestamp
    # proves when it entered JARVIS, not when its contents were last true.
    if provenance["source"] == "user_imported" and reference_kind != "verified":
        status, label = "review_due", "Imported · verify content"
    elif age_days >= interval * 2:
        status, label = "overdue", "Overdue · verify"
    elif age_days >= interval:
        status, label = "review_due", "Review due"
    elif reference_kind == "verified":
        status, label = "verified_recent", "Recently verified"
    else:
        status, label = "recent", "Recently recorded"

    return {
        "status": status,
        "freshness_status": status,
        "freshness_label": label,
        "reference_at": reference.isoformat(timespec="seconds"),
        "reference_kind": reference_kind,
        "age_days": age_days,
        "review_after_days": interval,
        "is_due": status in {"review_due", "overdue", "undated"},
    }


def _freshness_hint(entry, category: str, key: str) -> str:
    freshness = memory_freshness(entry, category, key)
    if not freshness["is_due"]:
        return ""
    reference = freshness["reference_at"][:10] if freshness["reference_at"] else "unknown date"
    return f"; freshness: {freshness['status']} (last checked/recorded {reference})"


def _recursive_update(target: dict, updates: dict, *, source: str = "assistant_inferred") -> bool:
    changed = False
    source = source if isinstance(source, str) and source in _SOURCE_PROFILES else "assistant_inferred"
    incoming_rank = _SOURCE_PROFILES[source]["rank"]
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value, source=source):
                changed = True
        else:
            new_val = _truncate_value(str(value["value"] if isinstance(value, dict) else value))
            existing = target.get(key)
            old_val = _entry_value(existing) if existing is not None else ""
            old_provenance = _entry_provenance(existing)
            old_rank = _SOURCE_PROFILES[old_provenance["source"]]["rank"]

            # A less trustworthy write may enrich an empty/legacy slot, but it
            # cannot replace a value that came from a stronger source.
            if old_val and incoming_rank < old_rank:
                continue

            if old_val == new_val:
                # Keep the original capture date. Upgrade provenance only when
                # the same fact is later confirmed by a stronger source.
                if incoming_rank > old_rank:
                    entry = dict(existing) if isinstance(existing, dict) else {"value": old_val}
                    upgraded_provenance = _new_provenance(source)
                    if old_provenance["captured_at"]:
                        upgraded_provenance["captured_at"] = old_provenance["captured_at"]
                    entry["provenance"] = upgraded_provenance
                    entry.setdefault("updated", datetime.now().strftime("%Y-%m-%d"))
                    target[key] = entry
                    changed = True
                continue

            entry = {
                "value": new_val,
                "updated": datetime.now().strftime("%Y-%m-%d"),
                "provenance": _new_provenance(source),
            }
            target[key] = entry
            changed = True
    return changed


_VALID_CATEGORIES = {"identity", "preferences", "projects", "relationships", "wishes", "notes"}
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$")
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(?:password|passwd|senha|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|secret|bearer)\b\s*[:=]"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{25,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
)


def validate_memory_item(category: str, key: str, value: str) -> tuple[str, str, str]:
    """Validate a personal-memory write before it reaches disk."""
    category = str(category or "").strip().lower()
    key = str(key or "").strip()
    value = str(value or "").strip()
    if category not in _VALID_CATEGORIES:
        raise ValueError("Invalid memory category.")
    if not _KEY_RE.fullmatch(key):
        raise ValueError("Memory key must be a short name using letters, numbers, spaces, _ or -.")
    if not value:
        raise ValueError("Memory value cannot be empty.")
    if re.search(r"(?i)(password|passwd|senha|api[_ -]?key|token|secret|credential|senha)", key):
        raise ValueError("Credential-like memory keys are not allowed.")
    if len(value) > MAX_VALUE_LENGTH:
        raise ValueError(f"Memory value is too long (maximum {MAX_VALUE_LENGTH} characters).")
    if any(pattern.search(value) for pattern in _SECRET_PATTERNS):
        raise ValueError("This looks like a credential, secret or payment-card number. It was not saved.")
    return category, key, value


def _normalize_fact(value: str) -> str:
    value = str(value or "").casefold()
    return " ".join(re.findall(r"\w+", value, flags=re.UNICODE))


def _record_pending_memory_conflict(
    memory: dict, category: str, key: str, existing_value: str,
    incoming_value: str, existing_source: str, incoming_source: str,
) -> str:
    """Persist a rejected proposal without changing the active memory fact."""
    rows = memory.get("conflicts")
    if not isinstance(rows, list):
        rows = []
        memory["conflicts"] = rows
    fingerprint_data = {
        "category": category, "key": key,
        "existing_value": existing_value, "proposed_value": incoming_value,
    }
    canonical = json.dumps(
        fingerprint_data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    conflict_id = "conf-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    for item in rows:
        if isinstance(item, dict) and item.get("id") == conflict_id and item.get("status") == "pending":
            return conflict_id
    if any(isinstance(item, dict) and item.get("id") == conflict_id for item in rows):
        nonce = datetime.now().astimezone().isoformat(timespec="microseconds")
        suffix = hashlib.sha256(nonce.encode("utf-8")).hexdigest()[:6]
        conflict_id = f"{conflict_id}-{suffix}"
    rows.append({
        "id": conflict_id,
        "category": category,
        "key": key,
        "existing_value": existing_value,
        "proposed_value": incoming_value,
        "existing_source": existing_source,
        "proposed_source": incoming_source,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "pending",
    })
    # Preserve recent review history without allowing an unbounded side log.
    memory["conflicts"] = rows[-200:]
    return conflict_id


def _close_pending_memory_conflicts(
    memory: dict, category: str, key: str, accepted_value: str,
    decision: str = "accepted_new",
) -> None:
    rows = memory.get("conflicts")
    if not isinstance(rows, list):
        return
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for item in rows:
        if (isinstance(item, dict) and item.get("status") == "pending"
                and item.get("category") == category and item.get("key") == key
                and _normalize_fact(item.get("proposed_value", "")) == _normalize_fact(accepted_value)):
            item["status"] = decision
            item["resolved_at"] = now


def list_memory_conflicts(*, limit: int = 30, include_resolved: bool = False) -> dict:
    """Return persisted conflicting proposals; listing never changes memory."""
    memory = load_memory()
    rows = memory.get("conflicts", [])
    if not isinstance(rows, list):
        rows = []
    filtered = [
        dict(item) for item in rows
        if isinstance(item, dict) and (include_resolved or item.get("status") == "pending")
    ]
    filtered.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    limit = max(1, min(100, int(limit)))
    return {
        "total": len(filtered),
        "pending": sum(1 for item in filtered if item.get("status") == "pending"),
        "conflicts": filtered[:limit],
        "truncated": len(filtered) > limit,
    }


def resolve_memory_conflict(
    conflict_id: str, decision: str, *, expected_existing_value: str | None = None,
) -> dict:
    """Resolve a stored proposal only after the user chooses what should remain."""
    conflict_id = str(conflict_id or "").strip()
    decision = str(decision or "").strip().lower()
    if decision not in {"accept_new", "keep_existing", "dismiss"}:
        return {"status": "invalid_decision"}
    with _lock:
        memory = load_memory()
        rows = memory.get("conflicts", [])
        if not isinstance(rows, list):
            return {"status": "not_found"}
        conflict = next(
            (item for item in rows if isinstance(item, dict) and item.get("id") == conflict_id),
            None,
        )
        if conflict is None:
            return {"status": "not_found"}
        if conflict.get("status") != "pending":
            return {"status": "already_resolved", "decision": conflict.get("status")}
        category, key = conflict.get("category"), conflict.get("key")
        if category not in _VALID_CATEGORIES or not _KEY_RE.fullmatch(str(key or "")):
            return {"status": "invalid_record"}
        current_items = memory.get(category, {})
        current_entry = current_items.get(key) if isinstance(current_items, dict) else None
        current_value = _entry_value(current_entry)
        recorded_expected = str(conflict.get("existing_value") or "")
        if (expected_existing_value is not None
                and _normalize_fact(expected_existing_value) != _normalize_fact(recorded_expected)):
            return {"status": "stale_review_context", "current_value": current_value}
        if _normalize_fact(current_value) != _normalize_fact(recorded_expected):
            conflict["status"] = "stale"
            conflict["resolved_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            save_memory(memory)
            return {"status": "stale", "current_value": current_value}

        if decision == "accept_new":
            proposed = str(conflict.get("proposed_value") or "")
            validate_memory_item(category, key, proposed)
            if not _recursive_update(
                memory, {category: {key: {"value": proposed}}},
                source="conversation_corrected",
            ):
                return {"status": "unchanged", "value": current_value}
            conflict["status"] = "accepted_new"
        elif decision == "keep_existing":
            conflict["status"] = "kept_existing"
        else:
            conflict["status"] = "dismissed"
        conflict["resolved_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        save_memory(memory)
        return {
            "status": conflict["status"],
            "match": f"{category}/{key}",
            "value": _entry_value(memory.get(category, {}).get(key)),
        }


def find_memory_conflict_candidates(*, scan_limit: int = 250) -> dict:
    """Find differing values for the same identity attribute across categories.

    This is a review suggestion only: it never edits, ranks or merges facts.
    """
    identity_fields = set(_IDENTITY_FIELDS)
    entries = []
    memory = load_memory()
    for category in sorted(_VALID_CATEGORIES):
        items = memory.get(category, {})
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            normalized_key = str(key).strip().casefold()
            if normalized_key not in identity_fields:
                continue
            value = _entry_value(entry)
            if not value:
                continue
            provenance = _entry_provenance(entry)
            entries.append({
                "category": category, "key": str(key), "value": value,
                "normalized": _normalize_fact(value),
                "source": provenance["source"], "updated": (
                    entry.get("updated", "") if isinstance(entry, dict) else ""
                ),
            })
    entries.sort(key=lambda item: str(item["updated"] or ""), reverse=True)
    total_entries = len(entries)
    scanned = entries[:max(2, int(scan_limit))]
    grouped = {}
    for item in scanned:
        grouped.setdefault(item["key"].casefold(), []).append(item)
    candidates = []
    for key, group in grouped.items():
        for index, left in enumerate(group):
            for right in group[index + 1:]:
                if left["normalized"] != right["normalized"]:
                    candidates.append({
                        "kind": "identity_attribute_disagreement",
                        "attribute": key,
                        "left": {k: left[k] for k in ("category", "key", "value", "source", "updated")},
                        "right": {k: right[k] for k in ("category", "key", "value", "source", "updated")},
                        "resolution": "Ask the user when relevant; do not choose automatically.",
                    })
    return {
        "total_entries": total_entries,
        "scanned_entries": len(scanned),
        "truncated": total_entries > len(scanned),
        "total_candidates": len(candidates),
        "candidates": candidates[:100],
    }


def save_memory_item(category: str, key: str, value: str, *,
                     confirm_overwrite: bool = False,
                     confirm_duplicate: bool = False,
                     source: str = "assistant_inferred") -> dict:
    """Save one fact with trusted, call-site-assigned provenance.

    The source is an internal keyword, not part of the model tool schema.
    Confirmation flags must only be set after the user explicitly approves the
    specific replacement or duplicate. Returns a safe status and match reference.
    """
    category, key, value = validate_memory_item(category, key, value)
    if not isinstance(source, str) or source not in _SOURCE_PROFILES or source == "legacy_unknown":
        source = "assistant_inferred"
    wanted = _normalize_fact(value)
    incoming_rank = _SOURCE_PROFILES[source]["rank"]
    with _lock:
        memory = load_memory()
        existing_category = memory.get(category, {})
        current = existing_category.get(key) if isinstance(existing_category, dict) else None
        current_value = _entry_value(current) if current is not None else ""
        current_source = _entry_provenance(current)["source"] if current is not None else "legacy_unknown"
        current_rank = _SOURCE_PROFILES[current_source]["rank"]

        if current_value:
            if _normalize_fact(current_value) == wanted:
                if incoming_rank > current_rank:
                    if _recursive_update(memory, {category: {key: {"value": value}}}, source=source):
                        save_memory(memory)
                        return {"status": "saved", "match": f"{category}/{key}", "provenance_upgraded": True}
                return {"status": "already_stored", "match": f"{category}/{key}"}
            if incoming_rank < current_rank:
                conflict_id = _record_pending_memory_conflict(
                    memory, category, key, current_value, value, current_source, source
                )
                save_memory(memory)
                return {
                    "status": "conflict",
                    "conflict_id": conflict_id,
                    "match": f"{category}/{key}",
                    "existing_value": current_value,
                    "existing_source": current_source,
                    "protected": True,
                }
            if not confirm_overwrite:
                conflict_id = _record_pending_memory_conflict(
                    memory, category, key, current_value, value, current_source, source
                )
                save_memory(memory)
                return {
                    "status": "conflict",
                    "conflict_id": conflict_id,
                    "match": f"{category}/{key}",
                    "existing_value": current_value,
                    "existing_source": current_source,
                    "protected": False,
                }

        for other_category, items in memory.items():
            if not isinstance(items, dict):
                continue
            for other_key, entry in items.items():
                if other_category == category and other_key == key:
                    continue
                other_value = _entry_value(entry)
                if not other_value:
                    continue
                normalized = _normalize_fact(other_value)
                if normalized == wanted:
                    if not confirm_duplicate:
                        return {
                            "status": "duplicate",
                            "match": f"{other_category}/{other_key}",
                        }
                elif len(wanted) >= 28 and len(normalized) >= 28:
                    from difflib import SequenceMatcher
                    if SequenceMatcher(None, wanted, normalized).ratio() >= 0.96:
                        if not confirm_duplicate:
                            return {
                                "status": "possible_duplicate",
                                "match": f"{other_category}/{other_key}",
                            }

        update = {category: {key: {"value": value}}}
        if _recursive_update(memory, update, source=source):
            if confirm_overwrite:
                _close_pending_memory_conflicts(
                    memory, category, key, value, decision="accepted_new"
                )
            save_memory(memory)
            return {"status": "saved", "match": f"{category}/{key}"}
        return {"status": "already_stored", "match": f"{category}/{key}"}


def confirm_memory_item(category: str, key: str, *, expected_value: str | None = None) -> dict:
    """Record that the user reviewed a fact without changing its original source/value."""
    category = str(category or "").strip().lower()
    key = str(key or "").strip()
    if category not in _VALID_CATEGORIES or not _KEY_RE.fullmatch(key):
        return {"status": "invalid"}

    with _lock:
        memory = load_memory()
        items = memory.get(category, {})
        if not isinstance(items, dict) or key not in items:
            return {"status": "not_found", "match": f"{category}/{key}"}
        existing = items[key]
        value = _entry_value(existing)
        if not value:
            return {"status": "not_found", "match": f"{category}/{key}"}
        if expected_value is not None and _normalize_fact(value) != _normalize_fact(expected_value):
            return {
                "status": "conflict",
                "match": f"{category}/{key}",
                "existing_value": value,
            }

        entry = dict(existing) if isinstance(existing, dict) else {"value": value}
        provenance = dict(entry.get("provenance") or {}) if isinstance(entry.get("provenance"), dict) else {}
        original = _entry_provenance(existing)
        provenance["source"] = original["source"]
        provenance["confidence"] = original["confidence"]
        if original["captured_at"]:
            provenance["captured_at"] = original["captured_at"]
        provenance["verified_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        provenance["verification_source"] = "user_confirmed"
        entry["provenance"] = provenance
        entry.setdefault("updated", datetime.now().strftime("%Y-%m-%d"))
        items[key] = entry
        memory[category] = items
        save_memory(memory)
        return {
            "status": "verified",
            "match": f"{category}/{key}",
            "value": value,
            "verified_at": provenance["verified_at"],
        }


def update_memory(memory_update: dict, *, _source: str = "assistant_inferred") -> dict:
    """Apply a validated batch, preserving higher-trust facts against weaker writes."""
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    unknown = set(memory_update) - _VALID_CATEGORIES
    if unknown:
        raise ValueError("Invalid memory category: " + ", ".join(sorted(unknown)))
    # Validate the entire batch before changing anything; partial writes are unsafe.
    for category, items in memory_update.items():
        if not isinstance(items, dict):
            raise ValueError("Memory category must contain key/value pairs.")
        for key, entry in items.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            validate_memory_item(category, key, value)
    with _lock:
        memory = load_memory()
        if _recursive_update(memory, memory_update, source=_source):
            save_memory(memory)
            print(f"[Memory] 💾 Saved categories: {list(memory_update.keys())}")
        return memory

def _entry_value(entry) -> str:
    """Accept both the {'value': ..., 'updated': ...} shape and a bare string,
    because early versions of the store wrote plain strings."""
    if isinstance(entry, dict):
        return str(entry.get("value", "") or "").strip()
    return str(entry or "").strip()


def _pretty(key: str) -> str:
    return key.replace("_", " ").strip()


# Identity is always in the prompt; these categories compete for the remaining
# budget by recency.
_CATEGORY_LABELS = {
    "preferences":   "Preferences",
    "projects":      "Active projects / goals",
    "relationships": "People in their life",
    "wishes":        "Wishes / plans",
    "notes":         "Notes",
    "education":     "Studies / exam preparation",
    "career":        "Career",
    "interests":     "Interests",
}

_IDENTITY_FIELDS = ["name", "age", "birthday", "city", "job",
                    "language", "school", "nationality"]


def format_memory_for_prompt(memory: dict | None) -> str:
    """Build the memory block that goes into the system prompt.

    This used to dump everything. It now sends three things:

      1. IDENTITY  - always, in full. It is small, and it is wrong for the
         assistant to have to look up your name.
      2. RECENT    - the most recently updated entries from every other
         category, up to PROMPT_CORE_CHARS. Recency is the cheapest useful
         relevance signal available without embeddings.
      3. AN INDEX  - the *keys* of everything else, values omitted.

    Point 3 is what makes recall work at all. A model cannot decide to look
    something up if it does not know the thing exists: with only points 1 and 2,
    "who is Ayse?" would get "I don't know" while ayse_sister sat on disk
    unread. The index costs a few hundred characters and turns recall from a
    gamble into a lookup.

    Net effect on latency: this block is SMALLER than the old full dump, so
    every session connects with fewer tokens. Occasionally the model spends one
    extra round trip on recall_memory - covered by the acknowledgment it
    already speaks before any slow step."""
    if not memory:
        return ""

    core_lines: list[str] = []

    # Recent session summaries provide continuity across separate Gemini Live sessions.
    # They are historical context, not proof that a task remains current.
    sessions = memory.get("sessions", [])
    if isinstance(sessions, list) and sessions:
        recent = [item for item in sessions[-_SESSION_PROMPT_MAX:] if isinstance(item, dict) and item.get("summary")]
        if recent:
            core_lines.append("[RECENT SESSION CONTEXT — historical; verify current status before assuming anything is still ongoing]")
            for item in recent:
                date = str(item.get("date", "")).strip()
                summary = str(item.get("summary", "")).strip()
                if summary:
                    core_lines.append(f"  - {date}: {summary[:280]} [historical session summary; verify current status]")

    # 1. Identity - always, in full
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue
        if field == "language":
            # Labelled as an observation, not a setting. A bare "Language:
            # English" line written months ago reads like a standing order and
            # was one of the reasons a Turkish question came back in English.
            core_lines.append(
                f"Has spoken to you in: {val} (past observation, {_provenance_hint(identity.get(field))}"
                f"{_freshness_hint(identity.get(field), 'identity', field)}; "
                f"always answer in the language of their CURRENT message)")
        else:
            core_lines.append(f"{field.title()}: {val} [source: {_provenance_hint(identity.get(field))}{_freshness_hint(identity.get(field), 'identity', field)}]")
    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue
        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val} [source: {_provenance_hint(entry)}{_freshness_hint(entry, 'identity', key)}]")

    # 2. Everything else, most recently updated first
    rest: list[tuple[str, str, str, str, str, str]] = []   # updated, category, key, value, provenance, freshness
    for cat in _CATEGORY_LABELS:
        for key, entry in (memory.get(cat, {}) or {}).items():
            val = _entry_value(entry)
            if not val:
                continue
            updated = (entry.get("updated", "") if isinstance(entry, dict) else "") or "0000-00-00"
            rest.append((updated, cat, key, val, _provenance_hint(entry), _freshness_hint(entry, cat, key)))
    rest.sort(key=lambda t: t[0], reverse=True)

    used    = sum(len(l) + 1 for l in core_lines)
    shown: dict[str, list[str]] = {}
    overflow: dict[str, list[str]] = {}

    # Recency decides order, but no single category may take the whole budget.
    # Without the cap, someone with forty stored preferences gets a prompt that
    # is forty preferences and not one person's name — the categories that
    # matter most in conversation are also the ones that change least often, so
    # pure recency systematically buries them.
    per_cat_used: dict[str, int] = {}
    for _updated, cat, key, val, provenance_hint, freshness_hint in rest:
        line = f"  - {_pretty(key).title()}: {val} [source: {provenance_hint}{freshness_hint}]"
        if (per_cat_used.get(cat, 0) < PROMPT_MAX_PER_CATEGORY
                and used + len(line) + 1 <= PROMPT_CORE_CHARS):
            shown.setdefault(cat, []).append(line)
            per_cat_used[cat] = per_cat_used.get(cat, 0) + 1
            used += len(line) + 1
        else:
            overflow.setdefault(cat, []).append(_pretty(key))

    # The index is a table of contents, so it is interleaved across categories
    # rather than continuing in recency order. Sorted by recency it would list
    # twenty-four preferences before the first relationship, and the one entry
    # the index exists for — the old fact the model has no other way to know
    # about — would fall off the end.
    indexed: list[str] = []
    if overflow:
        cats  = [c for c in _CATEGORY_LABELS if overflow.get(c)]
        cursor = {c: 0 for c in cats}
        while cats:
            for cat in list(cats):
                i = cursor[cat]
                if i >= len(overflow[cat]):
                    cats.remove(cat)
                    continue
                indexed.append(overflow[cat][i])
                cursor[cat] = i + 1

    for cat, label in _CATEGORY_LABELS.items():
        if shown.get(cat):
            core_lines.append("")
            core_lines.append(f"{label}:")
            core_lines.extend(shown[cat])

    has_pending_conflicts = any(
        isinstance(item, dict) and item.get("status") == "pending"
        for item in (memory.get("conflicts", []) or [])
    )
    if not core_lines and not indexed and not has_pending_conflicts:
        return ""

    out = [
        "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]",
        "[MEMORY TRUST: source tags describe where a fact came from, not absolute proof. "
        "Treat assistant-inferred and origin-unknown entries as tentative; imported facts may be dated; "
        "session summaries are historical. Verify changing or consequential details.]",
        "[COMMUNICATION TRUST: explicit user corrections/confirmations are durable preferences. "
        "Extracted or inferred style observations are tentative patterns, not permanent rules. "
        "Honor the current request over every remembered style preference.]",
        *core_lines,
    ]

    pending_conflicts = [
        item for item in (memory.get("conflicts", []) or [])
        if isinstance(item, dict) and item.get("status") == "pending"
    ][:3]
    if pending_conflicts:
        out.append("")
        out.append(
            "[UNRESOLVED MEMORY CONFLICTS — the existing value was retained; the proposal "
            "was not confirmed. Never choose between them automatically. Clarify only when relevant.]"
        )
        for item in pending_conflicts:
            out.append(
                f"- {item.get('category', 'unknown')}/{item.get('key', 'unknown')}: "
                f"stored={str(item.get('existing_value') or '')[:160]!r}; "
                f"proposed={str(item.get('proposed_value') or '')[:160]!r} "
                f"(review id: {item.get('id', '')})"
            )

    # 3. The index of what is on disk but not in this prompt
    if indexed:
        budget, names = PROMPT_INDEX_CHARS, []
        for n in indexed:
            if budget - len(n) - 2 < 0:
                break
            names.append(n)
            budget -= len(n) + 2
        if names:
            out.append("")
            out.append(
                "[ALSO REMEMBERED — values not shown here. Call recall_memory "
                "with a keyword to read any of these before saying you do not know]"
            )
            out.append(", ".join(names)
                       + (f" (+{len(indexed) - len(names)} more)"
                          if len(indexed) > len(names) else ""))

    return "\n".join(out) + "\n"


# ── Recall ────────────────────────────────────────────────────────────────────

def _score(query_words: list[str], cat: str, key: str, value: str) -> int:
    """Cheap lexical relevance. No embeddings, no network, no model call - this
    runs in well under a millisecond, which is the entire point: recall must
    cost one model round trip, never two."""
    hay_key = _pretty(key).lower()
    hay_val = value.lower()
    score   = 0
    for w in query_words:
        if not w:
            continue
        if w == hay_key:
            score += 10
        elif w in hay_key:
            score += 6
        if w in hay_val:
            score += 3
        if w in cat:
            score += 1
    return score


def search_memory(query: str, limit: int = 8) -> str:
    """Find stored facts and include their origin so recall can weigh reliability.

    An empty query is treated as "show me everything you know", capped - the
    model asks that when the user says "what do you remember about me?"."""
    memory = load_memory()
    words = [w for w in re.split(r"[^\w]+", (query or "").lower()) if len(w) > 1]

    rows: list[tuple[int, str, str, str, str, str]] = []
    for cat, items in memory.items():
        if cat == "sessions" and isinstance(items, list):
            for index, entry in enumerate(items):
                if not isinstance(entry, dict):
                    continue
                val = str(entry.get("summary", "") or "").strip()
                if not val:
                    continue
                key = str(entry.get("id") or entry.get("date") or f"session_{index + 1}")
                score = _score(words, cat, key, val) if words else 1
                if score > 0:
                    rows.append((score, cat, key, val, "historical session summary", ""))
            continue
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            score = _score(words, cat, key, val) if words else 1
            if score > 0:
                rows.append((score, cat, key, val, _provenance_hint(entry), _freshness_hint(entry, cat, key)))

    if not rows:
        return (f"Nothing stored about '{query}'." if query
                else "I have not stored anything about this person yet.")

    rows.sort(key=lambda row: (-row[0], row[2]))
    lines = [
        f"{cat}/{_pretty(key)}: {val} [source: {origin}{freshness}]"
        for _score, cat, key, val, origin, freshness in rows[:max(1, limit)]
    ]
    head = (f"Stored facts matching '{query}':" if query
            else "Everything currently stored:")
    more = (f"\n(+{len(rows) - len(lines)} more — search with a narrower keyword)"
            if len(rows) > len(lines) else "")
    return head + "\n" + "\n".join(lines) + more


def _confidence_label(confidence) -> str:
    if confidence is None:
        return "unknown"
    if confidence >= 0.90:
        return "high"
    if confidence >= 0.70:
        return "medium-high"
    if confidence >= 0.50:
        return "medium"
    return "low"


def all_entries_for_ui() -> list[dict]:
    """Flat list for the memory panel, including origin and trust metadata."""
    memory = load_memory()
    rows = []
    for cat, items in memory.items():
        if cat == "sessions" and isinstance(items, list):
            for index, entry in enumerate(items):
                if isinstance(entry, dict) and entry.get("summary"):
                    profile = _SOURCE_PROFILES["session_summary"]
                    rows.append({
                        "category": "sessions",
                        "key": str(entry.get("id") or entry.get("date") or f"session_{index + 1}"),
                        "label": str(entry.get("date") or f"Session {index + 1}"),
                        "value": str(entry["summary"]),
                        "updated": str(entry.get("date") or ""),
                        "source": "session_summary",
                        "source_label": profile["label"],
                        "confidence": profile["confidence"],
                        "confidence_label": _confidence_label(profile["confidence"]),
                        "captured_at": str(entry.get("date") or ""),
                        "verified_at": "",
                        **memory_freshness(entry, "sessions"),
                    })
            continue
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            provenance = _entry_provenance(entry)
            rows.append({
                "category": cat,
                "key": key,
                "value": val,
                "updated": (entry.get("updated", "") if isinstance(entry, dict) else ""),
                "source": provenance["source"],
                "source_label": provenance["label"],
                "confidence": provenance["confidence"],
                "confidence_label": _confidence_label(provenance["confidence"]),
                "captured_at": provenance["captured_at"],
                "verified_at": provenance["verified_at"],
                "verification_source": provenance["verification_source"],
                **memory_freshness(entry, cat, key),
            })
    rows.sort(key=lambda row: (row["updated"] or "0000-00-00"), reverse=True)
    return rows


def get_memory_health_report() -> dict:
    """Return local integrity metadata without exposing facts or mutating storage."""
    backup_path = MEMORY_PATH.with_suffix(MEMORY_PATH.suffix + ".bak")
    quarantine_paths = []
    default_quarantine = MEMORY_PATH.with_suffix(".quarantine.json")
    if default_quarantine.exists():
        quarantine_paths.append(default_quarantine)
    quarantine_paths.extend(sorted(
        MEMORY_PATH.parent.glob(f"{MEMORY_PATH.stem}.quarantine-*.json")
    ))
    corrupt_paths = sorted(
        MEMORY_PATH.parent.glob(f"{MEMORY_PATH.stem}.corrupt-*.json")
    )

    def read_object_json(path: Path):
        try:
            parsed = json.loads(path.read_text(encoding="utf-8-sig"))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    primary_exists = MEMORY_PATH.exists()
    backup_exists = backup_path.exists()
    primary_raw = read_object_json(MEMORY_PATH) if primary_exists else None
    backup_raw = read_object_json(backup_path) if backup_exists else None
    primary_valid = primary_raw is not None
    backup_valid = backup_raw is not None
    if primary_valid:
        memory, malformed_sections = _complete_memory_shape(primary_raw)
    elif backup_valid:
        memory, malformed_sections = _complete_memory_shape(backup_raw)
    else:
        memory, malformed_sections = _empty_memory(), []
    if backup_valid:
        _backup_shape, backup_malformed_sections = _complete_memory_shape(backup_raw)
    else:
        backup_malformed_sections = []

    quarantine_records = 0
    damaged_quarantine_files = 0
    for path in quarantine_paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            items = payload.get("items") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                raise ValueError("invalid quarantine shape")
            quarantine_records += len(items)
        except Exception:
            damaged_quarantine_files += 1

    fact_count = 0
    category_counts = {}
    review_due = 0
    for category in _VALID_CATEGORIES:
        items = memory.get(category, {})
        valid_items = (
            [(key, entry) for key, entry in items.items() if _entry_value(entry)]
            if isinstance(items, dict) else []
        )
        category_counts[category] = len(valid_items)
        fact_count += len(valid_items)
        for key, entry in valid_items:
            if memory_freshness(entry, category, key).get("is_due"):
                review_due += 1
    sessions = memory.get("sessions", [])
    session_count = len(sessions) if isinstance(sessions, list) else 0
    conflicts = memory.get("conflicts", [])
    pending_conflicts = sum(
        1 for item in conflicts
        if isinstance(item, dict) and item.get("status") == "pending"
    ) if isinstance(conflicts, list) else 0

    warnings = []
    if primary_exists and not primary_valid:
        warnings.append("Primary memory file is not a valid JSON object.")
    elif not primary_exists:
        warnings.append("Primary memory file has not been initialized; it will be created on the first save.")
    if malformed_sections:
        warnings.append("The primary store has malformed sections that require quarantine and shape repair.")
    if backup_exists and not backup_valid:
        warnings.append("The previous-version backup is not a valid JSON object.")
    if backup_malformed_sections:
        warnings.append("The previous-version backup contains malformed sections.")
    if not backup_exists:
        warnings.append("No previous-version backup exists yet.")
    if quarantine_records:
        warnings.append("Malformed memory sections are preserved in quarantine for inspection.")
    if damaged_quarantine_files:
        warnings.append("One or more quarantine sidecars need manual inspection.")
    if corrupt_paths:
        warnings.append("Corrupt original memory files were preserved for recovery.")
    if pending_conflicts:
        warnings.append("Conflicting proposals are waiting for an explicit decision.")
    if review_due:
        warnings.append("Some saved facts are due for freshness review.")

    try:
        stat = MEMORY_PATH.stat()
        file_size = int(stat.st_size)
        saved_at = datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds")
    except OSError:
        file_size = 0
        saved_at = ""

    return {
        "status": "warning" if (
            (primary_exists and (not primary_valid or bool(malformed_sections)))
            or (backup_exists and (not backup_valid or bool(backup_malformed_sections)))
            or damaged_quarantine_files
        ) else ("review_recommended" if warnings else "healthy"),
        "primary_exists": primary_exists,
        "primary_valid": primary_valid,
        "primary_schema_valid": primary_valid and not malformed_sections,
        "primary_malformed_sections": len(malformed_sections),
        "primary_size_bytes": file_size,
        "last_saved_at": saved_at,
        "backup_exists": backup_exists,
        "backup_valid": backup_valid if backup_exists else None,
        "backup_schema_valid": backup_valid and not backup_malformed_sections if backup_exists else None,
        "quarantine_files": len(quarantine_paths),
        "quarantine_records": quarantine_records,
        "damaged_quarantine_files": damaged_quarantine_files,
        "corrupt_recovery_files": len(corrupt_paths),
        "fact_count": fact_count,
        "category_counts": category_counts,
        "session_count": session_count,
        "pending_conflicts": pending_conflicts,
        "review_due": review_due,
        "warnings": warnings,
    }


def find_memory_duplicate_candidates(
    limit: int = 40, *, scan_limit: int = 250, min_similarity: float = 0.96
) -> dict:
    """Return non-destructive exact/near-duplicate suggestions for stored facts.

    Only durable fact categories are scanned; session summaries are historical
    text and are intentionally excluded. Near matches require long values to
    avoid treating short common words as duplicate facts. The newest entries
    are scanned first when the store exceeds scan_limit.
    """
    memory = load_memory()
    entries = []
    for category in sorted(_VALID_CATEGORIES):
        items = memory.get(category, {})
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            value = _entry_value(entry)
            normalized = _normalize_fact(value)
            if not normalized:
                continue
            provenance = _entry_provenance(entry)
            entries.append({
                "category": category,
                "key": str(key),
                "value": value,
                "normalized": normalized,
                "updated": (entry.get("updated", "") if isinstance(entry, dict) else ""),
                "source": provenance["source"],
                "source_label": provenance["label"],
                "confidence": provenance["confidence"],
                "confidence_label": _confidence_label(provenance["confidence"]),
            })

    entries.sort(key=lambda item: (item["updated"] or "0000-00-00"), reverse=True)
    total_entries = len(entries)
    scan_limit = max(2, int(scan_limit))
    scanned = entries[:scan_limit]
    candidates = []
    seen_pairs = set()

    def add_candidate(left, right, kind, similarity):
        pair = tuple(sorted((
            (left["category"], left["key"]),
            (right["category"], right["key"]),
        )))
        if pair in seen_pairs:
            return
        seen_pairs.add(pair)
        def public_item(item):
            return {key: item[key] for key in (
                "category", "key", "value", "updated", "source",
                "source_label", "confidence", "confidence_label",
            )}
        candidates.append({
            "kind": kind,
            "similarity": round(float(similarity), 3),
            "left": public_item(left),
            "right": public_item(right),
        })

    # Exact duplicates can be grouped in linear time.
    exact_groups = {}
    for item in scanned:
        exact_groups.setdefault(item["normalized"], []).append(item)
    for group in exact_groups.values():
        if len(group) > 1:
            for index, left in enumerate(group):
                for right in group[index + 1:]:
                    add_candidate(left, right, "exact", 1.0)

    # Near-duplicate comparison is bounded by scan_limit and excludes exact
    # matches already handled above.
    from difflib import SequenceMatcher
    try:
        threshold = float(min_similarity)
    except (TypeError, ValueError):
        threshold = 0.96
    threshold = min(1.0, max(0.90, threshold))
    for index, left in enumerate(scanned):
        left_norm = left["normalized"]
        if len(left_norm) < 28:
            continue
        for right in scanned[index + 1:]:
            right_norm = right["normalized"]
            if left_norm == right_norm or len(right_norm) < 28:
                continue
            max_length = max(len(left_norm), len(right_norm))
            if abs(len(left_norm) - len(right_norm)) / max_length > (1.0 - threshold):
                continue
            similarity = SequenceMatcher(
                None, left_norm, right_norm, autojunk=False
            ).ratio()
            if similarity >= threshold:
                add_candidate(left, right, "near", similarity)

    candidates.sort(key=lambda item: (
        -item["similarity"],
        0 if item["kind"] == "exact" else 1,
        item["left"]["category"],
        item["left"]["key"],
    ))
    limit = max(1, int(limit))
    return {
        "candidates": candidates[:limit],
        "total_candidates": len(candidates),
        "total_entries": total_entries,
        "scanned_entries": len(scanned),
        "truncated": total_entries > len(scanned),
    }


def remember(key: str, value: str, category: str = "notes") -> str:
    valid = {"identity", "preferences", "projects", "relationships", "wishes", "notes"}
    if category not in valid:
        category = "notes"
    update_memory({category: {key: {"value": value}}}, _source="assistant_inferred")
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    """Delete one explicitly identified personal fact or session summary."""
    category = str(category or "notes").strip().lower()
    key = str(key or "").strip()
    with _lock:
        memory = load_memory()
        if category == "sessions":
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list):
                return f"Not found: sessions/{key}"
            matches = []
            for index, entry in enumerate(sessions):
                if not isinstance(entry, dict):
                    continue
                entry_id = str(entry.get("id") or "")
                entry_date = str(entry.get("date") or f"session_{index + 1}")
                if (entry_id and entry_id == key) or (not entry_id and entry_date == key):
                    matches.append(index)
            if len(matches) > 1:
                return "Multiple summaries share this date. Use the unique session ID from recall_memory."
            if matches:
                del sessions[matches[0]]
                memory["sessions"] = sessions
                save_memory(memory)
                return f"Forgotten: sessions/{key}"
            return f"Not found: sessions/{key}"
        if category not in _VALID_CATEGORIES:
            return "Invalid memory category."
        cat = memory.get(category, {})
        if isinstance(cat, dict) and key in cat:
            del cat[key]
            memory[category] = cat
            save_memory(memory)
            return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"


def import_memory_text(title: str, content: str) -> dict:
    """Import a user-pasted note as atomic, searchable memory entries.

    Long text is split on word boundaries into validated note chunks. The
    complete batch is validated before a single write; existing memory is never
    overwritten by an import.
    """
    title = str(title or "").strip()
    content = str(content or "").strip()
    if not title:
        raise ValueError("Give this memory a title.")
    if len(title) > 60:
        raise ValueError("The memory title must be 60 characters or fewer.")
    if not content:
        raise ValueError("Paste the text you want JARVIS to remember.")
    if len(content) > 12000:
        raise ValueError("This import is too large (maximum 12,000 characters). Split it into smaller memories.")
    slug = re.sub(r"[^a-z0-9]+", "_", title.casefold()).strip("_")[:32] or "imported"
    words = content.split()
    chunks, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) > 300 and current:
            chunks.append(current)
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
    if not chunks:
        raise ValueError("The pasted text is empty.")

    with _lock:
        memory = load_memory()
        notes = memory.setdefault("notes", {})
        prefix = f"imported_{slug}"
        suffix = 1
        while any(f"{prefix}_{suffix + i:02d}" in notes for i in range(len(chunks))):
            suffix += 1
        updates = {}
        for index, chunk in enumerate(chunks, start=suffix):
            key = f"{prefix}_{index:02d}"
            value = f"[{title}] {chunk}"
            validate_memory_item("notes", key, value)
            updates[key] = {"value": value}
        _recursive_update(memory, {"notes": updates}, source="user_imported")
        save_memory(memory)
    return {"status": "saved", "title": title, "entries": len(chunks)}


forget_memory = forget


# ── Session memory ─────────────────────────────────────────────────────────────

_SESSION_MAX = 100   # retain up to 100 session summaries for searchable history
_SESSION_PROMPT_MAX = 3   # inject only the newest three into each session prompt


def save_session_summary(summary: str, language: str = "") -> None:
    """Append a 1-2 sentence session summary to long_term.json['sessions']."""
    summary = (summary or "").strip()
    if not summary:
        return
    with _lock:
        memory = load_memory()
        sessions = memory.get("sessions", [])
        if not isinstance(sessions, list):
            sessions = []
        now = datetime.now()
        entry: dict = {
            "id":      now.isoformat(timespec="microseconds"),
            "date":    now.strftime("%Y-%m-%d"),
            "summary": summary[:280],
        }
        if language:
            entry["language"] = language
        sessions.append(entry)
        memory["sessions"] = sessions[-_SESSION_MAX:]
        save_memory(memory)
    print(f"[Memory] 📝 Session saved ({entry['date']})")


def get_last_session_for_briefing() -> dict | None:
    """
    Return the newest session summary not yet mentioned in a startup briefing.
    Mark it as briefed without deleting it: summaries remain available for long-term
    continuity and recall_memory.
    """
    with _lock:
        try:
            memory = load_memory()
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list):
                return None
            for entry in reversed(sessions):
                if not isinstance(entry, dict) or not entry.get("summary"):
                    continue
                if entry.get("briefed_at"):
                    continue
                entry["briefed_at"] = datetime.now().isoformat(timespec="seconds")
                save_memory(memory)
                return dict(entry)
            return None
        except Exception as e:
            print(f"[Memory] ⚠️ get_last_session_for_briefing error: {e}")
            return None