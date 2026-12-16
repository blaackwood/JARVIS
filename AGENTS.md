# JARVIS project instructions

## Writing and user-facing prose

- Use .agents/skills/humanizer/SKILL.md when drafting, rewriting or reviewing prose. Read the full skill before applying it.
- Preserve intent, facts, names, dates, numbers, claims, citations, direct quotations and degree of certainty.
- Match the intended reader and the writer's voice. Keep casual conversation casual; do not edit prose that already works.
- Preserve code, commands, paths, YAML metadata, structured data and link targets exactly.
- The skill's examples are primarily English. Apply its editing principles in the language of the requested text; do not translate unless asked.

## Engineering

- Read the affected modules and their callers before changing application behavior.
- Preserve the Windows installer and existing Windows behavior when adding another platform.
- Keep user data outside the macOS app bundle. Use ~/Library/Application Support/JARVIS for mutable data.
- Never ship API keys, user memory, logs, task databases or local credentials in a release bundle.
- Test the platform-specific build and verify the generated artifact before claiming it is ready.
