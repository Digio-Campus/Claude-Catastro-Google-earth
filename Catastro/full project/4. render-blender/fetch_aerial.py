#!/usr/bin/env python3
"""
fetch_aerial.py
===============
Download a high-resolution aerial ortophoto from the Spanish IGN PNOA WMS
for the area covered by a Catastro GeoJSON parcel.

Source: Plan Nacional de Ortofotografía Aérea (PNOA) — IGN Spain
  Resolution: 25 cm/pixel
  Coverage: All of Spain
  License: CC BY 4.0 — free for any use with attribution
  System: ETRS89 (perfectly aligned with Catastro data)

Usage:
    python fetch_aerial.py <geojson> [options]

Examples:
    python fetch_aerial.py parcela.geojson
    python fetch_aerial.py parcela.geojson --padding 50 --size 4096 --out aerial.jpg
    python fetch_aerial.py parcela.geojson --padding 100 --size 2048 --out bg.jpg

Outputs:
    aerial.jpg        Ortophoto image (JPEG)
    aerial.json       Metadata: bbox, pixel size, origin in metres, etc.
                      (used by render_catastro.py to position the image correctly in Blender)
"""

import argparse
import json
import math
import sys
import urllib.request
import urllib.parse
from pathlib import Path


# ── IGN PNOA WMS ─────────────────────────────────────────────────────────────
# Public service, no API key required
# Documentation: https://www.ign.es/wms-inspire/pnoa-ma?SERVICE=WMS&REQUEST=GetCapabilities

PNOA_WMS_URL  = 'https://www.ign.es/wms-inspire/pnoa-ma'
PNOA_LAYER    = 'OI.OrthoimageCoverage'
PNOA_CRS      = 'EPSG:4326'              # lat/lon, same as Catastro GeoJSON
PNOA_FORMAT   = 'image/jpeg'

# Default headers to avoid 403 from the IGN server
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (compatible; catastro-pipeline/1.0)',
    'Referer':    'https://www.catastro.meh.es/',
    'Accept':     'image/jpeg,image/*',
}


# ── GeoJSON helpers ───────────────────────────────────────────────────────────

def bbox_from_geojson(geojson):
    """Return (min_lon, min_lat, max_lon, max_lat) from GeoJSON bbox or features."""
    if geojson.get('bbox') and len(geojson['bbox']) >= 4:
        b = geojson['bbox']
        return b[0], b[1], b[2], b[3]
    xs, ys = [], []
    for f in geojson.get('features', []):
        for ring in f.get('geometry', {}).get('coordinates', []):
            for pt in ring:
                xs.append(pt[0]); ys.append(pt[1])
    if not xs:
        raise ValueError("No coordinates found in GeoJSON")
    return min(xs), min(ys), max(xs), max(ys)


def bbox_add_padding_m(min_lon, min_lat, max_lon, max_lat, padding_m):
    """Add `padding_m` metres of margin around the bbox, return expanded bbox."""
    cos_lat   = math.cos(math.radians((min_lat + max_lat) / 2))
    lon_per_m = 1 / (111319 * cos_lat)
    lat_per_m = 1 / 110574
    return (
        min_lon - padding_m * lon_per_m,
        min_lat - padding_m * lat_per_m,
        max_lon + padding_m * lon_per_m,
        max_lat + padding_m * lat_per_m,
    )


def bbox_metres(min_lon, min_lat, max_lon, max_lat):
    """Return (width_m, height_m) of the bounding box."""
    cy       = (min_lat + max_lat) / 2
    cos_lat  = math.cos(math.radians(cy))
    width_m  = (max_lon - min_lon) * 111319 * cos_lat
    height_m = (max_lat - min_lat) * 110574
    return width_m, height_m


# ── WMS downloader ────────────────────────────────────────────────────────────

def wms_getmap(min_lon, min_lat, max_lon, max_lat, width_px, height_px):
    """
    Call IGN PNOA WMS GetMap and return the raw image bytes.

    BBOX for EPSG:4326 in WMS 1.3.0 is: minLat,minLon,maxLat,maxLon
    (axis order is lat/lon for geographic CRS in WMS 1.3.0)
    """
    params = {
        'SERVICE': 'WMS',
        'VERSION': '1.3.0',
        'REQUEST': 'GetMap',
        'LAYERS':  PNOA_LAYER,
        'STYLES':  '',
        'CRS':     PNOA_CRS,
        'BBOX':    f'{min_lat:.8f},{min_lon:.8f},{max_lat:.8f},{max_lon:.8f}',
        'WIDTH':   str(width_px),
        'HEIGHT':  str(height_px),
        'FORMAT':  PNOA_FORMAT,
        'TRANSPARENT': 'FALSE',
    }

    url = PNOA_WMS_URL + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            content_type = resp.headers.get('Content-Type', '')
            if 'image' not in content_type:
                body = resp.read(500).decode('utf-8', errors='replace')
                raise RuntimeError(
                    f"WMS returned non-image content ({content_type}):\n{body}"
                )
            return resp.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"WMS HTTP error {e.code}: {e.reason}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"WMS connection error: {e.reason}") from e


# ── Metadata ──────────────────────────────────────────────────────────────────

def build_metadata(min_lon, min_lat, max_lon, max_lat,
                   width_px, height_px, padding_m,
                   original_bbox, image_path):
    """
    Build a metadata dict describing the downloaded image.
    render_catastro.py reads this to size and position the image plane in Blender.
    """
    cy        = (min_lat + max_lat) / 2
    cos_lat   = math.cos(math.radians(cy))
    width_m   = (max_lon - min_lon) * 111319 * cos_lat
    height_m  = (max_lat - min_lat) * 110574

    # Centroid of the *image* bbox (not the building — used as Blender plane origin)
    cx = (min_lon + max_lon) / 2
    cy_geo = (min_lat + max_lat) / 2

    return {
        'image':        str(image_path),
        'source':       'IGN PNOA — CC BY 4.0',
        'crs':          PNOA_CRS,
        'bbox':         [min_lon, min_lat, max_lon, max_lat],
        'original_bbox': list(original_bbox),
        'padding_m':    padding_m,
        'width_m':      round(width_m, 2),
        'height_m':     round(height_m, 2),
        'width_px':     width_px,
        'height_px':    height_px,
        'm_per_px':     round(width_m / width_px, 4),
        'centroid_lon': cx,
        'centroid_lat': cy_geo,
    }


# ── Main ──────────────────────────────────────────────────────────────────────

def fetch(geojson_path, padding_m=80, size_px=4096, out_path=None):
    geojson_path = Path(geojson_path)
    if not geojson_path.exists():
        raise FileNotFoundError(f"GeoJSON not found: {geojson_path}")

    with open(geojson_path, encoding='utf-8') as f:
        geojson = json.load(f)

    # Determine output paths
    if out_path is None:
        out_path = geojson_path.parent / 'aerial.jpg'
    else:
        out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = out_path.with_suffix('.json')

    bar = '=' * 60
    print(f"\n{bar}")
    print("  PNOA Aerial Image Downloader")
    print(f"{bar}")
    print(f"  GeoJSON: {geojson_path.name}")
    print(f"  Output:  {out_path}")

    # Compute bounding box
    orig_bbox = bbox_from_geojson(geojson)
    orig_w, orig_h = bbox_metres(*orig_bbox)
    print(f"\n  Parcel bbox: {orig_w:.1f}m × {orig_h:.1f}m")

    padded_bbox = bbox_add_padding_m(*orig_bbox, padding_m)
    pad_w, pad_h = bbox_metres(*padded_bbox)
    print(f"  Image bbox:  {pad_w:.1f}m × {pad_h:.1f}m  (padding: {padding_m}m/side)")

    # Compute pixel dimensions maintaining aspect ratio
    aspect = pad_w / pad_h
    if aspect >= 1:
        w_px = size_px
        h_px = max(1, round(size_px / aspect))
    else:
        h_px = size_px
        w_px = max(1, round(size_px * aspect))

    m_per_px = pad_w / w_px
    print(f"  Resolution:  {w_px}×{h_px}px  ({m_per_px:.3f}m/px)")
    print(f"\n  Downloading from IGN PNOA WMS...")

    img_bytes = wms_getmap(*padded_bbox, w_px, h_px)
    print(f"  ✓ Received {len(img_bytes):,} bytes ({len(img_bytes)/1024:.0f} KB)")

    # Verify it's a real JPEG (starts with FF D8)
    if img_bytes[:2] != b'\xff\xd8':
        raise RuntimeError(
            f"Response is not a JPEG image. "
            f"First bytes: {img_bytes[:20].hex()}\n"
            f"Content: {img_bytes[:200].decode('utf-8', errors='replace')}"
        )

    # Save image
    out_path.write_bytes(img_bytes)
    print(f"  ✓ Image saved: {out_path}")

    # Save metadata
    meta = build_metadata(
        *padded_bbox, w_px, h_px, padding_m, orig_bbox, out_path
    )
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"  ✓ Metadata:   {meta_path}")

    print(f"\n{bar}")
    print(f"  ✓ DONE")
    print(f"     Image:     {out_path.name}  ({w_px}×{h_px}px)")
    print(f"     Real size: {pad_w:.1f}m × {pad_h:.1f}m")
    print(f"     Scale:     {m_per_px:.4f}m/px")
    print(f"     Source:    IGN PNOA — CC BY 4.0")
    print(f"{bar}\n")

    return out_path, meta_path


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Download PNOA aerial ortophoto from IGN WMS for a Catastro parcel',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic usage (80m padding, 4096px):
  python fetch_aerial.py 4258802XH6045N0002RP.geojson

  # More padding for wider context shot:
  python fetch_aerial.py parcela.geojson --padding 150 --out context.jpg

  # Smaller image for faster render tests:
  python fetch_aerial.py parcela.geojson --size 1024 --out test.jpg

  # Full pipeline:
  python fetch_aerial.py parcela.geojson --padding 80 --size 4096 --out aerial.jpg
  blender --background --python render_catastro.py -- \\
      --glb building.glb --aerial aerial.jpg \\
      --geojson parcela.geojson --out render.png
        """
    )
    parser.add_argument('geojson',
                        help='Path to <refcat>.geojson from catastro_extractor.py')
    parser.add_argument('--padding', type=float, default=80,
                        metavar='M',
                        help='Metres of context around the parcel (default: 80)')
    parser.add_argument('--size', type=int, default=4096,
                        metavar='PX',
                        help='Longest side of the output image in pixels (default: 4096)')
    parser.add_argument('--out', type=str, default=None,
                        help='Output image path (default: <geojson_dir>/aerial.jpg)')

    args = parser.parse_args()

    try:
        fetch(args.geojson, args.padding, args.size, args.out)
    except Exception as e:
        print(f"\n✗ ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
