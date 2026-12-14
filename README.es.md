<p align="center">
  <img src="custom_components/ute_mueve/brand/icon.png" alt="UTE Mueve para Home Assistant" width="128" />
</p>

# UTE Mueve para Home Assistant

[![HACS Validation](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/validate.yml/badge.svg)](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/validate.yml)
[![Tests and Lint](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/tests.yml/badge.svg)](https://github.com/mfbarcelo/ha-ute-mueve/actions/workflows/tests.yml)
[![GitHub Release](https://img.shields.io/github/v/release/mfbarcelo/ha-ute-mueve)](https://github.com/mfbarcelo/ha-ute-mueve/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> [Read in English (README.md)](README.md)

Integración nativa no oficial (HACS) para **UTE Mueve** — la red pública de carga de vehículos eléctricos de UTE en Uruguay — construida sobre la API v2 (`movilidadelectrica.ute.com.uy/api/v2`) y el servidor OAuth2 de UTE (`identityserver.ute.com.uy`).

## Qué ofrece

### Dispositivos y entidades

La integración crea un hub de **Cuenta** más **un dispositivo por cada tarjeta RFID** registrada (con descubrimiento dinámico si agregás nuevas tarjetas más adelante):

- **Hub Cuenta (`UTE Mueve (****XXXX)`):**
  - `binary_sensor` **Carga remota activa**: indica si tenés una sesión de carga remota iniciada desde la app (`/remotecharge/user/{ci}`).
  - `sensor` **Redes habilitadas** *(diagnóstico)*: cantidad y detalle de redes de carga habilitadas (`PUBLIC`, `TAXI`, `DMC`, `ONE`, `ANC`, `EVO`, `MOB`, `UMT`, etc.).
  - *(Solo si la cuenta tiene más de 1 tarjeta RFID)*: totales combinados de energía, costo y % renovable de la cuenta.
- **Un dispositivo por cada tarjeta RFID** (ej. `UTE Mueve Mi Auto`):
  - **Estado de tarjeta** *(diagnóstico)*: estado (`Habilitada`, etc.) con `card_id`, `alias`, `status_date` y `card_use_type_desc`.
  - **Energía hoy / mes / año** (`kWh`, `device_class: energy`, `state_class: total` con `last_reset` en hora `America/Montevideo`, compatible con el **Energy Dashboard**).
  - **Costo hoy / mes / año** (`UYU`, `device_class: monetary`, `state_class: total` con `last_reset` y precio promedio `UYU/kWh` en atributos).
  - **Energía renovable mes / año** (`%`, fracción renovable real de la matriz eléctrica uruguaya en los horarios en que cargaste, con `renewable_kwh` y `total_kwh` en atributos).

### Acciones (Servicios con respuesta)

- **`ute_mueve.get_energy_summary`**: consulta energía (`kWh`), porcentaje renovable (`%` y `kWh`) y costo facturado (`UYU`) para cualquier rango `start_date`..`end_date` y tarjetas opcionales de tu cuenta.
- **`ute_mueve.find_nearest_station`**: resuelve coordenadas GPS (`latitude`, `longitude`) al cargador público UTE más cercano (nombre, red, estado en vivo y distancia en metros) usando el catálogo público cacheado por 6 horas (~275 estaciones en Uruguay).

## Instalación

### Vía HACS (recomendado)

[![Abrí tu instancia de Home Assistant y abrí un repositorio dentro de HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mfbarcelo&repository=ha-ute-mueve&category=integration)

1. En Home Assistant, abrí **HACS → Integraciones → menú (⋮) → Repositorios personalizados**.
2. Agregá `https://github.com/mfbarcelo/ha-ute-mueve` con categoría **Integración**.
3. Buscá **UTE Mueve**, descargalo y reiniciá Home Assistant.

### Instalación manual

Copiá la carpeta `custom_components/ute_mueve` dentro de `/config/custom_components/ute_mueve` y reiniciá Home Assistant.

## Configuración

1. Ir a **Ajustes → Dispositivos y servicios → Añadir integración** y buscar **UTE Mueve**.
2. Ingresar tu **Cédula de Identidad (CI)** uruguaya (con o sin puntos/guión) y tu **contraseña de Mi UTE / UTE Mueve**.
3. Opcionalmente, ajustá el intervalo de actualización en **Configurar** (por defecto `30 min`, rango `10–180 min`) o actualizá tu contraseña proactivamente desde **Reconfigurar**.

## Ejemplos de acciones en automatizaciones

```yaml
action: ute_mueve.get_energy_summary
data:
  start_date: "2026-11-01"
  end_date: "2026-11-30"
response_variable: resumen_ute
```

```yaml
action: ute_mueve.find_nearest_station
data:
  latitude: -34.885144
  longitude: -56.195179
  max_distance_m: 350
response_variable: cargador_cercano
```

## Seguridad y privacidad

- **Sin secrets hardcodeados:** obtiene dinámicamente la configuración OAuth desde `rocme.ute.com.uy` validando estrictamente que el servidor de identidad sea `https://identityserver.ute.com.uy`.
- **Rotación automática de `refresh_token`:** los tokens rotados y la configuración OAuth cacheada se guardan en `.storage` de Home Assistant (sin provocar recargas de la integración) con un *circuit breaker* ante credenciales rechazadas para evitar bloqueos de cuenta Mi UTE.
- **Protección de PII:** CI, contraseñas, tokens y números de cuenta de facturación nunca se exponen en logs, atributos ni diagnósticos. Los códigos RFID (`card_id`, `card_ids`) quedan disponibles localmente en los sensores de tarjeta (para usar en acciones) y se redactan/anonimizan en los diagnósticos descargables. Ver [SECURITY.md](SECURITY.md).

## Limitaciones y resolución de problemas

- **Acumulados vs. listado sesión por sesión:** la API v2 de UTE Mueve devuelve acumulados por rango de fechas (`/station/renewEnergy`) y cargas remotas en curso (`/remotecharge/user/{ci}`), no un listado histórico individual por sesión. Para medir una carga puntual en la calle, podés consultar `ute_mueve.get_energy_summary` antes y después de la sesión y calcular el delta.
- **Límites de consulta (rate limits):** UTE aplica límites por minuto (`HTTP 429`). Mantené el intervalo en `≥15 min` (default `30 min`) y evitá disparar acciones con alta frecuencia.
- **El sensor renovable mensual muestra `unknown`:** es normal cuando todavía llevás `0 kWh` cargados en vía pública durante el mes corriente.
- **¿Necesitás ayuda?** Abrí un issue en [GitHub Issues](https://github.com/mfbarcelo/ha-ute-mueve/issues) adjuntando los diagnósticos descargables de la integración.

## Aviso

Este es un proyecto comunitario no oficial y no está afiliado, avalado ni soportado por UTE (Administración Nacional de Usinas y Trasmisiones Eléctricas).

## Créditos

- Relevamiento de endpoints API v2 y taxonomía de filtros de estaciones basado en [eduair94/ute-mueve](https://github.com/eduair94/ute-mueve).
- Flujo de bootstrap dinámico de UTE IdentityServer documentado por [juanmreyesa/ute-ha-uruguay](https://github.com/juanmreyesa/ute-ha-uruguay).
