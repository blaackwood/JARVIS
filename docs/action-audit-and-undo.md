# Action audit and undo

## Action journal

Every action dispatched through the built-in ActionRegistry writes a start and
finish event to the local action journal under the JARVIS application data
directory:

`memory/audit/actions.jsonl`

The journal records a correlation ID, tool name, safe action metadata,
completion category and duration. It intentionally does not record passwords,
tokens, message bodies, form values, file contents, command lines, full
filesystem paths or complete window titles. URL values are reduced to the host;
text-bearing inputs are reduced to character counts.

The read-only `action_history(action="recent")` tool is available to the
assistant and Mission Commander. It is an audit trail of what tools were
dispatched and how they returned, not proof that the current application or
filesystem still has the same state. Missions must independently verify
important postconditions.

## Persistent undo

Supported file operations can persist a guarded inverse under
`memory/undo/stack.json`, with previous text-file contents stored as
integrity-checked snapshots under `memory/undo/snapshots`.

The current restart-safe set covers supported file creation, copy, move,
rename, text writes and desktop organization. Before undoing, JARVIS checks
that the affected file/folder still matches its recorded post-action
fingerprint. File contents are hashed within bounded size limits; directories
are hashed with per-file contents under a bounded total. Symlinks and
ambiguous or oversized trees are not treated as safely reversible.

If a user or another application changed the target, if the destination now
conflicts, or if the original filesystem permission has expired, JARVIS does
not overwrite the newer state. A permission-blocked undo remains saved for
retry after the permission is restored. In-progress undo entries remain on
the stack until the inverse returns; the supported inverses recognize an
already-applied result after a process restart.

Not every operation is restart-safe. Some settings and application-level
changes remain session-only, and Trash restoration is not currently a
persistent undo descriptor. External commitments such as sending messages,
purchases, bookings or publishing are never reversed by this mechanism.
