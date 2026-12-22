"""Pure spoken-answer matching for the holographic quiz UI."""
from __future__ import annotations

import re
import unicodedata


def resolve_quiz_answer(answer, options):
    """Resolve a spoken/text answer to one unambiguous visible option index."""
    raw = " ".join(str(answer or "").split()).strip()
    if not raw:
        return None
    folded = unicodedata.normalize("NFKD", raw.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = " ".join(re.sub(r"[^a-z0-9 ]+", " ", folded).split())
    match = re.search(
        r"\b(?:alternativa|opcao|opção|letra|resposta)\s*([a-e1-5])\b",
        raw.casefold(),
    )
    token = match.group(1).lower() if match else (folded if folded in set("abcde12345") else "")
    if token:
        index = int(token) - 1 if token.isdigit() else ord(token.upper()) - ord("A")
        return index if 0 <= index < len(options) else None
    ordinals = {
        "primeira": 0, "primeiro": 0, "segunda": 1, "segundo": 1,
        "terceira": 2, "terceiro": 2, "quarta": 3, "quarto": 3,
        "quinta": 4, "quinto": 4,
    }
    matches = {value for word, value in ordinals.items() if word in folded}
    if len(matches) == 1:
        index = next(iter(matches))
        return index if index < len(options) else None
    option_matches = []
    for index, option in enumerate(options):
        candidate = unicodedata.normalize("NFKD", str(option or "").casefold())
        candidate = "".join(ch for ch in candidate if not unicodedata.combining(ch))
        candidate = " ".join(re.sub(r"[^a-z0-9 ]+", " ", candidate).split())
        if candidate and (candidate == folded or (len(candidate) >= 5 and candidate in folded)):
            option_matches.append(index)
    return option_matches[0] if len(option_matches) == 1 else None
