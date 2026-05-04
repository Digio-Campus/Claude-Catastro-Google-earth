"""
building_orientation_v2.py
==========================
What changed from v1 — lessons learned from live testing:

SPEED
  • Parallel HTTP with ThreadPoolExecutor (max 6 workers).
    All refcats are fetched simultaneously → ~6x faster.

API FIXES
  • OVC requires exactly 14 characters. Always trim refcat[:14].
  • The INSPIRE WFS attribute filter (PropertyIsEqualTo) is broken:
    it ignores the filter and returns all features in the tile.
    → Now uses BBOX queries centered on the OVC centroid instead.
  • After the BBOX query, the exact parcel is found by matching
    nationalCadastralReference in the response. Falls back to the
    nearest-centroid parcel if the exact refcat is not present
    (can happen when the Catastro internal code ≠ INSPIRE code).

CONCEPTUAL DISTINCTION  ← biggest change
  Urban parcel (no 'A' at position 5):
    The WFS polygon IS the building footprint.
    Orientation = direction the main facade faces
                = perpendicular to the longest edge.
    This is a fixed, measurable fact.

  Rustic / agricultural parcel ('A' at position 5):
    The WFS polygon is a LAND BOUNDARY, not a building.
    "Orientación de la parcela" ≠ "orientación de la vivienda".
    The parcel axis gives the terrain's longitudinal direction,
    but the future building can (and should) be rotated within
    the plot to maximise solar gain (South-facing in Spain).
    → Script reports:
        - Parcel axis (azimuth of longest boundary edge)
        - Deviation from South (how far from ideal solar orientation)
        - Solar score 0-100
        - Design recommendation for the building disposition

Usage
-----
  pip install requests
  python building_orientation_v2.py

  Or import and call run(list_of_refcats) from your own code.
"""

import math
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────

OVC_URL = (
    "https://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/"
    "OVCCoordenadas.asmx/Consulta_CPMRC"
)
WFS_URL = "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"

TIMEOUT    = 20      # seconds per HTTP request
BBOX_DEG   = 0.0012  # ~130 m radius around centroid for WFS BBOX query
MAX_WORKERS = 6      # parallel fetches

NS_GML = "http://www.opengis.net/gml/3.2"
NS_CP  = "http://inspire.ec.europa.eu/schemas/cp/4.0"

# ─────────────────────────────────────────────────────────────────────────────
# Geometry helpers
# ─────────────────────────────────────────────────────────────────────────────

def parse_poslist(text: str) -> list[tuple[float, float]]:
    """GML posList (lat lon lat lon …) → [(lon, lat), …]"""
    nums = list(map(float, text.split()))
    return [(nums[i + 1], nums[i]) for i in range(0, len(nums) - 1, 2)]


def compass_bearing(p1: tuple, p2: tuple) -> float:
    """Compass bearing of vector p1→p2 in (lon, lat) space. 0°=N, 90°=E."""
    dlon = p2[0] - p1[0]
    dlat = p2[1] - p1[1]
    return math.degrees(math.atan2(dlon, dlat)) % 360


def longest_edge_bearing(coords: list[tuple]) -> float | None:
    """Bearing of the longest edge in a polygon ring."""
    best_len, best_b = 0.0, None
    for i in range(len(coords) - 1):
        length = math.hypot(
            coords[i + 1][0] - coords[i][0],
            coords[i + 1][1] - coords[i][1],
        )
        if length > best_len:
            best_len = length
            best_b = compass_bearing(coords[i], coords[i + 1])
    return best_b


def facade_from_edge(edge_bearing: float) -> tuple[float, str, str]:
    """
    The facade is perpendicular to the longest edge.
    Returns (azimuth°, cardinal_name, arrow_symbol).
    """
    az = (edge_bearing + 90) % 360
    if az >= 315 or az < 45:
        return az, "North", "↑"
    elif az < 135:
        return az, "East", "→"
    elif az < 225:
        return az, "South", "↓"
    else:
        return az, "West", "←"


def axis_label(axis_deg: float) -> str:
    """Human-readable axis from 0–180° (building/parcel long axis)."""
    if axis_deg < 22.5 or axis_deg > 157.5:
        return "N–S"
    elif axis_deg < 67.5:
        return "NE–SW"
    elif axis_deg < 112.5:
        return "E–W"
    else:
        return "NW–SE"


def solar_score(azimuth_deg: float) -> tuple[float, str]:
    """
    Solar gain score for Spain (Northern Hemisphere).
    Ideal = South (180°). Score 0–100.
    """
    diff = abs(((azimuth_deg - 180) + 180) % 360 - 180)  # 0…180
    score = round(100 * (1 - diff / 180), 1)
    if diff <= 15:
        label = "Excellent — ≤15° from South"
    elif diff <= 30:
        label = "Good — ≤30° from South"
    elif diff <= 60:
        label = "Acceptable — ≤60° from South"
    elif diff <= 90:
        label = "Poor — facing East or West"
    else:
        label = "Very poor — facing North"
    return score, label


# ─────────────────────────────────────────────────────────────────────────────
# Refcat utilities
# ─────────────────────────────────────────────────────────────────────────────

def trim14(refcat: str) -> str:
    """OVC API requires exactly 14 characters."""
    return refcat[:14]


def is_rustic(refcat: str) -> bool:
    """
    Rustic (agricultural) parcels have 'A' at index 5 of the refcat.
    e.g.  19403A00501390  →  rustic
          9872021VH5797S  →  urban
    """
    return len(refcat) >= 6 and refcat[5].upper() == "A"


# ─────────────────────────────────────────────────────────────────────────────
# API calls
# ─────────────────────────────────────────────────────────────────────────────

def get_centroid(refcat14: str) -> tuple[float, float, str]:
    """
    Call OVC to get (lon, lat, address) for a 14-char refcat.
    Raises ValueError on API error.
    """
    resp = requests.get(
        OVC_URL,
        params={"Provincia": "", "Municipio": "", "SRS": "EPSG:4326", "RC": refcat14},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    ns = "http://www.catastro.meh.es/"

    def find(tag):
        el = root.find(f".//{{{ns}}}{tag}")
        return el.text.strip() if el is not None and el.text else None

    if find("cuerr") not in (None, "0"):
        desc = find("des") or "unknown error"
        raise ValueError(f"OVC error {find('cod')}: {desc}")

    xcen = find("xcen")
    ycen = find("ycen")
    if xcen is None or ycen is None:
        raise ValueError("OVC returned no coordinates")

    return float(xcen), float(ycen), find("ldt") or ""


def get_parcel_polygon(
    lon: float, lat: float, target_rc14: str
) -> tuple[list[tuple] | None, bool]:
    """
    WFS BBOX query around (lon, lat).
    Returns (polygon_coords, exact_match_found).

    Strategy:
      1. Look for the parcel whose nationalCadastralReference == target_rc14.
      2. If not found (can happen when Catastro internal codes differ from
         INSPIRE codes), fall back to the parcel whose referencePoint is
         closest to (lon, lat).
    """
    bbox = (
        f"{lat - BBOX_DEG},{lon - BBOX_DEG},"
        f"{lat + BBOX_DEG},{lon + BBOX_DEG},"
        "urn:ogc:def:crs:EPSG::4326"
    )
    resp = requests.get(
        WFS_URL,
        params={
            "SERVICE": "WFS",
            "VERSION": "2.0.0",
            "REQUEST": "GetFeature",
            "TYPENAMES": "cp:CadastralParcel",
            "SRSNAME": "EPSG:4326",
            "BBOX": bbox,
        },
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.content)

    exact_poly  = None
    nearest_poly = None
    nearest_dist = float("inf")

    for parcel in root.iter(f"{{{NS_CP}}}CadastralParcel"):
        # Get refcat
        ref_el = parcel.find(f"{{{NS_CP}}}nationalCadastralReference")
        refval = ref_el.text.strip() if ref_el is not None and ref_el.text else ""

        # Get polygon (first posList)
        pos_el = parcel.find(f".//{{{NS_GML}}}posList")
        if pos_el is None or not pos_el.text:
            continue
        coords = parse_poslist(pos_el.text)
        if len(coords) < 3:
            continue

        # Exact match check
        if refval == target_rc14:
            exact_poly = coords
            break

        # Nearest-centroid fallback
        rp_el = parcel.find(f".//{{{NS_GML}}}pos")
        if rp_el is not None and rp_el.text:
            rp = list(map(float, rp_el.text.split()))
            rp_lon, rp_lat = rp[1], rp[0]
            dist = math.hypot(rp_lon - lon, rp_lat - lat)
            if dist < nearest_dist:
                nearest_dist = dist
                nearest_poly = coords

    if exact_poly is not None:
        return exact_poly, True
    return nearest_poly, False


# ─────────────────────────────────────────────────────────────────────────────
# Per-refcat processor (runs in thread)
# ─────────────────────────────────────────────────────────────────────────────

def process(refcat: str) -> dict:
    rc14   = trim14(refcat)
    rustic = is_rustic(refcat)
    result = {"refcat": refcat, "rc14": rc14, "rustic": rustic, "error": None}

    # ── Step 1: centroid from OVC ────────────────────────────────────────────
    try:
        lon, lat, address = get_centroid(rc14)
        result.update({"lon": lon, "lat": lat, "address": address})
    except Exception as exc:
        result["error"] = f"OVC: {exc}"
        return result

    # ── Step 2: parcel polygon from WFS BBOX ─────────────────────────────────
    try:
        coords, exact = get_parcel_polygon(lon, lat, rc14)
        result["exact_match"] = exact
        if coords is None:
            result["error"] = "WFS: no polygon returned"
            return result
    except Exception as exc:
        result["error"] = f"WFS: {exc}"
        return result

    # ── Step 3: geometry ──────────────────────────────────────────────────────
    edge_b = longest_edge_bearing(coords)
    if edge_b is None:
        result["error"] = "Polygon degenerate"
        return result

    axis = edge_b % 180
    result["edge_bearing"] = round(edge_b, 1)
    result["axis"]         = round(axis, 1)
    result["axis_label"]   = axis_label(axis)

    # ── Step 4: orientation interpretation ───────────────────────────────────
    if not rustic:
        # ── Urban building ───────────────────────────────────────────────────
        # The cadastral parcel polygon IS the building footprint.
        # The main facade faces perpendicular to the longest edge.
        az, cardinal, arrow = facade_from_edge(edge_b)
        score, slabel = solar_score(az)
        result.update({
            "type":           "Urban building",
            "facade_azimuth": round(az, 1),
            "facade_cardinal": cardinal,
            "facade_arrow":   arrow,
            "solar_score":    score,
            "solar_label":    slabel,
        })
    else:
        # ── Rustic / land parcel ─────────────────────────────────────────────
        # KEY DISTINCTION: "orientación de la parcela" ≠ "orientación de la
        # vivienda". The parcel polygon is the land boundary. A building placed
        # on this parcel can be rotated freely (within planning rules) to
        # maximise solar gain. In Spain (N hemisphere), South-facing is best.
        #
        # We report:
        #   • The parcel's own axis (longest boundary edge direction)
        #   • How far that axis deviates from ideal South-facing (180°)
        #   • A solar score for the parcel's natural orientation
        #   • A practical recommendation for building disposition
        parcel_az = round((edge_b + 90) % 360, 1)   # same calc as urban facade
        dev = abs(((parcel_az - 180) + 180) % 360 - 180)
        score, slabel = solar_score(parcel_az)

        if dev <= 20:
            rec = (
                "✅ Parcel axis already near South. "
                "Align the building parallel to the longest boundary edge "
                "to maximise winter solar gain and natural ventilation."
            )
        elif dev <= 45:
            rec = (
                "⚠️  Parcel axis is moderately off South. "
                "Rotate the building floor plan up to "
                f"{round(dev)}° clockwise/anticlockwise within the plot "
                "to approach South-facing. Check local planning rules first."
            )
        else:
            rec = (
                "❌ Parcel axis is significantly off South "
                f"({round(dev)}° deviation). "
                "The building should be rotated independently of the parcel "
                "boundary to face South. Consider rear-garden orientation, "
                "roof overhangs for summer shading, and cross-ventilation "
                "from the prevailing wind direction."
            )

        result.update({
            "type":              "Rustic land parcel",
            "parcel_azimuth":    parcel_az,
            "south_deviation":   round(dev, 1),
            "solar_score":       score,
            "solar_label":       slabel,
            "recommendation":    rec,
        })

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Runner
# ─────────────────────────────────────────────────────────────────────────────

def run(refcats: list[str]) -> list[dict]:
    """
    Process all refcats in parallel. Returns list of result dicts.
    """
    print(f"\n🔍  Processing {len(refcats)} refcats in parallel "
          f"(max {MAX_WORKERS} workers)…\n")

    results = [None] * len(refcats)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(process, rc): i for i, rc in enumerate(refcats)}
        for future in as_completed(futures):
            idx = futures[future]
            try:
                results[idx] = future.result()
            except Exception as exc:
                results[idx] = {"refcat": refcats[idx], "error": str(exc)}

    # ── Print detailed results ────────────────────────────────────────────────
    BAR = "═" * 74
    print(BAR)
    for r in results:
        if r is None:
            continue
        print()
        icon = "❌" if r.get("error") else ("🌾" if r.get("rustic") else "🏠")
        print(f"  {icon}  {r['refcat']}")

        if r.get("error"):
            print(f"      ERROR: {r['error']}")
            continue

        print(f"      {r['address']}")
        print(f"      Centroid : lon={r['lon']:.5f}  lat={r['lat']:.5f}")
        print(f"      Type     : {r['type']}")
        print(f"      WFS match: {'✅ Exact' if r['exact_match'] else '⚠️  Nearest neighbour'}")
        print(f"      Axis     : {r['axis']:.1f}°  ({r['axis_label']})")

        if not r["rustic"]:
            print(f"      Facade   : {r['facade_arrow']} {r['facade_cardinal']}  "
                  f"({r['facade_azimuth']:.1f}°)")
            print(f"      Solar    : {r['solar_score']}/100  —  {r['solar_label']}")
        else:
            print(f"      Parcel azimuth : {r['parcel_azimuth']:.1f}°")
            print(f"      From South     : {r['south_deviation']:.1f}°")
            print(f"      Solar score    : {r['solar_score']}/100  —  {r['solar_label']}")
            print(f"      Recommendation : {r['recommendation']}")

    # ── Summary table ─────────────────────────────────────────────────────────
    print(f"\n{BAR}")
    print("  SUMMARY")
    print(BAR)
    print(f"  {'Refcat':<24} {'Location':<28} {'Orientation':<22} {'Solar'}")
    print(f"  {'─'*24} {'─'*28} {'─'*22} {'─'*6}")
    for r in results:
        if r is None or r.get("error"):
            loc = "—"
            ori = "ERROR"
            sol = "—"
        else:
            loc = (r["address"].split(",")[0])[:27]
            if not r["rustic"]:
                ori = f"{r['facade_arrow']} {r['facade_cardinal']} ({r['facade_azimuth']:.0f}°)"
            else:
                ori = f"Parcel {r['parcel_azimuth']:.0f}° (land)"
            sol = f"{r['solar_score']}/100"
        print(f"  {r['refcat']:<24} {loc:<28} {ori:<22} {sol}")
    print()

    return results


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    REFCATS = [
        "9872021VH5797S0001UX",   # Urban  — C/ Gloria, Santa Cruz de Mudela
        "19403A005013900000KG",   # Rustic — Zaorejas, Guadalajara
        "47206A019000490000GZ",   # Rustic — Villafrechos, Valladolid
        "22301A006000070000ZG",   # Rustic — Sena, Huesca
        "3949405XG4934N0001UJ",   # Urban  — Librilla, Murcia
        "8949412WF4884N0001HR",   # Urban  — Benahadux, Almería
    ]
    run(REFCATS)
