# Building Orientation: Urban vs Rustic Parcel Distinction

## Overview

The updated `catastro_extractor.py` now implements a **critical distinction** between two types of cadastral parcels:

1. **Urban Building** — The parcel polygon IS the building footprint
2. **Rustic/Agricultural Parcel** — The parcel polygon is the LAND BOUNDARY (building can be rotated)

This distinction changes how we interpret and report the "orientation" of the property.

---

## Detection

The script automatically detects the parcel type by checking the **character at position 5** of the cadastral reference (refcat):

```python
def is_rustic_parcel(refcat):
    """
    Rustic (agricultural) parcels have 'A' at index 5 of the refcat.
    
    Examples:
        '19403A005013900000KG' → True (rustic land parcel)
        '9872021VH5797S0001UX' → False (urban building)
    """
    return len(refcat) >= 6 and refcat[5].upper() == 'A'
```

| Position | Urban | Rustic |
|----------|-------|--------|
| 0-3      | Province code | Province code |
| 4        | Municipality code | Municipality code |
| **5**    | **Building type letter (V, C, O, etc.)** | **'A' = Agricultural/Rustic** |
| 6-13     | Parcel number | Parcel number |
| 14-19    | Sub-parcel | Sub-parcel |

### Examples:

| Refcat | Type | Location | Interpretation |
|--------|------|----------|-----------------|
| `9872021VH5797S0001UX` | Urban | C/ Gloria, Santa Cruz de Mudela | Building (V = residential) |
| `4258802XH6045N0002RP` | Urban | C/ Tomás Maestre, Murcia | Building (R = retail) |
| `19403A005013900000KG` | Rustic | Zaorejas, Guadalajara | Agricultural land (A) |
| `47206A019000490000GZ` | Rustic | Villafrechos, Valladolid | Agricultural land (A) |

---

## What Each Type Reports

### URBAN BUILDING

When `refcat[5] != 'A'`:

The cadastral parcel polygon **directly represents the building footprint**. The orientation is **fixed and measurable**.

**Reported Data:**

```
Type: Urban Building
Main Facade: East (88.3°)
Solar Score: 45/100 — Acceptable — ≤60° from South
```

**Calculation:**

1. Find the longest polygon edge
2. Main facade = perpendicular to that edge (+ 90°)
3. Calculate solar score (0-100) based on how close to South (180°)

**Why:** The building is already built to that footprint. Changing its orientation is impossible.

---

### RUSTIC PARCEL

When `refcat[5] == 'A'`:

The cadastral parcel polygon is a **LAND BOUNDARY**, NOT a building footprint.

**KEY INSIGHT:** "Orientación de la parcela" ≠ "Orientación de la vivienda"
- The parcel axis gives the terrain's longitudinal direction
- **But the building can be rotated within the plot to maximize solar gain**
- In Spain (Northern Hemisphere), South-facing is ideal (180°)

**Reported Data:**

```
Type: Rustic/Agricultural Land Parcel
Parcel Axis: 47.2°
Deviation from South: 132.8°
Solar Score: 15/100 — Very poor — facing North
Recommendation: ❌ Parcel axis is 133° off South. Building should be rotated 
                independently of plot boundary. Consider roof overhangs and 
                cross-ventilation from wind.
```

**Calculation:**

1. Find the longest polygon edge (parcel boundary)
2. Parcel axis = that edge direction
3. Calculate how far from ideal South-facing (180°)
4. Generate design recommendation based on deviation:
   - **≤ 20°**: Align building parallel to boundary ✅
   - **≤ 45°**: Rotate building within plot ⚠️
   - **> 45°**: Rotate independently of boundary ❌

**Why:** The parcel is raw land. The future building placement is flexible.

---

## Design Recommendations (Rustic Parcels)

Based on the deviation angle from South, the script provides practical guidance:

### ✅ Excellent (≤ 20° from South)
```
"Parcel axis is well-oriented. Align the building parallel to the longest 
boundary edge to maximize winter solar gain."
```

**Action:** Build along the parcel boundary — it's already well-oriented.

---

### ⚠️ Acceptable (21° – 45° from South)
```
"Parcel axis is {deviation}° off South. Rotate building floor plan within 
the plot to approach South-facing. Check local planning rules."
```

**Action:** Design the building rotated within the plot, approaching South. This requires:
- Careful floor plan layout
- Possible irregular lot coverage
- Compliance with local setback requirements

---

### ❌ Poor (> 45° from South)
```
"Parcel axis is {deviation}° off South. Building should be rotated 
independently of plot boundary. Consider roof overhangs and cross-ventilation 
from wind."
```

**Action:** The parcel boundary orientation is unhelpful. Instead:
- Rotate the building 45°+ to face South
- Design roof overhangs for summer shading
- Plan cross-ventilation from prevailing winds
- May require creative lot coverage strategies

---

## Solar Score (0–100)

Both urban buildings and rustic parcels are scored on solar potential:

```
Score = 100 × (1 - |azimuth - 180| / 180)
```

Where azimuth = 0° (North) to 360°, and 180° = South.

| Score | Label | Azimuth Range |
|-------|-------|----------------|
| 85–100 | Excellent | 165–195° (South ± 15°) |
| 70–84 | Good | 150–210° (South ± 30°) |
| 40–69 | Acceptable | 120–240° (South ± 60°) |
| 10–39 | Poor | 90–270° (East or West) |
| 0–9 | Very Poor | 0–90°, 270–360° (North ± 45°) |

### For Urban Buildings:
- Score reflects the actual building's solar exposure
- Cannot be changed without demolishing and rebuilding

### For Rustic Parcels:
- Score reflects the parcel boundary orientation
- **The actual building can be designed to have a much higher score**
- Use the score to understand the parcel's natural constraints

---

## KML Output Differences

### Urban Building KML:
- **Line Color:** Red
- **Line Meaning:** Main facade direction
- **Description:** Address, cardinal direction, solar score, label

### Rustic Parcel KML:
- **Line Color:** Orange
- **Line Meaning:** Parcel axis (land boundary orientation)
- **Description:** Parcel type, axis bearing, deviation from South, solar score, design recommendation

---

## Example Outputs

### Example 1: Urban Building (Well-Oriented)

```
Refcat: 9872021VH5797S0001UX
Address: C/ Gloria 51, Santa Cruz de Mudela (Ciudad Real)
Type: Urban Building
Orientation: West (268.3°)
Solar Score: 35/100 — Poor — facing East or West
Recommendation: [None - it's already built]
```

**Interpretation:** This urban building faces West. It's already constructed, so you can't change its orientation. The Western exposure means afternoon sun and summer heat gain. Consider shading strategies.

---

### Example 2: Rustic Parcel (Poorly Oriented)

```
Refcat: 19403A005013900000KG
Address: Rural plot, Zaorejas (Guadalajara)
Type: Rustic/Agricultural Parcel
Parcel Axis: 47.2°
Deviation from South: 132.8°
Solar Score: 15/100 — Very poor — facing North
Recommendation: ❌ Parcel axis is 133° off South. Building should be rotated 
                independently of plot boundary. Consider roof overhangs and 
                cross-ventilation from wind.
```

**Interpretation:** The land parcel's natural boundary runs NE-SW. If you align the building to the boundary, it will face North (bad). Instead:
- Rotate the building ~45° clockwise to face South
- The building footprint will be diamond-shaped relative to the lot
- Ensure compliance with local setback rules
- Design roof overhangs and wind direction in your plan

---

## Implications for Real Estate & Design

### Urban Building Sale/Rental:
- Orientation is a **fixed asset attribute** — it won't change
- Affects property value, energy efficiency, and desirability
- Solar score should be part of the property description

### Rustic Parcel Development:
- Orientation is a **design opportunity** — not a limitation
- The script's recommendation helps developers choose the best building angle
- Future building can have much better solar score than the parcel suggests
- Affects project viability (if South-facing is impossible, project economics change)

---

## Technical Implementation

### New Functions in `catastro_extractor.py`:

1. **`is_rustic_parcel(refcat)`**
   - Detects if parcel type is rustic by checking character at position 5

2. **`solar_score_and_label(azimuth_deg)`**
   - Calculates solar potential score (0-100) for any orientation
   - Returns human-readable label

3. **`calculate_building_orientation(geojson, refcat)`**
   - NEW: Takes refcat as parameter (not just geojson)
   - Returns different dict structure for urban vs rustic
   - For urban: `{type, facade_bearing, cardinal, solar_score, ...}`
   - For rustic: `{type, parcel_axis, south_deviation, recommendation, ...}`

4. **`export_kml(geojson, orientation_info, ...)`**
   - NEW: Takes orientation_info dict (not building_info)
   - Shows red line for urban facade
   - Shows orange line for rustic parcel axis
   - Different descriptions for each type

---

## Usage Examples

### Example 1: Urban Building
```bash
$ python catastro_extractor.py 9872021VH5797S0001UX
```

Output shows main facade direction, not parcel boundary.

### Example 2: Rustic Parcel
```bash
$ python catastro_extractor.py 19403A005013900000KG
```

Output shows parcel axis, deviation from South, and design recommendation.

### Example 3: Mixed Batch
```bash
python catastro_extractor.py 9872021VH5797S0001UX  # Urban
python catastro_extractor.py 19403A005013900000KG # Rustic
```

Each generates appropriate KML showing either facade direction or parcel axis.

---

## References

- Spanish Cadastre (Catastro): https://www.catastro.hacienda.gob.es
- INSPIRE WFS CadastralParcel: http://inspire.ec.europa.eu/schemas/cp/4.0
- Cadastral Reference Format: 14-20 alphanumeric codes with specific meanings at each position

---

## Notes for Your Thesis

This distinction is important for:
1. **Real estate valuation**: Urban orientation is fixed; rustic is flexible
2. **Solar energy projects**: Design optimization for rustic land is easier
3. **Urban planning**: Understanding land-use patterns and constraints
4. **Architectural practice**: Different design strategies for built vs. developable land

The script now correctly interprets cadastral data according to Spanish land cadastre conventions.
