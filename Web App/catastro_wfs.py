"""
catastro_wfs.py
~~~~~~~~~~~~~~~
Fetch building geometry and metadata from the Spanish Catastro INSPIRE WFS.

Endpoints used
--------------
OVC (metadata)  : https://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/
                  OVCCoordenadas.asmx/Consulta_CPMRC
WFS Buildings   : https://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx
WFS Parcels     : https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx

Install deps
------------
    pip install requests lxml shapely

Optional (for LOD1 mesh export):
    pip install trimesh numpy
"""

import requests
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional
import json


# ---------------------------------------------------------------------------
# Namespace map for the INSPIRE Building GML responses
# ---------------------------------------------------------------------------
NS = {
    "wfs":    "http://www.opengis.net/wfs/2.0",
    "bu-ext": "http://inspire.ec.europa.eu/schemas/bu-ext2d/4.0",
    "bu":     "http://inspire.ec.europa.eu/schemas/bu-core2d/4.0",
    "base":   "http://inspire.ec.europa.eu/schemas/base/3.3",
    "gml":    "http://www.opengis.net/gml/3.2",
    "xlink":  "http://www.w3.org/1999/xlink",
}

WFS_BU  = "https://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx"
WFS_CP  = "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"
OVC_URL = (
    "https://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/"
    "OVCCoordenadas.asmx/Consulta_CPMRC"
)

HEADERS = {"User-Agent": "catastro-wfs-client/1.0"}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class BuildingInfo:
    refcat: str
    address: str = ""
    municipality: str = ""
    # From WFS
    floors_above: Optional[int] = None
    height_m: Optional[float] = None
    current_use: str = ""
    condition: str = ""
    year_built: Optional[int] = None
    # Geometry: list of rings, each ring = list of (lon, lat) tuples
    footprint_rings: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Step 1 — OVC: resolve refcat → address + coordinates
# ---------------------------------------------------------------------------

def get_ovc_metadata(refcat: str) -> dict:
    """
    Call the OVC Coordenadas service.
    Returns a dict with keys: address, municipality, lon, lat.
    """
    params = {"RC": refcat, "SRS": "EPSG:4326", "Nivel": "1"}
    resp = requests.get(OVC_URL, params=params, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    # The response is XML — strip the default namespace for easy parsing
    root = ET.fromstring(resp.text)
    # Strip namespace prefixes for convenience
    ns = {"c": "http://www.catastro.meh.es/"}
    
    def txt(path):
        el = root.find(path, ns)
        return el.text.strip() if el is not None and el.text else ""

    address = " ".join(filter(None, [
        txt(".//c:ldt"),
        txt(".//c:cp"),
        txt(".//c:nm"),
    ]))
    municipality = txt(".//c:nm")
    lon = txt(".//c:xcen")
    lat = txt(".//c:ycen")

    return {
        "address":      address,
        "municipality": municipality,
        "lon":          float(lon) if lon else None,
        "lat":          float(lat) if lat else None,
    }


# ---------------------------------------------------------------------------
# Step 2 — WFS BU: fetch building GML
# ---------------------------------------------------------------------------

def fetch_building_gml(refcat: str, srs: str = "EPSG:4326") -> str:
    """
    Download the INSPIRE Building GML for one cadastral parcel reference.
    Returns the raw XML string.
    """
    params = {
        "service":           "WFS",
        "version":           "2.0.0",
        "request":           "GetFeature",
        "StoredQuerie_id":   "GetBuildingByParcel",  # note: Catastro's spelling
        "REFCAT":            refcat,
        "srsname":           f"EPSG::{srs.replace('EPSG:', '')}",
    }
    resp = requests.get(WFS_BU, params=params, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# Step 3 — Parse the GML into a BuildingInfo
# ---------------------------------------------------------------------------

def _gml_coords_to_ring(pos_list_text: str) -> list[tuple[float, float]]:
    """
    Parse a gml:posList string (space-separated lon lat lon lat …)
    into a list of (lon, lat) tuples.
    """
    nums = list(map(float, pos_list_text.split()))
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def parse_building_gml(xml_text: str, refcat: str) -> BuildingInfo:
    """
    Parse INSPIRE BU WFS GML into a BuildingInfo dataclass.

    The GML structure (simplified):
    <wfs:FeatureCollection>
      <wfs:member>
        <bu-ext:Building>
          <bu-ext:numberOfFloorsAboveGround>6</bu-ext:numberOfFloorsAboveGround>
          <bu-ext:heightAboveGround uom="m">19.5</bu-ext:heightAboveGround>
          <bu:currentUse>
            <bu:CurrentUse><bu:currentUse>residential</bu:currentUse></bu:CurrentUse>
          </bu:currentUse>
          <bu:conditionOfConstruction>functional</bu:conditionOfConstruction>
          <bu:dateOfConstruction>
            <bu:ConstructionDate><bu:yearOfConstruction>1978</bu:yearOfConstruction>
            </bu:ConstructionDate>
          </bu:dateOfConstruction>
          <bu:geometry2D>
            <bu:BuildingGeometry2D>
              <bu:geometry>
                <gml:MultiSurface>
                  <gml:surfaceMember>
                    <gml:Polygon>
                      <gml:exterior>
                        <gml:LinearRing>
                          <gml:posList>lon lat lon lat …</gml:posList>
                        </gml:LinearRing>
                      </gml:exterior>
                    </gml:Polygon>
                  </gml:surfaceMember>
                </gml:MultiSurface>
              </bu:geometry>
            </bu:BuildingGeometry2D>
          </bu:geometry2D>
        </bu-ext:Building>
      </wfs:member>
    </wfs:FeatureCollection>
    """
    root = ET.fromstring(xml_text)
    info = BuildingInfo(refcat=refcat)

    # Find the first Building element (handles both bu-ext:Building and bu:Building)
    building = (
        root.find(".//bu-ext:Building", NS)
        or root.find(".//bu:Building", NS)
    )
    if building is None:
        return info  # no building found (rural parcel, etc.)

    # --- scalar attributes ---
    def _txt(tag, ns_key):
        el = building.find(f".//{{{NS[ns_key]}}}{tag}")
        return el.text.strip() if el is not None and el.text else None

    floors_raw = _txt("numberOfFloorsAboveGround", "bu-ext")
    if floors_raw:
        info.floors_above = int(floors_raw)

    height_el = building.find(f".//{{{NS['bu-ext']}}}heightAboveGround")
    if height_el is not None and height_el.text:
        info.height_m = float(height_el.text)

    current_use_el = building.find(
        f".//{{{NS['bu']}}}currentUse/{{{NS['bu']}}}CurrentUse/{{{NS['bu']}}}currentUse"
    )
    if current_use_el is not None:
        info.current_use = current_use_el.text or ""

    cond_el = building.find(f".//{{{NS['bu']}}}conditionOfConstruction")
    if cond_el is not None:
        info.condition = cond_el.text or ""

    year_el = building.find(f".//{{{NS['bu']}}}yearOfConstruction")
    if year_el is not None and year_el.text:
        info.year_built = int(year_el.text)

    # --- geometry: collect all polygon rings ---
    rings = []
    for pos_list in building.findall(f".//{{{NS['gml']}}}posList"):
        if pos_list.text:
            rings.append(_gml_coords_to_ring(pos_list.text))
    info.footprint_rings = rings

    return info


# ---------------------------------------------------------------------------
# Step 4 — (Optional) Extrude LOD1 mesh with trimesh
# ---------------------------------------------------------------------------

def extrude_lod1(info: BuildingInfo, output_path: str = "building_lod1.obj") -> str:
    """
    Extrude the largest footprint ring by the building height to produce a
    simple LOD1 (box) 3D mesh saved as OBJ.

    Requires: pip install trimesh numpy shapely
    """
    try:
        import numpy as np
        import trimesh
        from shapely.geometry import Polygon as ShapelyPolygon
    except ImportError:
        raise ImportError("Install trimesh, numpy, shapely to use extrude_lod1()")

    if not info.footprint_rings:
        raise ValueError(f"No footprint geometry for {info.refcat}")

    # Use height if known, else estimate from floor count (avg 3 m/floor)
    height = info.height_m or (info.floors_above or 3) * 3.0

    # Pick the largest ring as the outer shell
    outer = max(info.footprint_rings, key=len)

    # Project from lon/lat to metres using a simple local Mercator offset
    # (good enough for a single building; use pyproj for large areas)
    import math
    lon0, lat0 = outer[0]
    R = 6_371_000
    def to_xy(lon, lat):
        x = math.radians(lon - lon0) * R * math.cos(math.radians(lat0))
        y = math.radians(lat - lat0) * R
        return x, y

    poly_2d = ShapelyPolygon([to_xy(lon, lat) for lon, lat in outer])
    if not poly_2d.is_valid:
        poly_2d = poly_2d.buffer(0)

    mesh = trimesh.creation.extrude_polygon(poly_2d, height=height)
    mesh.export(output_path)
    print(f"Saved LOD1 mesh → {output_path}  ({len(mesh.faces)} faces)")
    return output_path


# ---------------------------------------------------------------------------
# Step 5 — GeoJSON export (no extra deps)
# ---------------------------------------------------------------------------

def to_geojson(info: BuildingInfo) -> dict:
    """
    Export building footprint + attributes as a GeoJSON Feature.
    """
    if not info.footprint_rings:
        coordinates = []
    else:
        # GeoJSON Polygon: first ring = exterior, rest = holes
        coordinates = [
            [[lon, lat] for lon, lat in ring]
            for ring in info.footprint_rings
        ]

    return {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": coordinates,
        },
        "properties": {
            "refcat":       info.refcat,
            "address":      info.address,
            "municipality": info.municipality,
            "floors":       info.floors_above,
            "height_m":     info.height_m,
            "current_use":  info.current_use,
            "condition":    info.condition,
            "year_built":   info.year_built,
        },
    }


# ---------------------------------------------------------------------------
# High-level convenience function
# ---------------------------------------------------------------------------

def get_building(refcat: str, srs: str = "EPSG:4326") -> BuildingInfo:
    """
    Full pipeline: refcat → BuildingInfo with geometry + attributes.

    Example
    -------
    >>> b = get_building("4258802XH6045N")
    >>> print(b.floors_above, b.height_m)
    >>> print(b.footprint_rings[0][:3])   # first 3 vertices of outer ring
    """
    # 1. OVC metadata
    try:
        meta = get_ovc_metadata(refcat)
        address      = meta["address"]
        municipality = meta["municipality"]
    except Exception as e:
        print(f"[warn] OVC metadata failed: {e}")
        address = municipality = ""

    # 2. WFS geometry + attributes
    gml_text = fetch_building_gml(refcat, srs)

    # 3. Parse
    info = parse_building_gml(gml_text, refcat)
    info.address      = address
    info.municipality = municipality

    return info


# ---------------------------------------------------------------------------
# CLI / demo
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    refcat = sys.argv[1] if len(sys.argv) > 1 else "4258802XH6045N"
    print(f"\nFetching building: {refcat}\n{'─' * 40}")

    building = get_building(refcat)

    print(f"Address      : {building.address}")
    print(f"Municipality : {building.municipality}")
    print(f"Floors       : {building.floors_above}")
    print(f"Height       : {building.height_m} m")
    print(f"Use          : {building.current_use}")
    print(f"Condition    : {building.condition}")
    print(f"Year built   : {building.year_built}")
    print(f"Footprint rings: {len(building.footprint_rings)}")
    if building.footprint_rings:
        print(f"  Outer ring vertices: {len(building.footprint_rings[0])}")
        print(f"  First vertex (lon, lat): {building.footprint_rings[0][0]}")

    # Export GeoJSON
    gj = to_geojson(building)
    out_json = f"{refcat}_building.geojson"
    with open(out_json, "w") as f:
        json.dump(gj, f, indent=2)
    print(f"\nGeoJSON saved → {out_json}")

    # Export LOD1 OBJ (requires trimesh + shapely)
    try:
        extrude_lod1(building, output_path=f"{refcat}_lod1.obj")
    except ImportError:
        print("(skipping LOD1 export — install trimesh + shapely to enable)")
