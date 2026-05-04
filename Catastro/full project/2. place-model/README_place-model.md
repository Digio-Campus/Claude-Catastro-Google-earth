# 2. Place Model — Catastro 3D → Google Earth KMZ

Toma los archivos generados por el extractor y genera un **KMZ** listo para abrir en Google Earth Pro, con:
- El modelo 3D del edificio georreferenciado sobre la parcela catastral
- El contorno real de la parcela (33 vértices, geometría cóncava exacta del Catastro)
- La flecha de orientación de la fachada principal
- (Opcional) Tour orbital automático para grabar vídeo
- (Opcional) Overlay de ortofoto PNOA del IGN como referencia de posición

---

## Requisitos

Sin dependencias externas — solo la biblioteca estándar de Python (`json`, `math`, `zipfile`, `struct`…).

> El script genera el COLLADA directamente sin librerías de terceros.

---

## Uso

```powershell
python catastro_place_model.py <geojson> [opciones]
```

### Argumento obligatorio

| Argumento | Descripción |
|-----------|-------------|
| `geojson` | Ruta al `<refcat>.geojson` generado por `catastro_extractor.py` |

---

## Opciones

### Modelo 3D

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--model FILE` | — | Tu propio modelo (`.obj` del Catastro o `.dae` de Blender). Si se omite, genera una caja simple. |
| `--no-axis-swap` | — | Para OBJ en Z-up (omite la conversión de ejes automática) |
| `--scale X Y Z` | `1 1 1` | Escala del modelo |
| `--altitude M` | `0` | Elevación sobre el suelo en metros |

### Modelo generado (solo sin `--model`)

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--floors N` | auto | Número de plantas |
| `--setback M` | `3` | Retranqueo en metros por cada lado |
| `--roof` | — | Añadir tejado a dos aguas |
| `--roof-angle DEG` | `30` | Inclinación del tejado en grados |

### Posición y calibración

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--offset E N` | `0 0` | Corrección del offset de la imagen de Google Earth en metros (E=Este, N=Norte) |
| `--pnoa` | — | Incluir ortofoto PNOA del IGN en el KMZ como referencia |

### Tour automático

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--tour` | — | Añadir tour orbital `gx:Tour` al KMZ (para `render_video.py`) |
| `--tour-duration SEC` | `60` | Duración total del tour en segundos |
| `--tour-range M` | `150` | Distancia de la cámara al edificio en metros |

### Salida

| Opción | Por defecto | Descripción |
|--------|-------------|-------------|
| `--out DIR` | misma carpeta que el GeoJSON | Carpeta de salida |

---

## Ejemplos

```powershell
# Uso más habitual — modelo del Catastro, sin tour:
python catastro_place_model.py parcela.geojson --model building.obj

# Con tour orbital para grabar vídeo automático:
python catastro_place_model.py parcela.geojson --model building.obj ^
    --tour --tour-duration 60 --tour-range 150

# Con overlay PNOA para comparar posición vs imagen GE:
python catastro_place_model.py parcela.geojson --model building.obj --pnoa

# Con corrección de offset (imagen GE desplazada ~8m al Este y 5m al Norte):
python catastro_place_model.py parcela.geojson --model building.obj --offset 8 5

# Modelo generado automáticamente (caja simple, 3 plantas, tejado):
python catastro_place_model.py parcela.geojson --floors 3 --setback 4 --roof

# Con modelo Blender exportado como DAE:
python catastro_place_model.py parcela.geojson --model mi_edificio.dae

# Con carpeta de salida:
python catastro_place_model.py parcela.geojson --model building.obj --out ./output
```

---

## Archivo generado

| Archivo | Descripción |
|---------|-------------|
| `<refcat>_model.kmz` | KMZ para Google Earth Pro. Contiene el modelo COLLADA, la parcela, la flecha y opcionalmente el tour y el PNOA. |

---

## Abrir en Google Earth Pro

1. **File → Open** → selecciona el `.kmz`
2. Click derecho en el placemark → **Fly To**
3. Activa **View → Buildings** si el modelo no aparece

---

## Notas sobre formatos de modelo

| Formato | Soporte | Notas |
|---------|---------|-------|
| `.obj` (del Catastro) | ✅ | Conversión automática de ejes (`-x, z, y`) + `heading=180` |
| `.dae` (COLLADA de Blender) | ✅ | Se usa directamente, el usuario gestiona la orientación |
| `.glb` / `.gltf` | ❌ | Google Earth no los soporta. Exportar como `.dae` desde Blender. |
| `.fbx` / `.blend` | ❌ | Igual. Exportar como `.dae` desde Blender. |

---

## Archivos del proyecto

| Archivo | Descripción |
|---------|-------------|
| `catastro_place_model.py` | Script principal |
