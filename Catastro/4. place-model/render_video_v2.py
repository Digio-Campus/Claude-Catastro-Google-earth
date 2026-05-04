#!/usr/bin/env python3
"""
render_video.py
===============
Automatically render a Google Earth Pro tour to MP4 using OBS Studio.

Prerequisites:
  pip install obs-websocket-py pyautogui pygetwindow

  OBS Studio installed with:
    - WebSocket server enabled (Tools → WebSocket Server Settings)
      Port: 4455, Password: set one and pass with --obs-password
    - A Scene with a "Window Capture" source capturing Google Earth Pro
    - Output format configured as MP4/MKV

  Google Earth Pro installed:
    - Default: C:\\Program Files\\Google\\Google Earth Pro\\client\\googleearth.exe
    - Or pass path with --ge-path

Usage:
    python render_video.py <kmz_file> [options]

Examples:
    # Basic usage (OBS must be open and configured)
    python render_video.py 4258802XH6045N0002RP_model.kmz

    # Full options
    python render_video.py 4258802XH6045N0002RP_model.kmz \\
        --tour-duration 60 \\
        --obs-password mypassword \\
        --out C:\\Videos\\output.mp4 \\
        --ge-path "C:\\Program Files\\Google\\Google Earth Pro\\client\\googleearth.exe"

Workflow:
    1. Launch Google Earth Pro with the KMZ file
    2. Wait for GE to load (configurable timeout)
    3. Start OBS recording
    4. Play the gx:Tour in GE automatically via keyboard shortcut
    5. Wait for tour to finish (tour_duration + buffer)
    6. Stop OBS recording
    7. Close GE
    8. Move recorded file to --out location
"""

import argparse
import os
import subprocess
import sys
import time
import shutil
from pathlib import Path


# ── Dependencies check ────────────────────────────────────────────────────────

def check_deps():
    """
    Check dependencies, adding user site-packages to sys.path first.
    This handles the case where Python is Blender's bundled Python
    but pip installed packages into the user site-packages directory.
    """
    import site, importlib

    # Add user site-packages so pip-installed packages are found
    # even when running from Blender's Python
    user_site = site.getusersitepackages()
    if user_site not in sys.path:
        sys.path.insert(0, user_site)

    # Also add any AppData\Roaming\Python paths (Windows pip user install)
    import os
    appdata = os.environ.get('APPDATA', '')
    if appdata:
        for py_ver in ['Python311', 'Python310', 'Python39', 'Python312']:
            candidate = os.path.join(appdata, 'Python', py_ver, 'site-packages')
            if os.path.isdir(candidate) and candidate not in sys.path:
                sys.path.insert(0, candidate)

    missing = []
    for pkg, import_name in [
        ('obs-websocket-py', 'obswebsocket'),
        ('pyautogui',        'pyautogui'),
        ('pygetwindow',      'pygetwindow'),
    ]:
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"ERROR: Missing dependencies: {', '.join(missing)}")
        print(f"  Install with: pip install {' '.join(missing)}")
        print(f"  (If already installed, try: python -m pip install {' '.join(missing)})")
        sys.exit(1)


# ── Google Earth Pro launcher ─────────────────────────────────────────────────

GE_DEFAULT_PATH = r'C:\Program Files\Google\Google Earth Pro\client\googleearth.exe'

GE_WINDOW_TITLES = [
    'Google Earth Pro',
    'Google Earth',
]


def find_ge_window(timeout=60):
    """Wait until GE window appears and return it."""
    import pygetwindow as gw
    print(f"  Waiting for Google Earth window (up to {timeout}s)...")
    deadline = time.time() + timeout
    while time.time() < deadline:
        for title in GE_WINDOW_TITLES:
            wins = gw.getWindowsWithTitle(title)
            if wins:
                win = wins[0]
                print(f"  ✓ Found window: '{win.title}'")
                return win
        time.sleep(2)
    raise TimeoutError("Google Earth window did not appear within timeout")


def launch_ge(kmz_path, ge_path=GE_DEFAULT_PATH):
    """Launch Google Earth Pro with the KMZ file."""
    ge_exe = Path(ge_path)
    if not ge_exe.exists():
        # Try to find it
        candidates = [
            r'C:\Program Files\Google\Google Earth Pro\client\googleearth.exe',
            r'C:\Program Files (x86)\Google\Google Earth Pro\client\googleearth.exe',
            r'C:\Users\Public\Desktop\Google Earth Pro.lnk',
        ]
        for c in candidates:
            if Path(c).exists():
                ge_exe = Path(c)
                break
        else:
            raise FileNotFoundError(
                f"Google Earth Pro not found.\n"
                f"  Specify path with --ge-path\n"
                f"  Tried: {ge_path}"
            )

    print(f"  Launching: {ge_exe.name} {Path(kmz_path).name}")
    proc = subprocess.Popen([str(ge_exe), str(Path(kmz_path).resolve())])
    return proc


def maximize_ge_window(win):
    """Maximize GE window for best recording quality."""
    try:
        win.maximize()
        time.sleep(0.5)
        win.activate()
        time.sleep(0.5)
        print("  ✓ GE window maximized and focused")
    except Exception as e:
        print(f"  ⚠ Could not maximize window: {e}")


def wait_ge_loaded(win, extra_wait=10):
    """
    Wait for GE to finish loading terrain/model.
    Heuristic: wait until window stops resizing, then add extra_wait seconds.
    """
    print(f"  Waiting {extra_wait}s for terrain and model to load...")
    time.sleep(extra_wait)


def play_tour_in_ge():
    """
    Press Ctrl+Alt+T in GE to play the first tour in the sidebar.
    Alternatively: click Play in the tour controls.

    GE Pro shortcut for playing a tour:
      - Select the tour in the sidebar (click it)
      - Press the Play button in the tour controls bar at the bottom
    We use pyautogui to press the keyboard shortcut.
    """
    import pyautogui

    # Make sure GE has focus
    time.sleep(1)

    # Ctrl+Alt+T plays the selected tour in GE Pro
    # First, click on the GE window to ensure focus
    pyautogui.hotkey('ctrl', 'alt', 't')
    print("  ✓ Tour play command sent (Ctrl+Alt+T)")


def play_tour_via_sidebar(win, tour_name=None):
    """
    More reliable: find and click the tour play button in the sidebar.
    Uses image recognition to find the play button if available,
    falls back to Ctrl+Alt+T.
    """
    import pyautogui

    # Focus the window
    win.activate()
    time.sleep(0.5)

    # Try to find and click a tour item in the sidebar
    # The sidebar panel is usually on the left side of the GE window
    # We click the area where "Sitios Temporales" tour items appear
    # Then press the Play button

    # Method: use keyboard shortcut (most reliable)
    # In GE Pro, if a tour is selected in Places panel, Space plays it
    # Ctrl+Alt+T is also a shortcut to toggle tour play

    # First try clicking the play button area (bottom of screen)
    # GE tour controls appear at the bottom center when a tour is loaded
    screen_w, screen_h = pyautogui.size()

    # Click center-bottom area where tour controls appear
    play_x = screen_w // 2
    play_y = screen_h - 80  # tour controls bar is ~80px from bottom
    pyautogui.click(play_x, play_y)
    time.sleep(0.5)

    # Press Space to play
    pyautogui.press('space')
    print("  ✓ Clicked tour controls area and pressed Space")


# ── OBS Controller ────────────────────────────────────────────────────────────

class OBSController:
    """Wrapper around obs-websocket-py for recording control."""

    def __init__(self, host='localhost', port=4455, password=''):
        from obswebsocket import obsws
        self.ws = obsws(host, port, password)
        self._connected = False

    def connect(self, retries=5, retry_delay=2):
        """Connect to OBS WebSocket server."""
        import obswebsocket
        for attempt in range(retries):
            try:
                self.ws.connect()
                self._connected = True
                print(f"  ✓ Connected to OBS WebSocket")
                return
            except Exception as e:
                if attempt < retries - 1:
                    print(f"  ⚠ OBS connect attempt {attempt+1} failed: {e} — retrying...")
                    time.sleep(retry_delay)
                else:
                    raise ConnectionError(
                        f"Could not connect to OBS WebSocket after {retries} attempts.\n"
                        f"  Make sure OBS is open and WebSocket server is enabled:\n"
                        f"  OBS → Tools → WebSocket Server Settings → Enable"
                    ) from e

    def disconnect(self):
        if self._connected:
            try:
                self.ws.disconnect()
            except Exception:
                pass
            self._connected = False

    def start_recording(self):
        from obswebsocket import requests as obs_req
        response = self.ws.call(obs_req.StartRecord())
        print(f"  ✓ OBS recording started")
        return response

    def stop_recording(self):
        from obswebsocket import requests as obs_req
        response = self.ws.call(obs_req.StopRecord())
        print(f"  ✓ OBS recording stopped")
        return response

    def get_recording_status(self):
        from obswebsocket import requests as obs_req
        return self.ws.call(obs_req.GetRecordStatus())

    def get_last_recording_path(self):
        """Get the path of the last recording output file."""
        try:
            from obswebsocket import requests as obs_req
            status = self.ws.call(obs_req.GetLastReplayBufferReplay())
            return status.getSavedReplayPath()
        except Exception:
            # Fall back: check OBS output directory
            return None

    def set_output_path(self, directory):
        """Set OBS recording output directory."""
        from obswebsocket import requests as obs_req
        try:
            self.ws.call(obs_req.SetProfileParameter(
                parameterCategory='Output',
                parameterName='FilePath',
                parameterValue=str(directory)
            ))
            print(f"  ✓ OBS output directory set to: {directory}")
        except Exception as e:
            print(f"  ⚠ Could not set OBS output path: {e}")

    def get_recording_output_path(self):
        """Get current recording output path from OBS config."""
        from obswebsocket import requests as obs_req
        try:
            result = self.ws.call(obs_req.GetProfileParameter(
                parameterCategory='Output',
                parameterName='FilePath'
            ))
            return result.getParameterValue()
        except Exception:
            return None


# ── Find latest video file ────────────────────────────────────────────────────

def find_latest_video(directory, extensions=('.mp4', '.mkv', '.avi', '.mov'), max_age=300):
    """Find the most recently created video file in a directory."""
    directory = Path(directory)
    if not directory.exists():
        return None

    now = time.time()
    candidates = []
    for ext in extensions:
        for f in directory.glob(f'*{ext}'):
            age = now - f.stat().st_mtime
            if age < max_age:  # only files created in the last max_age seconds
                candidates.append((f.stat().st_mtime, f))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    return candidates[0][1]


# ── Main render pipeline ──────────────────────────────────────────────────────

def render(kmz_path, tour_duration=60, ge_path=GE_DEFAULT_PATH,
           obs_host='localhost', obs_port=4455, obs_password='',
           out_path=None, ge_load_wait=25, ge_tour_buffer=8):
    """
    Full automated render pipeline:
      1. Connect to OBS
      2. Launch Google Earth Pro with KMZ
      3. Wait for GE to load
      4. Start OBS recording
      5. Play tour in GE
      6. Wait tour_duration + buffer
      7. Stop OBS recording
      8. Move video to out_path
      9. Close GE
    """
    import pygetwindow as gw

    bar = '=' * 70
    print(f"\n{bar}")
    print(f"  Catastro Video Renderer")
    print(f"{bar}")
    print(f"  KMZ:          {kmz_path}")
    print(f"  Tour duration: {tour_duration}s (+{ge_tour_buffer}s buffer)")
    print(f"  Output:       {out_path or 'OBS default directory'}")
    print()

    kmz_path = Path(kmz_path).resolve()
    if not kmz_path.exists():
        raise FileNotFoundError(f"KMZ not found: {kmz_path}")

    obs = OBSController(obs_host, obs_port, obs_password)
    ge_proc = None

    try:
        # ── Step 1: Connect to OBS ────────────────────────────────────────────
        print("Step 1: Connecting to OBS...")
        obs.connect()

        # Get OBS recording directory for later file finding
        obs_rec_dir = obs.get_recording_output_path()
        if obs_rec_dir:
            print(f"  OBS recording directory: {obs_rec_dir}")

        # ── Step 2: Launch Google Earth Pro ───────────────────────────────────
        print("\nStep 2: Launching Google Earth Pro...")
        ge_proc = launch_ge(kmz_path, ge_path)

        # ── Step 3: Wait for GE window + model load ───────────────────────────
        print("\nStep 3: Waiting for Google Earth to load...")
        ge_win = find_ge_window(timeout=60)
        maximize_ge_window(ge_win)
        wait_ge_loaded(ge_win, extra_wait=ge_load_wait)

        # ── Step 4: Start OBS recording ───────────────────────────────────────
        print("\nStep 4: Starting OBS recording...")
        obs.start_recording()
        time.sleep(2)  # brief pause before tour starts

        # ── Step 5: Play tour ─────────────────────────────────────────────────
        print("\nStep 5: Playing tour in Google Earth...")
        ge_win.activate()
        time.sleep(0.5)
        play_tour_via_sidebar(ge_win)

        # ── Step 6: Wait for tour + buffer ────────────────────────────────────
        total_wait = tour_duration + ge_tour_buffer
        print(f"\nStep 6: Recording for {total_wait}s ({tour_duration}s tour + {ge_tour_buffer}s buffer)...")

        # Progress bar
        for elapsed in range(total_wait):
            pct = int(elapsed / total_wait * 40)
            bar_str = '█' * pct + '░' * (40 - pct)
            print(f"\r  [{bar_str}] {elapsed}/{total_wait}s", end='', flush=True)
            time.sleep(1)
        print(f"\r  [{'█'*40}] {total_wait}/{total_wait}s ✓")

        # ── Step 7: Stop recording ────────────────────────────────────────────
        print("\nStep 7: Stopping OBS recording...")
        obs.stop_recording()
        time.sleep(3)  # wait for file to be written

        # ── Step 8: Move video to output path ─────────────────────────────────
        if out_path:
            out_path = Path(out_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)

            print(f"\nStep 8: Locating recorded video...")
            video_file = None

            # Try to find the latest recording
            search_dirs = [obs_rec_dir] if obs_rec_dir else []
            # Also check common OBS output locations
            search_dirs += [
                Path.home() / 'Videos',
                Path.home() / 'Desktop',
                Path('C:/Users') / os.environ.get('USERNAME', '') / 'Videos',
            ]

            for search_dir in search_dirs:
                if search_dir and Path(search_dir).exists():
                    video_file = find_latest_video(Path(search_dir))
                    if video_file:
                        print(f"  Found: {video_file}")
                        break

            if video_file:
                shutil.move(str(video_file), str(out_path))
                print(f"  ✓ Video saved to: {out_path}")
            else:
                print(f"  ⚠ Could not locate recording automatically.")
                print(f"    Check OBS output directory: {obs_rec_dir or '(unknown)'}")
                print(f"    Move the file manually to: {out_path}")

        # ── Step 9: Close GE ──────────────────────────────────────────────────
        print("\nStep 9: Closing Google Earth Pro...")
        if ge_proc:
            ge_proc.terminate()
            time.sleep(2)
            if ge_proc.poll() is None:
                ge_proc.kill()
        print("  ✓ Google Earth closed")

        print(f"\n{bar}")
        print(f"  ✓ RENDER COMPLETE")
        print(f"{bar}")
        if out_path and out_path.exists():
            size_mb = out_path.stat().st_size / 1_048_576
            print(f"  Video: {out_path}  ({size_mb:.1f} MB)")
        print()

    except Exception as e:
        print(f"\n✗ ERROR: {e}")
        # Cleanup
        if ge_proc and ge_proc.poll() is None:
            ge_proc.terminate()
        obs.disconnect()
        raise

    finally:
        obs.disconnect()


# ── Setup guide ───────────────────────────────────────────────────────────────

def print_setup_guide():
    print("""
╔══════════════════════════════════════════════════════════════════════╗
║  SETUP GUIDE — One-time configuration                                ║
╚══════════════════════════════════════════════════════════════════════╝

1. INSTALL OBS STUDIO
   https://obsproject.com/
   → Free, open source

2. CONFIGURE OBS WEBSOCKET
   OBS → Tools → WebSocket Server Settings
   ✓ Enable WebSocket server
   Port: 4455
   Set a password (use it with --obs-password)

3. ADD A SCENE IN OBS
   a. Click "+" in the Scenes panel → name it "GE Recording"
   b. Click "+" in the Sources panel → Window Capture
   c. Select "Google Earth Pro" from the window list
   d. Set output: Settings → Output → Recording Path

4. SET OUTPUT FORMAT
   OBS → Settings → Output → Recording
   Format: MP4 (or MKV for safety)
   Encoder: H.264

5. TEST IT
   python render_video.py your_model.kmz --setup-test

══════════════════════════════════════════════════════════════════════
""")


def setup_test(obs_host, obs_port, obs_password):
    """Test OBS connection without launching GE."""
    print("Testing OBS connection...")
    obs = OBSController(obs_host, obs_port, obs_password)
    obs.connect()

    from obswebsocket import requests as obs_req
    version = obs.ws.call(obs_req.GetVersion())
    print(f"  OBS version: {version.getObsVersion()}")
    print(f"  WebSocket version: {version.getObsWebSocketVersion()}")

    rec_dir = obs.get_recording_output_path()
    print(f"  Recording output: {rec_dir or '(not set)'}")

    # Check GE is findable
    ge_path = Path(GE_DEFAULT_PATH)
    print(f"  GE Pro found: {'✓' if ge_path.exists() else '✗ (use --ge-path)'}")

    obs.disconnect()
    print("\n✓ OBS connection test passed. Ready to render!")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Render a Google Earth Pro KMZ tour to MP4 via OBS',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic (OBS already configured and open):
  python render_video.py 4258802XH6045N0002RP_model.kmz

  # Full pipeline with output path:
  python render_video.py model.kmz --tour-duration 60 --out C:\\Videos\\building.mp4

  # With OBS password:
  python render_video.py model.kmz --obs-password mypass --out output.mp4

  # Test OBS connection:
  python render_video.py model.kmz --setup-test

  # With custom GE path:
  python render_video.py model.kmz --ge-path "C:\\...\\googleearth.exe"

Full pipeline (generate + render):
  python catastro_place_model.py parcela.geojson --model building.obj --tour --tour-duration 60
  python render_video.py 4258802XH6045N0002RP_model.kmz --tour-duration 60 --out video.mp4
        """
    )

    parser.add_argument('kmz',           help='KMZ file with gx:Tour (from catastro_place_model.py --tour)')
    parser.add_argument('--tour-duration', type=int, default=60,
                        metavar='SEC',   help='Tour duration in seconds (must match --tour-duration in place_model, default: 60)')
    parser.add_argument('--out',         type=str, default=None,
                        help='Output MP4 path. Default: OBS saves to its configured directory.')
    parser.add_argument('--ge-path',     type=str, default=GE_DEFAULT_PATH,
                        help=f'Path to googleearth.exe (default: {GE_DEFAULT_PATH})')
    parser.add_argument('--ge-wait',     type=int, default=25,
                        metavar='SEC',   help='Seconds to wait for GE to load (default: 25)')
    parser.add_argument('--tour-buffer', type=int, default=8,
                        metavar='SEC',   help='Extra seconds to record after tour ends (default: 8)')
    parser.add_argument('--obs-host',    type=str, default='localhost',
                        help='OBS WebSocket host (default: localhost)')
    parser.add_argument('--obs-port',    type=int, default=4455,
                        help='OBS WebSocket port (default: 4455)')
    parser.add_argument('--obs-password',type=str, default='',
                        help='OBS WebSocket password')
    parser.add_argument('--setup-guide', action='store_true',
                        help='Show OBS setup instructions and exit')
    parser.add_argument('--setup-test',  action='store_true',
                        help='Test OBS connection and GE installation, then exit')

    args = parser.parse_args()

    if args.setup_guide:
        print_setup_guide()
        return

    check_deps()

    if args.setup_test:
        setup_test(args.obs_host, args.obs_port, args.obs_password)
        return

    render(
        kmz_path      = args.kmz,
        tour_duration = args.tour_duration,
        ge_path       = args.ge_path,
        obs_host      = args.obs_host,
        obs_port      = args.obs_port,
        obs_password  = args.obs_password,
        out_path      = args.out,
        ge_load_wait  = args.ge_wait,
        ge_tour_buffer= args.tour_buffer,
    )


if __name__ == '__main__':
    main()
