# Catastro 3D Building Extractor

Extract 3D building models from the Spanish National Cadastre (Catastro) directly from the Visor3D online tool. Downloads detailed building geometry with floor-by-floor data, calculates building orientation (with solar scoring), and exports to multiple formats.

**One command:**
```bash
python catastro_extractor.py 4258802XH6045N0002RP
```

## Features

✅ **No CORS issues** — Uses headless Chromium (Node.js Playwright) for browser automation  
✅ **No authentication** — CAPTCHA token is embedded in the page  
✅ **LOD3 + LOD1** — Detailed room-by-room models, with automatic fallback to building footprints  
✅ **Building orientation** — Calculates main facade direction with solar gain scoring  
✅ **Distinction: urban vs rustic** — Different interpretation for buildings vs land parcels  
✅ **Multiple formats** — GeoJSON, KML (Google Earth), OBJ+MTL (3D editing), glTF (web/AR)  
✅ **Zero external dependencies** — Only `simplekml` for Python; Playwright downloads on first run  

## Quick Start

### Prerequisites

- **Python 3.7+** — [python.org](https://www.python.org/downloads/)
- **Node.js 14+** — [nodejs.org](https://nodejs.org/)

### Installation (First Run)

```bash
# Clone or download this directory
cd catastro_extractor

# Install Python dependencies
pip install -r requirements.txt

# Install Node.js dependencies (downloads Playwright + Chromium ~120 MB)
npm install
npx playwright install chromium
```

### Usage

```bash
# Single building
python catastro_extractor.py 4258802XH6045N0002RP

# With custom output directory
python catastro_extractor.py 9872023VH5797S0001WX ./my_output

# Batch processing
for refcat in 4258802XH6045N0002RP 9872023VH5797S0001WX 19403A005013900000KG; do
    python catastro_extractor.py $refcat
done
```

## Output Files

Each run generates files in the output directory:

| File | Format | Use Case |
|------|--------|----------|
| `<refcat>.geojson` | GeoJSON | GIS analysis (QGIS, ArcGIS, PostGIS) |
| `<refcat>.kml` | KML | Google Earth (with orientation line) |
| `building.obj` | OBJ mesh | 3D editing (Blender, SketchUp, Maya, 3DS Max) |
| `building.mtl` | OBJ materials | Material definitions for OBJ |
| `<refcat>.glb` | glTF binary | Web 3D, AR, game engines (Three.js, Babylon.js, Unity) |

## Building Orientation

The script calculates building orientation differently for **urban buildings** vs **rustic (agricultural) parcels**:

### Urban Building
- Cadastral polygon **IS the building footprint**
- Orientation = main facade direction (perpendicular to longest edge)
- **Fixed** — cannot be changed
- Outputs: facade direction, cardinal (N/S/E/W), solar score

### Rustic/Agricultural Parcel
- Cadastral polygon is the **LAND BOUNDARY**, not a building
- Orientation = parcel axis + deviation from ideal South-facing
- **Flexible** — the future building can be rotated within the plot
- Outputs: parcel axis, solar score, design recommendation for optimal placement

→ See `ORIENTATION_DISTINCTION.md` for detailed explanation with examples.

## How It Works

```
1. Python checks for Node.js + Playwright
   (auto-installs Playwright on first run)

2. Python launches: node catastro_browser.js <refcat>
   
3. Browser (headless Chromium) navigates to Catastro Visor3D
   - Extracts edificio3D_geojson from page JavaScript (LOD3 detailed)
   - If no LOD3 model: calls getBuildings endpoint for LOD1 footprint
   - No proxies needed — real browser session
   
4. Browser returns JSON via stdout
   
5. Python processes:
   - Parses GeoJSON features
   - Calculates orientation (urban vs rustic)
   - Computes solar scores
   
6. Python exports to 5 formats
   - KML includes orientation line (red=facade, orange=parcel axis)
```

## Examples

### Example 1: Urban Building (Detailed Model)

```bash
$ python catastro_extractor.py 4258802XH6045N0002RP

Reference : 4258802XH6045N0002RP
Output    : /current/directory

Step 1: Checking dependencies...
  ✓ Node.js v22.22.2
  ✓ Playwright installed

Step 2: Extracting building data from Catastro...
  ✓ LOD3 (detailed) — 60 rooms

Step 3: Calculating orientation...
  ✓ Urban Building
    Facade : East (88.3°)
    Solar  : 45/100 — Acceptable — ≤60° from South

Step 4: Exporting...
  ✓ GeoJSON : 4258802XH6045N0002RP.geojson
  ✓ KML     : 4258802XH6045N0002RP.kml
  ✓ OBJ     : building.obj
  ✓ MTL     : building.mtl
  ✓ glTF    : 4258802XH6045N0002RP.glb

=======================================================================
  ✓ SUCCESS
=======================================================================
  Refcat  : 4258802XH6045N0002RP
  Address : C/ TOMÁS MAESTRE 1 · Murcia
  Model   : LOD3 — 60 features
  Type    : Urban Building
  Facade  : East (88.3°)  |  Solar 45/100
  Files   : /current/directory
```

### Example 2: Rustic Parcel (Fallback LOD1)

```bash
$ python catastro_extractor.py 19403A005013900000KG

Step 2: Extracting building data from Catastro...
  ✓ LOD1 (footprint extruded) — 5 building blocks

Step 3: Calculating orientation...
  ✓ Rustic/Agricultural Parcel
    Axis   : 47.2°
    ΔSouth : 132.8°
    Solar  : 15/100 — Very poor — facing North
    Note   : ❌ Parcel axis is 133° off South. The building should be 
             rotated independently of the boundary. Consider roof 
             overhangs and cross-ventilation.
```

## File Formats in Detail

### GeoJSON
Standard GIS format with one Feature per floor/building-part.

Properties per feature:
- `Planta` — floor number (0=ground, -1=basement, 1+=upper)
- `NomPlanta` — floor name (e.g., "PLANTA 00", "SOTANO 1")
- `Uso` — use code (V=residential, C=commercial, O=office, etc.)
- `Superficie` — floor area in m²

### KML (Google Earth)
Two layers:
1. **Building Geometry** — colored polygons (one per floor)
2. **Orientation** — directional line from centroid
   - **Red line** (urban) — main facade direction
   - **Orange line** (rustic) — parcel axis

Import into Google Earth to visualize with 3D terrain.

### OBJ + MTL (3D Editing)
Triangulated mesh with:
- One vertex group per floor
- Z-extrusion = 3 meters per floor (configurable)
- Materials colored by use code
- Compatible with all major 3D tools

Open `building.obj` in Blender, SketchUp, Maya, etc. The `.mtl` file defines colors.

### glTF/GLB (Web & AR)
Binary glTF 2.0 format for:
- Web visualization (Three.js, Babylon.js)
- AR applications (AR.js, WebAR)
- Game engines (Unity, Godot import via plugins)
- Mobile AR (uses `<model-viewer>` tag in HTML)

## Troubleshooting

### "Node.js not found"
Install from [nodejs.org](https://nodejs.org/). Make sure `node` and `npm` are in your PATH.

```bash
node --version   # Should show v14.0.0 or higher
npm --version
```

### "Playwright installation failed"
This happens on the first run when it downloads Chromium (~120 MB). 

Make sure you have internet access and run:
```bash
npx playwright install chromium
```

If you're behind a proxy, configure it:
```bash
npm config set https-proxy https://proxy.company.com:8080
npx playwright install chromium
```

### "Browser timed out after 90 seconds"
The Catastro server was slow to respond. Try again — usually succeeds on retry.

For very slow connections, edit `catastro_extractor.py`:
```python
BROWSER_TIMEOUT = 180  # increase from 90 to 180 seconds
```

### Building not found
Verify the cadastral reference is correct (14 characters):
```bash
# ✓ Correct format
python catastro_extractor.py 4258802XH6045N0002RP

# ✗ Wrong (only 13 chars)
python catastro_extractor.py 425880XH6045N0002RP
```

## Configuration

Edit `catastro_extractor.py` to customize:

```python
# Meters per floor (default: 3.0)
EXTRUSION_HEIGHT = 3.0

# Timeout for browser automation (default: 90 seconds)
BROWSER_TIMEOUT = 90

# Colors for use codes
USE_COLORS = {
    'V': (232, 160, 174),  # Residential (vivienda)
    'C': (232, 134, 46),   # Commercial (comercial)
    # ... see full list in script
}
```

## Performance

Typical extraction time per building:
- **LOD3 (detailed):** 15–30 seconds
- **LOD1 (fallback):** 20–40 seconds

Time breakdown:
- Browser launch: 3–5s
- Page navigation + JS extraction: 8–15s
- Data processing + export: 2–5s
- Network delays: variable

## Architecture

- **`catastro_extractor.py`** — Main orchestrator (Python 3.7+)
  - Dependency checks
  - Subprocess management
  - Geometry processing
  - Format exports

- **`catastro_browser.js`** — Browser automation (Node.js)
  - Playwright headless Chromium
  - Page navigation
  - JavaScript variable extraction
  - LOD1 fallback via GML parsing

- **`package.json`** — Node.js dependencies
  - Playwright (headless browser)
  - Chromium browser binary

## Dependencies

### Python (pip)
- `simplekml` ≥1.3.0 — KML export

### Node.js (npm)
- `playwright` ≥1.44.0 — Headless browser automation

Both are installed automatically on first run.

## Data Sources

- **LOD3 (detailed):** Catastro Visor3D `edificio3D_geojson` variable (embedded in page)
- **LOD1 (fallback):** Catastro INSPIRE WFS via `getBuildings` endpoint (GML parsing)
- **Coordinates:** EPSG:4326 (WGS84) for exports; EPSG:3857 internally

## Credits

Built from reverse-engineering the Spanish Cadastre (Catastro) Visor3D interface:
- [Catastro](https://www.catastro.hacienda.gob.es)
- [Visor3D](https://www1.sedecatastro.gob.es/Cartografia/FXCC/Visor3D.aspx)
- INSPIRE WFS specification

## License

MIT License — Use freely for research, education, or commercial projects.

## Related Documents

- `ORIENTATION_DISTINCTION.md` — Urban vs rustic parcel orientation (detailed explanation)
- `requirements.txt` — Python dependencies
- `package.json` — Node.js dependencies

---

**Questions or issues?** Check `ORIENTATION_DISTINCTION.md` for building orientation logic, or review example output above.
