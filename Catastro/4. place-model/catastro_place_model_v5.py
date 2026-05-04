#!/usr/bin/env python3
"""
catastro_place_model.py
=======================
Place a 3D building model on a Catastro parcel and export to Google Earth.

Reads the GeoJSON produced by catastro_extractor.py, fits a configurable
building volume inside the parcel (with setbacks), and exports a KMZ that
Google Earth Pro loads with the model in the correct position, orientation,
and scale.

Usage:
    python catastro_place_model.py <refcat.geojson> [options]

Options:
    --model FILE        Use your own model file instead of generating one.
                          Accepted formats:
                            .dae  — COLLADA (used directly, no conversion)
                            .obj  — Wavefront OBJ (auto-converted to COLLADA)
                          NOT accepted by Google Earth (export as .dae first):
                            .glb / .gltf / .fbx / .blend
                            In Blender: File → Export → Collada (.dae)
    --floors N          Number of floors for the generated model (ignored with --model)
    --setback N         Setback in metres on each side (default: 3, ignored with --model)
    --roof              Add a pitched roof to the generated model (ignored with --model)
    --roof-angle DEG    Pitch of the roof in degrees (default: 30, ignored with --model)
    --scale X Y Z       Scale factors for the model (default: 1 1 1)
    --altitude M        Ground altitude offset in metres (default: 0)
    --out DIR           Output directory (default: same as input GeoJSON)

Outputs:
    <refcat>_model.kmz  KMZ for Google Earth (model + parcel + orientation)

Requires only Python standard library.

IMPORTANT — model coordinate system for Google Earth:
    Google Earth uses COLLADA with Z_UP (Z = vertical).
    When exporting from Blender, use File → Export → Collada (.dae).
    Blender's COLLADA exporter handles the Z-up conversion automatically.

    For .obj files: the script assumes standard Blender OBJ export
    (Y-up). It will swap axes to Z-up automatically.
    If your OBJ is already Z-up, add --no-axis-swap.
"""

import argparse
import json
import math
import os
import struct
import sys
import zipfile
from pathlib import Path
from datetime import datetime


# ── Configuration defaults ────────────────────────────────────────────────────

DEFAULT_SETBACK    = 3.0   # metres each side
DEFAULT_FLOORS     = 3
FLOOR_HEIGHT       = 3.0   # metres per floor
ROOF_ANGLE_DEG     = 30.0  # pitch from horizontal
RIDGE_FRACTION     = 0.5   # ridge position along depth (0=front 1=back)

# Catastro use-code colours (same as extractor)
USE_COLORS = {
    'V': (232, 160, 174), 'C': (232, 134,  46), 'O': ( 74, 170, 120),
    'I': (100, 130, 160), 'G': (255, 215,   0), 'E': (173, 216, 230),
    'K': (152, 251, 152), 'P': (210, 180, 140), 'R': (218, 112, 214),
    'T': (255,  20, 147), 'A': (169, 169, 169), 'J': (173, 255,  47),
}
DEFAULT_BUILD_COLOR = (200, 210, 220)   # light blue-grey facade
ROOF_COLOR          = (180, 100,  60)   # terracotta
PARCEL_COLOR_KML    = 'ff00ff88'        # ABGR green semi-transparent
ARROW_COLOR_KML     = 'ff0000ff'        # ABGR red


# ── Geometry helpers ──────────────────────────────────────────────────────────

def bbox_of_geojson(geojson):
    """Return [min_lon, min_lat, max_lon, max_lat] from geojson.bbox or features."""
    if geojson.get('bbox'):
        b = geojson['bbox']
        return b[0], b[1], b[2], b[3]
    xs, ys = [], []
    for f in geojson.get('features', []):
        for ring in f.get('geometry', {}).get('coordinates', []):
            for lon, lat in ring:
                xs.append(lon); ys.append(lat)
    return min(xs), min(ys), max(xs), max(ys)


def parcel_centroid_and_scale(geojson):
    """
    Return centroid (lon, lat) and metric scale factors.
    Scale factors use the same constants as the HTML Three.js tool.
    """
    min_lon, min_lat, max_lon, max_lat = bbox_of_geojson(geojson)
    cx = (min_lon + max_lon) / 2
    cy = (min_lat + max_lat) / 2
    cos_lat  = math.cos(math.radians(cy))
    lon_to_m = 111319 * cos_lat
    lat_to_m = 110574
    return cx, cy, lon_to_m, lat_to_m


def parcel_dims_m(geojson):
    """Return (width_m, depth_m) of the parcel bounding box in metres."""
    min_lon, min_lat, max_lon, max_lat = bbox_of_geojson(geojson)
    cx, cy, lon_to_m, lat_to_m = parcel_centroid_and_scale(geojson)
    w = (max_lon - min_lon) * lon_to_m
    d = (max_lat - min_lat) * lat_to_m
    return w, d


def compute_orientation(geojson, refcat):
    """
    Return facade bearing (0°=N, 90°=E) and type (urban/rustic).
    Replicates catastro_extractor logic without importing it.
    """
    segments = []
    for f in geojson.get('features', []):
        ring = f.get('geometry', {}).get('coordinates', [[]])[0]
        for i in range(len(ring) - 1):
            p1, p2 = tuple(ring[i]), tuple(ring[i + 1])
            if p1 != p2:
                segments.append((p1, p2))
    if not segments:
        return 0.0, 'unknown'
    longest = max(segments, key=lambda s: math.dist(s[0], s[1]))
    p1, p2 = longest
    dlon = p2[0] - p1[0]; dlat = p2[1] - p1[1]
    edge_b = math.degrees(math.atan2(dlon, dlat)) % 360
    rustic = len(refcat) >= 6 and refcat[5].upper() == 'A'
    if rustic:
        return round((edge_b + 90) % 360, 1), 'rustic'
    else:
        return round((edge_b + 90) % 360, 1), 'urban'


def cardinal(bearing):
    labels = ['N','NNE','NE','ENE','E','ESE','SE','SSE',
              'S','SSW','SW','WSW','W','WNW','NW','NNW']
    return labels[round(bearing / 22.5) % 16]


def destination_point(lon, lat, bearing_deg, distance_m):
    """Return (lon2, lat2) at `distance_m` metres in `bearing_deg` from (lon, lat)."""
    R = 6_371_000
    d = distance_m / R
    b = math.radians(bearing_deg)
    lat1 = math.radians(lat)
    lon1 = math.radians(lon)
    lat2 = math.asin(math.sin(lat1)*math.cos(d) +
                     math.cos(lat1)*math.sin(d)*math.cos(b))
    lon2 = lon1 + math.atan2(math.sin(b)*math.sin(d)*math.cos(lat1),
                              math.cos(d) - math.sin(lat1)*math.sin(lat2))
    return math.degrees(lon2), math.degrees(lat2)


# ── COLLADA generator ─────────────────────────────────────────────────────────

def rgb_hex(rgb):
    return '#{:02X}{:02X}{:02X}'.format(*rgb)



def _pnoa_network_link_kml(min_lon, min_lat, max_lon, max_lat):
    """
    Generate a KML NetworkLink that loads the IGN PNOA ortophoto (ETRS89-aligned)
    as a WMS GroundOverlay inside Google Earth.

    The PNOA (Plan Nacional de Ortofotografía Aérea) is the official Spanish aerial
    ortophoto with <0.5m positional accuracy — it is perfectly georeferenced in ETRS89
    and shows the true ground position, unlike Google Earth's own imagery which can
    be offset by 5–15m.

    Loading this layer lets you visually compare:
      • Our KML model/parcel  (ETRS89 = correct coordinates)
      • Google Earth's imagery  (may be offset)
      • PNOA ortophoto          (ETRS89 = correct reference)

    If our parcel aligns with the PNOA but not with GE's imagery, the problem is
    confirmed to be a Google Earth imagery offset.
    """
    # WMS GetMap URL for PNOA (served by IGN, always ETRS89/EPSG:4326)
    wms_base = "https://www.ign.es/wms-inspire/pnoa-ma"
    wms_params = (
        f"?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap"
        f"&BBOX={min_lat:.7f},{min_lon:.7f},{max_lat:.7f},{max_lon:.7f}"
        f"&CRS=EPSG:4326&WIDTH=1024&HEIGHT=512"
        f"&LAYERS=OI.OrthoimageCoverage&STYLES=&FORMAT=image/jpeg"
        f"&TRANSPARENT=FALSE"
    )
    wms_url = wms_base + wms_params

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>Ortofoto PNOA IGN (ETRS89)</name>
  <description>
Ortofoto oficial del IGN (Plan Nacional de Ortofotografía Aérea).
Resolución: ~0.25m. Sistema de referencia: ETRS89 (idéntico a WGS84).

Esta imagen está perfectamente georeferenciada y muestra la posición
real de los edificios. Si la parcela catastral verde coincide con la
ortofoto pero NO con la imagen base de Google Earth, el offset es de
la imagen de Google Earth, no de los datos catastrales.

Fuente: IGN — https://www.ign.es
  </description>

  <!-- WMS GroundOverlay — Google Earth lo carga directamente -->
  <GroundOverlay>
    <name>PNOA Máxima Actualidad</name>
    <visibility>1</visibility>
    <color>ddffffff</color>
    <Icon>
      <href>{wms_url}</href>
      <viewBoundScale>1.2</viewBoundScale>
    </Icon>
    <LatLonBox>
      <north>{max_lat:.7f}</north>
      <south>{min_lat:.7f}</south>
      <east>{max_lon:.7f}</east>
      <west>{min_lon:.7f}</west>
    </LatLonBox>
  </GroundOverlay>

</Document>
</kml>
"""



def build_collada(width, depth, height, pitched=False, roof_angle_deg=30,
                  wall_color=DEFAULT_BUILD_COLOR, roof_color=ROOF_COLOR):
    """
    Generate a COLLADA (.dae) string for a simple building block.

    The model is centred at the origin in the XY plane (Z-up, Google Earth).
    X = width (East-West), Y = depth (North-South), Z = height (up).

    The facade faces +Y (North) — KML heading rotates it to the correct compass direction.

    Args:
        width      Building width in metres  (X axis)
        depth      Building depth in metres  (Y axis)
        height     Wall height in metres     (Z axis)
        pitched    If True, add a pitched gable roof
        roof_angle_deg  Roof pitch from horizontal (degrees)
        wall_color (R,G,B) 0-255
        roof_color (R,G,B) 0-255
    """
    hw = width / 2
    hd = depth / 2

    # ── Wall vertices (8 corners of the box) ─────────────────────────────
    # Bottom ring (Z=0)
    b = [(-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0)]
    # Top ring (Z=height)
    t = [(-hw, -hd, height), (hw, -hd, height), (hw, hd, height), (-hw, hd, height)]
    wall_verts = b + t  # indices 0-7

    # ── Wall triangles (faces) — 4 walls × 2 triangles each ──────────────
    # Each wall = bottom edge → top edge (CCW from outside)
    wall_tris = [
        # Front wall (-Y face, facade)
        (0, 1, 5), (0, 5, 4),
        # Right wall (+X face)
        (1, 2, 6), (1, 6, 5),
        # Back wall (+Y face)
        (2, 3, 7), (2, 7, 6),
        # Left wall (-X face)
        (3, 0, 4), (3, 4, 7),
        # Floor (bottom)
        (0, 3, 2), (0, 2, 1),
    ]

    roof_verts = []
    roof_tris  = []

    if not pitched:
        # Flat roof — top of box
        roof_verts = list(t)
        roof_tris  = [(0, 3, 2), (0, 2, 1)]
    else:
        # Pitched gable roof
        ridge_z  = height + depth / 2 * math.tan(math.radians(roof_angle_deg))
        ridge_z  = min(ridge_z, height + width * 0.5)  # sanity cap
        ridge_l  = (-hw, 0, ridge_z)
        ridge_r  = ( hw, 0, ridge_z)

        # 6 roof vertices: 4 eaves + 2 ridge
        rv = list(t) + [ridge_l, ridge_r]  # indices 0-5: top corners, 4-5: ridge
        # Roof slopes (2 × 2 quads)
        # Front slope (from eaves t[0], t[1] to ridge)
        # Back slope
        # Gable ends (triangles)
        rt = [
            # Front slope
            (0, 1, 5), (0, 5, 4),
            # Back slope
            (3, 4, 5), (3, 5, 2),  # NOTE: 2=t[2], 3=t[3]
            # Left gable
            (0, 3, 4),
            # Right gable
            (1, 5, 2),
        ]
        roof_verts = rv
        roof_tris  = rt

    # ── COLLADA XML ────────────────────────────────────────────────────────
    def fmt_verts(verts):
        return ' '.join(f'{x:.4f} {y:.4f} {z:.4f}' for x, y, z in verts)

    def fmt_tris(tris):
        return ' '.join(f'{a} {b} {c}' for a, b, c in tris)

    wc = rgb_hex(wall_color)
    rc = rgb_hex(roof_color)
    now = datetime.utcnow().isoformat()

    nwv = len(wall_verts)
    nrv = len(roof_verts)
    nwt = len(wall_tris)
    nrt = len(roof_tris)

    dae = f"""<?xml version="1.0" encoding="utf-8"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset>
    <created>{now}</created>
    <modified>{now}</modified>
    <unit name="meter" meter="1"/>
    <up_axis>Z_UP</up_axis>
  </asset>

  <library_effects>
    <effect id="wall-effect">
      <profile_COMMON>
        <technique sid="common">
          <lambert>
            <diffuse><color>{"%.4f %.4f %.4f 1" % (wall_color[0]/255, wall_color[1]/255, wall_color[2]/255)}</color></diffuse>
          </lambert>
        </technique>
        <extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>
      </profile_COMMON>
    </effect>
    <effect id="roof-effect">
      <profile_COMMON>
        <technique sid="common">
          <lambert>
            <diffuse><color>{"%.4f %.4f %.4f 1" % (roof_color[0]/255, roof_color[1]/255, roof_color[2]/255)}</color></diffuse>
          </lambert>
        </technique>
        <extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>
      </profile_COMMON>
    </effect>
  </library_effects>

  <library_materials>
    <material id="wall-mat" name="Wall">
      <instance_effect url="#wall-effect"/>
    </material>
    <material id="roof-mat" name="Roof">
      <instance_effect url="#roof-effect"/>
    </material>
  </library_materials>

  <library_geometries>

    <geometry id="walls-geo" name="Walls">
      <mesh>
        <source id="wall-pos">
          <float_array id="wall-pos-arr" count="{nwv * 3}">{fmt_verts(wall_verts)}</float_array>
          <technique_common>
            <accessor source="#wall-pos-arr" count="{nwv}" stride="3">
              <param name="X" type="float"/>
              <param name="Y" type="float"/>
              <param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <vertices id="wall-verts">
          <input semantic="POSITION" source="#wall-pos"/>
        </vertices>
        <triangles count="{nwt}" material="wall-mat">
          <input semantic="VERTEX" source="#wall-verts" offset="0"/>
          <p>{fmt_tris(wall_tris)}</p>
        </triangles>
      </mesh>
    </geometry>

    <geometry id="roof-geo" name="Roof">
      <mesh>
        <source id="roof-pos">
          <float_array id="roof-pos-arr" count="{nrv * 3}">{fmt_verts(roof_verts)}</float_array>
          <technique_common>
            <accessor source="#roof-pos-arr" count="{nrv}" stride="3">
              <param name="X" type="float"/>
              <param name="Y" type="float"/>
              <param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <vertices id="roof-verts">
          <input semantic="VERTEX" source="#roof-pos"/>
        </vertices>
        <triangles count="{nrt}" material="roof-mat">
          <input semantic="VERTEX" source="#roof-verts" offset="0"/>
          <p>{fmt_tris(roof_tris)}</p>
        </triangles>
      </mesh>
    </geometry>

  </library_geometries>

  <library_visual_scenes>
    <visual_scene id="Scene" name="Scene">
      <node id="Building" name="Building" type="NODE">
        <instance_geometry url="#walls-geo">
          <bind_material>
            <technique_common>
              <instance_material symbol="wall-mat" target="#wall-mat"/>
            </technique_common>
          </bind_material>
        </instance_geometry>
        <instance_geometry url="#roof-geo">
          <bind_material>
            <technique_common>
              <instance_material symbol="roof-mat" target="#roof-mat"/>
            </technique_common>
          </bind_material>
        </instance_geometry>
      </node>
    </visual_scene>
  </library_visual_scenes>

  <scene>
    <instance_visual_scene url="#Scene"/>
  </scene>
</COLLADA>
"""
    return dae


# ── KML generator ─────────────────────────────────────────────────────────────

def build_kml(refcat, cx, cy, facade_bearing, heading_kml, parcel_type, solar_score, solar_label,
              build_w, build_d, build_h, pitched, parcel_coords, model_filename,
              scale=(1,1,1), altitude=0, model_desc=None, pnoa_bbox=None):
    """
    Build the KML string for doc.kml inside the KMZ.

    Includes:
      - Model placemark (references the COLLADA via model_filename)
      - Parcel boundary polygon (green semi-transparent)
      - Orientation arrow (red line pointing facade direction)
      - Description with orientation metadata
    """
    card = cardinal(facade_bearing)

    # Parcel polygon in KML (longitude,latitude,altitude tuples)
    def coords_kml(ring):
        return ' '.join(f'{lon:.8f},{lat:.8f},0' for lon, lat in ring)

    parcel_kml = coords_kml(parcel_coords)

    # Orientation arrow: triangle scaled to parcel size, elevated above the model.
    # Tip = 30% of shortest parcel dimension ahead of centroid.
    # Base = 15% wide, offset 10% behind centroid.
    # altitudeMode=relativeToGround so it floats above the 3D model.
    parcel_short = min(build_w, build_d) if (build_w and build_d) else 20
    arr_len   = max(6, parcel_short * 0.30)   # tip distance (min 6m)
    arr_width = max(3, parcel_short * 0.15)   # half-base width (min 3m)
    arr_back  = max(2, parcel_short * 0.10)   # behind centroid
    arr_alt   = build_h + 2 if build_h else 10  # 2m above roof

    arr_tip  = destination_point(cx, cy, facade_bearing, arr_len)
    base_lon, base_lat = destination_point(cx, cy, facade_bearing, -arr_back)
    arr_left_base  = destination_point(base_lon, base_lat, (facade_bearing + 90) % 360, arr_width)
    arr_right_base = destination_point(base_lon, base_lat, (facade_bearing - 90) % 360, arr_width)
    arrow_kml = (
        f'{arr_left_base[0]:.8f},{arr_left_base[1]:.8f},{arr_alt:.1f} '
        f'{arr_tip[0]:.8f},{arr_tip[1]:.8f},{arr_alt:.1f} '
        f'{arr_right_base[0]:.8f},{arr_right_base[1]:.8f},{arr_alt:.1f} '
        f'{arr_left_base[0]:.8f},{arr_left_base[1]:.8f},{arr_alt:.1f}'
    )

    # Solar deviation from South
    diff = abs(((facade_bearing - 180) + 180) % 360 - 180)

    now = datetime.utcnow().isoformat() + 'Z'

    # PNOA GroundOverlay block — injected directly into doc.kml
    if pnoa_bbox:
        mn_lon, mn_lat, mx_lon, mx_lat = pnoa_bbox
        # Build WMS URL and escape & as &amp; (required for valid XML/KML)
        wms_params = "&amp;".join([
            "SERVICE=WMS",
            "VERSION=1.3.0",
            "REQUEST=GetMap",
            f"BBOX={mn_lat:.7f},{mn_lon:.7f},{mx_lat:.7f},{mx_lon:.7f}",
            "CRS=EPSG:4326",
            "WIDTH=1024",
            "HEIGHT=512",
            "LAYERS=OI.OrthoimageCoverage",
            "STYLES=",
            "FORMAT=image/jpeg",
        ])
        wms_url = f"https://www.ign.es/wms-inspire/pnoa-ma?{wms_params}"
        pnoa_block = f"""
  <!-- ── Ortofoto PNOA IGN (ETRS89 — referencia georreferenciada) ── -->
  <!-- Si la parcela verde coincide con ESTA imagen pero no con la    -->
  <!-- imagen base de Google Earth, el offset es de GE, no del dato.  -->
  <GroundOverlay>
    <name>Ortofoto PNOA IGNETRS89)</n>
    <description>Ortofoto oficial IGN — perfectamente alineada con ETRS89.
Compara: si la parcela catastral (verde) coincide con ESTA imagen
pero no con el fondo de Google Earth, el desplazamiento es de GE.
Usa --offset E N para corregir la posición en Google Earth.</description>
    <visibility>1</visibility>
    <color>ccffffff</color>
    <Icon>
      <href>{wms_url}</href>
      <viewBoundScale>1.2</viewBoundScale>
    </Icon>
    <LatLonBox>
      <north>{mx_lat:.7f}</north>
      <south>{mn_lat:.7f}</south>
      <east>{mx_lon:.7f}</east>
      <west>{mn_lon:.7f}</west>
    </LatLonBox>
  </GroundOverlay>"""
    else:
        pnoa_block = ""

    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"
     xmlns:gx="http://www.google.com/kml/ext/2.2">
<Document>
  <name>Catastro Model — {refcat}</name>
  <description>3D building model placed on cadastral parcel {refcat}.
Facade orientation: {card} ({facade_bearing:.1f}°)
Solar deviation from South: {diff:.1f}°  ({solar_score}/100 — {solar_label})
{model_desc}
Generated: {now}</description>

  <!-- ── Styles ─────────────────────────────────────────────────── -->
  <Style id="parcel-style">
    <LineStyle><color>ff00aa44</color><width>2</width></LineStyle>
    <PolyStyle><color>4400aa44</color></PolyStyle>
  </Style>
  <Style id="arrow-style">
    <LineStyle><color>ff0000ff</color><width>3</width></LineStyle>
    <PolyStyle><color>990000ff</color></PolyStyle>
  </Style>
  <Style id="model-style">
    <LabelStyle><scale>0.8</scale></LabelStyle>
  </Style>

  <!-- ── Parcel boundary ───────────────────────────────────────── -->
  <Placemark>
    <name>Parcela catastral</name>
    <styleUrl>#parcel-style</styleUrl>
    <Polygon>
      <altitudeMode>clampToGround</altitudeMode>
      <outerBoundaryIs>
        <LinearRing><coordinates>{parcel_kml}</coordinates></LinearRing>
      </outerBoundaryIs>
    </Polygon>
  </Placemark>

  <!-- ── Orientation arrow ─────────────────────────────────────── -->
  <Placemark>
    <name>Fachada principal — {card} ({facade_bearing:.1f}°)</name>
    <description>La fachada principal del edificio propuesto mira hacia {card} ({facade_bearing:.1f}°).
Desviación del Sur: {diff:.1f}°
Puntuación solar: {solar_score}/100 — {solar_label}</description>
    <styleUrl>#arrow-style</styleUrl>
    <Polygon>
      <altitudeMode>relativeToGround</altitudeMode>
      <outerBoundaryIs>
        <LinearRing><coordinates>{arrow_kml}</coordinates></LinearRing>
      </outerBoundaryIs>
    </Polygon>
  </Placemark>

  <!-- ── 3D Building model ─────────────────────────────────────── -->
  <Placemark>
    <name>Edificio propuesto — {refcat}</name>
    <description>{model_desc}
Orientado {card} ({facade_bearing:.1f}°)
Tipo de parcela: {parcel_type}</description>
    <styleUrl>#model-style</styleUrl>
    <Model>
      <altitudeMode>relativeToGround</altitudeMode>
      <Location>
        <longitude>{cx:.8f}</longitude>
        <latitude>{cy:.8f}</latitude>
        <altitude>{altitude}</altitude>
      </Location>
      <Orientation>
        <!-- heading = façade bearing (° clockwise from North) -->
        <!-- The COLLADA model's +Y axis is the facade face -->
        <!-- KML rotates it so +Y points in facade_bearing direction -->
        <heading>{heading_kml:.2f}</heading>
        <tilt>0</tilt>
        <roll>0</roll>
      </Orientation>
      <Scale>
        <x>{scale[0]}</x><y>{scale[1]}</y><z>{scale[2]}</z>
      </Scale>
      <Link>
        <href>models/{model_filename}</href>
      </Link>
    </Model>
  </Placemark>

{pnoa_block}
</Document>
</kml>
"""
    return kml


# ── External model loader ─────────────────────────────────────────────────────

# Formats Google Earth Pro cannot load directly → must convert to .dae first
_UNSUPPORTED_FORMATS = {
    '.glb':   'Binary glTF',
    '.gltf':  'glTF',
    '.fbx':   'FBX',
    '.blend': 'Blender',
    '.3ds':   '3DS Max',
    '.stl':   'STL',
}


def obj_to_collada(obj_path, axis_swap=True):
    """
    Convert a Wavefront OBJ file to COLLADA XML string.

    axis_swap=True  → assumes Blender default OBJ export (Y-up):
                       transforms (x,y,z)→(x,z,−y) to get Z-up for Google Earth.
    axis_swap=False → OBJ already in Z-up; no transformation applied.

    Handles:
      - Multiple objects / groups (o / g)
      - Multiple materials (usemtl)
      - Quads and n-gons (fan-triangulated)
      - v / v/vt / v//vn / v/vt/vn face tokens
      - Per-vertex normals (if present; computed flat otherwise)
    """
    obj_path = Path(obj_path)

    # ── Parse OBJ ─────────────────────────────────────────────────────────
    raw_pos  = []   # (x, y, z) as read
    raw_norm = []   # (nx, ny, nz) as read

    # Groups: list of dicts {name, material, tris}
    # Each tri = ((vi0,ni0), (vi1,ni1), (vi2,ni2))  — 0-based indices
    groups   = []
    cur      = {'name': 'default', 'material': 'default', 'tris': []}

    def push_group():
        if cur['tris']:
            groups.append({'name': cur['name'],
                           'material': cur['material'],
                           'tris': list(cur['tris'])})

    def parse_fv(tok):
        """'v', 'v/vt', 'v//vn', 'v/vt/vn' → (v_idx0, vn_idx0_or_None)"""
        p = tok.split('/')
        vi = int(p[0]) - 1
        ni = int(p[2]) - 1 if len(p) >= 3 and p[2] else None
        return vi, ni

    with open(obj_path, 'r', encoding='utf-8', errors='ignore') as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split()
            cmd   = parts[0]

            if cmd == 'v' and len(parts) >= 4:
                x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                raw_pos.append((x, y, z))

            elif cmd == 'vn' and len(parts) >= 4:
                nx, ny, nz = float(parts[1]), float(parts[2]), float(parts[3])
                raw_norm.append((nx, ny, nz))

            elif cmd in ('o', 'g') and len(parts) >= 2:
                push_group()
                cur = {'name': parts[1], 'material': cur['material'], 'tris': []}

            elif cmd == 'usemtl' and len(parts) >= 2:
                push_group()
                cur = {'name': cur['name'], 'material': parts[1], 'tris': []}

            elif cmd == 'f' and len(parts) >= 4:
                fverts = [parse_fv(t) for t in parts[1:]]
                # Fan triangulation
                for i in range(1, len(fverts) - 1):
                    cur['tris'].append((fverts[0], fverts[i], fverts[i + 1]))

    push_group()

    if not groups or all(not g['tris'] for g in groups):
        raise ValueError(f"OBJ file '{obj_path.name}' contains no usable faces.")

    # ── Axis conversion: OBJ (Catastro LH) → COLLADA Z_UP (RH) ─────────────
    # Catastro OBJ: LEFT-HAND  X=East, Y=Up,   Z=North
    # COLLADA Z_UP: RIGHT-HAND X=East, Y=North, Z=Up
    #
    # Positions: (-x, z, y)    — negate X → det=+1 (proper rotation, no mirror)
    # Normals:   (-nx, -nz, ny) — negate X and Z (vn from build_room_geometry use Z=-North)
    # Winding:   (a, b, c) — NO reversal (det=+1 preserves CCW)
    #
    # For standard Blender Y_UP OBJ (RH, Z=South): use axis_swap=False
    # and handle the conversion in Blender's own COLLADA exporter instead.

    def swap_pos(x, y, z):
        if axis_swap:
            return (-x, z, y)      # Catastro LH → COLLADA Z_UP RH
        return (x, y, z)           # no change

    def swap_norm(nx, ny, nz):
        if axis_swap:
            return (-nx, -nz, ny)  # negate X and Z components
        return (nx, ny, nz)

    # ── Build flat per-triangle vertex data ───────────────────────────────
    # Each triangle gets its own 3 vertices (avoids index-mapping complexity).
    # This is what most simple COLLADA consumers expect.

    def geo_xml(group_idx, group):
        """Return <geometry> XML for one group."""
        tris  = group['tris']
        verts = []   # flat list of (x,y,z)
        norms = []   # flat list of (nx,ny,nz) — one per vertex

        for (vi0, ni0), (vi1, ni1), (vi2, ni2) in tris:
            for vi, ni in ((vi0, ni0), (vi1, ni1), (vi2, ni2)):
                x, y, z = raw_pos[vi]
                verts.append(swap_pos(x, y, z))
                if ni is not None and ni < len(raw_norm):
                    nx, ny, nz = raw_norm[ni]
                    norms.append(swap_norm(nx, ny, nz))
                else:
                    norms.append((0.0, 0.0, 1.0))  # placeholder

        n  = len(verts)
        gid = f"geo-{group_idx}"
        mat = group['material'].replace(' ', '_')

        pos_arr  = ' '.join(f'{x:.5f} {y:.5f} {z:.5f}' for x,y,z in verts)
        norm_arr = ' '.join(f'{x:.5f} {y:.5f} {z:.5f}' for x,y,z in norms)
        idx_str  = ' '.join(str(i) for i in range(n))

        return f"""
    <geometry id="{gid}" name="{group['name']}">
      <mesh>
        <source id="{gid}-pos">
          <float_array id="{gid}-pos-arr" count="{n*3}">{pos_arr}</float_array>
          <technique_common>
            <accessor source="#{gid}-pos-arr" count="{n}" stride="3">
              <param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <source id="{gid}-norm">
          <float_array id="{gid}-norm-arr" count="{n*3}">{norm_arr}</float_array>
          <technique_common>
            <accessor source="#{gid}-norm-arr" count="{n}" stride="3">
              <param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>
            </accessor>
          </technique_common>
        </source>
        <vertices id="{gid}-verts">
          <input semantic="POSITION" source="#{gid}-pos"/>
          <input semantic="NORMAL"   source="#{gid}-norm"/>
        </vertices>
        <triangles count="{len(tris)}" material="{mat}">
          <input semantic="VERTEX" source="#{gid}-verts" offset="0"/>
          <p>{idx_str}</p>
        </triangles>
      </mesh>
    </geometry>"""

    def mat_xml(mat_name):
        mid = mat_name.replace(' ', '_')
        return f"""
    <material id="{mid}-mat" name="{mat_name}">
      <instance_effect url="#{mid}-eff"/>
    </material>""", f"""
    <effect id="{mid}-eff">
      <profile_COMMON>
        <technique sid="common">
          <lambert>
            <diffuse><color>0.8 0.8 0.8 1</color></diffuse>
          </lambert>
        </technique>
        <extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>
      </profile_COMMON>
    </effect>"""

    now = datetime.utcnow().isoformat()
    geo_blocks  = '\n'.join(geo_xml(i, g) for i, g in enumerate(groups))
    mats        = list({g['material'] for g in groups})
    mat_blocks  = ''; eff_blocks = ''
    for m in mats:
        mb, eb = mat_xml(m)
        mat_blocks += mb;  eff_blocks += eb

    node_instances = '\n'.join(
        f'        <instance_geometry url="#geo-{i}">'
        f'<bind_material><technique_common>'
        f'<instance_material symbol="{g["material"].replace(" ","_")}" '
        f'target="#{g["material"].replace(" ","_")}-mat"/>'
        f'</technique_common></bind_material></instance_geometry>'
        for i, g in enumerate(groups)
    )

    return f"""<?xml version="1.0" encoding="utf-8"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset>
    <created>{now}</created><modified>{now}</modified>
    <unit name="meter" meter="1"/><up_axis>Z_UP</up_axis>
  </asset>
  <library_effects>{eff_blocks}
  </library_effects>
  <library_materials>{mat_blocks}
  </library_materials>
  <library_geometries>{geo_blocks}
  </library_geometries>
  <library_visual_scenes>
    <visual_scene id="Scene" name="Scene">
      <node id="Model" name="Model" type="NODE">
{node_instances}
      </node>
    </visual_scene>
  </library_visual_scenes>
  <scene><instance_visual_scene url="#Scene"/></scene>
</COLLADA>
"""


def load_external_model(model_path, axis_swap=True):
    """
    Load a user-supplied 3D model and return (dae_content, dae_filename).

    model_path : path to .dae or .obj file
    axis_swap  : for OBJ — True = assume Blender Y-up export (swap to Z-up)
                           False = OBJ already Z-up (no swap)

    Returns:
        (dae_bytes : bytes,  filename : str)

    Raises:
        ValueError  if format is unsupported or file doesn't exist
    """
    model_path = Path(model_path)

    if not model_path.exists():
        raise ValueError(f"Model file not found: {model_path}")

    ext = model_path.suffix.lower()

    # ── Unsupported formats ───────────────────────────────────────────────
    if ext in _UNSUPPORTED_FORMATS:
        fmt = _UNSUPPORTED_FORMATS[ext]
        raise ValueError(
            f"Google Earth cannot load {fmt} ({ext}) files directly.\n"
            f"  Convert to COLLADA (.dae) first:\n"
            f"  Blender: File → Export → Collada (.dae)\n"
            f"     ✓ Enable: 'Apply Global Orientation'\n"
            f"     ✓ Axis: Forward=-Y  Up=Z  (Blender default COLLADA)\n"
            f"  Then run:\n"
            f"     python catastro_place_model.py <geojson> --model your_building.dae"
        )

    # ── COLLADA: use directly ─────────────────────────────────────────────
    if ext == '.dae':
        dae_bytes = model_path.read_bytes()
        print(f"  ✓ Loaded COLLADA: {model_path.name}  ({len(dae_bytes):,} bytes)")
        return dae_bytes, model_path.name

    # ── OBJ: convert to COLLADA ───────────────────────────────────────────
    if ext == '.obj':
        print(f"  Converting OBJ → COLLADA  ({'axis Y→Z swap' if axis_swap else 'no axis swap'})...")
        dae_str   = obj_to_collada(model_path, axis_swap=axis_swap)
        dae_bytes = dae_str.encode('utf-8')
        dae_name  = model_path.stem + '.dae'
        print(f"  ✓ Converted: {model_path.name} → {dae_name}  ({len(dae_bytes):,} bytes)")
        return dae_bytes, dae_name

    raise ValueError(
        f"Unsupported format: '{ext}'\n"
        f"  Supported: .dae (COLLADA), .obj (Wavefront OBJ)\n"
        f"  Others:    export as .dae from Blender first."
    )




def _exterior_boundary(floor0_rings):
    """
    Compute the exterior boundary of a set of polygons using shared-edge removal.

    Algorithm (polygon union boundary without external libraries):
      1. Collect all directed edges (a→b) from every ring.
      2. An edge whose reverse (b→a) also exists is an interior/shared edge — cancel both.
      3. Remaining directed edges form the exterior boundary.
      4. Assemble them into one or more rings (outer contour + possible inner holes).
      5. Return the largest ring by area = the outer footprint.

    This is mathematically equivalent to a GIS "dissolve" / "union" operation.
    It correctly handles concave (non-convex) building shapes.
    """
    import collections

    PREC = 6
    def snap(p): return (round(p[0], PREC), round(p[1], PREC))

    edge_count = collections.Counter()
    for ring in floor0_rings:
        n = len(ring)
        for i in range(n):
            a = snap(ring[i])
            b = snap(ring[(i + 1) % n])
            edge_count[(a, b)] += 1

    # Build adjacency map: only edges with no matching reverse
    adj = collections.defaultdict(list)
    for (a, b), cnt in edge_count.items():
        if edge_count.get((b, a), 0) == 0:
            adj[a].append(b)

    if not adj:
        return None

    # Assemble all rings from the remaining edges
    remaining = {k: list(v) for k, v in adj.items()}
    rings = []
    while remaining:
        start = next(iter(remaining))
        ring = [start]
        cur = start
        for _ in range(len(adj) + 1):
            opts = remaining.get(cur, [])
            if not opts:
                break
            nxt = opts.pop(0)
            if not remaining[cur]:
                del remaining[cur]
            if nxt == start:
                ring.append(start)
                break
            ring.append(nxt)
            cur = nxt
        if len(ring) >= 4:
            rings.append(ring)

    if not rings:
        return None

    # Return the largest ring by shoelace area (= outer footprint)
    def area(ring):
        n = len(ring)
        s = 0
        for i in range(n):
            j = (i + 1) % n
            s += ring[i][0] * ring[j][1] - ring[j][0] * ring[i][1]
        return abs(s) / 2

    return max(rings, key=area)


def get_parcel_footprint(geojson):
    """
    Return the true exterior building footprint as a closed [(lon, lat), ...] ring.

    For LOD3 data (room-by-room polygons), computes the exterior boundary by
    shared-edge removal (polygon union) — the only correct approach for concave
    building shapes.

    Falls back to bbox if no floor-0 data is available (LOD1).
    """
    # Collect all floor-0 rings (open, no closing duplicate)
    floor0_rings = []
    for f in geojson.get('features', []):
        planta = f.get('properties', {}).get('Planta', 0)
        if abs(planta) <= 0:
            ring = f.get('geometry', {}).get('coordinates', [[]])[0]
            # Open ring (remove closing vertex if present)
            pts = [(p[0], p[1]) for p in ring]
            if pts and pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) >= 3:
                floor0_rings.append(pts)

    if floor0_rings:
        boundary = _exterior_boundary(floor0_rings)
        if boundary and len(boundary) >= 4:
            return [[p[0], p[1]] for p in boundary]

    # Fallback: bbox rectangle
    min_lon, min_lat, max_lon, max_lat = bbox_of_geojson(geojson)
    return [
        [min_lon, min_lat], [max_lon, min_lat],
        [max_lon, max_lat], [min_lon, max_lat],
        [min_lon, min_lat],
    ]



def build_tour(cx, cy, build_h, duration_s=60, orbit_range=150, tour_name="Tour orbital"):
    """
    Generate a gx:Tour that orbits the building automatically.

    The tour has 4 phases:
      1. Approach  – fly in from far away (bounce)
      2. Orbit     – smooth 360° orbit at mid-height (N→E→S→W→N, 16 keyframes)
      3. Detail    – slow close-up from street level
      4. Exit      – pull back and rise

    Parameters:
        cx, cy       – building centroid (lon, lat)
        build_h      – building height in metres (for camera offset)
        duration_s   – total tour duration in seconds (default 60)
        orbit_range  – camera distance from building in metres (default 150)
        tour_alt     – camera altitude above ground in metres
    """
    import math

    orbit_alt   = max(build_h * 1.5, 30)   # camera altitude (m above ground)
    detail_alt  = max(build_h * 0.6, 15)   # street-level zoom
    far_range   = orbit_range * 5           # starting far distance

    # Seconds per phase (proportional to duration_s)
    t_approach  = max(5,  int(duration_s * 0.12))
    t_orbit     = max(20, int(duration_s * 0.60))  # most of the time
    t_detail    = max(5,  int(duration_s * 0.15))
    t_exit      = max(5,  int(duration_s * 0.13))

    # metres → degrees (approximate, fine for small distances)
    import math
    cos_lat  = math.cos(math.radians(cy))
    m_to_lon = 1 / (111319 * cos_lat)
    m_to_lat = 1 / 110574

    def offset(bearing_deg, dist_m):
        """Return (lon, lat) of a point `dist_m` from centroid at `bearing_deg`."""
        b = math.radians(bearing_deg)
        return (cx + math.sin(b) * dist_m * m_to_lon,
                cy + math.cos(b) * dist_m * m_to_lat)

    # ── Name tag helpers ──────────────────────────────────────────────────────
    _n  = '<' + 'name' + '>'
    _nc = '</' + 'name' + '>'

    # ── Build orbit keyframes ─────────────────────────────────────────────────
    n_orbit = 16                                 # keyframes in the orbit
    t_per_kf = t_orbit / n_orbit                 # seconds per keyframe
    orbit_kfs = []
    for i in range(n_orbit + 1):                 # +1 to close the circle
        bearing = (i / n_orbit) * 360            # N→E→S→W→N
        lon, lat = offset(bearing, orbit_range)
        # heading: camera always looks toward centroid from current position
        # = opposite of bearing (we're looking inward)
        cam_heading = (bearing + 180) % 360
        orbit_kfs.append({
            'lon': lon, 'lat': lat,
            'alt': orbit_alt,
            'heading': cam_heading,
            'tilt': 70,                          # 70° tilt = nice aerial angle
            'duration': t_per_kf,
        })

    # ── Start position: north of building, high up ────────────────────────────
    start_lon, start_lat = offset(0, far_range)

    # ── Detail position: south-east, street level ─────────────────────────────
    detail_lon, detail_lat = offset(135, orbit_range * 0.6)

    # ── Exit position: high overhead ──────────────────────────────────────────
    exit_lon, exit_lat = cx, cy

    # ── Assemble KML ──────────────────────────────────────────────────────────
    kml_parts = []

    def flyto(lon, lat, alt, heading, tilt, duration, mode='bounce', rng=None):
        if rng:
            # LookAt
            return (f'<gx:FlyTo>'
                    f'<gx:duration>{duration:.1f}</gx:duration>'
                    f'<gx:flyToMode>{mode}</gx:flyToMode>'
                    f'<LookAt>'
                    f'<longitude>{lon:.8f}</longitude>'
                    f'<latitude>{lat:.8f}</latitude>'
                    f'<altitude>0</altitude>'
                    f'<heading>{heading:.1f}</heading>'
                    f'<tilt>{tilt:.1f}</tilt>'
                    f'<range>{rng:.1f}</range>'
                    f'<altitudeMode>relativeToGround</altitudeMode>'
                    f'</LookAt>'
                    f'</gx:FlyTo>')
        else:
            # Camera
            return (f'<gx:FlyTo>'
                    f'<gx:duration>{duration:.1f}</gx:duration>'
                    f'<gx:flyToMode>{mode}</gx:flyToMode>'
                    f'<Camera>'
                    f'<longitude>{lon:.8f}</longitude>'
                    f'<latitude>{lat:.8f}</latitude>'
                    f'<altitude>{alt:.1f}</altitude>'
                    f'<heading>{heading:.1f}</heading>'
                    f'<tilt>{tilt:.1f}</tilt>'
                    f'<altitudeMode>relativeToGround</altitudeMode>'
                    f'</Camera>'
                    f'</gx:FlyTo>')

    # Phase 1: approach
    kml_parts.append(flyto(start_lon, start_lat, orbit_alt * 3,
                           180, 45, t_approach, 'bounce', far_range))
    kml_parts.append(f'<gx:Wait><gx:duration>1.0</gx:duration></gx:Wait>')

    # Phase 2: orbit (smooth)
    for kf in orbit_kfs[:-1]:  # last == first, skip
        kml_parts.append(flyto(kf['lon'], kf['lat'], kf['alt'],
                               kf['heading'], kf['tilt'],
                               kf['duration'], 'smooth'))

    kml_parts.append(f'<gx:Wait><gx:duration>0.5</gx:duration></gx:Wait>')

    # Phase 3: detail close-up
    kml_parts.append(flyto(detail_lon, detail_lat, detail_alt,
                           315, 80, t_detail, 'bounce'))
    kml_parts.append(f'<gx:Wait><gx:duration>2.0</gx:duration></gx:Wait>')

    # Phase 4: exit — rise straight up
    kml_parts.append(flyto(exit_lon, exit_lat, orbit_alt * 4,
                           0, 10, t_exit, 'bounce', far_range))

    playlist = '\n'.join(kml_parts)

    return (f'<gx:Tour>'
            f'{_n}{tour_name}{_nc}'
            f'<gx:Playlist>'
            f'{playlist}'
            f'</gx:Playlist>'
            f'</gx:Tour>')


def place_model(geojson_path, floors=None, setback=DEFAULT_SETBACK,
                pitched=False, roof_angle=ROOF_ANGLE_DEG, out_dir=None,
                model_path=None, scale=(1,1,1), altitude=0, axis_swap=True,
                offset_m=(0.0, 0.0), pnoa=False, tour=False,
                tour_duration=60, tour_range=150):
    """
    offset_m : (east_m, north_m) correction in metres applied to every coordinate.
               Use this to compensate for Google Earth imagery offset vs. ETRS89.
               Measure: in GE Pro, hover over a known building corner → read coords
               → compare with cadastral coords of same corner → difference = offset.
    pnoa     : If True, add a NetworkLink layer to the KMZ that loads the official
               Spanish ortophoto (PNOA) from IGN, which is perfectly georeferenced
               in ETRS89 and lets you see the true position vs GE imagery.
    """

    geojson_path = Path(geojson_path)
    refcat       = geojson_path.stem

    with open(geojson_path, 'r', encoding='utf-8') as f:
        geojson = json.load(f)

    # Parcel geometry
    cx, cy, lon_to_m, lat_to_m = parcel_centroid_and_scale(geojson)
    parcel_w, parcel_d = parcel_dims_m(geojson)
    parcel_ring = get_parcel_footprint(geojson)

    # Apply offset (metres east/north → degrees lon/lat)
    off_e, off_n = offset_m
    if off_e or off_n:
        dlon = off_e / (111319 * math.cos(math.radians(cy)))
        dlat = off_n / 110574
        cx   += dlon
        cy   += dlat
        parcel_ring = [[p[0] + dlon, p[1] + dlat] for p in parcel_ring]
        print(f"  Offset    : {off_e:+.1f}m E, {off_n:+.1f}m N "
              f"(→ Δlon={dlon:+.7f}°, Δlat={dlat:+.7f}°)")

    # Orientation
    facade_bearing, parcel_type = compute_orientation(geojson, refcat)
    diff   = abs(((facade_bearing - 180) + 180) % 360 - 180)
    score  = round(100 * (1 - diff / 180), 1)
    if diff <= 15:   slabel = "Excellent"
    elif diff <= 30: slabel = "Good"
    elif diff <= 60: slabel = "Acceptable"
    elif diff <= 90: slabel = "Poor"
    else:            slabel = "Very poor"

    out_dir = Path(out_dir) if out_dir else geojson_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    kmz_path = out_dir / f"{refcat}_model.kmz"

    bar = '=' * 70
    print(f"\n{bar}")
    print(f"  Catastro Model Placer")
    print(f"{bar}")
    print(f"  Refcat    : {refcat}")
    print(f"  Centroid  : lon={cx:.6f}  lat={cy:.6f}")
    print(f"  Parcel    : {parcel_w:.1f}m × {parcel_d:.1f}m")
    print(f"  Facade    : {cardinal(facade_bearing)} ({facade_bearing:.1f}°)")
    print(f"  Solar     : {score}/100 — {slabel}")

    # ── Source of the 3D model ────────────────────────────────────────────
    if model_path:
        model_ext = Path(model_path).suffix.lower()
        if model_ext == '.obj':
            # Catastro OBJ (Left-Hand: X=East, Y=Up, Z=North):
            # After (-x, z, y) conversion + heading=180, model is correctly oriented.
            # The heading=180 compensates for the X-negation in the axis conversion.
            heading_kml = 180
        else:
            # External DAE: user manages orientation — heading = facade_bearing
            heading_kml = facade_bearing
        # User-supplied model
        print(f"\n  Model     : {Path(model_path).name}  (external)")
        dae_bytes, model_filename = load_external_model(model_path, axis_swap=axis_swap)
        build_w = parcel_w;  build_d = parcel_d;  build_h = 0   # unknown
        model_desc = f"Modelo externo: {Path(model_path).name}"
    else:
        # Generated model: build_collada() places the facade at -Y (faces South at heading=0°)
        # To make -Y face point to facade_bearing, rotate 180° extra. ✓
        heading_kml = (facade_bearing + 180) % 360
        # Procedurally generated model
        build_w = max(4.0, parcel_w - 2 * setback)
        build_d = max(4.0, parcel_d - 2 * setback)
        n_floors = floors if floors is not None else max(1, round(parcel_d / 5))
        build_h  = n_floors * FLOOR_HEIGHT
        print(f"  Setback   : {setback}m → model {build_w:.1f}m × {build_d:.1f}m × {build_h:.1f}m")
        print(f"  Floors    : {n_floors}  ({'Pitched' if pitched else 'Flat'} roof)")

        dae_str = build_collada(
            width=build_w, depth=build_d, height=build_h,
            pitched=pitched, roof_angle_deg=roof_angle,
        )
        dae_bytes = dae_str.encode('utf-8')
        model_filename = 'building.dae'
        model_desc = f"Modelo generado: {build_w:.1f}m × {build_d:.1f}m × {build_h:.1f}m"

    # ── KML ───────────────────────────────────────────────────────────────
    # PNOA bbox: use the (possibly offset) building bbox + 100m padding
    pnoa_bbox_arg = None
    if pnoa:
        mn_lon, mn_lat, max_lon_g, max_lat_g = bbox_of_geojson(geojson)
        if off_e or off_n:
            mn_lon += dlon; max_lon_g += dlon
            mn_lat += dlat; max_lat_g += dlat
        pad = 0.0009  # ~100m padding
        pnoa_bbox_arg = (mn_lon - pad, mn_lat - pad, max_lon_g + pad, max_lat_g + pad)

    kml_str = build_kml(
        refcat=refcat, cx=cx, cy=cy,
        facade_bearing=facade_bearing,
        heading_kml=heading_kml,
        parcel_type=parcel_type,
        solar_score=score, solar_label=slabel,
        build_w=build_w, build_d=build_d, build_h=build_h,
        pitched=pitched,
        parcel_coords=parcel_ring,
        model_filename=model_filename,
        scale=scale,
        altitude=altitude,
        model_desc=model_desc,
        pnoa_bbox=pnoa_bbox_arg,
    )

    # ── Tour KML (si --tour) ──────────────────────────────────────────────
    tour_kml = None
    if tour:
        tour_kml = build_tour(
            cx=cx, cy=cy,
            build_h=build_h if build_h else 20,
            duration_s=tour_duration,
            orbit_range=tour_range,
        )
        print(f"  ✓ Tour orbital ({tour_duration}s, range={tour_range}m) generado")

    # ── Pack KMZ ─────────────────────────────────────────────────────────
    with zipfile.ZipFile(kmz_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        # Insertar tour en el KML si existe
        final_kml = kml_str
        if tour_kml:
            # Insertar el gx:Tour antes del </Document>
            final_kml = kml_str.replace('</Document>', tour_kml + '</Document>')
        zf.writestr('doc.kml', final_kml.encode('utf-8'))
        zf.writestr(f'models/{model_filename}', dae_bytes)
        if pnoa:
            print(f"  ✓ PNOA ortofoto incluida en doc.kml (activar en panel lateral de GE)")


    print(f"\n  ✓ KMZ : {kmz_path}")
    print(f"\n  Open in Google Earth Pro:")
    print(f"    File → Open → select {kmz_path.name}")
    print(f"    Right-click the placemark → 'Fly To'")
    print(bar)

    return kmz_path


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Place a 3D building model on a Catastro parcel → Google Earth KMZ',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Use the auto-generated model (3 floors, pitched roof, 4m setback):
  python catastro_place_model.py 4258802XH6045N0002RP.geojson --floors 3 --setback 4 --roof

  # Use YOUR OWJ model (exported from Blender as OBJ):
  python catastro_place_model.py 4258802XH6045N0002RP.geojson --model mi_casa.obj

  # Use YOUR COLLADA model (exported from Blender as .dae):
  python catastro_place_model.py 4258802XH6045N0002RP.geojson --model mi_casa.dae

  # Scale model 0.5x horizontally, full height:
  python catastro_place_model.py parcela.geojson --model edificio.dae --scale 0.5 0.5 1

  # Model already in Z-up (skip axis swap):
  python catastro_place_model.py parcela.geojson --model model_zup.obj --no-axis-swap

Blender export for .dae (COLLADA):
  File → Export → Collada (.dae)
  ✓ Enable: Apply Global Orientation
  ✓ Forward Axis: -Z   Up Axis: Y  (Blender default)
  The script accepts the result directly.

Blender export for .obj:
  File → Export → Wavefront (.obj)
  ✓ Forward: -Z   Up: Y  (default)
  The script auto-converts OBJ → COLLADA.
        """
    )
    parser.add_argument('geojson', help='Path to <refcat>.geojson from catastro_extractor.py')
    # External model
    parser.add_argument('--model',        type=str,   default=None,
                        help='Your own model file (.dae or .obj). Skips auto-generation.')
    parser.add_argument('--no-axis-swap', action='store_true',
                        help='For OBJ: skip Y→Z axis swap (use if your OBJ is already Z-up)')
    parser.add_argument('--scale',        type=float, nargs=3, default=[1,1,1],
                        metavar=('X','Y','Z'),
                        help='Scale factors for the model (default: 1 1 1)')
    parser.add_argument('--altitude',     type=float, default=0,
                        help='Ground altitude offset in metres (default: 0)')
    # Auto-generated model options (ignored when --model is used)
    parser.add_argument('--floors',       type=int,   default=None,
                        help='Floors for generated model (default: auto, ignored with --model)')
    parser.add_argument('--setback',      type=float, default=DEFAULT_SETBACK,
                        help='Setback metres per side (default: 3, ignored with --model)')
    parser.add_argument('--roof',         action='store_true',
                        help='Add pitched roof to generated model (ignored with --model)')
    parser.add_argument('--roof-angle',   type=float, default=ROOF_ANGLE_DEG,
                        help='Roof pitch in degrees (default: 30, ignored with --model)')
    # Output
    # Calibration
    parser.add_argument('--offset',       type=float, nargs=2, default=[0.0, 0.0],
                        metavar=('E_M', 'N_M'),
                        help='Spatial offset in metres (east, north). Use to align '
                             'with Google Earth imagery. Example: --offset 8 5')
    parser.add_argument('--pnoa',         action='store_true',
                        help='Add IGN PNOA ortophoto overlay (perfectly georeferenced '
                             'in ETRS89) to the KMZ for comparison with GE imagery.')
    # Output
    parser.add_argument('--tour',         action='store_true',
                        help='Add an automatic orbital gx:Tour to the KMZ')
    parser.add_argument('--tour-duration', type=int,   default=60,
                        metavar='SEC', help='Tour duration in seconds (default: 60)')
    parser.add_argument('--tour-range',    type=int,   default=150,
                        metavar='M',   help='Camera orbit distance in metres (default: 150)')
    parser.add_argument('--out',          type=str,   default=None,
                        help='Output directory (default: same as input GeoJSON)')

    args = parser.parse_args()

    if not Path(args.geojson).exists():
        print(f"ERROR: {args.geojson} not found.")
        sys.exit(1)

    if args.model and not Path(args.model).exists():
        print(f"ERROR: model file '{args.model}' not found.")
        sys.exit(1)

    try:
        place_model(
            geojson_path = args.geojson,
            floors       = args.floors,
            setback      = args.setback,
            pitched      = args.roof,
            roof_angle   = args.roof_angle,
            out_dir      = args.out,
            model_path   = args.model,
            scale        = tuple(args.scale),
            altitude     = args.altitude,
            axis_swap    = not args.no_axis_swap,
            offset_m     = tuple(args.offset),
            pnoa         = args.pnoa,
            tour         = args.tour,
            tour_duration= args.tour_duration,
            tour_range   = args.tour_range,
        )
    except ValueError as e:
        print(f"\nERROR: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
