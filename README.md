<p align="center">
  <img src="custom_components/ute_mueve/brand/icon.png" alt="UTE Mueve for Home Assistant" width="128" />
</p>

# UTE Mueve for Home Assistant

[![HACS Validation](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/validate.yml/badge.svg)](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/validate.yml)
[![Tests and Lint](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/tests.yml/badge.svg)](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/mfbarcelo/ha-ute-mueve)](https://github.com/mfbarcelo/ha-ute-mueve/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> [Leer en Español (README.es.md)](README.es.md)

Unofficial native Home Assistant integration (HACS) for **UTE Mueve** — Uruguay's public electric vehicle charging network operated by UTE — powered by UTE's v2 electric-mobility API (`movilidadelectrica.ute.com.uy/api/v2`) and UTE IdentityServer (`identityserver.ute.com.uy`).

## Features

### Devices and Entities

The integration creates one **Account** service hub plus **one device per registered RFID card** (automatically discovering new cards over time):

- **Account hub (`UTE Mueve (****XXXX)`):**
  - `binary_sensor` **Active remote charge**: shows whether a remote charging session initiated via the app is currently active (`/remotecharge/user/{ci}`).
  - `sensor` **Enabled networks** *(diagnostic)*: count and list of enabled charging networks (`PUBLIC`, `TAXI`, `DMC`, `ONE`, `ANC`, `EVO`, `MOB`, `UMT`, etc.).
  - *(Only when the account has more than 1 RFID card)*: combined account energy, cost, and renewable percentage totals.
- **Per RFID card device** (e.g., `UTE Mueve My EV`):
  - **Card status** *(diagnostic)*: card status (`Habilitada`, etc.) with `card_id`, `alias`, `status_date`, and `card_use_type_desc`.
  - **Energy today / this month / this year** (`kWh`, `device_class: energy`, `state_class: total` with `America/Montevideo` `last_reset`, compatible with the **Energy Dashboard**).
  - **Cost today / this month / this year** (`UYU`, `device_class: monetary`, `state_class: total` with `last_reset` and average `UYU/kWh` attribute).
  - **Renewable energy this month / this year** (`%`, share of your public charging sourced from Uruguay's renewable grid, with `renewable_kwh` and `total_kwh` attributes).

### Actions (Services with Response)

- **`ute_mueve.get_energy_summary`**: returns aggregated public charging energy (`kWh`), renewable share (`%` / `kWh`), and billed cost (`UYU`) for any date range (`start_date`..`end_date`) and optional owned `card_ids`.
- **`ute_mueve.find_nearest_station`**: resolves GPS coordinates (`latitude`, `longitude`) to the nearest public UTE charging station (name, network, live status, distance in meters) using the 6-hour cached catalog (~275 stations across Uruguay).

## Installation

### Via HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mfbarcelo&repository=ha-ute-mueve&category=integration)

1. In Home Assistant, open **HACS → Integrations → menu (⋮) → Custom repositories**.
2. Add `https://github.com/mfbarcelo/ha-ute-mueve` with category **Integration**.
3. Search for **UTE Mueve**, download it, and restart Home Assistant.

### Manual Installation

Copy `custom_components/ute_mueve` into `/config/custom_components/ute_mueve` and restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & Services → Add Integration** and search for **UTE Mueve**.
2. Enter your **Uruguayan ID (CI)** (with or without dots/dashes) and your **Mi UTE / UTE Mueve password**.
3. Optionally adjust the polling interval under **Configure** (`30 min` default, `10–180 min` range) or update your password proactively via **Reconfigure**.

## Example Actions in Automations

```yaml
action: ute_mueve.get_energy_summary
data:
  start_date: "2026-11-01"
  end_date: "2026-11-30"
response_variable: ute_summary
```

```yaml
action: ute_mueve.find_nearest_station
data:
  latitude: -34.885144
  longitude: -56.195179
  max_distance_m: 350
response_variable: nearest_charger
```

## Security & Privacy

- **Zero hardcoded OAuth secrets:** dynamically fetches OAuth client configuration from UTE's bootstrap endpoint while strictly allowlisting `https://identityserver.ute.com.uy`.
- **Automatic `refresh_token` rotation:** rotated tokens and cached OAuth bootstrap config are stored in Home Assistant's internal `.storage` (without triggering entry reloads) with an auth circuit breaker to prevent Mi UTE account lockouts.
- **PII protection:** CIs, passwords, tokens, and billing account IDs are never exposed in logs, entity attributes, or diagnostics. RFID card IDs (`card_id`, `card_ids`) are exposed locally on card sensors (for use with actions) and redacted/anonymized in downloadable diagnostics. See [SECURITY.md](SECURITY.md) for details.

## Limitations & Troubleshooting

- **Aggregated totals vs. session list:** UTE Mueve's v2 API returns aggregated energy/cost per date range (`/station/renewEnergy`) and active remote sessions (`/remotecharge/user/{ci}`), not an individual per-session historical list. To measure a single charging session, capture `ute_mueve.get_energy_summary` before and after the session (or compare deltas).
- **Rate limits:** UTE enforces per-minute rate limits (`HTTP 429`). Keep polling at `≥15 min` (default `30 min`) and avoid calling actions on high-frequency triggers.
- **Month renewable sensor shows `unknown`:** expected when `0 kWh` have been charged publicly in the current month.
- **Need help?** Open an issue at [GitHub Issues](https://github.com/mfbarcelo/ha-ute-mueve/issues) with redacted diagnostics.

## Disclaimer

This is an unofficial community project and is not affiliated with, endorsed by, or supported by UTE (Administración Nacional de Usinas y Trasmisiones Eléctricas).

## Credits

- API v2 endpoint research and station filter taxonomy inspired by [eduair94/ute-mueve](https://github.com/eduair94/ute-mueve).
- UTE IdentityServer dynamic bootstrap flow documented by [juanmreyesa/ute-ha-uruguay](https://github.com/juanmreyesa/ute-ha-uruguay).
