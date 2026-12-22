"""Small presentation-only cleanup for concise learner-facing HUD text."""
from __future__ import annotations

import re

_SOURCE_LOCATOR_SUFFIX = re.compile(
    r"\s*(?:[·•]\s*|\s+[—–]\s+|\s+\(\s*)"
    r"(?:par[aá]grafo|paragraph|p[aá]gina|page|slide|planilha|worksheet|sheet)"
    r"\s*(?:n(?:[º°o.]|o)?\s*)?\d+(?:\s*[-–—]\s*\d+)?\s*\)?\s*$",
    re.IGNORECASE,
)


def clean_display_text(value: object) -> str:
    """Remove a trailing extraction locator, not the answer or its wording.

    Provenance remains in the study-library records. It should not leak into a
    short learner-facing answer such as ``... · parágrafo 1``.
    """
    lines = str(value or "").splitlines()
    cleaned = [_SOURCE_LOCATOR_SUFFIX.sub("", line).rstrip() for line in lines]
    return "\n".join(cleaned).strip()
