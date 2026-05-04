#!/usr/bin/env python3
"""
catastro_extractor.py
=====================
Extract 3D building models from the Spanish National Cadastre (Catastro).

Single command:
    python catastro_extractor.py <refcat> [output_dir]

Examples:
    python catastro_extractor.py 4258802XH6045N0002RP
    python catastro_extractor.py 9872023VH5797S0001WX ./output
    python catastro_extractor.py 19403A005013900000KG ./rustic_test

How it works:
    1. Python checks Node.js + Playwright are installed (auto-installs if not)
    2. Python runs catastro_browser.js via subprocess (Node.js + headless Chromium)
    3. The browser navigates to Catastro Visor3D and extracts building data
       directly from the page JS — no CORS, no proxies, no authentication
    4. Python receives JSON via stdout, calculates building orientation, exports

Outputs (in output_dir):
    <refcat>.geojson   GIS analysis (QGIS, ArcGIS)
    <refcat>.kml       Google Earth (with orientation line)
    building.obj       3D editing (Blender, SketchUp, Maya)
    building.mtl       Materials for OBJ
    <refcat>.glb       Web 3D / AR / game engines
"""

import json
import math
import sys
import os
import re
import struct
import subprocess
import shutil
from pathlib import Path


# ============================================================================
# CONFIGURATION
# ============================================================================

EXTRUSION_HEIGHT = 3.0   # metres per floor
BROWSER_TIMEOUT  = 90    # seconds to wait for the Node.js browser script

# This script's own directory — Node.js files live here
SCRIPT_DIR = Path(__file__).parent.resolve()

USE_COLORS = {
    'V':   (232, 160, 174),
    'C':   (232, 134,  46),
    'O':   ( 74, 170, 120),
    'I':   (100, 130, 160),
    'G':   (255, 215,   0),
    'E':   (173, 216, 230),
    'K':   (152, 251, 152),
    'P':   (210, 180, 140),
    'R':   (218, 112, 214),
    'T':   (255,  20, 147),
    'A':   (169, 169, 169),
    'J':   (173, 255,  47),
    'COM': (200, 200, 200),
    'PTO': (240, 240, 240),
    'TZA': (240, 230, 200),
    'AAP': (160, 160, 184),
    'AAL': (152, 152, 152),
    'CCE': (255, 200,   0),
}
DEFAULT_COLOR = (180, 180, 180)


# ============================================================================
# DEPENDENCY MANAGEMENT
# ============================================================================

def check_node():
    """Check Node.js is installed and return its path."""
    node = shutil.which('node') or shutil.which('node.exe')
    if not node:
        print("ERROR: Node.js not found.")
        print("  Install from: https://nodejs.org/  (LTS version)")
        sys.exit(1)
    
    result = subprocess.run([node, '--version'], capture_output=True, text=True)
    version = result.stdout.strip()
    print(f"  ✓ Node.js {version}")
    return node


def ensure_playwright(node_bin):
    """
    Install Playwright and Chromium if not already present.
    Runs: npm install  →  npx playwright install chromium
    """
    node_modules = SCRIPT_DIR / 'node_modules' / 'playwright'
    
    if not node_modules.exists():
        print("  Installing Playwright (first run only — ~120 MB)...")
        
        npm = shutil.which('npm') or shutil.which('npm.cmd')
        if not npm:
            print("ERROR: npm not found. Install Node.js from https://nodejs.org/")
            sys.exit(1)
        
        result = subprocess.run(
            [npm, 'install'],
            cwd=SCRIPT_DIR,
            capture_output=True, text=True
        )
        if result.returncode != 0:
            print(f"ERROR: npm install failed:\n{result.stderr}")
            sys.exit(1)
        print("  ✓ Playwright installed")
    
    # Check if Chromium browser binary exists
    npx = shutil.which('npx') or shutil.which('npx.cmd')
    if npx:
        chromium_check = subprocess.run(
            [npx, 'playwright', 'install', 'chromium', '--dry-run'],
            cwd=SCRIPT_DIR, capture_output=True, text=True
        )
        if 'chromium' in chromium_check.stdout.lower() and 'already' not in chromium_check.stdout.lower():
            print("  Installing Chromium browser...")
            subprocess.run(
                [npx, 'playwright', 'install', 'chromium'],
                cwd=SCRIPT_DIR, capture_output=True, text=True
            )
    else:
        # Fallback: run via node directly
        subprocess.run(
            [node_bin, SCRIPT_DIR / 'node_modules' / '.bin' / 'playwright', 'install', 'chromium'],
            cwd=SCRIPT_DIR, capture_output=True, text=True
        )


# ============================================================================
# BROWSER EXTRACTION (delegates to Node.js)
# ============================================================================

def extract_via_browser(refcat, node_bin):
    """
    Launch catastro_browser.js (Node.js + Playwright headless Chromium).
    Returns parsed JSON dict from the browser script.
    """
    browser_script = SCRIPT_DIR / 'catastro_browser.js'
    if not browser_script.exists():
        print(f"ERROR: {browser_script} not found.")
        print("  Make sure catastro_browser.js is in the same folder as catastro_extractor.py")
        sys.exit(1)
    
    print(f"  Launching headless browser (Node.js + Chromium)...")
    
    result = subprocess.run(
        [node_bin, str(browser_script), refcat],
        capture_output=True,
        text=True,
        timeout=BROWSER_TIMEOUT,
        cwd=SCRIPT_DIR,
    )
    
    # Node.js debug messages go to stderr — show them in verbose mode
    if result.stderr.strip():
        for line in result.stderr.strip().splitlines():
            print(f"    [browser] {line}")
    
    if not result.stdout.strip():
        raise RuntimeError(
            "Node.js script produced no output.\n"
            f"  Exit code: {result.returncode}\n"
            f"  stderr: {result.stderr[:500]}"
        )
    
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"Node.js output is not valid JSON: {e}\n"
            f"  stdout: {result.stdout[:500]}"
        )
    
    if not payload.get('success'):
        raise RuntimeError(f"Browser extraction failed: {payload.get('error', 'unknown error')}")
    
    return payload


# ============================================================================
# ORIENTATION CALCULATION
# ============================================================================

def is_rustic_parcel(refcat):
    """
    Rustic (agricultural) parcels have 'A' at position 5 of the refcat.
    
      '19403A005013900000KG' → True  (land parcel, polygon = land boundary)
      '4258802XH6045N0002RP' → False (urban building, polygon = footprint)
    
    DISTINCTION:
      Urban  → orientation = main facade direction (fixed, perpendicular to longest edge)
      Rustic → orientation = parcel axis + solar deviation + design recommendation
               (the BUILDING can be rotated freely within the plot)
    """
    return len(refcat) >= 6 and refcat[5].upper() == 'A'


def compass_bearing(p1, p2):
    """
    Compass bearing (0°=N, clockwise) of the vector p1 → p2.
    p1, p2: (lon, lat) in decimal degrees.
    """
    dlon = p2[0] - p1[0]
    dlat = p2[1] - p1[1]
    return math.degrees(math.atan2(dlon, dlat)) % 360


def cardinal_direction(bearing):
    """Map bearing (0-360°) to 16-point compass name."""
    labels = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE',
              'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
    return labels[round(bearing / 22.5) % 16]


def solar_score_and_label(azimuth_deg):
    """
    Solar gain score for Spain (Northern Hemisphere).
    Ideal = South (180°). Returns (score 0–100, label).
    """
    diff = abs(((azimuth_deg - 180) + 180) % 360 - 180)
    score = round(100 * (1 - diff / 180), 1)
    if   diff <= 15: label = "Excellent — ≤15° from South"
    elif diff <= 30: label = "Good — ≤30° from South"
    elif diff <= 60: label = "Acceptable — ≤60° from South"
    elif diff <= 90: label = "Poor — facing East or West"
    else:            label = "Very poor — facing North"
    return score, label


def calculate_orientation(geojson, refcat):
    """
    Calculate building orientation.
    
    Urban  → longest polygon edge → facade = perpendicular (+90°)
    Rustic → longest polygon edge = parcel axis;
             report deviation from South + design recommendation.
    
    Returns a rich dict consumed by exports and CLI output.
    """
    segments = []
    for feature in geojson.get('features', []):
        ring = feature.get('geometry', {}).get('coordinates', [[]])[0]
        for i in range(len(ring) - 1):
            p1, p2 = tuple(ring[i]), tuple(ring[i + 1])
            if p1 != p2:
                segments.append((p1, p2))
    
    if not segments:
        return {'type': 'error', 'reason': 'No polygon geometry found'}
    
    longest = max(segments, key=lambda s: math.dist(s[0], s[1]))
    edge_b  = compass_bearing(longest[0], longest[1])
    
    rustic = is_rustic_parcel(refcat)
    
    if not rustic:
        # ── Urban building ────────────────────────────────────────────────────
        # Polygon IS the building.  Facade ⊥ longest edge.
        facade_b = (edge_b + 90) % 360
        solar_score, solar_label = solar_score_and_label(facade_b)
        return {
            'type':          'urban_building',
            'parcel_type':   'Urban Building',
            'edge_bearing':  round(edge_b, 1),
            'facade_bearing': round(facade_b, 1),
            'cardinal':      cardinal_direction(facade_b),
            'solar_score':   solar_score,
            'solar_label':   solar_label,
        }
    else:
        # ── Rustic / land parcel ──────────────────────────────────────────────
        # Polygon is a LAND BOUNDARY.
        # "Parcel orientation" ≠ "building orientation".
        # Building can be rotated within plot to maximise solar gain.
        parcel_az     = round((edge_b + 90) % 360, 1)
        south_dev     = abs(((parcel_az - 180) + 180) % 360 - 180)
        solar_score, solar_label = solar_score_and_label(parcel_az)
        
        if south_dev <= 20:
            rec = (
                "✅ Parcel axis is well-oriented. Align the building parallel "
                "to the longest boundary edge to maximise winter solar gain."
            )
        elif south_dev <= 45:
            rec = (
                f"⚠️  Parcel axis is {south_dev:.0f}° off South. Rotate the building "
                "floor plan within the plot to approach South-facing. "
                "Check local planning rules."
            )
        else:
            rec = (
                f"❌ Parcel axis is {south_dev:.0f}° off South. The building should "
                "be rotated independently of the boundary. Consider roof overhangs "
                "and cross-ventilation."
            )
        
        return {
            'type':           'rustic_parcel',
            'parcel_type':    'Rustic/Agricultural Land Parcel',
            'edge_bearing':   round(edge_b, 1),
            'parcel_azimuth': parcel_az,
            'south_deviation': round(south_dev, 1),
            'solar_score':    solar_score,
            'solar_label':    solar_label,
            'recommendation': rec,
        }


# ============================================================================
# EXPORT FUNCTIONS
# ============================================================================

def export_geojson(geojson, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(geojson, f, indent=2, ensure_ascii=False)
    print(f"  ✓ GeoJSON : {path}")


def export_kml(geojson, orientation, refcat, path):
    # Add user site-packages so pip-installed packages work with Blender's Python
    import site, os
    for _p in ([site.getusersitepackages()] + [
        os.path.join(os.environ.get('APPDATA', ''), 'Python', _v, 'site-packages')
        for _v in ['Python311', 'Python312', 'Python310', 'Python39']
    ]):
        if _p and os.path.isdir(_p) and _p not in sys.path:
            sys.path.insert(0, _p)

    try:
        import simplekml
    except ImportError:
        print("  ⚠ KML skipped — run: pip install simplekml")
        return
    
    kml    = simplekml.Kml()
    folder = kml.newdocument(name=refcat).newfolder(name=refcat)
    
    # Building geometry
    geom_folder = folder.newfolder(name="Building Geometry")
    for i, feature in enumerate(geojson.get('features', [])):
        geom = feature.get('geometry', {})
        if geom.get('type') == 'Polygon':
            use  = feature['properties'].get('Uso', '')
            rgb  = USE_COLORS.get(use, DEFAULT_COLOR)
            pol  = geom_folder.newpolygon(
                name            = feature['properties'].get('NomPlanta', f'Floor {i}'),
                outerboundaryis = geom['coordinates'][0],
            )
            pol.style.polystyle.color    = simplekml.Color.rgb(*rgb, 150)
            pol.style.linestyle.color    = simplekml.Color.rgb(100, 100, 100, 200)
    
    # Orientation line
    bbox = geojson.get('bbox')
    if bbox:
        cx = (bbox[0] + bbox[2]) / 2
        cy = (bbox[1] + bbox[3]) / 2
        
        if orientation['type'] == 'urban_building':
            bearing   = orientation['facade_bearing']
            line_name = f"Main Facade: {orientation['cardinal']} ({bearing:.1f}°)"
            line_rgb  = (255, 0, 0)
        else:
            bearing   = orientation['parcel_azimuth']
            line_name = f"Parcel Axis: {bearing:.1f}° ({orientation['south_deviation']:.1f}° from South)"
            line_rgb  = (255, 140, 0)
        
        d          = 50 / (6_371_000)
        b_rad      = math.radians(bearing)
        lat_rad    = math.radians(cy)
        lon_rad    = math.radians(cx)
        dest_lat   = math.asin(
            math.sin(lat_rad) * math.cos(d) +
            math.cos(lat_rad) * math.sin(d) * math.cos(b_rad)
        )
        dest_lon   = lon_rad + math.atan2(
            math.sin(b_rad) * math.sin(d) * math.cos(lat_rad),
            math.cos(d) - math.sin(lat_rad) * math.sin(dest_lat)
        )
        
        ori_folder = folder.newfolder(name="Orientation")
        line = ori_folder.newlinestring(
            name   = line_name,
            coords = [(cx, cy), (math.degrees(dest_lon), math.degrees(dest_lat))],
        )
        line.style.linestyle.color = simplekml.Color.rgb(*line_rgb, 255)
        line.style.linestyle.width = 3
    
    kml.save(str(path))
    print(f"  ✓ KML     : {path}")


def building_origin(geojson):
    """Return (cx, cy) centroid from geojson bbox, or from first vertex."""
    bbox = geojson.get('bbox')
    if bbox and len(bbox) >= 4:
        return (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    for f in geojson.get('features', []):
        ring = f.get('geometry', {}).get('coordinates', [[]])[0]
        if ring:
            return ring[0][0], ring[0][1]
    return 0.0, 0.0


def lonlat_to_xy(lon, lat, cx, cy, lon_to_m, lat_to_m):
    """
    Convert lon/lat to local 2D metres relative to centroid (cx, cy).
    Uses the same constants as Three.js in the HTML tool:
      lon_to_m = 111319 * cos(cy_rad)
      lat_to_m = 110574
    Returns (x_east, y_north) in metres.
    """
    return (lon - cx) * lon_to_m, (lat - cy) * lat_to_m


# ── Polygon triangulation (ear-clipping) ────────────────────────────────────

def _signed_area_2d(pts):
    """Signed area of a 2D polygon (positive = CCW winding)."""
    n, s = len(pts), 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s * 0.5


def _is_convex_vertex(prev, curr, nxt, winding):
    """Return True if curr is a convex (ear-eligible) vertex given polygon winding."""
    cross = ((curr[0] - prev[0]) * (nxt[1] - prev[1]) -
             (curr[1] - prev[1]) * (nxt[0] - prev[0]))
    return (cross * winding) >= 0


def _point_in_triangle(p, a, b, c):
    """Return True if point p is strictly inside triangle abc."""
    def sign(px, py, ax, ay, bx, by):
        return (px - bx) * (ay - by) - (ax - bx) * (py - by)
    d1 = sign(p[0], p[1], a[0], a[1], b[0], b[1])
    d2 = sign(p[0], p[1], b[0], b[1], c[0], c[1])
    d3 = sign(p[0], p[1], c[0], c[1], a[0], a[1])
    has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (has_neg and has_pos)


def triangulate_polygon_2d(pts):
    """
    Ear-clipping triangulation of a 2D polygon.
    pts: list of (x, y) tuples (open ring, last ≠ first).
    Returns list of (i, j, k) index triples into pts.
    Works for convex and mildly concave polygons.
    """
    pts = list(pts)
    # Remove closing duplicate if present
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return []
    if n == 3:
        return [(0, 1, 2)]

    area = _signed_area_2d(pts)
    if abs(area) < 1e-12:          # degenerate polygon
        return []
    winding = 1.0 if area > 0 else -1.0

    indices = list(range(n))
    triangles = []
    guard = n * 2 + 10             # prevent infinite loop on degenerate input

    while len(indices) > 3 and guard > 0:
        guard -= 1
        clipped = False
        m = len(indices)
        for k in range(m):
            ip = indices[(k - 1) % m]
            ic = indices[k]
            iN = indices[(k + 1) % m]
            prev, curr, nxt = pts[ip], pts[ic], pts[iN]

            if not _is_convex_vertex(prev, curr, nxt, winding):
                continue

            # Check no other vertex is inside this potential ear
            ear = True
            for j in range(m):
                ij = indices[j]
                if ij in (ip, ic, iN):
                    continue
                if _point_in_triangle(pts[ij], prev, curr, nxt):
                    ear = False
                    break

            if ear:
                triangles.append((ip, ic, iN))
                indices.pop(k)
                clipped = True
                break

        if not clipped:
            # Fallback: fan triangulation from first vertex
            for k in range(1, len(indices) - 1):
                triangles.append((indices[0], indices[k], indices[k + 1]))
            break

    if len(indices) == 3:
        triangles.append(tuple(indices))

    return triangles


# ── 3D geometry builder ──────────────────────────────────────────────────────

def build_room_geometry(pts2d, y_bot, y_top):
    """
    Build closed solid geometry for one room/floor polygon.
    Replicates THREE.ExtrudeGeometry + rotateX(-π/2) + translate.

    Coordinate system (matching HTML / glTF Y-up right-hand):
      X = East, Y = Height (up), Z = -North

    pts2d: list of (x_east, y_north) in metres (open ring)
    Returns (verts, norms, tris) where each vert/norm is [x, y, z].
    """
    # Close the ring if needed
    if pts2d and pts2d[0] != pts2d[-1]:
        pts2d = pts2d + [pts2d[0]]
    open_pts = pts2d[:-1]          # without closing vertex
    n = len(open_pts)
    if n < 3:
        return [], [], []

    verts, norms, tris = [], [], []

    def add_vert(x, y, z, nx, ny, nz):
        i = len(verts)
        verts.append([x, y, z])
        norms.append([nx, ny, nz])
        return i

    # ── Top cap (Y = y_top, normal = 0,1,0) ──────────────────────────────
    top_base = len(verts)
    for xE, yN in open_pts:
        add_vert(xE, y_top, -yN, 0.0, 1.0, 0.0)
    for ia, ib, ic in triangulate_polygon_2d(open_pts):
        tris.extend([top_base + ia, top_base + ib, top_base + ic])

    # ── Bottom cap (Y = y_bot, normal = 0,-1,0, reversed winding) ────────
    bot_base = len(verts)
    for xE, yN in open_pts:
        add_vert(xE, y_bot, -yN, 0.0, -1.0, 0.0)
    for ia, ib, ic in triangulate_polygon_2d(open_pts):
        tris.extend([bot_base + ic, bot_base + ib, bot_base + ia])  # reversed

    # ── Side walls ────────────────────────────────────────────────────────
    for i in range(n):
        x0, y0 = open_pts[i]
        x1, y1 = open_pts[(i + 1) % n]

        # Outward wall normal (perpendicular to edge, in XZ plane)
        ex, ey = x1 - x0, y1 - y0
        length = math.hypot(ex, ey)
        if length < 1e-9:
            continue
        # Normal points outward: rotate edge 90° CCW in 2D → (−ey, ex)
        # In 3D (X=east, Z=-north): edge is (ex, 0, -ey)
        # Outward normal (CCW polygon) = (ey/len, 0, ex/len)
        nx, nz = ey / length, ex / length

        # 4 vertices of this wall quad
        v0 = add_vert(x0, y_bot, -y0, nx, 0.0, nz)
        v1 = add_vert(x1, y_bot, -y1, nx, 0.0, nz)
        v2 = add_vert(x1, y_top, -y1, nx, 0.0, nz)
        v3 = add_vert(x0, y_top, -y0, nx, 0.0, nz)

        tris.extend([v0, v1, v2, v0, v2, v3])

    return verts, norms, tris


# ── Pack glTF binary buffer ──────────────────────────────────────────────────

def _pad4(data: bytes) -> bytes:
    r = len(data) % 4
    return data + b'\x00' * (4 - r if r else 0)


def _pack_floats(lst):
    return struct.pack(f'<{len(lst)}f', *lst)


def _pack_uints(lst):
    return struct.pack(f'<{len(lst)}I', *lst)


# ── Exporters ────────────────────────────────────────────────────────────────

def export_obj(geojson, out_dir):
    """
    Export building as OBJ + MTL.
    Same coordinate system and geometry as the glTF exporter.
    Includes walls + top cap + bottom cap, with vertex normals.
    """
    obj_path = out_dir / 'building.obj'
    mtl_path = out_dir / 'building.mtl'

    cx, cy = building_origin(geojson)
    cos_lat = math.cos(math.radians(cy))
    lon_to_m = 111319 * cos_lat    # same constants as HTML/Three.js
    lat_to_m = 110574

    uses = {f['properties'].get('Uso', '') for f in geojson.get('features', [])}

    with open(mtl_path, 'w') as f:
        f.write("# Catastro building materials\n")
        for use in sorted(uses):
            r, g, b = (c / 255 for c in USE_COLORS.get(use, DEFAULT_COLOR))
            f.write(f"\nnewmtl {use or 'DEFAULT'}\n"
                    f"Ka {r:.4f} {g:.4f} {b:.4f}\n"
                    f"Kd {r:.4f} {g:.4f} {b:.4f}\n"
                    f"Ks 0.05 0.05 0.05\nNs 10.0\n")

    with open(obj_path, 'w') as f:
        f.write(f"# Catastro 3D — lon0={cx:.6f} lat0={cy:.6f}\n")
        f.write("mtllib building.mtl\n\n")
        global_v = 1  # OBJ indices are 1-based
        for feat in geojson.get('features', []):
            props  = feat.get('properties', {})
            planta = props.get('Planta', 0)
            use    = props.get('Uso', '')
            name   = props.get('NomPlanta', f'Floor_{planta}')
            ring   = feat['geometry']['coordinates'][0]

            pts2d = [lonlat_to_xy(lon, lat, cx, cy, lon_to_m, lat_to_m)
                     for lon, lat in ring]
            y_bot = planta * EXTRUSION_HEIGHT
            y_top = y_bot + EXTRUSION_HEIGHT

            verts, norms, tris = build_room_geometry(pts2d, y_bot, y_top)
            if not verts:
                continue

            f.write(f"o {name}\nusemtl {use or 'DEFAULT'}\n")
            for x, y, z in verts:
                f.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
            for nx, ny, nz in norms:
                f.write(f"vn {nx:.4f} {ny:.4f} {nz:.4f}\n")
            for k in range(0, len(tris), 3):
                a, b, c = (tris[k] + global_v, tris[k+1] + global_v, tris[k+2] + global_v)
                # OBJ f v//vn v//vn v//vn
                f.write(f"f {a}//{a} {b}//{b} {c}//{c}\n")
            global_v += len(verts)
            f.write("\n")

    print(f"  ✓ OBJ     : {obj_path}")
    print(f"  ✓ MTL     : {mtl_path}")


def export_gltf(geojson, path):
    """
    Export building as binary glTF 2.0 (GLB).

    Replicates THREE.ExtrudeGeometry + rotateX(-π/2) + translate output
    (same as HTML tool).

    Geometry: full solid (walls + top cap + bottom cap) per room.
    Materials: per-room color (PBR metallic-roughness).
    Normals: computed per face (flat shading, same as Three.js default).
    Coordinate system (Y-up, right-hand):  X=East, Y=Height, Z=-North
    """
    cx, cy = building_origin(geojson)
    cos_lat = math.cos(math.radians(cy))
    lon_to_m = 111319 * cos_lat    # same constants as HTML/Three.js
    lat_to_m = 110574

    # ── Build per-room buffers ────────────────────────────────────────────
    bin_parts   = []               # binary chunks to concatenate
    byte_offset = 0
    accessors   = []
    buffer_views = []
    meshes      = []
    nodes       = []
    materials   = []

    all_min = [float('inf')] * 3
    all_max = [float('-inf')] * 3

    for feat in geojson.get('features', []):
        props  = feat.get('properties', {})
        planta = props.get('Planta', 0)
        use    = props.get('Uso', '')
        name   = props.get('NomPlanta', f'Floor_{planta}')
        ring   = feat['geometry']['coordinates'][0]

        pts2d = [lonlat_to_xy(lon, lat, cx, cy, lon_to_m, lat_to_m)
                 for lon, lat in ring]
        y_bot = planta * EXTRUSION_HEIGHT
        y_top = y_bot + EXTRUSION_HEIGHT

        verts, norms, tris = build_room_geometry(pts2d, y_bot, y_top)
        if not verts or not tris:
            continue

        # Flatten verts and norms
        flat_v = [c for xyz in verts for c in xyz]
        flat_n = [c for xyz in norms for c in xyz]
        flat_i = tris

        v_min = [min(flat_v[i::3]) for i in range(3)]
        v_max = [max(flat_v[i::3]) for i in range(3)]
        for i in range(3):
            all_min[i] = min(all_min[i], v_min[i])
            all_max[i] = max(all_max[i], v_max[i])

        # Binary data: positions, normals, indices
        pos_bin  = _pack_floats(flat_v)
        norm_bin = _pack_floats(flat_n)
        idx_bin  = _pack_uints(flat_i)
        # Pad each to 4-byte boundary
        pos_bin  = _pad4(pos_bin)
        norm_bin = _pad4(norm_bin)
        idx_bin  = _pad4(idx_bin)

        n_verts = len(verts)
        n_idx   = len(flat_i)

        pos_bv_idx  = len(buffer_views)
        norm_bv_idx = pos_bv_idx + 1
        idx_bv_idx  = pos_bv_idx + 2
        pos_acc_idx  = len(accessors)
        norm_acc_idx = pos_acc_idx + 1
        idx_acc_idx  = pos_acc_idx + 2
        mat_idx      = len(materials)
        mesh_idx     = len(meshes)
        node_idx     = len(nodes)

        buffer_views.extend([
            {"buffer": 0, "byteOffset": byte_offset,
             "byteLength": len(pos_bin),  "target": 34962},
            {"buffer": 0, "byteOffset": byte_offset + len(pos_bin),
             "byteLength": len(norm_bin), "target": 34962},
            {"buffer": 0, "byteOffset": byte_offset + len(pos_bin) + len(norm_bin),
             "byteLength": len(idx_bin),  "target": 34963},
        ])
        accessors.extend([
            {"bufferView": pos_bv_idx,  "componentType": 5126, "count": n_verts,
             "type": "VEC3", "min": v_min, "max": v_max},
            {"bufferView": norm_bv_idx, "componentType": 5126, "count": n_verts,
             "type": "VEC3"},
            {"bufferView": idx_bv_idx,  "componentType": 5125, "count": n_idx,
             "type": "SCALAR"},
        ])

        # Material color from use code
        rgb = USE_COLORS.get(use.upper().split('.')[0], DEFAULT_COLOR)
        materials.append({
            "name": use or "DEFAULT",
            "pbrMetallicRoughness": {
                "baseColorFactor": [rgb[0]/255, rgb[1]/255, rgb[2]/255, 1.0],
                "metallicFactor":  0.0,
                "roughnessFactor": 0.85,
            },
            "doubleSided": True,
        })
        meshes.append({
            "name": name,
            "primitives": [{
                "attributes": {"POSITION": pos_acc_idx, "NORMAL": norm_acc_idx},
                "indices": idx_acc_idx,
                "material": mat_idx,
                "mode": 4,
            }]
        })
        nodes.append({"mesh": mesh_idx, "name": name})

        bin_parts.extend([pos_bin, norm_bin, idx_bin])
        byte_offset += len(pos_bin) + len(norm_bin) + len(idx_bin)

    if not meshes:
        raise RuntimeError("No geometry could be built from the GeoJSON features.")

    # ── Assemble glTF JSON ────────────────────────────────────────────────
    gltf_json = {
        "asset": {
            "version": "2.0",
            "generator": "catastro_extractor — replicates THREE.ExtrudeGeometry"
        },
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes))), "name": "Building"}],
        "nodes":      nodes,
        "meshes":     meshes,
        "materials":  materials,
        "accessors":  accessors,
        "bufferViews": buffer_views,
        "buffers":    [{"byteLength": byte_offset}],
    }

    js = json.dumps(gltf_json, separators=(',', ':')).encode()
    # GLB spec: JSON chunk padding = 0x20 (space), binary chunk padding = 0x00
    r = len(js) % 4
    if r:
        js += b' ' * (4 - r)

    bin_blob = b''.join(bin_parts)
    r2 = len(bin_blob) % 4
    if r2:
        bin_blob += b'\x00' * (4 - r2)

    total = 12 + 8 + len(js) + 8 + len(bin_blob)
    glb  = struct.pack('<III', 0x46546C67, 2, total)
    glb += struct.pack('<II', len(js),      0x4E4F534A) + js
    glb += struct.pack('<II', len(bin_blob), 0x004E4942) + bin_blob

    with open(path, 'wb') as f:
        f.write(glb)
    print(f"  ✓ glTF    : {path}")


# ============================================================================
# MAIN
# ============================================================================

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    
    refcat     = sys.argv[1].strip().upper()
    output_dir = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path.cwd()
    output_dir.mkdir(parents=True, exist_ok=True)
    
    bar = '=' * 70
    print(f"\n{bar}")
    print(f"  Catastro 3D Extractor")
    print(f"{bar}")
    print(f"  Reference : {refcat}")
    print(f"  Output    : {output_dir}\n")
    
    try:
        # ── Step 1: Check dependencies ─────────────────────────────────────────
        print("Step 1: Checking dependencies...")
        node_bin = check_node()
        ensure_playwright(node_bin)
        
        # ── Step 2: Extract building data via headless browser ─────────────────
        print("\nStep 2: Extracting building data from Catastro...")
        payload = extract_via_browser(refcat, node_bin)
        
        geojson   = payload['geojson']
        lod       = payload['lod']
        n_features = len(geojson.get('features', []))
        
        if lod == 3:
            print(f"  ✓ LOD3 (detailed) — {n_features} rooms")
        else:
            print(f"  ✓ LOD1 (footprint extruded) — {n_features} building blocks")
        
        # ── Step 3: Calculate orientation ─────────────────────────────────────
        print("\nStep 3: Calculating orientation...")
        orientation = calculate_orientation(geojson, refcat)
        
        if orientation['type'] == 'urban_building':
            print(f"  ✓ Urban Building")
            print(f"    Facade : {orientation['cardinal']} ({orientation['facade_bearing']:.1f}°)")
            print(f"    Solar  : {orientation['solar_score']}/100 — {orientation['solar_label']}")
        elif orientation['type'] == 'rustic_parcel':
            print(f"  ✓ Rustic/Agricultural Parcel")
            print(f"    Axis   : {orientation['parcel_azimuth']:.1f}°")
            print(f"    ΔSouth : {orientation['south_deviation']:.1f}°")
            print(f"    Solar  : {orientation['solar_score']}/100 — {orientation['solar_label']}")
            print(f"    Note   : {orientation['recommendation']}")
        else:
            print(f"  ⚠ Orientation error: {orientation.get('reason')}")
        
        # ── Step 4: Export ─────────────────────────────────────────────────────
        print("\nStep 4: Exporting...")
        export_geojson(geojson,                   output_dir / f"{refcat}.geojson")
        export_kml(geojson, orientation, refcat,  output_dir / f"{refcat}.kml")
        export_obj(geojson,                       output_dir)
        export_gltf(geojson,                      output_dir / f"{refcat}.glb")
        
        # ── Summary ────────────────────────────────────────────────────────────
        loc  = geojson.get('localizacion', {})
        addr = f"{loc.get('Direccion1', '')} · {loc.get('Direccion2', '')}".strip(' ·')
        
        print(f"\n{bar}")
        print(f"  ✓ SUCCESS")
        print(f"{bar}")
        print(f"  Refcat  : {refcat}")
        if addr: print(f"  Address : {addr}")
        print(f"  Model   : LOD{lod} — {n_features} features")
        print(f"  Type    : {orientation.get('parcel_type', 'Unknown')}")
        
        if orientation['type'] == 'urban_building':
            print(f"  Facade  : {orientation['cardinal']} ({orientation['facade_bearing']:.1f}°)  |  Solar {orientation['solar_score']}/100")
        elif orientation['type'] == 'rustic_parcel':
            print(f"  Axis    : {orientation['parcel_azimuth']:.1f}°  |  {orientation['south_deviation']:.1f}° from South  |  Solar {orientation['solar_score']}/100")
        
        print(f"  Files   : {output_dir}")
        print()
    
    except subprocess.TimeoutExpired:
        print(f"\n{bar}")
        print(f"  ✗ ERROR: Browser timed out after {BROWSER_TIMEOUT}s")
        print("  The Catastro website may be slow. Try again.")
        sys.exit(1)
    
    except Exception as e:
        print(f"\n{bar}")
        print(f"  ✗ ERROR: {type(e).__name__}: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
