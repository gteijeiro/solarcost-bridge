# SolarCost Bridge

Bridge en Python para:

- autenticarse contra SolarAssistant,
- consultar los contadores en kWh de la API oficial `GET /api/v1/metrics`,
- mantener un estado actualizado y persistido,
- publicar ese estado por HTTP para que otra aplicacion lo consulte.

## Estructura

- `src/sa_totals_bridge`: codigo fuente
- `requirements.txt`: dependencias
- `data/`: base SQLite local generada en ejecucion

## Instalacion

```bash
sudo apt update
sudo apt install -y python3-full python3-venv
sudo mkdir -p /opt/solarcost/bridge
sudo chown -R "$USER":"$USER" /opt/solarcost/bridge
cd /opt/solarcost/bridge
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install solarcost-bridge
sudo "$(command -v sa_bridge)" init
```

El comando recomendado es `sa_bridge`. Los comandos anteriores `sa-bridge` y `sa-totals-bridge` siguen funcionando por compatibilidad.

Si prefieres mantener el comando anterior, tambien funciona:

```bash
sudo "$(command -v sa-totals-bridge)" init
```

Si Solar Assistant corre en la misma maquina que el bridge, el asistente propone por defecto `http://127.0.0.1`.

## Desinstalacion

`pip uninstall` solo elimina el paquete instalado dentro del entorno virtual. No borra automaticamente:

- el archivo `solarcost-bridge.env`,
- la base SQLite,
- el directorio de trabajo,
- los unit files de `systemd`,
- ni los servicios habilitados.

Eso es intencional para no perder configuracion o datos sin querer.

Si quieres una desinstalacion conservando configuracion:

```bash
source .venv/bin/activate
python -m pip uninstall solarcost-bridge
```

O con el asistente interactivo:

```bash
sa_bridge uninstall
```

Si quieres tocar un servicio `system`, usa:

```bash
sudo "$(command -v sa_bridge)" uninstall
```

Si quieres una desinstalacion limpia completa:

```bash
sudo systemctl stop solarcost-bridge.service
sudo systemctl disable solarcost-bridge.service
sudo rm -f /etc/systemd/system/solarcost-bridge.service
sudo systemctl daemon-reload

rm -f /ruta/a/solarcost-bridge.env
rm -f /ruta/a/data/solar_assistant_totals.sqlite3
rm -rf /ruta/al/directorio/de/trabajo
```

## Uso diario

Para ver logs del servicio:

```bash
sudo journalctl -u solarcost-bridge.service -f
```

Para reiniciarlo:

```bash
sudo systemctl restart solarcost-bridge.service
```

Si prefieres ejecutarlo manualmente:

```bash
cd /opt/solarcost/bridge
source .venv/bin/activate
sa_bridge run
```

La API queda por defecto en `http://127.0.0.1:8765`.

## Actualizacion

Desde 0.4.0 la captura usa la API REST del dispositivo. Conserva el archivo
`SA_DB_PATH`: el snapshot historico permanece intacto y las nuevas lecturas se
guardan en tablas separadas de la misma SQLite. Para actualizar una instalacion
existente no ejecutes `init` otra vez. Antes del reinicio, configura en el .env
`SA_RESET_PERIOD` con el mismo valor que el dispositivo (`monthly`, `weekly` o
`daily`; predeterminado: `weekly`). El dia se calcula en `SA_TIMEZONE` (nombre
IANA), o en la zona del snapshot anterior o del sistema, en ese orden.

```bash
cd /opt/solarcost/bridge
source .venv/bin/activate
python -m pip install --upgrade solarcost-bridge
sudo systemctl restart solarcost-bridge.service
```

- La primera lectura fija una referencia. Los incrementos posteriores se suman al valor ya capturado del dia; el checkpoint y los incrementos se guardan juntos. El intervalo predeterminado es de 10 segundos (`SA_REFRESH_INTERVAL`).
- El bridge usa muestras desde la actualizacion en adelante. El primer dia y las coberturas incompletas llevan `partial: true`. Los dias enteros sin muestras quedan ausentes. Un corte que atraviesa medianoche no se reparte entre dias; un intervalo normal entre dos lecturas alrededor de medianoche se prorratea por segundos. En el reinicio programado se toma el contador del nuevo ciclo desde cero. No se estiman kWh a partir de potencia.
- Se conservan las rutas HTTP existentes y las unidades de cada campo. Como en el historico anterior, `/totals/monthly/points` agrupa por semana y `/totals/monthly` contiene filas mensuales. Las opciones antiguas de backfill y heartbeat se aceptan para compatibilidad.
- Swagger UI esta en `/docs` y carga assets desde CDN.

## Build y publicacion

Build local:

```bash
python -m pip install --upgrade build
python -m build
```

El repo incluye workflows de GitHub Actions para:

- CI en `push` y `pull_request`,
- publicacion manual a TestPyPI con `workflow_dispatch`,
- publicacion a PyPI al crear un tag `v*`.
