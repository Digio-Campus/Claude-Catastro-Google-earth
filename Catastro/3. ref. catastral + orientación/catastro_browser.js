#!/usr/bin/env node
/**
 * catastro_browser.js
 * ===================
 * Headless browser extractor for Spanish Catastro 3D building data.
 * Uses Playwright (Chromium) to navigate the Catastro Visor3D page and
 * extract the edificio3D_geojson variable directly from the page JS context.
 *
 * No CORS issues — runs as a real browser, not an HTTP client.
 * No authentication needed — the CAPTCHA token is embedded in the page HTML.
 *
 * Called by catastro_extractor.py via subprocess.
 * Output: JSON written to stdout.
 *
 * Usage:
 *   node catastro_browser.js <refcat>
 *
 * Example:
 *   node catastro_browser.js 4258802XH6045N0002RP
 */

'use strict';

const { chromium } = require('playwright');

const CATASTRO_VISOR_URL =
    'https://www1.sedecatastro.gob.es/Cartografia/FXCC/Visor3D.aspx';

const TIMEOUT_MS  = 45000;  // page load timeout
const NETWORK_IDLE_MS = 5000; // wait for JS to run after page load

/** Write JSON result to stdout and exit. */
function done(payload) {
    process.stdout.write(JSON.stringify(payload));
    process.exit(payload.success ? 0 : 1);
}

/** Parse GML posList text (lat lon lat lon ...) into [[lon, lat], ...] */
function parsePosListLatLon(text) {
    const nums = text.trim().split(/\s+/).map(Number);
    const coords = [];
    for (let i = 0; i < nums.length - 1; i += 2) {
        coords.push([nums[i + 1], nums[i]]);  // swap: GML is lat/lon
    }
    return coords;
}

/** Parse GML posList text (x y x y ...) in EPSG:3857 — returns [[x, y], ...] */
function parsePosListXY(text) {
    const nums = text.trim().split(/\s+/).map(Number);
    const coords = [];
    for (let i = 0; i < nums.length - 1; i += 2) {
        coords.push([nums[i], nums[i + 1]]);
    }
    return coords;
}

/** EPSG:3857 → [lon, lat] */
function merc3857ToLonLat(x, y) {
    const r = 6378137;
    const lon = (x * 180) / (Math.PI * r);
    const lat = (2 * Math.atan(Math.exp(y / r)) - Math.PI / 2) * (180 / Math.PI);
    return [lon, lat];
}

/**
 * Parse the GML returned by the Catastro getBuildings endpoint.
 * Returns an array of { localId, floorsAbove, floorsBelow, ring: [[lon, lat]] }
 */
function parseBuildingGml(gmlText, targetPrefix) {
    const parts = [];

    // Match each BuildingPart block
    const partRe = /<bu-ext2d:BuildingPart\b[^>]*>([\s\S]*?)<\/bu-ext2d:BuildingPart>/g;
    let pm;
    while ((pm = partRe.exec(gmlText)) !== null) {
        const block = pm[1];

        // localId
        const idM = block.match(/<base:localId>([^<]+)<\/base:localId>/);
        if (!idM) continue;
        const localId = idM[1].trim();
        if (targetPrefix && !localId.startsWith(targetPrefix)) continue;

        const floorAboveM = block.match(/<bu-ext2d:numberOfFloorsAboveGround>(\d+)<\/bu-ext2d:numberOfFloorsAboveGround>/);
        const floorBelowM = block.match(/<bu-ext2d:numberOfFloorsBelowGround>(\d+)<\/bu-ext2d:numberOfFloorsBelowGround>/);
        const floorsAbove = floorAboveM ? parseInt(floorAboveM[1], 10) : 1;
        const floorsBelow = floorBelowM ? parseInt(floorBelowM[1], 10) : 0;

        // SRS from this block
        const srsM = block.match(/srsName="[^"]*EPSG::(\d+)"/);
        const epsg = srsM ? parseInt(srsM[1], 10) : 3857;

        const posM = block.match(/<gml:posList[^>]*>([\s\S]*?)<\/gml:posList>/);
        if (!posM) continue;

        let ring;
        if (epsg === 4326) {
            ring = parsePosListLatLon(posM[1]);
        } else {
            // 3857 → lon/lat
            const xy = parsePosListXY(posM[1]);
            ring = xy.map(([x, y]) => merc3857ToLonLat(x, y));
        }

        parts.push({ localId, floorsAbove, floorsBelow, ring });
    }
    return parts;
}

/**
 * Build a synthetic GeoJSON FeatureCollection from LOD1 BuildingParts,
 * matching the structure of edificio3D_geojson so Python can process it identically.
 */
function buildLod1GeoJson(parts, refcat, localizacion) {
    const features = [];
    let minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity;

    for (const part of parts) {
        for (const [lon, lat] of part.ring) {
            if (lon < minLon) minLon = lon;
            if (lat < minLat) minLat = lat;
            if (lon > maxLon) maxLon = lon;
            if (lat > maxLat) maxLat = lat;
        }

        for (let f = -part.floorsBelow; f < part.floorsAbove; f++) {
            features.push({
                type: 'Feature',
                geometry: { type: 'Polygon', coordinates: [part.ring] },
                properties: {
                    Planta: f,
                    NomPlanta: f < 0 ? `SOTANO ${f}` : (f === 0 ? 'PLANTA 00 (LOD1)' : `PLANTA ${String(f).padStart(2, '0')}`),
                    Uso: 'EDIFICIO',
                    Descripcion: 'Edificio (LOD1 footprint)',
                    Superficie: 0,
                }
            });
        }
    }

    return {
        type: 'FeatureCollection',
        localizacion: localizacion || { ReferenciaCatastral: refcat },
        bbox: [minLon, minLat, maxLon, maxLat],
        features,
        __lod1: true,
    };
}

async function run(refcat) {
    const browser = await chromium.launch({
        headless: true,
        args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });

    const page = await browser.newPage();

    // Block images, fonts, and styles to speed things up
    await page.route('**/*', (route) => {
        const type = route.request().resourceType();
        if (['image', 'media', 'font', 'stylesheet'].includes(type)) {
            route.abort();
        } else {
            route.continue();
        }
    });

    try {
        const url = `${CATASTRO_VISOR_URL}?refcat=${encodeURIComponent(refcat)}&final=`;
        process.stderr.write(`Navigating to: ${url}\n`);

        await page.goto(url, {
            waitUntil: 'domcontentloaded',
            timeout: TIMEOUT_MS,
        });

        // Wait for the page JS to define the variables
        await page.waitForTimeout(NETWORK_IDLE_MS);

        // Extract all relevant page-level JS variables
        const pageData = await page.evaluate(() => {
            const safe = (expr) => {
                try { return expr(); } catch (_) { return undefined; }
            };
            return {
                geojson:       safe(() => typeof edificio3D_geojson !== 'undefined' ? edificio3D_geojson : null),
                hasFeatures:   safe(() => typeof hasFeatures !== 'undefined' ? hasFeatures : false),
                extrusion:     safe(() => typeof extrusion !== 'undefined' ? extrusion : 3),
                buildingCenter:safe(() => typeof buildingCenter !== 'undefined' ? buildingCenter : null),
                urlBuildings:  safe(() => typeof UrlBuildings !== 'undefined' ? UrlBuildings : null),
            };
        });

        process.stderr.write(`Page data: hasFeatures=${pageData.hasFeatures}, geojson.features=${pageData.geojson?.features?.length ?? 'null'}\n`);

        const hasDetailedModel = (
            pageData.geojson &&
            Array.isArray(pageData.geojson.features) &&
            pageData.geojson.features.length > 0 &&
            pageData.geojson.bbox
        );

        if (hasDetailedModel) {
            // LOD3: full room-by-room model already in the page variable
            await browser.close();
            done({
                success: true,
                lod: 3,
                refcat,
                geojson: pageData.geojson,
                extrusion: pageData.extrusion || 3,
            });
            return;
        }

        // LOD1 fallback: fetch building footprint from the authenticated endpoint
        // The CAPTCHA token is already embedded in UrlBuildings inside the page.
        if (!pageData.urlBuildings || !pageData.buildingCenter) {
            throw new Error('No LOD3 model and no UrlBuildings/buildingCenter found in page');
        }

        process.stderr.write('No LOD3 model — trying LOD1 fallback via getBuildings endpoint\n');

        const [cx, cy] = pageData.buildingCenter;
        const buffer = 30;
        const bbox = [cx - buffer, cy - buffer, cx + buffer, cy + buffer];
        const buildingsUrl = `https://www1.sedecatastro.gob.es/Cartografia/FXCC/${pageData.urlBuildings}&SRSNAME=EPSG::3857&BBOX=${bbox.join(',')}`;

        // Fetch from within the page to reuse its session/cookies
        const gmlText = await page.evaluate(async (url) => {
            const resp = await fetch(url);
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            return resp.text();
        }, buildingsUrl);

        process.stderr.write(`GML received: ${gmlText.length} bytes\n`);

        const targetPrefix = refcat.slice(0, 14);
        const parts = parseBuildingGml(gmlText, targetPrefix);

        if (parts.length === 0) {
            throw new Error(`No BuildingParts found for prefix "${targetPrefix}" in getBuildings response`);
        }

        process.stderr.write(`LOD1 parts found: ${parts.length}\n`);

        const localizacion = pageData.geojson?.localizacion || { ReferenciaCatastral: refcat };
        const geojson = buildLod1GeoJson(parts, refcat, localizacion);

        await browser.close();
        done({
            success: true,
            lod: 1,
            refcat,
            geojson,
            extrusion: pageData.extrusion || 3,
        });

    } catch (err) {
        await browser.close();
        done({ success: false, error: err.message });
    }
}

// ─── Entry point ─────────────────────────────────────────────────────────────
const refcat = process.argv[2];
if (!refcat) {
    done({ success: false, error: 'Usage: node catastro_browser.js <refcat>' });
}

run(refcat);
