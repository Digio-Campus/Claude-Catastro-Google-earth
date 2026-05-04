# 4. Render Blender — PNG alta calidad con Cycles

Genera un render PNG de alta calidad del modelo 3D del Catastro sobre una ortofoto aérea real, usando **Blender Cycles** en modo headless (sin abrir la interfaz gráfica de Blender).

Son dos scripts independientes que se usan en secuencia:
1. `fetch_aerial.py` — descarga la ortofoto del IGN PNOA
2. `render_catastro.py` — monta la escena en Blender y renderiza

---

## Requisitos

### `fetch_aerial.py`
Solo biblioteca estándar de Python — **sin dependencias externas**.

### `render_catastro.py`
Requiere **Blender 3.6+** (probado con Blender 5.0) instalado en el sistema.

| Software | Descarga | Para qué |
|----------|----------|----------|
| **Blender** | [blender.org](https://www.blender.org/download/) | Motor de render Cycles |

> El script se ejecuta con el Python **integrado en Blender**, no con el Python del sistema.

---

## fetch_aerial.py

Descarga una ortofoto aérea de la zona del edificio desde el **servicio WMS del PNOA** (Plan Nacional de Ortofotografía Aérea del IGN).

- **Resolución real:** 25 cm/pixel
- **Fuente:** Instituto Geográfico Nacional (IGN) — gratuito, sin API key
- **Licencia:** CC BY 4.0 — libre para cualquier uso con atribución
- **Sistema de referencia:** ETRS89 (perfectamente alineado con los datos del Catastro)

### Uso

```powershell
python fetch_aerial.py <geojson> [opciones]
```

### Opciones

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `geojson` | ✅ obligatorio | Ruta al `<refcat>.geojson` del extractor |
| `--padding M` | `80` | Metros de contexto alrededor de la parcela (por cada lado) |
| `--size PX` | `4096` | Lado mayor de la imagen en píxeles |
| `--out PATH` | `<geojson_dir>/aerial.jpg` | Ruta de la imagen de salida |

### Ejemplos

```powershell
# Básico (80m contexto, 4096px):
python fetch_aerial.py 4258802XH6045N0002RP.geojson

# Más contexto para vista de barrio:
python fetch_aerial.py parcela.geojson --padding 200 --out barrio.jpg

# Resolución menor para test rápido:
python fetch_aerial.py parcela.geojson --size 1024 --out test.jpg

# Ruta de salida personalizada:
python fetch_aerial.py parcela.geojson --padding 80 --size 4096 --out output/aerial.jpg
```

### Archivos generados

| Archivo | Descripción |
|---------|-------------|
| `aerial.jpg` | Ortofoto JPEG del área del edificio |
| `aerial.json` | Metadatos de georreferenciación (bbox, m/px, dimensiones) — necesario para `render_catastro.py` |

---

## render_catastro.py

Monta y renderiza la escena en Blender Cycles. Debe ejecutarse **con el Python de Blender**, usando el flag `--background` para modo headless.

La escena incluye:
- 🌍 **Plano de ortofoto** georeferenciado (tamaño real en metros)
- 👻 **Shadow Catcher** (plano invisible que recibe las sombras del edificio)
- ☀️ **Sol Nishita** (atmósfera física realista)
- 📷 **Cámara** en uno de tres presets
- 🎨 **Denoiser OIDN** automático (Intel Open Image Denoise)
- 🖥️ **Detección automática de GPU** (OPTIX → CUDA → HIP → METAL → CPU)

### Uso

```powershell
blender --background --python render_catastro.py -- [opciones]
```

> Los argumentos van **después del `--`** para que Blender los pase al script Python.

### Opciones obligatorias

| Opción | Descripción |
|--------|-------------|
| `--glb PATH` | GLB del edificio generado por `catastro_extractor.py` |
| `--aerial PATH` | Ortofoto JPEG generada por `fetch_aerial.py` |
| `--geojson PATH` | GeoJSON de la parcela generado por `catastro_extractor.py` |

### Opciones de render

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--out PATH` | `render.png` junto al GLB | Ruta de salida del PNG |
| `--resolution WxH` | `3840x2160` | Resolución (4K por defecto) |
| `--samples N` | `128` | Samples de Cycles (más = más calidad, más lento) |
| `--device TYPE` | `auto` | `CUDA`, `OPTIX`, `HIP`, `METAL`, `CPU` o `auto` |

### Opciones de cámara

| Opción | Por defecto | Opciones | Descripción |
|--------|-------------|----------|-------------|
| `--camera MODE` | `perspective` | `overhead`, `perspective`, `street` | Preset de cámara |

| Preset | Descripción |
|--------|-------------|
| `overhead` | Cenital, vista desde arriba. Cámara ortográfica. Ideal para planos. |
| `perspective` | Vista 3/4 desde el SW a ~40° de inclinación. Clásico de visualización arquitectónica. |
| `street` | Nivel de calle desde el Sur, mirando la fachada principal. Perspectiva humana. |

### Opciones de iluminación

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--sun-angle DEG` | `45` | Elevación del sol en grados (0=horizonte, 90=cénit) |
| `--sun-azimuth DEG` | `180` | Acimut del sol en grados desde el Norte (0=N, 90=E, 180=S, 270=O) |

### Ejemplos

```powershell
# Test rápido (32 samples, 1080p, ~1 minuto con GPU):
blender --background --python render_catastro.py -- ^
    --glb building.glb ^
    --aerial aerial.jpg ^
    --geojson 4258802XH6045N0002RP.geojson ^
    --resolution 1920x1080 --samples 32 --out test.png

# Render final 4K (256 samples, ~10-20 min con GPU):
blender --background --python render_catastro.py -- ^
    --glb building.glb ^
    --aerial aerial.jpg ^
    --geojson 4258802XH6045N0002RP.geojson ^
    --resolution 3840x2160 --samples 256 --out final.png

# Vista cenital (para documentación técnica y planos):
blender --background --python render_catastro.py -- ^
    --glb building.glb ^
    --aerial aerial.jpg ^
    --geojson parcela.geojson ^
    --camera overhead --out overhead.png

# Vista a pie de calle, mañana temprano (sol bajo desde el Este):
blender --background --python render_catastro.py -- ^
    --glb building.glb ^
    --aerial aerial.jpg ^
    --geojson parcela.geojson ^
    --camera street --sun-angle 20 --sun-azimuth 90 --out street.png

# Forzar CPU (sin GPU):
blender --background --python render_catastro.py -- ^
    --glb building.glb --aerial aerial.jpg --geojson parcela.geojson ^
    --device CPU --samples 64 --out cpu_render.png
```

---

## Pipeline completo del paso 4

```powershell
# Paso 4a: Descargar ortofoto del IGN (gratis, sin registro)
python fetch_aerial.py 4258802XH6045N0002RP.geojson ^
    --padding 80 --size 4096 --out output/aerial.jpg

# Paso 4b: Render Cycles (ajusta --samples según tiempo disponible)
blender --background --python render_catastro.py -- ^
    --glb output/4258802XH6045N0002RP.glb ^
    --aerial output/aerial.jpg ^
    --geojson output/4258802XH6045N0002RP.geojson ^
    --resolution 3840x2160 --samples 256 ^
    --camera perspective ^
    --out output/render_final.png
```

---

## Tiempos de render orientativos

| Configuración | Samples | Tiempo aprox. |
|---------------|---------|----------------|
| Test rápido | 32 | 1-3 min (GPU) |
| Calidad media | 128 | 5-10 min (GPU) |
| Calidad alta | 256 | 15-30 min (GPU) |
| Sin GPU (CPU) | 64 | 20-60 min |

Los tiempos dependen de la GPU, la complejidad del modelo (número de habitaciones LOD3) y la resolución.

---

## Localización de Blender

Si `blender` no está en el PATH del sistema:

```powershell
# Windows (ruta típica):
"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe" ^
    --background --python render_catastro.py -- [opciones]

# macOS:
/Applications/Blender.app/Contents/MacOS/Blender ^
    --background --python render_catastro.py -- [opciones]

# Linux:
/usr/bin/blender --background --python render_catastro.py -- [opciones]
# o si está instalado en /opt:
/opt/blender/blender --background --python render_catastro.py -- [opciones]
```

---

## Archivos del proyecto

| Archivo | Descripción |
|---------|-------------|
| `fetch_aerial.py` | Descarga ortofoto PNOA del IGN WMS |
| `render_catastro.py` | Script Blender headless — monta escena y renderiza |
