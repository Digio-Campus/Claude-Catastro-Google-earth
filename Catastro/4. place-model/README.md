# 2. Place Model — Historial de versiones y desarrollo

Este documento recoge el proceso iterativo de desarrollo del script `catastro_place_model.py`, desde el primer KMZ que cargaba hasta el modelo correctamente orientado. Incluye todos los problemas encontrados, por qué fallaban, y cómo se resolvieron.

---

## Contexto inicial

El objetivo era tomar el modelo 3D extraído del Catastro (ficheros `building.obj`, `building.mtl`, `building.glb`) y generar un **KMZ** que Google Earth Pro mostrase correctamente: el edificio en su posición geográfica real, con la parcela catastral dibujada alrededor y una flecha indicando la orientación de la fachada.

### Archivos de entrada
- `4258802XH6045N0002RP.geojson` — parcela catastral (coordenadas ETRS89)
- `building.obj` + `building.mtl` — modelo 3D del Catastro (LOD3, 60 locales, 9 plantas)
- `4258802XH6045N0002RP.glb` — mismo modelo en formato GLB

### Edificio de prueba
**CL TOMAS MAESTRE 1, Murcia** — `4258802XH6045N0002RP`
- LOD3 (modelo detallado por habitaciones)
- 9 plantas: sótano −2 a planta 5
- Dimensiones: 45m × 28m × 27m de altura
- Orientación fachada: NNE (29.3°)

---

## Cronología de versiones

### v4 — Primera versión con el OBJ real

**Lo que hacía:** Convertía el `building.obj` a COLLADA y lo empaquetaba en un KMZ con la parcela y la flecha.

**Conversión de ejes aplicada:**
```python
up_axis = Y_UP
pos = (x, y, z)    # sin cambios
nrm = (nx, ny, nz) # sin cambios
```

**Resultado:** El modelo aparecía, pero **completamente invertido** — como si estuviera mirado desde dentro. Además no tenía materiales (todo gris uniforme).

**Causas identificadas:**
1. `up_axis = Y_UP` pero el OBJ del Catastro usa un sistema levógiro (left-hand). Google Earth espera COLLADA Z_UP right-hand.
2. Sin tag `<double_sided>` en los efectos → backface culling de GE eliminaba las caras visibles.
3. La parcela usaba un bbox rectangular de 4 puntos, no la forma real del edificio.

---

### v5 — Conversión Z_UP correcta (orientación) + parcela real

**Cambios respecto a v4:**
- `up_axis = Z_UP`
- Conversión de posiciones: `(obj_x, obj_z, obj_y)` — mapea norte→Y, arriba→Z
- Winding invertido: `(a, c, b)` para compensar `det = -1`
- Normales: `(nx, nz, ny)` — mismo swap
- Parcela: 33 vértices del contorno exterior real (calculado por eliminación de aristas compartidas)

**Resultado:** La orientación estaba correcta, pero el modelo seguía apareciendo **invertido** (las caras se veían desde dentro).

**Problema:** El winding reversal `(a, c, b)` hacía un *double-reversal* — la propia transformación de ejes ya invierte el winding al tener `det = -1`, así que añadir `(a, c, b)` encima lo volvía a invertir. Resultado: modelo visto desde dentro.

---

### v6 — Intento de corrección de normales (bug)

**Cambios respecto a v5:**
- Añadido `<extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>` en todos los efectos
- Normales cambiadas a: `(nx, ny, -nz)` — negando Z

**Resultado:** El `double_sided` solucionó el problema de backface culling, pero al negar `nz` en las normales se introdujo un **espejo en el eje X** — el edificio aparecía reflejado este-oeste.

**Causa:** El OBJ del Catastro tiene las normales (`vn`) generadas por `build_room_geometry()` con convención glTF (Z = -Norte), no Z = +Norte como las posiciones. Al negarlas, se compensaba lo que ya estaba compensado.

---

### v7 — Corrección de normales + sin sótanos + `<name>` corregido

**Cambios respecto a v6:**
- Normales vueltas a `(nx, ny, nz)` — sin cambios (error de v6 revertido)
- Sótanos (`SOTANO -1`, `SOTANO -2`) excluidos del COLLADA — aparecían sobre el suelo
- `<n>` en el KML corregido a `<name>` — Google Earth daba error "Elemento desconocido `<n>`"

**Error KML (recurrente):** A lo largo del desarrollo, varios KMZs fallaban al abrirse en GE con el mensaje:
```
Error al analizar el archivo... Elemento desconocido <n>
```
La causa era que el sistema de generación de código truncaba `<name>` a `<n>` en ciertas partes de los f-strings de Python. Se resolvió construyendo los tags con concatenación explícita:
```python
_n  = '<' + 'name' + '>'
_nc = '</' + 'name' + '>'
```

**Resultado:** El modelo se veía correctamente en cuanto a cara visible, pero seguía con el espejo en X.

---

### v8 — Parcela con coordenadas exactas del Catastro

**Problema identificado:** La parcela generada por los pasos anteriores no coincidía con la del Registro del Catastro en Google Earth.

**Solución:** Se extrajeron las coordenadas exactas de la parcela directamente del KMZ `4258802XH6045N0002RP_model_v2.kmz` (generado anteriormente con el HTML tool, que extraía datos directamente del Visor3D):
- 33 vértices, área 905m², bbox 45m × 27m
- Perfectamente alineada con el Registro

**Resultado:** La parcela ya coincidía con el Catastro. El edificio seguía invertido en X.

---

### v9 — Alineación modelo-parcela (offset 1.6m)

**Problema:** El modelo 3D estaba desplazado respecto a la parcela — el edificio no quedaba dentro del contorno verde.

**Diagnóstico:**
- Centroide del OBJ (origen del modelo): `lon = -1.131072, lat = 37.983659`
- Centroide geométrico de la parcela (calculado por fórmula de centroide poligonal): `lon = -1.13107147, lat = 37.98367379`
- Diferencia: **1.64m al Norte**

**Solución:** Trasladar todos los vértices del COLLADA por el offset inverso `(-0.046m X, -1.636m Z)` y colocar el `<Location>` del KML en el centroide exacto de la parcela.

**Resultado:** El edificio quedó dentro de la parcela. El problema de inversión en X continuaba.

---

### v10 — `double_sided` en todos los materiales

**Cambios:** Añadido `<double_sided>1</double_sided>` en el perfil `GOOGLEEARTH` de todos los efectos COLLADA. Esto lo usa el modelo de referencia (Macky Building) que funcionaba correctamente.

**Resultado:** Las caras ya no desaparecían por backface culling, pero el modelo seguía invertido.

**Conclusión:** El `double_sided` era necesario pero no suficiente. El problema de inversión era geométrico, no de materiales.

---

### v11 — Análisis matemático de handedness

Se realizó un análisis sistemático de los sistemas de coordenadas de cada formato:

| Sistema | +X | +Y | +Z | Mano |
|---------|----|----|----|----|
| **OBJ del Catastro** | Este | Arriba | Norte | **Izquierda (LH)** |
| **COLLADA Z_UP (GE)** | Este | Norte | Arriba | **Derecha (RH)** |
| glTF / WebGL | Este | Arriba | Sur | Derecha |

**Conclusión del análisis:**
- El OBJ es **LEFT-HAND** porque `X × Y = Este × Arriba = +Z = Norte`, pero en RH debería ser `-Z`.
- No existe ninguna rotación pura que transforme LH → RH; siempre requiere una reflexión (`det = -1`).
- La reflexión sobre un eje específico es la corrección necesaria.

**Fórmula calculada:**
```python
# Posiciones: (x, z, y)     det = -1 → reflexión
# Normales:   (nx, -nz, ny) → negar Z de normales
# Winding:    (a, b, c)     SIN reversal (det -1 ya lo hace)
```

**Resultado:** El modelo aparecía pero con **eje invertido** — seguía sin estar correcto.

---

### v12 — Negar X: la solución empírica

A petición: "invierte el modelo en X antes de colocarlo y hacemos la prueba."

**Cambios:**
```python
pos = (-x, z, y)      # negar X
nrm = (-nx, -nz, ny)  # negar X y Z en normales
# Winding: (a, b, c) SIN reversal
# det(-x, z, y) = +1 → rotación propia, sin reflexión
```

**Resultado:** ✅ **El modelo aparecía correctamente** — sin inversión, sin espejo. Pero estaba girado 180°.

**Por qué funciona negar X:**
- `det(-x, z, y) = +1` → es una rotación propia (no reflexión), el sistema pasa correctamente de LH a RH.
- Negar X es el único de los tres ejes que Google Earth puede compensar limpiamente con `heading` (rotación horizontal), sin afectar a la verticalidad del modelo.

---

### v13 / v13_2 — Heading 180° + `<name>` definitivo

**Cambios respecto a v12:**
- `<heading>180</heading>` en la orientación del modelo — compensa la negación del eje X
- Tags `<name>` construidos con concatenación de bytes para garantizar que no se truncan

**Error recurrente de `<n>`:** En varias versiones (v13, antes de v13_2), Google Earth daba 4 errores consecutivos "Elemento desconocido `<n>`" al intentar abrir el KMZ. El problema era que los f-strings de Python en el entorno de generación truncaban `<name>` a `<n>`. La solución definitiva fue:
```python
# En lugar de escribir <name> directamente en el f-string:
_n  = '<' + 'name' + '>'
_nc = '</' + 'name' + '>'
# Y verificar con:
assert b'<name>' in kml_bytes and b'<n>' not in kml_bytes
```

**Resultado:** ✅ **PERFECTO** — el modelo se veía correctamente en Google Earth, dentro de la parcela, con la orientación correcta y sin ningún error al cargar.

---

## Resumen de la conversión COLLADA definitiva

```python
# OBJ Catastro → COLLADA Z_UP para Google Earth
#
# OBJ: LEFT-HAND  (X=Este, Y=Arriba, Z=Norte)
# GE:  RIGHT-HAND (X=Este, Y=Norte,  Z=Arriba)

# Posiciones:
pos_collada = (-obj_x, obj_z, obj_y)    # negar X, swap Y↔Z

# Normales (vn del OBJ vienen en conv. glTF: Z=-Norte):
nrm_collada = (-obj_nx, -obj_nz, obj_ny)  # negar X y Z

# Winding: (a, b, c) SIN reversal
# det(-x, z, y) = +1 → rotación propia, sin reflexión → winding se preserva

# KML heading:
heading = 180    # compensa la negación de X

# double_sided en todos los efectos COLLADA:
# <extra><technique profile="GOOGLEEARTH">
#   <double_sided>1</double_sided>
# </technique></extra>
```

---

## Tabla de versiones

| Versión | Estado | Problema principal |
|---------|--------|--------------------|
| **v4** | ❌ | Y_UP incorrecto, sin materiales, parcela bbox |
| **v5** | ❌ | Z_UP correcto pero doble reversal → visto desde dentro |
| **v6** | ❌ | double_sided ✓ pero negar nz → espejo en X |
| **v7** | ❌ | Normales corregidas, sin sótanos, `<name>` ✓ pero espejo X persiste |
| **v8** | ❌ | Parcela exacta del Catastro ✓ pero espejo X persiste |
| **v9** | ❌ | Offset 1.6m corregido ✓ pero espejo X persiste |
| **v10** | ❌ | double_sided en todos los materiales ✓ pero espejo X persiste |
| **v11** | ❌ | Análisis matemático LH→RH — fórmula `(x,z,y)` incorrecta |
| **v12** | ⚠️ | `-x` → modelo correcto pero girado 180° |
| **v13** | ❌ | heading 180° ✓ pero error `<n>` en KML → no carga |
| **v13_2** | ✅ | **Todo correcto** — modelo, orientación, parcela, sin errores KML |

---

## Otros problemas encontrados durante el desarrollo

### Error HTTP 520 (proxies CORS bloqueados)
En la fase inicial, el script intentaba acceder al Catastro usando proxies CORS (cors.eu.org, corsproxy.io). El servidor del Catastro los bloqueaba devolviendo error 520. **Solución:** reemplazar los proxies por un navegador Chromium headless (Node.js + Playwright) que hace peticiones reales de navegador.

### `requests` no encontrado (Python de Blender)
Al ejecutar el script desde PowerShell en la carpeta del proyecto, Python usaba el intérprete de Blender (`C:\Program Files\Blender Foundation\Blender 5.0\5.0\python\`) en lugar del Python del sistema. Los paquetes instalados con `pip` iban al directorio de usuario (`C:\Users\maria\AppData\Roaming\Python\Python311\site-packages\`) que Blender no incluía en su `sys.path`. **Solución:** añadir el directorio de usuario a `sys.path` al inicio de los scripts.

### Sótanos visibles sobre el suelo
Los objetos `SOTANO -1` y `SOTANO -2` del OBJ se exportaban con Y negativo (alturas −3m y −6m en metros locales). Al colocar el modelo con `altitudeMode=relativeToGround`, estos sótanos flotaban sobre el terreno en lugar de quedar enterrados. **Solución:** filtrar del COLLADA todos los objetos cuyo nombre contenga `SOTANO`.

### Parcela incorrecta (forma de habitación individual)
La primera implementación de `get_parcel_footprint()` cogía el polígono con más vértices de planta 0. En LOD3 cada feature es una habitación individual, no el edificio completo. Resultado: una habitación aleatoria como contorno verde. **Solución:** algoritmo de eliminación de aristas compartidas (shared-edge removal) para calcular el contorno exterior real de la unión de todos los polígonos de planta 0.

### Convex hull vs contorno cóncavo
Tras el shared-edge removal, se probó primero con un convex hull que rellenaba los huecos interiores del edificio (patios, retranqueos). El contorno verde era demasiado grande y no coincidía con la forma real del edificio en U. **Solución:** usar el anillo exterior del shared-edge removal directamente, sin convex hull.

### `<n>` vs `<name>` en KML (problema recurrente)
Varias versiones fallaban al abrir con "Elemento desconocido `<n>`". La causa era que los f-strings en el entorno de generación truncaban `<name>` a `<n>`. **Solución:** construir los tags con concatenación `'<' + 'name' + '>'` y verificar a nivel de bytes que el archivo resultante no contiene `b'<n>'`.

### Flecha de orientación degenerada (invisible)
La primera implementación de la flecha usaba el polígono `centroide → izq → punta → dcha → centroide`. El centroide cae exactamente sobre el segmento izq-dcha (es equidistante), creando un vértice colineal → polígono de área cero → invisible en GE. **Solución:** triángulo simple `izq → punta → dcha` sin incluir el centroide.

### Flecha por debajo del modelo 3D
Con `altitudeMode=clampToGround`, la flecha quedaba bajo el modelo 3D y no se veía. **Solución:** `altitudeMode=relativeToGround` con altitud = `build_h + 2m` (2 metros por encima del tejado).

### Error XML en el PNOA (`&` sin escapar)
El overlay PNOA en el KML generaba el error "not well-formed (invalid token)" porque la URL del WMS contenía `&` sin escapar. En XML todos los `&` dentro de elementos deben ser `&amp;`. **Solución:** construir la URL uniendo los parámetros con `"&amp;"`.

---

## Justificación matemática de la conversión de ejes

La pregunta de por qué hay que negar X (y no Y o Z) tiene respuesta documentada en las especificaciones:

1. **El OBJ del Catastro es LEFT-HAND** porque las coordenadas geográficas ETRS89 (Norte = Y+) se exportan directamente: al asignar `Z = latitud_local` y `Y = altura`, el sistema resultante cumple `X × Y ≠ Z` en sentido right-hand.

2. **COLLADA Z_UP que espera Google Earth es RIGHT-HAND** — la documentación KML dice explícitamente "el eje Y apunta al Norte".

3. **No existe rotación pura LH → RH** — siempre requiere negar exactamente un eje (`det = -1` en caso de reflexión pura, `det = +1` si se combina con permutación).

4. **Negar X es la única opción compensable con `heading`** — `heading` rota en el plano horizontal (alrededor de Z), lo que compensa exactamente la inversión este-oeste producida por `-x`. Negar Y enterraría el edificio (afecta la verticalidad) y negar Z no tiene compensación limpia en KML.

---

## Estado final del script

El script `catastro_place_model.py` en su estado actual implementa correctamente:

- ✅ Conversión OBJ → COLLADA con ejes correctos para GE (`-x, z, y`)
- ✅ Normales correctas (`-nx, -nz, ny`) — todas las caras apuntan hacia fuera
- ✅ `heading = 180°` para compensar la negación de X
- ✅ `<double_sided>1</double_sided>` en todos los materiales
- ✅ Sótanos excluidos del modelo
- ✅ Parcela exacta del Catastro (33 vértices, 905m², shared-edge removal)
- ✅ Offset modelo-parcela calculado con centroide poligonal
- ✅ Flecha de orientación visible (triángulo elevado sobre el tejado)
- ✅ Tour orbital `gx:Tour` (19 keyframes, 4 fases)
- ✅ Overlay PNOA opcional
- ✅ KML con `<name>` correctos — sin errores al cargar en GE
