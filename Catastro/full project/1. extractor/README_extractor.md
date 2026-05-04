# 1. Extractor — Catastro 3D Building Extractor

Extrae el modelo 3D de un edificio directamente del Visor3D del Catastro español a partir de su referencia catastral.

Usa un navegador Chromium headless (Node.js + Playwright) para evitar CORS y autenticación. Calcula la orientación del edificio (fachada principal, puntuación solar) y exporta a múltiples formatos.

---

## Requisitos

### Python
| Paquete | Instalación | Para qué |
|---------|-------------|----------|
| `simplekml` | `pip install simplekml` | Exportar KML para Google Earth |

El resto de dependencias son de la biblioteca estándar de Python (`json`, `math`, `struct`, `subprocess`…).

### Node.js
| Paquete | Instalación | Para qué |
|---------|-------------|----------|
| `playwright` | `npm install` | Navegador Chromium headless |
| Chromium | `npx playwright install chromium` | Browser para extraer datos del Catastro |

### Sistema
- **Python 3.7+**
- **Node.js 14+** — [nodejs.org](https://nodejs.org/)

---

## Setup inicial (solo una vez)

```powershell
cd "1. extractor"

# Instalar dependencia Python
pip install simplekml

# Instalar Playwright + Chromium (~120 MB, puede tardar unos minutos)
npm install
npx playwright install chromium
```

---

## Uso

```powershell
python catastro_extractor.py <refcat> [carpeta_salida]
```

### Argumentos

| Argumento | Obligatorio | Descripción |
|-----------|-------------|-------------|
| `refcat` | ✅ | Referencia catastral (14-20 caracteres) |
| `carpeta_salida` | ❌ | Carpeta de salida (por defecto: carpeta actual) |

### Ejemplos

```powershell
# Edificio urbano en Murcia (LOD3 — modelo detallado por habitaciones)
python catastro_extractor.py 4258802XH6045N0002RP

# Con carpeta de salida personalizada
python catastro_extractor.py 4258802XH6045N0002RP ./output

# Edificio sencillo (LOD1 — huella extruida)
python catastro_extractor.py 9872023VH5797S0001WX ./output

# Parcela rústica (muestra orientación óptima para construcción)
python catastro_extractor.py 19403A005013900000KG ./rustic
```

---

## Archivos generados

Todos en la carpeta de salida:

| Archivo | Formato | Uso |
|---------|---------|-----|
| `<refcat>.geojson` | GeoJSON | GIS (QGIS, ArcGIS). **Necesario para los pasos 2 y 4.** |
| `building.obj` | Wavefront OBJ | Edición 3D (Blender, SketchUp, Maya). **Necesario para el paso 2.** |
| `building.mtl` | OBJ Materials | Materiales y colores por tipo de uso catastral |
| `<refcat>.glb` | glTF binario | Web 3D, AR, motores de juego. **Necesario para el paso 4.** |
| `<refcat>.kml` | KML | Google Earth (con línea de orientación de fachada) |

---

## Funcionamiento interno

```
python catastro_extractor.py <refcat>
    │
    ├─ Verifica Node.js + Playwright (instala si no están)
    │
    └─ node catastro_browser.js <refcat>
            │
            ├─ Chromium headless navega a Catastro Visor3D
            ├─ Extrae edificio3D_geojson del JavaScript de la página (LOD3)
            ├─ Si no hay LOD3 → llama getBuildings para huella LOD1
            └─ Devuelve JSON por stdout
    │
    ├─ Calcula orientación (urbano vs rústico, puntuación solar)
    └─ Exporta: GeoJSON · KML · OBJ+MTL · GLB
```

---

## Archivos del proyecto

| Archivo | Descripción |
|---------|-------------|
| `catastro_extractor.py` | Script principal — punto de entrada |
| `catastro_browser.js` | Automatización del navegador (llamado internamente) |
| `package.json` | Dependencias Node.js |
