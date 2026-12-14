"""Constants for the UTE Mueve integration."""

from __future__ import annotations

DOMAIN = "ute_mueve"
MANUFACTURER = "UTE"

ME_BASE_URL = "https://movilidadelectrica.ute.com.uy/api/v2"
ROCME_SETUP_URL = "https://rocme.ute.com.uy/customersapp/customers/setup"
DEFAULT_IDENTITY_AUTHORITY = "https://identityserver.ute.com.uy"
ALLOWED_IDENTITY_HOSTS: frozenset[str] = frozenset({"identityserver.ute.com.uy"})

URUGUAY_TZ = "America/Montevideo"

USER_AGENT_ME = "Dart/3.4 (dart:io)"
USER_AGENT_ROCME = "Dart/3.7 (dart:io)"

CONF_CI = "ci"
CONF_PASSWORD = "password"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_UNIQUE_KEY = "unique_key"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL_MINUTES = 30
MIN_SCAN_INTERVAL_MINUTES = 10
MAX_SCAN_INTERVAL_MINUTES = 180

METADATA_CACHE_TTL_SECONDS = 6 * 3600
STATIONS_CACHE_TTL_SECONDS = 6 * 3600
STATIONS_MIN_REFRESH_COOLDOWN_SECONDS = 300
TOKEN_SKEW_SECONDS = 90
HTTP_TIMEOUT_SECONDS = 25
CARD_PACING_DELAY_SECONDS = 0.2
MAX_ENERGY_QUERY_DAYS = 1826  # ~5 years

STORAGE_VERSION = 1
STORAGE_KEY_PREFIX = f"{DOMAIN}_auth"

CURRENCY_UYU = "UYU"

SERVICE_GET_ENERGY_SUMMARY = "get_energy_summary"
SERVICE_FIND_NEAREST_STATION = "find_nearest_station"

ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_CARD_IDS = "card_ids"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_LATITUDE = "latitude"
ATTR_LONGITUDE = "longitude"
ATTR_MAX_DISTANCE_M = "max_distance_m"
ATTR_FORCE_REFRESH = "force_refresh"

ALL_STATIONS_FILTER_BODY = {
    "connectorTypes": [
        {
            "id": 1,
            "internalCode": "",
            "text": "Tipo 2",
            "selected": True,
            "icon": "assets/images/Tipo2/desconocido.png",
        },
        {
            "id": 2,
            "internalCode": "",
            "text": "CCS2",
            "selected": True,
            "icon": "assets/images/CCS2/desconocido.png",
        },
        {
            "id": 3,
            "internalCode": "",
            "text": "CHAdeMO",
            "selected": True,
            "icon": "assets/images/Chademo/desconocido.png",
        },
        {
            "id": 4,
            "internalCode": "",
            "text": "GB/T",
            "selected": True,
            "icon": "assets/images/Gbt/desconocido.png",
        },
    ],
    "connectorStatuses": [
        {"id": 1, "internalCode": "", "text": "Disponible", "selected": True, "icon": ""},
        {"id": 2, "internalCode": "", "text": "Cargando", "selected": True, "icon": ""},
        {
            "id": 3,
            "internalCode": "",
            "text": "Sin Comunicación",
            "selected": True,
            "icon": "",
        },
        {
            "id": 4,
            "internalCode": "",
            "text": "No Disponible",
            "selected": True,
            "icon": "",
        },
    ],
    "connectorPaymentTypes": [
        {"id": 1, "internalCode": "", "text": "Tarjeta RFID", "selected": True, "icon": ""},
        {"id": 2, "internalCode": "", "text": "App", "selected": True, "icon": ""},
    ],
    "connectorPowers": [
        {"id": 1, "internalCode": "", "text": "0", "selected": True, "icon": ""},
    ],
    "connectorCables": [
        {"id": 1, "internalCode": "", "text": "Con cable", "selected": True, "icon": ""},
        {"id": 2, "internalCode": "", "text": "Sin cable", "selected": True, "icon": ""},
    ],
    "connectorNetworks": [
        {"id": 1, "internalCode": "PUBLIC", "text": "Pública", "selected": True, "icon": ""},
        {"id": 2, "internalCode": "TAXI", "text": "Taxi", "selected": True, "icon": ""},
        {"id": 3, "internalCode": "DMC", "text": "DMC", "selected": True, "icon": ""},
        {"id": 4, "internalCode": "ONE", "text": "eOne", "selected": True, "icon": ""},
        {"id": 5, "internalCode": "ANC", "text": "ANC", "selected": True, "icon": ""},
        {"id": 6, "internalCode": "EVO", "text": "EVO", "selected": True, "icon": ""},
        {"id": 7, "internalCode": "MOB", "text": "MOB", "selected": True, "icon": ""},
        {"id": 8, "internalCode": "UMT", "text": "UMT", "selected": True, "icon": ""},
    ],
}
