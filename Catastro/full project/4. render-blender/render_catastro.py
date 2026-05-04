#!/usr/bin/env python3
"""
render_catastro.py
==================
Blender headless Cycles render of a Catastro 3D building
over a georeferenced PNOA aerial ortophoto.

Run from terminal (no Blender GUI):
    blender --background --python render_catastro.py -- [options]

Required arguments:
    --glb PATH          GLB model from catastro_extractor.py
    --aerial PATH       Aerial JPEG from fetch_aerial.py
    --geojson PATH      GeoJSON parcel from catastro_extractor.py

Optional arguments:
    --out PATH          Output PNG path (default: render.png next to GLB)
    --resolution WxH    Render resolution (default: 3840x2160 = 4K)
    --samples N         Cycles samples (default: 128)
    --camera MODE       Camera mode: overhead|perspective|street (default: perspective)
    --sun-angle DEG     Sun elevation angle in degrees (default: 45)
    --sun-azimuth DEG   Sun azimuth in degrees from North (default: 180 = South)
    --device TYPE       GPU/CPU: CUDA|OPTIX|HIP|METAL|CPU (default: auto)

Examples:
    # Quick test render (low samples, small res):
    blender --background --python render_catastro.py -- \\
        --glb building.glb --aerial aerial.jpg --geojson parcela.geojson \\
        --resolution 1920x1080 --samples 32 --out test.png

    # Final quality render (4K, 256 samples):
    blender --background --python render_catastro.py -- \\
        --glb building.glb --aerial aerial.jpg --geojson parcela.geojson \\
        --resolution 3840x2160 --samples 256 --out final.png

    # Overhead top view:
    blender --background --python render_catastro.py -- \\
        --glb building.glb --aerial aerial.jpg --geojson parcela.geojson \\
        --camera overhead --out overhead.png

    # Street-level view:
    blender --background --python render_catastro.py -- \\
        --glb building.glb --aerial aerial.jpg --geojson parcela.geojson \\
        --camera street --out street.png
"""

import sys
import json
import math
import argparse
from pathlib import Path


# ── Parse args BEFORE importing bpy (must extract our args after '--') ────────

def parse_args():
    # Args after '--' are passed to the Python script
    if '--' in sys.argv:
        script_args = sys.argv[sys.argv.index('--') + 1:]
    else:
        script_args = []

    parser = argparse.ArgumentParser(description='Blender Cycles render for Catastro')
    parser.add_argument('--glb',        required=True,  help='GLB model path')
    parser.add_argument('--aerial',     required=True,  help='Aerial JPEG path')
    parser.add_argument('--geojson',    required=True,  help='GeoJSON parcel path')
    parser.add_argument('--out',        default=None,   help='Output PNG path')
    parser.add_argument('--resolution', default='3840x2160',
                        help='Render resolution WxH (default: 3840x2160)')
    parser.add_argument('--samples',    type=int, default=128,
                        help='Cycles samples (default: 128)')
    parser.add_argument('--camera',     default='perspective',
                        choices=['overhead', 'perspective', 'street'],
                        help='Camera preset (default: perspective)')
    parser.add_argument('--sun-angle',  type=float, default=45,
                        help='Sun elevation degrees (default: 45)')
    parser.add_argument('--sun-azimuth', type=float, default=180,
                        help='Sun azimuth degrees from North (default: 180=South)')
    parser.add_argument('--device',     default='auto',
                        help='Render device: CUDA|OPTIX|HIP|METAL|CPU|auto (default: auto)')

    return parser.parse_args(script_args)


ARGS = parse_args()

# ── Now import bpy (Blender Python API) ──────────────────────────────────────

import bpy
import bmesh
from mathutils import Vector, Matrix, Euler


# ── Helpers ───────────────────────────────────────────────────────────────────

def clear_scene():
    """Remove all default objects (cube, light, camera)."""
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    # Remove all orphan data
    for block in list(bpy.data.meshes):    bpy.data.meshes.remove(block)
    for block in list(bpy.data.lights):    bpy.data.lights.remove(block)
    for block in list(bpy.data.cameras):   bpy.data.cameras.remove(block)
    for block in list(bpy.data.materials): bpy.data.materials.remove(block)
    print("  ✓ Scene cleared")


def setup_render_engine(samples, device, res_w, res_h):
    """Configure Cycles render engine."""
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = 'OPENIMAGEDENOISE'

    scene.render.resolution_x = res_w
    scene.render.resolution_y = res_h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_depth = '16'
    scene.render.image_settings.compression = 15   # 0-100, lower = bigger file

    # Transparent background (alpha channel for compositing)
    scene.render.film_transparent = False

    # GPU setup
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.refresh_devices()

    if device == 'auto':
        # Try GPUs in preference order
        for dtype in ('OPTIX', 'CUDA', 'HIP', 'METAL'):
            devs = [d for d in prefs.devices if d.type == dtype]
            if devs:
                prefs.compute_device_type = dtype
                for d in prefs.devices:
                    d.use = (d.type == dtype)
                scene.cycles.device = 'GPU'
                print(f"  ✓ Render device: {dtype} GPU")
                return
        # Fall back to CPU
        scene.cycles.device = 'CPU'
        print("  ✓ Render device: CPU (no GPU found)")
    else:
        if device == 'CPU':
            scene.cycles.device = 'CPU'
        else:
            prefs.compute_device_type = device
            for d in prefs.devices:
                d.use = (d.type == device)
            scene.cycles.device = 'GPU'
        print(f"  ✓ Render device: {device}")


def import_glb(glb_path):
    """Import the Catastro GLB model."""
    bpy.ops.import_scene.gltf(
        filepath=str(glb_path),
        import_pack_images=True,
        merge_vertices=False,
        import_shading='NORMALS',
        import_scene_as_collection=True,
    )
    imported = [o for o in bpy.context.scene.objects
                if o.type == 'MESH']
    print(f"  ✓ GLB imported: {len(imported)} mesh objects")
    return imported


def get_building_bounds(mesh_objects):
    """Return (min_corner, max_corner, centroid, dimensions) in world space."""
    all_verts = []
    for obj in mesh_objects:
        mat = obj.matrix_world
        for v in obj.data.vertices:
            all_verts.append(mat @ v.co)

    if not all_verts:
        raise ValueError("No vertices found in imported GLB")

    xs = [v.x for v in all_verts]
    ys = [v.y for v in all_verts]
    zs = [v.z for v in all_verts]

    mn = Vector((min(xs), min(ys), min(zs)))
    mx = Vector((max(xs), max(ys), max(zs)))
    centroid = (mn + mx) / 2
    dims = mx - mn

    return mn, mx, centroid, dims


def create_aerial_plane(aerial_path, meta, building_centroid, building_dims):
    """
    Create a plane mesh sized and positioned to match the real-world aerial image.
    The plane is georeferenced: its size in Blender units = metres on the ground.
    """
    width_m  = meta['width_m']
    height_m = meta['height_m']

    # In our COLLADA Z_UP space (used by the GLB):
    # X = East, Y = North, Z = Up
    # The building centroid in local metres from the GeoJSON centroid is (0,0)
    # The aerial image centroid may differ slightly — apply offset
    bld_cx = meta['centroid_lon']   # we don't have local metres in meta,
    bld_cy = meta['centroid_lat']   # but the building is centred at 0,0 in Blender

    # The aerial plane is also centred at 0,0 (same geographic centre)
    # because fetch_aerial.py always centres the bbox on the parcel
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, -0.01))  # slightly below Z=0
    plane = bpy.context.active_object
    plane.name = 'AerialImage'
    plane.scale = (width_m, height_m, 1)
    bpy.ops.object.transform_apply(scale=True)

    # Material with the aerial image
    mat = bpy.data.materials.new(name='AerialMaterial')
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    # Image texture node
    tex_node = nodes.new('ShaderNodeTexImage')
    img = bpy.data.images.load(str(aerial_path))
    img.colorspace_settings.name = 'sRGB'
    tex_node.image = img
    tex_node.location = (-300, 0)

    # Emission shader (flat, no lighting on the background)
    emission = nodes.new('ShaderNodeEmission')
    emission.inputs['Strength'].default_value = 1.0
    emission.location = (0, 0)

    output = nodes.new('ShaderNodeOutputMaterial')
    output.location = (200, 0)

    links.new(tex_node.outputs['Color'], emission.inputs['Color'])
    links.new(emission.outputs['Emission'], output.inputs['Surface'])

    plane.data.materials.append(mat)

    # Shadow catcher: a second invisible plane that receives shadows from the building
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, 0))
    shadow_plane = bpy.context.active_object
    shadow_plane.name = 'ShadowCatcher'
    shadow_plane.scale = (width_m * 1.2, height_m * 1.2, 1)
    bpy.ops.object.transform_apply(scale=True)
    shadow_plane.is_shadow_catcher = True   # Cycles Shadow Catcher

    # Shadow catcher material: transparent with shadow
    smat = bpy.data.materials.new('ShadowMaterial')
    smat.use_nodes = True
    smat.node_tree.nodes.clear()
    bsdf = smat.node_tree.nodes.new('ShaderNodeBsdfDiffuse')
    bsdf.inputs['Color'].default_value = (1, 1, 1, 1)
    out = smat.node_tree.nodes.new('ShaderNodeOutputMaterial')
    smat.node_tree.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    shadow_plane.data.materials.append(smat)

    print(f"  ✓ Aerial plane: {width_m:.1f}m × {height_m:.1f}m")
    return plane, shadow_plane


def add_sun(elevation_deg, azimuth_from_north_deg, building_centroid):
    """
    Add a Sun light simulating a realistic time-of-day.
    Elevation: 0=horizon, 90=overhead
    Azimuth: 0=North, 90=East, 180=South, 270=West
    """
    # Convert azimuth from North to Blender rotation
    # In Blender Z_UP: North=+Y, East=+X
    # azimuth from North clockwise: 0=+Y, 90=+X, 180=-Y, 270=-X
    az_rad  = math.radians(azimuth_from_north_deg)
    el_rad  = math.radians(elevation_deg)

    # Sun direction vector (from where light COMES, pointing toward origin)
    sun_x = math.sin(az_rad) * math.cos(el_rad)
    sun_y = math.cos(az_rad) * math.cos(el_rad)
    sun_z = math.sin(el_rad)

    bpy.ops.object.light_add(type='SUN', location=building_centroid + Vector((0, 0, 50)))
    sun = bpy.context.active_object
    sun.name = 'Sun'
    sun.data.energy  = 5.0
    sun.data.angle   = math.radians(0.53)  # realistic solar disk size

    # Point sun toward the scene
    direction = Vector((-sun_x, -sun_y, -sun_z))
    rot = direction.to_track_quat('-Z', 'Y')
    sun.rotation_euler = rot.to_euler()

    print(f"  ✓ Sun: elevation {elevation_deg}°, azimuth {azimuth_from_north_deg}° from North")
    return sun


def add_sky_world():
    """Add a Nishita sky texture as the world background (realistic sky/atmosphere)."""
    world = bpy.data.worlds['World'] if 'World' in bpy.data.worlds else bpy.data.worlds.new('World')
    bpy.context.scene.world = world
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    nodes.clear()

    sky = nodes.new('ShaderNodeTexSky')
    sky.sky_type = 'NISHITA'
    sky.sun_elevation = math.radians(45)
    sky.sun_rotation   = math.radians(180)
    sky.altitude = 0
    sky.air_density = 1.0
    sky.dust_density = 1.0
    sky.ozone_density = 1.0

    bg = nodes.new('ShaderNodeBackground')
    bg.inputs['Strength'].default_value = 1.0

    out = nodes.new('ShaderNodeOutputWorld')

    links.new(sky.outputs['Color'], bg.inputs['Color'])
    links.new(bg.outputs['Background'], out.inputs['Surface'])

    print("  ✓ Sky: Nishita atmosphere")
    return world


def add_camera(mode, building_centroid, building_dims):
    """
    Add a camera in one of three presets:
      overhead    – directly above, looking straight down
      perspective – 3/4 aerial view from SW at ~45° tilt (classic arch viz)
      street      – eye-level from the street, looking at the facade
    """
    bx, by, bz = building_centroid
    w, d, h_b  = building_dims   # X width, Y depth, Z height

    diag = math.sqrt(w**2 + d**2)   # building footprint diagonal

    bpy.ops.object.camera_add()
    cam_obj  = bpy.context.active_object
    cam_obj.name = 'Camera'
    cam_data = cam_obj.data

    bpy.context.scene.camera = cam_obj

    if mode == 'overhead':
        # Straight down, centred over building
        altitude = h_b + diag * 1.2
        cam_obj.location = (bx, by, bz + altitude)
        cam_obj.rotation_euler = Euler((0, 0, 0), 'XYZ')
        cam_data.type = 'ORTHO'
        cam_data.ortho_scale = diag * 1.4

    elif mode == 'perspective':
        # Classic 3/4 aerial from SW (~NE-facing)
        # Camera 1.5× diagonal away, at 45° elevation from SW
        dist    = diag * 1.8
        elev    = math.radians(40)
        azimuth = math.radians(225)   # SW = 225° from North
        cam_x   = bx + dist * math.sin(azimuth) * math.cos(elev)
        cam_y   = by + dist * math.cos(azimuth) * math.cos(elev)
        cam_z   = bz + h_b + dist * math.sin(elev)
        cam_obj.location = (cam_x, cam_y, cam_z)
        # Point camera at building centroid
        look_at = building_centroid + Vector((0, 0, h_b * 0.5))
        direction = (look_at - cam_obj.location).normalized()
        rot = direction.to_track_quat('-Z', 'Y')
        cam_obj.rotation_euler = rot.to_euler()
        cam_data.type = 'PERSP'
        cam_data.lens = 35  # 35mm equivalent

    elif mode == 'street':
        # Eye level from the South, looking North at the facade
        eye_h   = 1.65  # human eye height
        dist    = diag * 0.8
        cam_obj.location = (bx, by - dist, bz + eye_h)
        look_at = Vector((bx, by, bz + h_b * 0.5))
        direction = (look_at - cam_obj.location).normalized()
        rot = direction.to_track_quat('-Z', 'Y')
        cam_obj.rotation_euler = rot.to_euler()
        cam_data.type = 'PERSP'
        cam_data.lens = 50

    print(f"  ✓ Camera: {mode} preset  {cam_data.type}")
    return cam_obj


# ── Main pipeline ─────────────────────────────────────────────────────────────

def main():
    args = ARGS

    # Resolve paths
    glb_path     = Path(args.glb).resolve()
    aerial_path  = Path(args.aerial).resolve()
    geojson_path = Path(args.geojson).resolve()

    # aerial metadata (from fetch_aerial.py)
    meta_path = aerial_path.with_suffix('.json')
    if not meta_path.exists():
        raise FileNotFoundError(
            f"Aerial metadata not found: {meta_path}\n"
            f"  Run fetch_aerial.py first to generate both the image and its metadata."
        )

    with open(meta_path, encoding='utf-8') as f:
        meta = json.load(f)

    # Output path
    out_path = Path(args.out) if args.out else glb_path.parent / 'render.png'
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Resolution
    try:
        res_w, res_h = map(int, args.resolution.lower().split('x'))
    except ValueError:
        print(f"  ✗ Invalid resolution: {args.resolution} (use WxH e.g. 1920x1080)")
        sys.exit(1)

    bar = '=' * 60
    print(f"\n{bar}")
    print("  Blender Cycles Render — Catastro")
    print(f"{bar}")
    print(f"  GLB:        {glb_path.name}")
    print(f"  Aerial:     {aerial_path.name}  ({meta['width_m']}m × {meta['height_m']}m)")
    print(f"  Output:     {out_path}")
    print(f"  Resolution: {res_w}×{res_h}  —  {args.samples} samples  —  camera: {args.camera}")

    # ── Scene setup ───────────────────────────────────────────────────────────
    print("\nSetting up scene...")
    clear_scene()
    setup_render_engine(args.samples, args.device, res_w, res_h)

    # ── Import building ───────────────────────────────────────────────────────
    print("\nImporting building...")
    meshes = import_glb(glb_path)
    mn, mx, centroid, dims = get_building_bounds(meshes)
    print(f"  Building bounds: {dims.x:.1f}m × {dims.y:.1f}m × {dims.z:.1f}m")
    print(f"  Centroid: ({centroid.x:.2f}, {centroid.y:.2f}, {centroid.z:.2f})")

    # ── Aerial image plane ────────────────────────────────────────────────────
    print("\nSetting up aerial background...")
    plane, shadow_plane = create_aerial_plane(aerial_path, meta, centroid, dims)

    # ── Lighting ──────────────────────────────────────────────────────────────
    print("\nSetting up lighting...")
    add_sun(args.sun_angle, args.sun_azimuth, centroid)
    add_sky_world()

    # ── Camera ────────────────────────────────────────────────────────────────
    print("\nAdding camera...")
    add_camera(args.camera, centroid, dims)

    # ── Render ────────────────────────────────────────────────────────────────
    bpy.context.scene.render.filepath = str(out_path)

    print(f"\n{bar}")
    print(f"  Rendering {res_w}×{res_h} @ {args.samples} samples...")
    print(f"  (This may take several minutes depending on GPU/CPU)")
    print(f"{bar}")

    bpy.ops.render.render(write_still=True)

    size_mb = out_path.stat().st_size / 1_048_576
    print(f"\n{bar}")
    print(f"  ✓ RENDER COMPLETE")
    print(f"  Output: {out_path}  ({size_mb:.1f} MB)")
    print(f"{bar}\n")


if __name__ == '__main__':
    main()
