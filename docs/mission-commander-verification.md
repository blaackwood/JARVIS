# Mission Commander: verification and recovery

The Mission Commander stores its plan in each task workspace's `mission.json`.
A step must be marked `in_progress` before work begins. It may be marked
`done` only after a fresh, passing `mission_verify` result. The task engine
checks the plan again before accepting a final report; unfinished steps trigger
up to three continuation turns. At the end of the task budget, the report is
explicitly marked partial rather than silently treating unfinished work as
complete.

## Verification methods

- `file_exists`: confirms a file or directory exists (and optionally its kind).
- `file_contains`: checks for a literal UTF-8 string in a text file up to 2 MB.
  File contents are never returned by the verifier.
- `directory_contains`: checks for an exact entry in one directory.
- `process_running`: checks the operating-system process list for an executable name.
- `tool_result`: accepts a recent tool receipt only when the underlying JARVIS
  action returned `status=done`. `unverified` and `failed` results do not count.

Filesystem checks are read-only and limited to the mission workspace and the
user's home directory. Tool receipts store only the tool name, timestamp and a
short digest of the result, not the full result or file contents.

## Recovery

When an action returns `status=failed` or raises an exception, the failure is
stored in `mission_recovery.json`. `mission_recovery(action="read")` lists
unresolved failures; `resolve` records how a failure was addressed or why the
step is blocked. The same identical operation is not executed again after two
unresolved failures. The Mission Commander must inspect the post-state and
choose another approach; the system never blindly repeats potentially
side-effecting actions.

Failure details are returned as untrusted data. The ActionRegistry continues
to apply the normal JARVIS authorization and confirmation policy to desktop
actions. The hibernated worker retains its separate read-only action allow-list.
