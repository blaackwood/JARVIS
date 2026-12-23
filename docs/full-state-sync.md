# Full desktop state sync

JARVIS can synchronize portable state between macOS and Windows installations through the user's own Cloudflare Worker and D1 database. The Worker stores one canonical snapshot and one baseline per device. Desktop clients perform a three-way merge; independent changes are preserved, while conflicting scalar edits are recorded instead of silently overwriting the canonical value.

## What is synchronized

- Long-term memory and project notes through the existing memory sync protocol.
- Custom and built-in routines, their triggers, options and quiet-hours configuration.
- Background task metadata and serialized task checkpoints/turn history.
- The conversation archive (up to the latest 5,000 archived user/assistant entries).
- Portable application preferences, such as assistant name, voice name, interface style and language.
- The study engine SQLite database, captured through SQLite's online backup API so committed WAL data is included consistently.
- The user profile dossier, news history, Markdown task reports, custom agent prompt files and the custom JARVIS icon.

Phone/desktop reminders continue to use the dedicated /api/reminders endpoint. Local OS scheduler IDs are not copied between Windows and macOS; each installation keeps its own scheduler integration.

## What stays on each computer

API keys, provider credentials, passwords, Worker tokens, pair codes, plugin credentials, native credential-vault entries, microphone/speaker selections, OS identifiers, display/window geometry and other machine-bound settings remain local. This prevents credentials from being placed in D1 and avoids copying macOS device IDs into Windows or vice versa.

The semantic search index is derived from long-term memory and is not authoritative. The authorization store, caches, application binaries, plugins' executable code, arbitrary workspace files and backup copies are also local. Custom agent prompts are data files and are synchronized; executable plugin code remains version/platform-specific.

## Pairing order

1. Install a JARVIS version that advertises app_state_sync_version: 1 on the Mac and Windows installations.
2. On the Mac, open Plugin Settings → JARVIS cloud link. Enter the same Cloudflare Worker URL and the JARVIS_ADMIN_TOKEN in the password field. Use the Test connection action. The Mac's current memory and portable app state become the initial canonical snapshot.
3. On Windows, enter the exact same Worker URL and token in its JARVIS cloud link settings, then Test connection. Its state is merged with the Mac's canonical snapshot; an empty Windows installation cannot erase the Mac's data.
4. Leave both installations configured. The plugin checks for updates periodically while JARVIS is running.

The token must be copied directly into the password field; never send it in chat, a task prompt, a log or a screenshot.

## Limits and conflict behavior

The application bounds each portable snapshot and individual file payload to protect the Worker and D1 database. If a payload is too large or a checkpoint cannot be parsed safely, the sync reports an error rather than uploading malformed data. Local edits made while a sync request is in flight are kept for the next sync. Simultaneous edits to the same setting or record create a reviewable conflict entry; the canonical value is retained until the user resolves the difference.

Cloudflare Workers and D1 free quotas are sufficient for ordinary personal use. No paid plan is required for this design. The Worker URL and authorization token are the only shared connection details; each desktop retains its own OS-specific credentials.
