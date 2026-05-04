# 3. Render Video — Google Earth Pro → MP4 automático

Automatiza la grabación de un vídeo del tour orbital del KMZ usando **Google Earth Pro** + **OBS Studio**, sin que el usuario tenga que pulsar nada. El script lanza GE Pro, espera a que cargue el modelo 3D, inicia OBS, reproduce el tour, para la grabación y guarda el `.mp4`.

---

## Requisitos

### Python
| Paquete | Instalación | Para qué |
|---------|-------------|----------|
| `obs-websocket-py` | `pip install obs-websocket-py` | Controlar OBS desde Python |
| `pyautogui` | `pip install pyautogui` | Simular teclado para reproducir el tour en GE |
| `pygetwindow` | `pip install pygetwindow` | Encontrar y maximizar la ventana de GE (solo Windows) |

### Software externo
| Software | Descarga | Para qué |
|----------|----------|----------|
| **Google Earth Pro** | [earth.google.com](https://www.google.com/earth/about/versions/#earth-pro) | Renderizar el modelo 3D |
| **OBS Studio** | [obsproject.com](https://obsproject.com/) | Grabar la pantalla |

---

## Setup inicial (solo una vez)

### 1. Instalar dependencias Python
```powershell
pip install obs-websocket-py pyautogui pygetwindow
```

### 2. Configurar OBS Studio
1. Abre OBS → **Tools → WebSocket Server Settings**
   - ✅ Enable WebSocket server
   - Port: `4455`
   - Establece una contraseña

2. Crea una Scene llamada `"GE Recording"`:
   - Sources → `+` → **Window Capture**
   - Selecciona `Google Earth Pro` en la lista de ventanas
   - Método de captura: **Windows Graphics Capture** (evita la pantalla en blanco)

3. Configura el formato de salida:
   - **Settings → Output → Recording**
   - Format: `MP4`
   - Encoder: `H.264`

> ⚠️ **Pantalla en blanco en OBS:** Google Earth usa GPU para renderizar. Si la captura sale en blanco, cambia el método a **Display Capture** o usa **Windows Graphics Capture** en lugar de Window Capture (XSHM/BitBlt).

### 3. Verificar configuración
```powershell
python render_video.py model.kmz --setup-test --obs-password tupassword
```

Para ver la guía de configuración completa:
```powershell
python render_video.py model.kmz --setup-guide
```

---

## Uso

```powershell
python render_video.py <kmz> [opciones]
```

> El KMZ debe tener un `gx:Tour` incorporado (generado con `--tour` en `catastro_place_model.py`).

### Argumento obligatorio

| Argumento | Descripción |
|-----------|-------------|
| `kmz` | Ruta al KMZ con tour generado por `catastro_place_model.py --tour` |

---

## Opciones

### Tour

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--tour-duration SEC` | `60` | Duración del tour en segundos (debe coincidir con el valor usado en `place_model --tour-duration`) |
| `--tour-buffer SEC` | `8` | Segundos extra de grabación después del tour |

### Google Earth Pro

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--ge-path PATH` | `C:\Program Files\Google\Google Earth Pro\client\googleearth.exe` | Ruta al ejecutable de GE Pro |
| `--ge-wait SEC` | `25` | Segundos de espera para que GE cargue el modelo |

### OBS

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--obs-password PASS` | — | Contraseña del WebSocket de OBS |
| `--obs-host HOST` | `localhost` | Host del WebSocket de OBS |
| `--obs-port PORT` | `4455` | Puerto del WebSocket de OBS |

### Salida

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--out PATH` | directorio de OBS | Ruta del MP4 de salida |

### Utilidades

| Opción | Descripción |
|--------|-------------|
| `--setup-guide` | Muestra instrucciones detalladas de configuración y sale |
| `--setup-test` | Verifica la conexión con OBS y la instalación de GE, luego sale |

---

## Ejemplos

```powershell
# Uso básico (OBS ya configurado y abierto):
python render_video.py 4258802XH6045N0002RP_model.kmz --obs-password tupass

# Con duración de tour y salida personalizada:
python render_video.py 4258802XH6045N0002RP_model.kmz ^
    --tour-duration 60 ^
    --obs-password tupass ^
    --out C:\Videos\edificio_murcia.mp4

# Tour más largo, más tiempo de espera para modelos grandes:
python render_video.py model.kmz ^
    --tour-duration 90 ^
    --ge-wait 40 ^
    --obs-password tupass ^
    --out output.mp4

# GE Pro en ruta personalizada:
python render_video.py model.kmz ^
    --ge-path "D:\Programas\Google Earth Pro\googleearth.exe" ^
    --obs-password tupass

# Verificar setup antes de lanzar:
python render_video.py model.kmz --setup-test --obs-password tupass
```

---

## Pipeline completo

```powershell
# 1. Generar KMZ con tour orbital
python catastro_place_model.py parcela.geojson ^
    --model building.obj ^
    --tour --tour-duration 60 ^
    --out output/

# 2. Grabar el vídeo automáticamente
python render_video.py output/4258802XH6045N0002RP_model.kmz ^
    --tour-duration 60 ^
    --obs-password tupass ^
    --out output/video.mp4
```

---

## Secuencia automática del script

```
1. Conecta con OBS por WebSocket
2. Lanza Google Earth Pro con el KMZ como argumento
3. Espera a que aparezca la ventana de GE (timeout configurable)
4. Maximiza la ventana de GE
5. Espera --ge-wait segundos (carga del modelo 3D)
6. Inicia grabación OBS
7. Envía Space a GE para reproducir el tour
8. Espera --tour-duration + --tour-buffer segundos
9. Para la grabación OBS
10. Mueve el vídeo a --out
11. Cierra Google Earth Pro
```

---

## Adaptación a Linux

Ver `LINUX_SETUP.md` para las diferencias:
- Ejecutable de GE: `/opt/google/earth/pro/googleearth`
- Control de ventanas: `wmctrl` + `xdotool` (en lugar de `pygetwindow` + `pyautogui`)
- Captura OBS: Screen Capture (XSHM) en sesión X11/Xorg

---

## Archivos del proyecto

| Archivo | Descripción |
|---------|-------------|
| `render_video.py` | Script principal |
| `LINUX_SETUP.md` | Guía de adaptación para Linux |
