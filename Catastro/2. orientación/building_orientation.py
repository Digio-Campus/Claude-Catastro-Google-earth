"""
building_orientation.py
=======================
Compares two methods for extracting the orientation (main façade bearing)
of Spanish buildings from public, key-free data sources.

METHOD 1 – Catastro INSPIRE WFS
  Fetches the cadastral parcel polygon → finds the longest edge → computes
  its compass bearing.  100% geometric; no image processing.

METHOD 2 – PNOA aerial imagery (IGN WMS) + OpenCV
  Downloads a 512×512 aerial photo centred on the building → Canny edge
  detection → Hough line transform → dominant angle cluster.

Dependencies
------------
  pip install requests shapely opencv-python numpy matplotlib pandas

Usage
-----
  python building_orientation.py          # runs all 10, saves results.csv + plot.png
"""

import math, time, requests, xml.etree.ElementTree as ET
import numpy as np
import cv2
from shapely.geometry import Polygon
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import pandas as pd


# ─────────────────────────────────────────────────────────────
# 10 BUILDINGS  (refcat, human label)
# ─────────────────────────────────────────────────────────────
BUILDINGS = [
    ("9872021VH5797S0001UX",  "Manzanares – Bloque residencial"),
    ("4258802XH6045N0001FZ",  "Madrid – Prado Museum"),
    ("7537903VK4773H0001IU",  "Madrid – Palacio Real"),
    ("0069501DF3806N0001UX",  "Barcelona – Sagrada Família area"),
    ("5328502TF3352N0001AZ",  "Sevilla – Catedral"),
    ("4900601WN3040N0001SU",  "Bilbao – Guggenheim"),
    ("3281304VG5138B0001QI",  "Granada – Alhambra gate"),
    ("1717301NH2411N0001SQ",  "Santiago de Compostela – Catedral"),
    ("3948301YJ2694N0001HA",  "Valencia – Arts i Ciències"),
    ("4382501XM7148B0001GS",  "Zaragoza – Basílica Pilar"),
]


# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

def bearing(p1, p2):
    """Compass bearing (0°=N, 90°=E, …) of the vector p1→p2 (lon, lat)."""
    dlon = p2[0] - p1[0]
    dlat = p2[1] - p1[1]
    b = math.degrees(math.atan2(dlon, dlat)) % 360
    return b


def edge_bearing(coords):
    """Return the bearing of the longest edge in a coordinate ring."""
    best_len, best_b = 0, None
    for i in range(len(coords) - 1):
        p1, p2 = coords[i], coords[i + 1]
        # use Euclidean length in degrees (fine for small polygons)
        length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if length > best_len:
            best_len = length
            best_b = bearing(p1, p2)
    # normalise to 0–180° (we don't care about facing direction)
    return best_b % 180 if best_b is not None else None


def normalize_bearing(b):
    """Collapse to 0–180° (building axis, not direction)."""
    return b % 180 if b is not None else None


def angular_diff(a, b):
    """Smallest angle between two axis bearings (0–90°)."""
    if a is None or b is None:
        return None
    d = abs(a - b) % 180
    return min(d, 180 - d)


# ─────────────────────────────────────────────────────────────
# METHOD 1 – INSPIRE WFS
# ─────────────────────────────────────────────────────────────
NS = {
    "wfs":  "http://www.opengis.net/wfs/2.0",
    "cp":   "urn:x-inspire:specification:gmlas:CadastralParcels:3.0",
    "gml":  "http://www.opengis.net/gml/3.2",
}

WFS_URL = "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"


def get_parcel_polygon_wfs(refcat14):
    """Fetch cadastral parcel polygon via INSPIRE WFS. Returns Shapely polygon or None."""
    filt = (
        "<fes:Filter xmlns:fes='http://www.opengis.net/fes/2.0' "
        "xmlns:cp='urn:x-inspire:specification:gmlas:CadastralParcels:3.0'>"
        "<fes:PropertyIsEqualTo>"
        "<fes:ValueReference>cp:nationalCadastralReference</fes:ValueReference>"
        f"<fes:Literal>{refcat14}</fes:Literal>"
        "</fes:PropertyIsEqualTo>"
        "</fes:Filter>"
    )
    params = {
        "SERVICE":    "WFS",
        "VERSION":    "2.0.0",
        "REQUEST":    "GetFeature",
        "TYPENAMES":  "cp:CadastralParcel",
        "SRSNAME":    "EPSG:4326",
        "Filter":     filt,
    }
    try:
        r = requests.get(WFS_URL, params=params, timeout=20)
        r.raise_for_status()
    except Exception as e:
        print(f"  [WFS error] {e}")
        return None

    root = ET.fromstring(r.text)
    # look for posList or coordinates inside gml:Polygon
    pos_lists = root.findall(".//{http://www.opengis.net/gml/3.2}posList")
    if not pos_lists:
        pos_lists = root.findall(".//{http://www.opengis.net/gml/3.2}coordinates")
    if not pos_lists:
        print(f"  [WFS] no geometry found in response")
        return None

    raw = pos_lists[0].text.strip().split()
    # posList is: lat lon lat lon ... (axis order for EPSG:4326 in GML3)
    coords = [(float(raw[i+1]), float(raw[i])) for i in range(0, len(raw)-1, 2)]
    if len(coords) < 3:
        return None
    return Polygon(coords)


def method1_wfs(refcat):
    """Return axis bearing (0–180°) from WFS polygon, or None on failure."""
    refcat14 = refcat[:14]
    poly = get_parcel_polygon_wfs(refcat14)
    if poly is None:
        return None
    coords = list(poly.exterior.coords)
    b = edge_bearing(coords)
    return normalize_bearing(b)


# ─────────────────────────────────────────────────────────────
# OVC – get centroid coordinates (needed for Method 2)
# ─────────────────────────────────────────────────────────────
OVC_URL = ("https://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/"
           "OVCCoordenadas.asmx/Consulta_CPMRC")


def get_centroid_ovc(refcat):
    """Return (lon, lat) from OVC, or None."""
    params = {"Provincia": "", "Municipio": "", "SRS": "EPSG:4326", "RC": refcat}
    try:
        r = requests.get(OVC_URL, params=params, timeout=15)
        r.raise_for_status()
        root = ET.fromstring(r.text)
        ns = {"c": "http://www.catastro.meh.es/"}
        xc = root.find(".//c:xcen", ns) or root.find(".//xcen")
        yc = root.find(".//c:ycen", ns) or root.find(".//ycen")
        if xc is not None and yc is not None:
            return float(xc.text), float(yc.text)
    except Exception as e:
        print(f"  [OVC error] {e}")
    return None


# ─────────────────────────────────────────────────────────────
# METHOD 2 – PNOA aerial imagery + OpenCV
# ─────────────────────────────────────────────────────────────
PNOA_WMS = "https://www.ign.es/wms-inspire/pnoa-ma"


def fetch_pnoa(lon, lat, size_m=60, px=512):
    """
    Download a PNOA aerial tile centred on (lon, lat).
    size_m: half-width of the bounding box in metres.
    Returns a numpy BGR image or None.
    """
    # approximate degrees per metre at this latitude
    deg_per_m_lat = 1 / 111320
    deg_per_m_lon = 1 / (111320 * math.cos(math.radians(lat)))
    d_lat = size_m * deg_per_m_lat
    d_lon = size_m * deg_per_m_lon

    bbox = f"{lon-d_lon},{lat-d_lat},{lon+d_lon},{lat+d_lat}"
    params = {
        "SERVICE":     "WMS",
        "VERSION":     "1.3.0",
        "REQUEST":     "GetMap",
        "LAYERS":      "OI.OrthoimageCoverage",
        "STYLES":      "",
        "FORMAT":      "image/jpeg",
        "CRS":         "EPSG:4326",
        "BBOX":        f"{lat-d_lat},{lon-d_lon},{lat+d_lat},{lon+d_lon}",
        "WIDTH":       px,
        "HEIGHT":      px,
    }
    try:
        r = requests.get(PNOA_WMS, params=params, timeout=25)
        r.raise_for_status()
        arr = np.frombuffer(r.content, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return img
    except Exception as e:
        print(f"  [PNOA error] {e}")
        return None


def dominant_angle_hough(img):
    """
    Detect the dominant building edge angle (0–180°) using Canny + HoughLinesP.
    Returns angle in degrees or None.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # CLAHE to improve contrast on aerial images
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)

    edges = cv2.Canny(gray, 40, 120, apertureSize=3)

    lines = cv2.HoughLinesP(
        edges, rho=1, theta=np.pi/180,
        threshold=60, minLineLength=30, maxLineGap=8
    )
    if lines is None or len(lines) == 0:
        return None

    angles = []
    weights = []
    for x1, y1, x2, y2 in lines[:, 0]:
        length = math.hypot(x2-x1, y2-y1)
        angle = math.degrees(math.atan2(y2-y1, x2-x1)) % 180
        angles.append(angle)
        weights.append(length)

    # weighted circular mean on 0–180° space
    # map to unit circle doubled (to handle 0/180 wrap)
    sin_sum = sum(w * math.sin(2 * math.radians(a)) for a, w in zip(angles, weights))
    cos_sum = sum(w * math.cos(2 * math.radians(a)) for a, w in zip(angles, weights))
    dominant = math.degrees(math.atan2(sin_sum, cos_sum)) / 2 % 180
    return dominant


def method2_pnoa(lon, lat):
    """Return axis bearing (0–180°) from PNOA imagery, or None."""
    img = fetch_pnoa(lon, lat)
    if img is None:
        return None
    angle = dominant_angle_hough(img)
    if angle is None:
        return None
    # OpenCV image angle → compass bearing:
    # In the image, x increases East, y increases South.
    # angle=0° means horizontal (East-West) → compass bearing 90°
    compass = (90 - angle) % 180
    return compass


# ─────────────────────────────────────────────────────────────
# MAIN LOOP
# ─────────────────────────────────────────────────────────────

def run():
    results = []
    for refcat, label in BUILDINGS:
        print(f"\n{'='*60}")
        print(f"  {label}")
        print(f"  RC: {refcat}")

        # ── Method 1 ──────────────────────────────────────────
        print("  → Method 1: INSPIRE WFS …")
        m1 = method1_wfs(refcat)
        print(f"     WFS bearing:  {m1:.1f}°" if m1 is not None else "     WFS bearing:  FAILED")
        time.sleep(0.5)  # be polite to the server

        # ── Coordinates for Method 2 ───────────────────────────
        print("  → Getting centroid from OVC …")
        coord = get_centroid_ovc(refcat)
        if coord is None:
            print("     Centroid: FAILED — skipping Method 2")
            m2 = None
        else:
            lon, lat = coord
            print(f"     Centroid: lon={lon:.5f}, lat={lat:.5f}")

            # ── Method 2 ───────────────────────────────────────
            print("  → Method 2: PNOA imagery + OpenCV …")
            m2 = method2_pnoa(lon, lat)
            print(f"     PNOA bearing: {m2:.1f}°" if m2 is not None else "     PNOA bearing: FAILED")

        diff = angular_diff(m1, m2)
        print(f"  → Difference: {diff:.1f}°" if diff is not None else "  → Difference: N/A")

        results.append({
            "refcat":         refcat,
            "label":          label,
            "method1_wfs":    round(m1, 1) if m1 is not None else None,
            "method2_pnoa":   round(m2, 1) if m2 is not None else None,
            "diff_deg":       round(diff, 1) if diff is not None else None,
        })
        time.sleep(0.5)

    # ── Save CSV ───────────────────────────────────────────────
    df = pd.DataFrame(results)
    df.to_csv("results.csv", index=False)
    print("\n\nResults saved to results.csv")
    print(df.to_string(index=False))

    # ── Plot ───────────────────────────────────────────────────
    plot_results(df)


# ─────────────────────────────────────────────────────────────
# PLOT
# ─────────────────────────────────────────────────────────────

def plot_results(df):
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    fig.suptitle("Building Orientation: INSPIRE WFS vs PNOA+OpenCV", fontsize=14, fontweight="bold")

    # ── Left: scatter comparison ───────────────────────────────
    ax = axes[0]
    valid = df.dropna(subset=["method1_wfs", "method2_pnoa"])
    ax.plot([0, 180], [0, 180], "k--", alpha=0.3, label="Perfect agreement")
    ax.scatter(valid["method1_wfs"], valid["method2_pnoa"],
               s=90, zorder=3, color="#2563EB")
    for _, row in valid.iterrows():
        ax.annotate(row["label"].split("–")[-1].strip(),
                    (row["method1_wfs"], row["method2_pnoa"]),
                    textcoords="offset points", xytext=(6, 4), fontsize=7)
    ax.set_xlabel("Method 1 – INSPIRE WFS bearing (°)", fontsize=10)
    ax.set_ylabel("Method 2 – PNOA + OpenCV bearing (°)", fontsize=10)
    ax.set_xlim(0, 180); ax.set_ylim(0, 180)
    ax.set_aspect("equal")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8)
    ax.set_title("Agreement scatter", fontsize=11)

    # ── Right: grouped bar ─────────────────────────────────────
    ax2 = axes[1]
    short_labels = [r["label"].split("–")[-1].strip() for _, r in df.iterrows()]
    x = np.arange(len(df))
    w = 0.35

    bars1 = ax2.bar(x - w/2, df["method1_wfs"].fillna(0), w,
                    label="Method 1 (WFS)", color="#2563EB", alpha=0.85)
    bars2 = ax2.bar(x + w/2, df["method2_pnoa"].fillna(0), w,
                    label="Method 2 (PNOA)", color="#16A34A", alpha=0.85)

    # mark failed bars in grey
    for i, (_, row) in enumerate(df.iterrows()):
        if pd.isna(row["method1_wfs"]):
            ax2.bar(i - w/2, 5, w, color="#9CA3AF", alpha=0.5, hatch="//")
        if pd.isna(row["method2_pnoa"]):
            ax2.bar(i + w/2, 5, w, color="#9CA3AF", alpha=0.5, hatch="//")

    ax2.set_xticks(x)
    ax2.set_xticklabels(short_labels, rotation=35, ha="right", fontsize=8)
    ax2.set_ylabel("Bearing (°, axis 0–180°)", fontsize=10)
    ax2.set_ylim(0, 200)
    ax2.legend(fontsize=9)
    ax2.grid(axis="y", alpha=0.3)
    ax2.set_title("Per-building comparison", fontsize=11)

    # annotate diff
    for i, (_, row) in enumerate(df.iterrows()):
        if not pd.isna(row["diff_deg"]):
            color = "#16A34A" if row["diff_deg"] <= 10 else "#DC2626"
            ax2.text(i, max(row["method1_wfs"] or 0, row["method2_pnoa"] or 0) + 4,
                     f"Δ{row['diff_deg']:.0f}°", ha="center", fontsize=7,
                     color=color, fontweight="bold")

    plt.tight_layout()
    plt.savefig("orientation_comparison.png", dpi=150, bbox_inches="tight")
    print("Plot saved to orientation_comparison.png")
    plt.show()


if __name__ == "__main__":
    run()
