# Catastro 3D Pipeline

Pipeline completo para extraer edificios del Catastro español, colocarlos en Google Earth y generar renders de alta calidad de forma automática.

---

## Estructura del proyecto

```
project/
│
├── 1. extractor/               ← Extrae el modelo 3D del Catastro
│   ├── catastro_extractor.py
│   ├── catastro_browser.js
│   └── package.json
│
├── 2. place-model/             ← Genera el KMZ para Google Earth
│   └── catastro_place_model.py
│
├── 3. render-video/            ← Graba el tour automáticamente con OBS
│   ├── render_video.py
│   └── LINUX_SETUP.md
│
└── 4. render-blender/          ← Render PNG alta calidad con Blender Cycles
    ├── fetch_aerial.py
    └── render_catastro.py
```

---

## Flujo completo

```powershell
# ── PASO 1: Extraer edificio del Catastro ─────────────────────────────────────
cd "1. extractor"
python catastro_extractor.py 4258802XH6045N0002RP --out ../output

# Genera:
#   output/4258802XH6045N0002RP.geojson
#   output/building.obj + building.mtl
#   output/4258802XH6045N0002RP.glb
#   output/4258802XH6045N0002RP.kml


# ── PASO 2: Colocar en Google Earth ───────────────────────────────────────────
cd "../2. place-model"
python catastro_place_model.py ../output/4258802XH6045N0002RP.geojson ^
    --model ../output/building.obj ^
    --tour --tour-duration 60 ^
    --out ../output

# Genera:
#   output/4258802XH6045N0002RP_model.kmz


# ── PASO 3a: Grabar vídeo automático (Google Earth + OBS) ────────────────────
cd "../3. render-video"
python render_video.py ../output/4258802XH6045N0002RP_model.kmz ^
    --tour-duration 60 ^
    --obs-password tupassword ^
    --out ../output/video.mp4

# Genera:
#   output/video.mp4


# ── PASO 4: Render PNG alta calidad (Blender Cycles) ─────────────────────────
cd "../4. render-blender"

# 4a: Descargar ortofoto del IGN (gratis, sin registro)
python fetch_aerial.py ../output/4258802XH6045N0002RP.geojson ^
    --out ../output/aerial.jpg

# 4b: Render
blender --background --python render_catastro.py -- ^
    --glb ../output/4258802XH6045N0002RP.glb ^
    --aerial ../output/aerial.jpg ^
    --geojson ../output/4258802XH6045N0002RP.geojson ^
    --resolution 3840x2160 --samples 256 ^
    --out ../output/render.png

# Genera:
#   output/aerial.jpg + aerial.json
#   output/render.png
```

---

## Setup rápido (primera vez)

```powershell
# ── Paso 1: extractor ──────────────────────────────────────────────────────────
cd "1. extractor"
pip install simplekml
npm install
npx playwright install chromium

# ── Paso 3: render-video ──────────────────────────────────────────────────────
pip install obs-websocket-py pyautogui pygetwindow
# + Instalar OBS Studio: https://obsproject.com/
# + Activar WebSocket en OBS: Tools → WebSocket Server Settings

# ── Paso 4: render-blender ────────────────────────────────────────────────────
# + Instalar Blender: https://www.blender.org/download/
# No hay dependencias Python adicionales (usa el Python de Blender)
```

---

## READMEs por carpeta

Cada carpeta tiene su propio README con instrucciones detalladas, opciones completas y ejemplos:

| Carpeta | README |
|---------|--------|
| `1. extractor/` | `README.md` — Extracción del Catastro, setup Node.js, formatos de salida |
| `2. place-model/` | `README.md` — KMZ, opciones de modelo, tour, offset, PNOA |
| `3. render-video/` | `README.md` — Setup OBS, grabación automática, Linux |
| `4. render-blender/` | `README.md` — Descarga PNOA, render Cycles, presets de cámara |

---

## Dependencias por paso

| Paso | Python | Node.js | Software externo |
|------|--------|---------|-----------------|
| 1. Extractor | `simplekml` | `playwright` + Chromium | — |
| 2. Place Model | — (stdlib) | — | — |
| 3. Render Video | `obs-websocket-py` `pyautogui` `pygetwindow` | — | Google Earth Pro + OBS Studio |
| 4. Render Blender | — (stdlib para fetch) | — | Blender 3.6+ |

---

## Formatos de archivo en el pipeline

```
refcat (ej: 4258802XH6045N0002RP)
    │
    ├─ .geojson   → Parcela catastral georeferenciada (pasos 2 y 4)
    ├─ .glb       → Modelo 3D web/AR (paso 4 → Blender)
    ├─ .obj/.mtl  → Modelo 3D edición (paso 2 → Google Earth)
    ├─ .kml       → Google Earth con orientación
    │
    ├─ _model.kmz → Google Earth Pro (modelo + parcela + tour)
    │
    ├─ aerial.jpg → Ortofoto PNOA IGN (paso 4)
    └─ render.png → Render Cycles final (salida del paso 4)
```
