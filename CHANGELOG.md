# Changelog

All notable changes to this project will be documented in this file.

## [1.0.0] - 2026-12-14

### Added
- Native Home Assistant config flow (UI setup with Uruguayan CI check-digit validation), automatic `reauth` flow, proactive `reconfigure` flow, and `options` flow for polling interval.
- Dynamic OAuth2 bootstrap (`rocme.ute.com.uy`) with strict HTTPS host allowlist (`identityserver.ute.com.uy`), automatic `refresh_token` rotation stored in HA `.storage`, and auth circuit breaker.
- Account hub device with `active_remote_charge` binary sensor and `enabled_networks` diagnostic sensor (plus combined account totals when multiple RFID cards exist).
- Per-RFID-card devices with dynamic discovery, `card_status` diagnostic sensor, Energy Dashboard compatible `energy_*` and `cost_*` sensors with `America/Montevideo` `last_reset`, and `renewable_*` percentage sensors.
- Domain actions `ute_mueve.get_energy_summary` and `ute_mueve.find_nearest_station` with strict validation and bilingual (`en` / `es`) translations.
- Redacted diagnostics, custom icons (`icons.json`), original open-source brand icon, GitHub Actions CI (`hacs/action`, `hassfest`, `pytest`, `ruff`, `mypy`), and comprehensive unit test suite.
