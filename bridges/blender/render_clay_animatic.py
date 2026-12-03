"""Standardized Omni3D Studio Clay/Blocking Animatic Bridge (`o3d render --clay`).

Runs inside Blender 4.2-5.3+ subprocess via `o3d.core.blender_runner`.
Features:
  - Color-coded low-saturation Matte Clay (Hero / Vehicle / Road / Env / Dark Tire / Tinted Glass / Accent)
    so silhouettes, gaps, wheel-ground contact, and interpenetrations read effortlessly without grey-on-grey mush.
  - Fast EEVEE (default) or low-spp Cycles GPU at reduced width (default 960px, preserving scene aspect).
  - Auto-hides heavy volumes / VDBs / motion blur / glare for crisp blocking inspection.
  - Auto-degrades for static stills / CAD (`kind='still'|'cad'`) into a 4-angle clay turnaround (Front/Side/3-4/Top).
  - Emits per-frame camera/lens/height metadata in `result.json` so host Python burns crisp Slate HUD + Contact Sheet + MP4.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
import time
import bpy
from mathutils import Vector

_BRIDGE_DIR = Path(__file__).resolve().parent
if str(_BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(_BRIDGE_DIR))
import _compat  # noqa: E402


def _make_clay_mat(name: str, rgb: tuple[float, float, float], rough: float = 0.55) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    nt = _compat.ensure_material_node_tree(mat)
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is not None:
        _compat.set_principled_socket(bsdf, "Base Color", rgb)
        _compat.set_principled_socket(bsdf, "Roughness", rough)
        _compat.set_principled_socket(bsdf, "Metallic", 0.05)
    return mat


def _apply_color_coded_clay(scene: bpy.types.Scene) -> None:
    m_hero = _make_clay_mat("O3D_Clay_Hero", (0.62, 0.66, 0.72), rough=0.42)
    m_env = _make_clay_mat("O3D_Clay_Env", (0.36, 0.38, 0.42), rough=0.64)
    m_ground = _make_clay_mat("O3D_Clay_Ground", (0.18, 0.20, 0.23), rough=0.68)
    m_dark = _make_clay_mat("O3D_Clay_Dark", (0.07, 0.07, 0.08), rough=0.70)
    m_glass = _make_clay_mat("O3D_Clay_Glass", (0.09, 0.13, 0.18), rough=0.22)
    m_accent = _make_clay_mat("O3D_Clay_Accent", (0.76, 0.16, 0.10), rough=0.38)

    for obj in bpy.data.objects:
        low = obj.name.lower()
        if obj.type == "VOLUME" or any(k in low for k in ("vdb", "volume", "fog", "mist", "rain_curtain", "pop_droplet", "raindrop")):
            obj.hide_render = True
            continue
        if obj.type != "MESH" or not obj.data:
            continue
        if any(k in low for k in ("headlight", "taillight", "brakelight", "lamp_lens", "emitter", "rotor")):
            continue  # Preserve functional light/thermal cue reads!
        if any(k in low for k in ("asphalt", "road", "ground", "floor", "terrain")):
            tgt = m_ground
        elif any(k in low for k in ("tire", "tyre", "rubber", "wheel_rubber")):
            tgt = m_dark
        elif any(k in low for k in ("glass", "windshield", "window", "lens")):
            tgt = m_glass
        elif any(k in low for k in ("caliper", "spring", "coilover", "brake")):
            tgt = m_accent
        elif any(k in low for k in ("track_", "guardrail", "pole", "wall", "building", "tree", "env", "distant")):
            tgt = m_env
        else:
            tgt = m_hero

        if len(obj.data.materials) == 0:
            obj.data.materials.append(tgt)
        else:
            for i, old_m in enumerate(list(obj.data.materials)):
                mn = (old_m.name.lower() if old_m else "")
                if "glass" in mn:
                    obj.data.materials[i] = m_glass
                elif any(k in mn for k in ("trim", "carbon", "tire", "rubber")):
                    obj.data.materials[i] = m_dark
                elif any(k in mn for k in ("light", "emit", "rotor", "caliper")):
                    continue
                else:
                    obj.data.materials[i] = tgt

    # Clean studio clay daylight/overcast world + key sun
    if scene.world is None:
        scene.world = bpy.data.worlds.new("O3D_Clay_World")
    nt_w = _compat.ensure_world_node_tree(scene.world)
    if nt_w is not None:
        nt_w.nodes.clear()
        out_w = nt_w.nodes.new("ShaderNodeOutputWorld")
        bg_w = nt_w.nodes.new("ShaderNodeBackground")
        bg_w.inputs["Color"].default_value = (0.34, 0.38, 0.44, 1.0)
        bg_w.inputs["Strength"].default_value = 0.95
        nt_w.links.new(bg_w.outputs["Background"], out_w.inputs["Surface"])

    sun_d = bpy.data.lights.new("O3D_Clay_Sun", type="SUN")
    sun_d.energy = 2.6
    sun_d.angle = math.radians(8.0)
    sun_o = bpy.data.objects.new("O3D_Clay_Sun", sun_d)
    sun_o.rotation_euler = (math.radians(48.0), math.radians(15.0), math.radians(-35.0))
    scene.collection.objects.link(sun_o)

    # Recursively mute compositor glare / EXR output nodes across top-level & nested node groups (EP-06!)
    import warnings

    def _mute_tree(tree, seen: set[int]) -> None:
        if tree is None or id(tree) in seen:
            return
        seen.add(id(tree))
        for nd in getattr(tree, "nodes", []) or []:
            if getattr(nd, "type", None) in ("GLARE", "OUTPUT_FILE"):
                nd.mute = True
            sub_nt = getattr(nd, "node_tree", None)
            if sub_nt is not None:
                _mute_tree(sub_nt, seen)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        nt_c = getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)
    _mute_tree(nt_c, set())


def _hero_bounds() -> tuple[Vector, float]:
    pts = []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.hide_render:
            continue
        low = obj.name.lower()
        if any(k in low for k in ("track_", "ground", "floor", "terrain", "distant", "sky")):
            continue
        for corner in obj.bound_box:
            pts.append(obj.matrix_world @ Vector(corner))
    if not pts:
        return Vector((0.0, 0.0, 0.5)), 2.5
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = 0.5 * (mn + mx)
    radius = max(0.5, (mx - mn).length * 0.5)
    return center, radius


def main() -> None:
    job = _compat.load_job_from_argv()
    params = job.get("params") or {}
    out_dir = Path(job["output_dir"]).resolve()
    frames_dir = out_dir / "clay_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    scene_blend = Path(params["scene_blend"]).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(scene_blend))
    scene = bpy.context.scene

    kind = str(params.get("kind", "video")).lower()
    clay_engine = str(params.get("engine", "eevee")).lower()
    target_w = max(320, int(params.get("width", 960)))
    aspect = float(scene.render.resolution_y) / max(1.0, float(scene.render.resolution_x))
    target_h = max(180, int(round((target_w * aspect) / 2.0)) * 2)

    _apply_color_coded_clay(scene)

    scene.render.use_motion_blur = False
    scene.render.resolution_x = target_w
    scene.render.resolution_y = target_h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.exposure = 0.0

    if clay_engine == "cycles":
        _compat.configure_quiet_gpu_cycles(scene, samples=8, adaptive_threshold=0.05, ecores=4, use_gpu_denoising=True)
        scene.cycles.max_bounces = 2
        scene.cycles.diffuse_bounces = 1
        scene.cycles.glossy_bounces = 1
    else:
        _compat.set_eevee_engine(scene)
        if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 16

    rendered: list[dict] = []
    t0 = time.perf_counter()

    if kind in ("still", "cad"):
        # Auto-degrade static stills / CAD to 4-angle clay turnaround (Front, 3/4, Side, Top)!
        center, rad = _hero_bounds()
        cam_d = bpy.data.cameras.new("O3D_Clay_TurnCam")
        cam_d.lens = 50.0
        cam_o = bpy.data.objects.new("O3D_Clay_TurnCam", cam_d)
        scene.collection.objects.link(cam_o)
        scene.camera = cam_o
        dist = rad * 2.85
        views = [
            ("01_front", Vector((0.0, -dist, rad * 0.25))),
            ("02_three_quarter", Vector((dist * 0.72, -dist * 0.72, rad * 0.55))),
            ("03_side", Vector((dist, 0.0, rad * 0.20))),
            ("04_top_iso", Vector((dist * 0.55, -dist * 0.55, dist * 0.85))),
        ]
        for idx, (label, off) in enumerate(views, start=1):
            cam_o.location = center + off
            cam_o.rotation_mode = "QUATERNION"
            cam_o.rotation_quaternion = (center - cam_o.location).normalized().to_track_quat("-Z", "Y")
            out_p = frames_dir / f"clay_{idx:04d}.png"
            scene.render.filepath = str(out_p)
            bpy.ops.render.render(write_still=True)
            rendered.append({
                "frame": idx,
                "label": label,
                "path": str(out_p),
                "lens_mm": round(float(cam_d.lens), 1),
                "cam_z": round(float(cam_o.location.z), 2),
            })
    else:
        req_frames = params.get("frames") or list(range(int(scene.frame_start), int(scene.frame_end) + 1))
        for f in req_frames:
            f_int = int(f)
            scene.frame_set(f_int)
            cam = scene.camera
            out_p = frames_dir / f"clay_{f_int:04d}.png"
            scene.render.filepath = str(out_p)
            bpy.ops.render.render(write_still=True)
            rendered.append({
                "frame": f_int,
                "label": f"F{f_int:04d}",
                "path": str(out_p),
                "lens_mm": round(float(cam.data.lens), 1) if (cam and cam.data) else 0.0,
                "cam_z": round(float(cam.matrix_world.translation.z), 2) if cam else 0.0,
            })

    elapsed = round(time.perf_counter() - t0, 2)
    _compat.write_result_atomic(
        out_dir,
        {
            "ok": True,
            "op": "clay_animatic",
            "kind": kind,
            "engine": scene.render.engine,
            "resolution": [target_w, target_h],
            "fps": int(scene.render.fps),
            "elapsed_s": elapsed,
            "frames": rendered,
        },
    )


if __name__ == "__main__":
    main()
