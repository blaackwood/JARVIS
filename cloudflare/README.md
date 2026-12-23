# JARVIS Reminders on Cloudflare

This folder contains the Cloudflare Worker + D1 implementation of the JARVIS cloud link. It provides the HTTPS CalDAV endpoint for Apple Reminders and the authenticated memory-replication endpoint used by Windows/macOS JARVIS installs. It is independent of the old Python/Radicale server, so the computer does not need to stay online for the cloud copy to be available.

## What it provides

- HTTPS CalDAV endpoint for Apple Reminders on the Cloudflare workers.dev hostname.
- D1-backed persistent VTODO items.
- Basic authentication for the iPhone account.
- Separate Bearer-token API for the JARVIS desktop connector.
- A password-free iOS configuration profile behind a private random setup URL.
- Completion, title, due-time and delete/cancel updates through CalDAV.
- A D1 change journal for incremental sync-collection responses and deletion tombstones.
- A desktop API that exposes phone-created reminders to the existing JARVIS reminders store.

The Worker supports one-shot VTODO reminders with a timed due date or date-only due date. Recurrence, subtasks, attachments, locations, alarms and advanced calendar features are not implemented yet.

## Local validation

Node.js 24 and Wrangler 4 are used. In this directory:

    npm install
    npx wrangler d1 migrations apply jarvis-reminders --local

Create local-only secrets in .dev.vars (this file is ignored by Git):

    JARVIS_ADMIN_TOKEN=<random token, at least 32 characters>
    CALDAV_USERNAME=jarvis
    CALDAV_PASSWORD=<random password, at least 24 characters>
    SETUP_TOKEN=<random token, at least 32 characters>
    DEFAULT_TIMEZONE=America/Sao_Paulo

Then start the local Worker:

    npx wrangler dev --local --port 8787 --ip 127.0.0.1

In another terminal:

    node smoke.mjs
    npm test

To run the same end-to-end smoke test against the deployed Worker (PowerShell):

    $env:JARVIS_ORIGIN = "https://jarvis-reminders.<your-workers-subdomain>.workers.dev"
    npm run test:smoke

The smoke client prefers IPv4 so it also works on Windows networks that publish an IPv6 DNS record without a working IPv6 route.

## First deployment

1. Authenticate Wrangler against the user's Cloudflare account with npx wrangler login --device.
2. Create the D1 database: npx wrangler d1 create jarvis-reminders.
3. Copy the returned database UUID into wrangler.toml, replacing REPLACE_WITH_D1_DATABASE_ID.
4. Apply the schema: npx wrangler d1 migrations apply jarvis-reminders --remote.
5. Upload all five production secrets from the local-only .dev.vars file: npx wrangler secret bulk .dev.vars. This creates JARVIS_ADMIN_TOKEN, CALDAV_USERNAME, CALDAV_PASSWORD, SETUP_TOKEN and DEFAULT_TIMEZONE. The setup token protects both the iOS profile and the private page that displays the CalDAV password.
6. Deploy with npm run deploy.

Do not put production credentials in source files, commit them, or send them in chat. The desktop connector's worker_token must match JARVIS_ADMIN_TOKEN; the iPhone CalDAV password must match CALDAV_PASSWORD.

## JARVIS desktop connector

In JARVIS > Settings > Plugin Settings > JARVIS cloud link, fill:

- Cloudflare Worker HTTPS URL: the URL Wrangler prints after deployment, e.g. https://jarvis-reminders.<workers-subdomain>.workers.dev.
- Cloudflare JARVIS API token: the value stored as JARVIS_ADMIN_TOKEN.

Keep the legacy pinned-TLS pairing code empty when using the Cloudflare Worker. The existing desktop reminder store and HUD remain the canonical local UI; this connector only mirrors the cloud copy and imports phone-created reminders.

## iPhone

Open the private setup profile link shown in JARVIS Plugin Settings on the iPhone and install the JARVIS Reminders profile. The setup page link displays the CalDAV username and password. Enter them when iOS requests login credentials.

- Username: jarvis
- Password: the value stored as CALDAV_PASSWORD

The profile intentionally does not contain the password. The setup links contain a private random token and must not be shared. Cloudflare supplies publicly trusted HTTPS, so no self-signed root certificate profile is needed.

## Free-plan notes

Cloudflare Workers Free costs $0/month and includes 100,000 requests/day across the account, with 10 ms CPU time per invocation. D1 is available on the Free plan and includes 5 million rows read/day, 100,000 rows written/day, and 5 GB of total storage. This memory sync uses only Workers + D1: no Workers Paid plan, Durable Objects, Workers AI, or paid add-on is required. For a dual-boot computer with Windows and macOS installed, only one JARVIS instance is running at a time. Even assuming that active instance syncs continuously every 45 seconds all day, that is about 1,920 memory syncs/day, roughly 3,840 D1 row writes/day, and about 5,760 combined Worker requests/day including reminder polling and health checks. Normal use is substantially lower. If a Free quota is reached, syncing may pause until the quota resets; do not upgrade to Workers Paid for this feature. Check total account usage in the Cloudflare dashboard.


## Cross-device personal memory

The Worker stores one canonical JARVIS memory snapshot and a last-synced baseline per JARVIS installation (Windows and macOS are separate installations even when they are on the same dual-boot computer). Only the currently booted OS needs to be online. Apply the new D1 migration and redeploy the Worker:

```powershell
npx wrangler d1 migrations apply jarvis-reminders --remote
npm run deploy
```

On Windows and macOS, open Settings → Plugin Settings → JARVIS cloud link and use the same Worker HTTPS URL and private API token (the value of JARVIS_ADMIN_TOKEN). Each installation creates its own private device ID automatically.

Memory sync stays disabled until a successful Test connection on a device. First open JARVIS in the OS that currently contains the complete memory (the Mac installation), enter the shared Worker URL and token, and run Test connection there. This seeds the canonical snapshot. Only after it reports memory synchronized should you reboot into Windows, enter the same Worker URL and token, and run Test connection there. The systems do not need to run simultaneously. Independent changes are merged; simultaneous edits to the same fact become reviewable memory conflicts. Project notes and decisions are included.

Do not share the API token in chat or commit it to source control.

## Full desktop state sync

The POST /api/memory_sync payload can carry an optional app_state snapshot in addition to long-term memory and project notes. The canonical D1 snapshot stores the portable app state and a baseline per device. The merge is backward-compatible with older clients that omit app_state.

The desktop sync includes routines, task metadata/checkpoints, conversation history, portable preferences, the study-engine SQLite database, the user profile dossier, news history, Markdown reports, custom agent prompts and the custom JARVIS icon. API keys, provider and plugin credentials, Worker tokens, native credential-vault entries, hardware/device IDs and OS-specific settings stay local. Reminders continue through /api/reminders so native scheduler IDs are not shared. See the full-state sync guide in docs/full-state-sync.md for pairing and limits.
