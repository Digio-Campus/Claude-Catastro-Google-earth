# Pipeline Catastro 3D — Adaptación a Linux

## Diferencias respecto a Windows

El pipeline funciona en Linux con tres cambios concretos:

| Componente | Windows | Linux |
|-----------|---------|-------|
| Google Earth Pro ejecutable | `googleearth.exe` | `/opt/google/earth/pro/googleearth` |
| Buscar/activar ventana | `pygetwindow` | `wmctrl` + `xdotool` |
| Captura de pantalla OBS | Window Capture | Screen Capture (XSHM) en X11 |
| Sesión de escritorio | cualquiera | X11/Xorg (no Wayland) |

---

## 1. Instalar Google Earth Pro

### Opción A — Paquete .deb (recomendada)

```bash
wget -q https://dl.google.com/linux/direct/google-earth-pro-stable_current_amd64.deb
sudo apt install ./google-earth-pro-stable_current_amd64.deb
```

Ejecutable instalado en:
```
/opt/google/earth/pro/googleearth
```

### Opción B — Flatpak

```bash
flatpak install https://dl.flathub.org/repo/appstream/com.google.EarthPro.flatpakref
```

Lanzar con:
```bash
flatpak run com.google.EarthPro /ruta/al/modelo.kmz
```

### Abrir un KMZ desde terminal

Igual que en Windows, Google Earth acepta el KMZ como argumento directo:

```bash
/opt/google/earth/pro/googleearth /ruta/al/modelo.kmz
```

---

## 2. Instalar herramientas de control de ventanas

`pygetwindow` no existe en Linux. El equivalente son dos utilidades del sistema:

```bash
sudo apt install wmctrl xdotool
```

| Herramienta | Función |
|-------------|---------|
| `wmctrl` | Buscar, activar y maximizar ventanas por título |
| `xdotool` | Simular pulsaciones de teclado y clicks de ratón |

### Equivalencias de código

```python
import subprocess, time

# ── Buscar la ventana de Google Earth ──────────────────────────────────────────
def find_ge_window_linux(timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = subprocess.run(['wmctrl', '-l'], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            if 'Google Earth' in line:
                win_id = line.split()[0]
                print(f"  ✓ Ventana GE encontrada: {win_id}")
                return win_id
        time.sleep(2)
    raise TimeoutError("Google Earth no apareció en el tiempo esperado")

# ── Activar y maximizar la ventana ────────────────────────────────────────────
def maximize_ge_linux(win_id):
    subprocess.run(['wmctrl', '-ia', win_id])   # activar (traer al frente)
    subprocess.run(['wmctrl', '-ir', win_id,    # maximizar
                    '-b', 'add,maximized_vert,maximized_horz'])
    time.sleep(0.5)

# ── Reproducir el tour (equivale a pulsar Space en GE) ───────────────────────
def play_tour_linux(win_id):
    subprocess.run(['wmctrl', '-ia', win_id])
    time.sleep(0.5)
    subprocess.run(['xdotool', 'key', '--window', win_id, 'space'])
    print("  ✓ Tour iniciado (Space enviado a Google Earth)")
```

---

## 3. Configurar OBS Studio en Linux

### Requisito previo: sesión X11/Xorg

OBS en Linux necesita X11 para capturar ventanas de aplicaciones OpenGL como Google Earth.

**Verificar qué sesión estás usando:**
```bash
echo $XDG_SESSION_TYPE
# "x11"    → correcto ✓
# "wayland" → hay que cambiar (ver abajo)
```

**Si el resultado es `wayland` → cambiar a X11:**

En la pantalla de login de Ubuntu, antes de introducir la contraseña:
1. Hacer click en el icono de engranaje **⚙** (esquina inferior derecha)
2. Seleccionar **"Ubuntu on Xorg"**
3. Iniciar sesión normalmente

### Captura en OBS

En OBS, usar **Screen Capture (XSHM)** en lugar de Window Capture:

1. En la Scene, click en **+** en Sources
2. Seleccionar **Screen Capture (XSHM)**
3. Seleccionar el monitor donde aparece Google Earth
4. Opcionalmente añadir un filtro **Crop/Pad** para recortar solo la ventana de GE

> **¿Por qué no Window Capture (Xcomposite)?**
> Google Earth Pro usa OpenGL para renderizar el globo. Xcomposite tiene problemas conocidos
> con aplicaciones OpenGL y suele mostrar la ventana en negro. Screen Capture (XSHM)
> captura la salida final del compositor y funciona correctamente.

### Instalar OBS Studio

```bash
# Ubuntu 22.04 o superior
sudo apt install obs-studio

# O desde el repositorio oficial de OBS (versión más reciente)
sudo add-apt-repository ppa:obsproject/obs-studio
sudo apt update
sudo apt install obs-studio
```

### Activar WebSocket en OBS

OBS → Tools → WebSocket Server Settings:
- ✓ Enable WebSocket server
- Port: `4455`
- Establecer una contraseña

---

## 4. Instalar dependencias Python

```bash
pip install obs-websocket-py pyautogui
# pygetwindow NO es necesario en Linux (se reemplaza por wmctrl)
```

---

## 5. Cambios en render_video.py para Linux

El script detecta el sistema operativo automáticamente con `platform.system()`.
Los cambios necesarios respecto a Windows son:

```python
import platform
LINUX = platform.system() == 'Linux'

# Ejecutable de Google Earth
GE_DEFAULT_PATH_LINUX = '/opt/google/earth/pro/googleearth'
GE_DEFAULT_PATH_WIN   = r'C:\Program Files\Google\Google Earth Pro\client\googleearth.exe'

def launch_ge(kmz_path, ge_path=None):
    if LINUX:
        exe = ge_path or GE_DEFAULT_PATH_LINUX
        if exe == 'flatpak':
            cmd = ['flatpak', 'run', 'com.google.EarthPro', str(kmz_path)]
        else:
            cmd = [exe, str(kmz_path)]
    else:
        exe = ge_path or GE_DEFAULT_PATH_WIN
        cmd = [exe, str(kmz_path)]
    return subprocess.Popen(cmd)
```

---

## 6. Uso del pipeline en Linux

### Setup inicial (una sola vez)

```bash
# 1. Instalar Google Earth Pro
wget -q https://dl.google.com/linux/direct/google-earth-pro-stable_current_amd64.deb
sudo apt install ./google-earth-pro-stable_current_amd64.deb

# 2. Instalar herramientas de ventana
sudo apt install wmctrl xdotool

# 3. Instalar OBS Studio
sudo add-apt-repository ppa:obsproject/obs-studio
sudo apt update && sudo apt install obs-studio

# 4. Instalar dependencias Python
pip install obs-websocket-py pyautogui simplekml

# 5. Instalar Node.js (para catastro_browser.js)
curl -fsSL https://deb.nodesource.com/setup_lts.x | sudo -E bash -
sudo apt install nodejs

# 6. Instalar Playwright (para catastro_extractor.py)
cd /ruta/al/proyecto
npm install
npx playwright install chromium
```

### Ejecutar el pipeline

```bash
# Paso 1: Extraer el edificio del Catastro
python catastro_extractor.py 4258802XH6045N0002RP

# Paso 2: Generar KMZ con tour orbital
python catastro_place_model.py 4258802XH6045N0002RP.geojson \
    --model building.obj \
    --tour --tour-duration 60 \
    --out ./output

# Paso 3: Renderizar el vídeo automáticamente
python render_video.py output/4258802XH6045N0002RP_model.kmz \
    --tour-duration 60 \
    --obs-password tupassword \
    --ge-path /opt/google/earth/pro/googleearth \
    --out output/video.mp4
```

---

## 7. Solución de problemas frecuentes en Linux

### "Google Earth no aparece" (wmctrl no encuentra la ventana)

Verificar que el título de la ventana coincide:
```bash
wmctrl -l   # lista todas las ventanas abiertas
```
El título puede variar entre versiones. Si es diferente, editar `find_ge_window_linux()`.

### "OBS graba en negro"

1. Verificar sesión X11: `echo $XDG_SESSION_TYPE` → debe ser `x11`
2. Usar Screen Capture (XSHM) en lugar de Window Capture (Xcomposite)
3. Si usas Nvidia, asegurarse de que los drivers están actualizados:
   ```bash
   sudo apt install nvidia-driver-535
   ```

### "Space no reproduce el tour en GE"

Puede que la ventana no tenga el foco al enviar la tecla. Añadir una espera:
```python
subprocess.run(['wmctrl', '-ia', win_id])
time.sleep(1.5)   # aumentar si sigue fallando
subprocess.run(['xdotool', 'key', '--window', win_id, 'space'])
```

### "Playwright no encuentra Chromium"

```bash
npx playwright install chromium --with-deps
```

### "pip install no encuentra los paquetes"

Si Python es el de sistema y pip instala en el directorio de usuario:
```bash
python -m pip install --user obs-websocket-py pyautogui simplekml
```

---

## Resumen comparativo completo

```
Windows:                              Linux:
─────────────────────────────────     ─────────────────────────────────────
googleearth.exe modelo.kmz      →     /opt/google/earth/pro/googleearth m.kmz
pygetwindow.getWindowsWith...   →     wmctrl -l | grep "Google Earth"
win.activate()                  →     wmctrl -ia <win_id>
win.maximize()                  →     wmctrl -ir <win_id> -b add,maximized...
pyautogui.press('space')        →     xdotool key --window <win_id> space
Window Capture (GE)             →     Screen Capture (XSHM)
sesión cualquiera               →     sesión X11/Xorg obligatoria
```
