# Local memory integrity and recovery

JARVIS keeps durable personal facts and session summaries in the local `memory/long_term.json` store. The memory store is separate from the raw conversation archive and the SQLite semantic search index.

## Normal writes

Memory updates are written to a temporary file in the same directory, flushed, synchronized and atomically replaced. Before replacing a valid primary JSON object, JARVIS saves its previous bytes to `long_term.json.bak`. If it cannot read the existing primary or rotate the valid backup, it refuses to replace the primary.

Session summaries and startup-briefing markers use the same protected save path. Existing unknown extension keys are preserved during shape repair.

## Invalid memory shape

The live schema expects object-valued sections for `identity`, `preferences`, `projects`, `relationships`, `wishes` and `notes`, plus list-valued `sessions` and `conflicts` sections. If an existing built-in section has the wrong type, JARVIS first preserves the original value in `long_term.json.quarantine.json`, then normalizes the live section and writes a repaired primary. The pre-repair primary remains in `.bak`.

Quarantine records include the section name, expected-type reason, local timestamp, source filename, original value and a SHA-256 fingerprint. Repeated encounters with the same malformed section are deduplicated. Unknown extension fields are not discarded. An optional `monitors` extension is normalized to an object when malformed.

If the quarantine file cannot be written, JARVIS keeps the original primary untouched and refuses a later write until the pending malformed data can be preserved. It does not silently discard the bad section.

## Corrupt or non-object primary

If the primary file is syntactically invalid JSON, invalidly encoded, or a valid JSON value that is not an object, a future write preserves its exact original bytes in a timestamped file such as `long_term.corrupt-20261217-031500-123456.json` before replacing it. When a usable `.bak` exists, normal recovery loads that last known-good object first.

## Inspecting recovery files

The `.bak`, `.quarantine.json` and timestamped `.corrupt-*.json` files stay in the local memory directory. They may contain old personal notes, so treat them as private data and do not upload or share them casually. JARVIS does not automatically delete quarantine or corrupt-recovery files; inspect them before manually removing anything.

Credential-like values are still rejected by the normal memory validation rules. This recovery layer is not a way to store passwords, API keys, tokens or payment-card numbers.

## Provenance and confidence

New fact entries include a `provenance` object with a call-site-assigned `source`, a heuristic `confidence` score, and a local `captured_at` timestamp. Explicit UI confirmation and a clearly confirmed conversational correction also record `verified_at`. The confidence score is a deterministic trust weight based on how the entry was captured; it is not a measured probability that the statement is true.

Sources are kept distinct:

- `user_confirmed` — the user directly reviewed or entered the fact in the memory interface.
- `conversation_corrected` — the user clearly corrected an existing fact in conversation and the assistant used the correction path.
- `conversation_extracted` — a durable fact extracted from the user's own conversation.
- `user_imported` — content the user deliberately imported; it may still be old or quoted.
- `assistant_inferred` — an assistant-side inference; tentative and lower trust.
- `session_summary` — historical continuity, not a current fact.
- `legacy_unknown` — an older entry with no reliable provenance metadata.

The source is assigned by trusted application call sites. The `save_memory` tool schema cannot set provenance or confidence itself. A lower-trust write cannot replace a higher-trust fact. The ordinary save path still detects same-key conflicts and asks for the appropriate confirmation instead of silently overwriting them. The cloud memory path uses the same conflict-safe function as the desktop.

Older memory files remain readable and are not bulk-rewritten merely to add metadata. Until a fact is confirmed or safely re-saved from a known source, the system treats its origin as unknown. No automatic expiration is applied: a timestamp indicates when it was captured, not whether it is still true. The assistant should verify time-sensitive or changed circumstances in conversation.

The local memory panel and `recall_memory` output show each entry's source and confidence classification so the assistant and user can distinguish confirmed facts from imports, historical summaries, inferences and legacy entries.

## Duplicate review

The persistent-memory panel offers a non-destructive duplicate review. It reports exact matches after normalization and near matches for longer facts using a conservative text-similarity threshold. Short values are only grouped when they are exact matches; they are not compared as fuzzy text because common short phrases can be misleading.

The review excludes session summaries, reports the number of facts scanned, and examines at most the 250 most recently updated facts by default. When the store is larger, the UI clearly states that older facts were outside the scan. Similarity is a review signal, not proof that two entries mean the same thing.

JARVIS never merges, overwrites or deletes entries during this review. The user must inspect each suggested pair and manually edit or forget entries through the existing memory controls.

## Temporal validity and user verification

Memory entries are not automatically expired or deleted. JARVIS derives a review status from the last explicit user verification, otherwise the capture timestamp, or the legacy recorded date when available. Review intervals are category-sensitive: active projects are reviewed more frequently than stable identity details, preferences, relationships, wishes or general notes. Certain changing identity fields such as age, city, job, school and language have shorter review intervals than stable identifiers.

The statuses are reminders, not claims that an old fact is false. Recent entries are shown as recently recorded or recently verified; older entries move to review due and then overdue. Entries with no usable date are marked undated. Imported notes require an explicit review even when the import itself just happened, because the import timestamp does not establish when the note's contents were true.

The memory panel's VERIFY action asks the user to confirm the exact currently stored value. It writes a `verified_at` timestamp and `verification_source=user_confirmed` while preserving the original value and capture source. It checks the value again before writing, so an item changed after the panel was opened cannot be confirmed accidentally. Editing, verifying, or forgetting remain separate actions.

The prompt and `recall_memory` surface outdated or undated facts as needing verification. Session summaries remain historical context and are not subjected to fact review intervals.

Default review intervals are 90 days for projects, 180 days for wishes, 365 days for relationships and general notes, 540 days for preferences, and 730 days for identity. Age, city, job, school and language use shorter identity intervals (365 days for age and 180 days for city, job, school and language); name, birthday and nationality use 1,825 days. A fact becomes overdue at twice its review interval. These are conservative operational reminders and can be revised as the user's workflow requires.


## Conflicting facts and review

Rejected same-key writes are recorded in the local `conflicts` list with the current value, proposed value, source labels, timestamp and a stable review id. The current fact remains authoritative until the user explicitly chooses otherwise. Repeated attempts to submit the same still-pending proposal are deduplicated, and the review history is bounded to the latest 200 records.

The `review_memory_conflicts` action supports read-only listing of pending proposals and a conservative scan for differing values stored under the same identity attribute in different categories. The scan is a suggestion only; it does not merge, rank or rewrite entries. It intentionally limits cross-category checks to identity fields such as name, age, city, job, school and language, because arbitrary similarly named fields can refer to different contexts.

A proposal may be accepted, kept as-is or dismissed only after the user makes that choice. Accepting a proposal records it as a conversational correction. Before applying it, JARVIS checks that the current stored value still matches the value shown when the conflict was created; a stale decision is refused rather than overwriting newer data. The system never resolves contradictions by recency, confidence score or model inference alone.

## Adaptive communication preferences

The communication prompt is installation-local and uses the preferences already stored in that installation's memory. Explicit user corrections and confirmations are durable; extracted or inferred style observations remain tentative. A one-off request applies to the current exchange, and the current request always overrides a remembered style preference. The runtime does not force an honorific such as "senhor" or "senhora" as a universal default in Brazilian Portuguese, and it avoids repeatedly using a configured first name as a vocative.


The primary Memory workspace also exposes a **REVIEW CONFLICTS** control for pending proposals and a separate **SCAN DISAGREEMENTS** review. The user can select **USE PROPOSED**, **KEEP SAVED**, or **DISMISS** for each proposal; **CANCEL** leaves the remaining items pending. The scan only displays possible identity-field disagreements and never changes stored data. The action policy classifies list/scan as read-only and explicit resolution choices as reversible local changes; unknown actions remain blocked by the conservative default.


## Memory health report

The primary Memory workspace includes a read-only health report. It checks whether the primary store and previous-version backup are valid JSON objects, counts quarantine and corrupt-recovery sidecars, and reports stored-fact/session counts, pending conflicts and facts due for review. It returns storage metadata and static warning descriptions only; it does not display the contents of the primary memory, backups or recovery files. A fresh installation with no memory file yet is marked for review rather than treated as a corrupt store.
