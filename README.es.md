# UTE Mueve para Home Assistant

> [Read in English (README.md)](README.md)

Integración nativa no oficial (HACS) para **UTE Mueve** (red pública de carga de vehículos eléctricos de UTE, Uruguay), construida sobre la API v2 (`movilidadelectrica.ute.com.uy/api/v2`) y el servidor OAuth2 de UTE (`identityserver.ute.com.uy`).

## Qué ofrece

### Dispositivos y entidades

La integración crea un hub de **Cuenta** y **un dispositivo por cada tarjeta RFID** registrada (con descubrimiento dinámico si agregás nuevas tarjetas más adelante):

- **Hub Cuenta (`UTE Mueve (****XXXX)`):**
  - `binary_sensor` **Carga remota activa**: indica si tenés una sesión de carga remota iniciada desde la app (`/remotecharge/user/{ci}`).
  - `sensor` **Redes habilitadas** *(diagnóstico)*: cantidad y detalle de redes habilitadas (`PUBLIC`, `TAXI`, `DMC`, `ONE`, `ANC`, `EVO`, `MOB`, `UMT`, etc.).
  - *(Solo si tenés más de 1 tarjeta RFID)*: totales combinados de energía, costo y % renovable de la cuenta.
- **Un dispositivo por cada tarjeta RFID** (ej. `UTE Mueve Mi Auto`):
  - **Estado de tarjeta** *(diagnóstico)*: estado (`Habilitada`, etc.) y metadatos de la tarjeta.
  - **Energía hoy / mes / año** (`kWh`, `device_class: energy`, `state_class: total` con `last_reset` en hora `America/Montevideo`, compatible con el **Energy Dashboard**).
  - **Costo hoy / mes / año** (`UYU`, `device_class: monetary`, `state_class: total` con `last_reset` y precio promedio `UYU/kWh` en atributos).
  - **Energía renovable mes / año** (`%`, fracción renovable real de la matriz uruguaya en los horarios en que cargaste, con `renewable_kwh` y `total_kwh` en atributos).

### Acciones (Servicios con respuesta)

- **`ute_mueve.get_energy_summary`**: consulta energía (`kWh`), porcentaje renovable y costo facturado (`UYU`) para cualquier rango `start_date`..`end_date` y tarjetas opcionales de tu cuenta.
- **`ute_mueve.find_nearest_station`**: resuelve `latitude`/`longitude` al cargador público UTE más cercano (nombre, red, estado y distancia en metros) usando el catálogo público cacheado por 6 horas (~275 estaciones en Uruguay).

## Instalación

### Vía HACS (recomendado)
1. En Home Assistant, abrí **HACS → Integraciones → menú (⋮) → Repositorios personalizados**.
2. Agregá `https://github.com/mfbarcelo/ha-ute-mueve` con categoría **Integración**.
3. Buscá **UTE Mueve**, descargalo y reiniciá Home Assistant.

### Instalación manual
Copiá la carpeta `custom_components/ute_mueve` dentro de `/config/custom_components/ute_mueve` y reiniciá Home Assistant.

## Configuración

1. Ir a **Ajustes → Dispositivos y servicios → Añadir integración** y buscar **UTE Mueve**.
2. Ingresar tu **CI uruguaya** (con o sin puntos/guión) y tu **contraseña de Mi UTE / UTE Mueve**.
3. En **Configurar** podés ajustar el intervalo de actualización (por defecto `30 min`, mínimo `10 min`, máximo `180 min`), y en **Reconfigurar** podés actualizar la contraseña antes de que expire.

## Seguridad y limitaciones

- **Sin secrets hardcodeados:** obtiene dinámicamente la configuración OAuth desde `rocme.ute.com.uy` validando estrictamente que el servidor de identidad sea `https://identityserver.ute.com.uy`.
- **Persistencia segura de `refresh_token`:** se guarda en `.storage` sin provocar recargas de la integración y con *circuit breaker* ante credenciales rechazadas para evitar bloqueos de cuenta Mi UTE.
- **Acumulados vs. listado sesión por sesión:** la API v2 de UTE expone acumulados por rango de fechas (`/station/renewEnergy`) y carga remota en curso (`/remotecharge/user/{ci}`), no un listado histórico individual de sesiones.
- **Sensor renovable mensual en `unknown`:** es normal mientras lleves `0 kWh` cargados en vía pública durante el mes corriente.

## Aviso

Proyecto comunitario no oficial, sin afiliación ni respaldo de UTE.
