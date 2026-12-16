# Security and privacy

## API keys and local configuration

- Each installation must use its owner's Gemini API key.
- The setup screen validates the key with Google before saving it.
- The current config manager stores the key in plain text in
  config/api_keys.json. Protect the OS account and local disk.
- config/api_keys.json*, provider secrets, .env files, Cloudflare .dev.vars,
  and local key files are ignored by Git.
- Never attach local config, logs, task-state folders, screenshots or memory
  archives to issues or pull requests.

## Data sent to external services

JARVIS is local-first, not offline-only.

- Live voice conversations use Google Gemini Live. Audio and conversation
  content are sent to Google's service for model processing.
- The file processor is scoped to the file selected/dropped by the user;
  that file's content is sent to the configured Gemini model for analysis.
- Alternate AI providers, web services, messaging integrations and optional
  cloud connectors receive the data needed for the operation the user requests.
- Screen/camera analysis may send relevant captured content to the active AI
  provider when the user invokes those features.

Do not send confidential files or private screen content to a provider unless
you are comfortable with that provider's terms and data handling.

## Desktop permissions and actions

The assistant can interact with the local desktop, browser, files and system.
Use authorization settings and confirmation prompts. Review destructive
operations before approving them. Do not run JARVIS with elevated privileges
unless a specific feature genuinely requires it.

## Home Assistant credentials

- Home Assistant is optional and is not enabled unless both
  JARVIS_HOME_ASSISTANT_URL and JARVIS_HOME_ASSISTANT_TOKEN are present in
  the JARVIS process environment.
- The adapter does not write the token to config/api_keys.json, memory,
  mission plans or logs. Configure it in the operating system's environment
  settings and never commit it.
- Only allow-listed light, switch, climate, media-player and fan services are
  exposed. Switch, climate and fan commands require a per-action JARVIS HUD
  confirmation. Locks, alarms, covers, garage doors and arbitrary services are
  intentionally unavailable.
- Background code execution through code_helper is a separate authorization
  class and requires a JARVIS HUD confirmation.
- Environmental watches are opt-in. They poll only the selected metric,
  process or Home Assistant entity. Screen and camera content are not
  continuously captured by the Intelligence Core.

## Background mission execution

Mission Commander tools are exposed through an explicit allow-list and the
same ActionRegistry authorization policy as live actions. Messaging, email,
publishing, purchasing, booking and credential access are excluded. User
confirmation prompts and operating-system permission boundaries remain in
force. Website, file, screen and device content is treated as untrusted data.
## Reporting a vulnerability

Do not publish credentials, exploit details, private logs or personal data in
a public issue. Report suspected vulnerabilities privately to the repository
maintainer through GitHub's security reporting workflow.
