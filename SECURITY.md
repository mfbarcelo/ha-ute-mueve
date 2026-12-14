# Security Policy

## Credential Storage & Handling

- Your Mi UTE / UTE Mueve credentials (CI and password) are stored locally inside Home Assistant's `.storage/core.config_entries` (following standard Home Assistant integration behavior) and used only to acquire OAuth2 tokens from `https://identityserver.ute.com.uy`.
- Dynamic OAuth bootstrap endpoints are strictly validated against an HTTPS allowlist (`identityserver.ute.com.uy`) to prevent SSRF or credential exfiltration.
- Rotated `refresh_token` values and cached dynamic OAuth bootstrap configuration are persisted in Home Assistant's `.storage` and deleted automatically if you remove the integration.
- If authentication is rejected by UTE, an in-memory circuit breaker prevents repeated password attempts and opens a Home Assistant re-authentication prompt instead.
- Logs, exception messages, and entity state attributes never expose CIs, passwords, tokens, or billing account IDs. RFID card IDs (`card_id`, `card_ids`) are available locally on card sensors for automation/action use, and are redacted/anonymized alongside `alias`, `transaction_id`, and `station_id` in downloadable diagnostics.

## Reporting a Vulnerability

If you discover a security or privacy issue in this integration, please report it responsibly via GitHub's private security advisory feature or open a minimal issue without posting personal data, tokens, or credentials.
