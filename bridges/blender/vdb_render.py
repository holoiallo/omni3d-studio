"""Blender Cycles watermark-free OpenVDB Blackbody Volume renderer (`bridges/blender/vdb_render.py`).

Consumes OpenVDB `.vdb` files exported by Houdini Apprentice (or Blender/JangaFX), automatically binds
`density` + `flame`/`temperature` to a physical Blackbody `Principled Volume` shader, frames the volume
bounding box automatically, and renders 1080p/2K AgX Cycles PNGs with zero watermarks.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import traceback


def _load_job(argv: list[str]) -> dict:
    for idx, tok in enumerate(argv):
        if tok == "--job" and idx + 1 < len(argv):
            return json.loads(Path(argv[idx + 1]).read_text(encoding="utf-8"))
        if tok.endswith(".json") and Path(tok).is_file():
            return json.loads(Path(tok).read_text(encoding="utf-8"))
    raise RuntimeError("Missing job json path")


def main() -> int:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _compat  # noqa: E402

    job = _load_job(sys.argv)
    params = job.get("params") or {}
    out_dir_raw = job.get("output_dir")
    result_path = (
        (Path(out_dir_raw) / "result.json")
        if out_dir_raw
        else Path(job.get("result_path") or params.get("result_path") or "result.json")
    )
    result_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        vdb_path = Path(params["vdb_path"]).expanduser().resolve()
        if not vdb_path.is_file():
            raise FileNotFoundError(f"OpenVDB file not found: {vdb_path}")
        out_image = Path(params["out_image"]).expanduser().resolve()
        out_image.parent.mkdir(parents=True, exist_ok=True)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        scene.render.engine = "CYCLES"

        # Prefer GPU OptiX/CUDA if available
        prefs = bpy.context.preferences.addons.get("cycles")
        device_used = "CPU"
        if prefs is not None:
            cprefs = prefs.preferences
            for ctype in ("OPTIX", "CUDA", "HIP", "METAL"):
                try:
                    cprefs.compute_device_type = ctype
                    cprefs.get_devices()
                    devs = [d for d in cprefs.devices if d.type != "CPU"]
                    if devs:
                        for d in cprefs.devices:
                            d.use = d.type != "CPU"
                        scene.cycles.device = "GPU"
                        device_used = ctype
                        break
                except Exception:
                    continue

        scene.cycles.samples = int(params.get("samples", 48))
        scene.cycles.use_denoising = True
        scene.cycles.volume_bounces = 2
        scene.cycles.volume_step_rate = 0.75
        scene.render.resolution_x = int(params.get("width", 1280))
        scene.render.resolution_y = int(params.get("height", 720))
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(out_image)

        # AgX Filmic Color Management
        try:
            scene.view_settings.view_transform = "AgX"
            scene.view_settings.look = "AgX - Medium High Contrast"
        except Exception:
            scene.view_settings.view_transform = "Filmic"

        # Dark studio world so blackbody fire & rim-lit smoke pop cleanly
        world = bpy.data.worlds.new("O3D_VDB_World")
        scene.world = world
        w_nt = _compat.ensure_world_node_tree(world)
        bg = w_nt.nodes.get("Background") if w_nt else None
        if bg:
            bg.inputs[0].default_value = (0.012, 0.015, 0.022, 1.0)
            bg.inputs[1].default_value = 0.6

        # Import OpenVDB volume
        bpy.ops.object.volume_import(filepath=str(vdb_path), align="WORLD", location=(0.0, 0.0, 0.0))
        vol_obj = bpy.context.active_object
        vol_obj.name = "O3D_Houdini_VDB"
        # Houdini exports +Y up; rotate +90 deg around X for Blender +Z up unless already Z-up
        if params.get("source_up", "y").lower() == "y":
            vol_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
        bpy.context.view_layer.update()

        # Inspect VDB grids & compute world bounding box
        vol_data = vol_obj.data
        grid_names: list[str] = []
        try:
            vol_data.grids.load()
            grid_names = [g.name for g in vol_data.grids]
        except Exception:
            pass

        corners = [vol_obj.matrix_world @ Vector(c) for c in vol_obj.bound_box]
        bmin = Vector((min(v.x for v in corners), min(v.y for v in corners), min(v.z for v in corners)))
        bmax = Vector((max(v.x for v in corners), max(v.y for v in corners), max(v.z for v in corners)))
        center = (bmin + bmax) * 0.5
        size = bmax - bmin
        radius = max(size.length * 0.5, 0.6)

        # Shift volume to sit cleanly above Z=0
        vol_obj.location.z -= bmin.z
        bpy.context.view_layer.update()
        center.z -= bmin.z

        # Physical Blackbody Principled Volume material
        mat = bpy.data.materials.new("O3D_Mat_BlackbodyPyro")
        nt = _compat.ensure_material_node_tree(mat)
        nt.nodes.clear()
        out_node = nt.nodes.new("ShaderNodeOutputMaterial")
        vol_bsdf = nt.nodes.new("ShaderNodeVolumePrincipled")
        vol_bsdf.inputs["Color"].default_value = (0.48, 0.46, 0.44, 1.0)
        vol_bsdf.inputs["Density"].default_value = float(params.get("density_scale", 4.5))
        vol_bsdf.inputs["Density Attribute"].default_value = "density"
        vol_bsdf.inputs["Anisotropy"].default_value = 0.25

        # Bind flame or temperature if present for physically-based fire emission
        has_fire = any(g in ("flame", "temperature", "burn") for g in grid_names)
        if has_fire:
            vol_bsdf.inputs["Blackbody Intensity"].default_value = float(params.get("blackbody_intensity", 3.5))
            vol_bsdf.inputs["Blackbody Tint"].default_value = (1.0, 0.72, 0.38, 1.0)
            vol_bsdf.inputs["Temperature"].default_value = float(params.get("temperature_k", 2600.0))
            if "temperature" in grid_names:
                vol_bsdf.inputs["Temperature Attribute"].default_value = "temperature"
            elif "flame" in grid_names:
                vol_bsdf.inputs["Temperature Attribute"].default_value = "flame"
        nt.links.new(vol_bsdf.outputs["Volume"], out_node.inputs["Volume"])
        vol_obj.data.materials.append(mat)

        # Studio floor to catch fire/smoke bounce & shadow
        bpy.ops.mesh.primitive_plane_add(size=max(12.0, radius * 10.0), location=(center.x, center.y, 0.0))
        floor = bpy.context.active_object
        fmat = bpy.data.materials.new("O3D_DarkFloor")
        fnt = _compat.ensure_material_node_tree(fmat)
        pbsdf = fnt.nodes.get("Principled BSDF") if fnt else None
        if pbsdf:
            pbsdf.inputs["Base Color"].default_value = (0.04, 0.045, 0.055, 1.0)
            pbsdf.inputs["Roughness"].default_value = 0.35
        floor.data.materials.append(fmat)

        # Key & Rim Area lights for crisp volume sculpting
        for lname, loc, energy, color in (
            ("O3D_KeyLight", center + Vector((radius * 2.4, -radius * 2.2, radius * 2.0)), 650.0, (1.0, 0.92, 0.84)),
            ("O3D_RimLight", center + Vector((-radius * 2.5, radius * 2.0, radius * 1.4)), 420.0, (0.45, 0.72, 1.0)),
        ):
            ldata = bpy.data.lights.new(lname, type="AREA")
            ldata.energy = energy
            ldata.color = color
            ldata.size = radius * 1.4
            lobj = bpy.data.objects.new(lname, ldata)
            scene.collection.objects.link(lobj)
            lobj.location = loc
            direction = center - loc
            lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

        # Frame camera cleanly on volume center
        cam_data = bpy.data.cameras.new("O3D_VDB_Cam")
        cam_data.lens = 50.0
        cam_obj = bpy.data.objects.new("O3D_VDB_Cam", cam_data)
        scene.collection.objects.link(cam_obj)
        cam_loc = center + Vector((radius * 2.3, -radius * 2.6, radius * 0.65))
        cam_obj.location = cam_loc
        cam_obj.rotation_euler = (center - cam_loc).to_track_quat("-Z", "Y").to_euler()
        scene.camera = cam_obj

        bpy.ops.render.render(write_still=True)

        result = {
            "ok": True,
            "engine": "blender_cycles_vdb",
            "device": device_used,
            "vdb_path": str(vdb_path),
            "out_image": str(out_image),
            "grids": grid_names,
            "has_fire_emission": has_fire,
            "size_bytes": out_image.stat().st_size if out_image.is_file() else 0,
        }
        result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0
    except Exception as exc:
        err = {"ok": False, "error": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
        result_path.write_text(json.dumps(err, indent=2), encoding="utf-8")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
