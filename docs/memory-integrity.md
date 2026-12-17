# Local memory integrity and recovery

JARVIS keeps durable personal facts and session summaries in the local `memory/long_term.json` store. The memory store is separate from the raw conversation archive and the SQLite semantic search index.

## Normal writes

Memory updates are written to a temporary file in the same directory, flushed, synchronized and atomically replaced. Before replacing a valid primary JSON object, JARVIS saves its previous bytes to `long_term.json.bak`. If it cannot read the existing primary or rotate the valid backup, it refuses to replace the primary.

Session summaries and startup-briefing markers use the same protected save path. Existing unknown extension keys are preserved during shape repair.

## Invalid memory shape

The live schema expects object-valued sections for `identity`, `preferences`, `projects`, `relationships`, `wishes` and `notes`, plus a list-valued `sessions` section. If an existing built-in section has the wrong type, JARVIS first preserves the original value in `long_term.json.quarantine.json`, then normalizes the live section and writes a repaired primary. The pre-repair primary remains in `.bak`.

Quarantine records include the section name, expected-type reason, local timestamp, source filename, original value and a SHA-256 fingerprint. Repeated encounters with the same malformed section are deduplicated. Unknown extension fields are not discarded. An optional `monitors` extension is normalized to an object when malformed.

If the quarantine file cannot be written, JARVIS keeps the original primary untouched and refuses a later write until the pending malformed data can be preserved. It does not silently discard the bad section.

## Corrupt or non-object primary

If the primary file is syntactically invalid JSON, invalidly encoded, or a valid JSON value that is not an object, a future write preserves its exact original bytes in a timestamped file such as `long_term.corrupt-20261217-031500-123456.json` before replacing it. When a usable `.bak` exists, normal recovery loads that last known-good object first.

## Inspecting recovery files

The `.bak`, `.quarantine.json` and timestamped `.corrupt-*.json` files stay in the local memory directory. They may contain old personal notes, so treat them as private data and do not upload or share them casually. JARVIS does not automatically delete quarantine or corrupt-recovery files; inspect them before manually removing anything.

Credential-like values are still rejected by the normal memory validation rules. This recovery layer is not a way to store passwords, API keys, tokens or payment-card numbers.
