"""Headless Unreal Engine 5 (`UnrealEditor-Cmd.exe`) bridge script.

Runs strictly inside UE5's embedded Python runtime (`import unreal`), keeping `o3d/` MIT-clean.
Supports:
  - `probe`             : Inspect UE5 version & enabled plugins
  - `import_asset`      : Automated import of `.glb`/`.fbx`/`.obj`/`.usd`/`.vdb` into `/Game/Omni3D/...`
  - `build_lumen_stage` : Build a studio/outdoor Lumen level with Sun/Sky/Floor/CineCamera and optional imported mesh
  - `stage_and_render`  : Build a Lumen stage with imported asset + render an offscreen screenshot PNG
  - `render_mrq`        : Queue and run Movie Render Queue (MRQ) via `MoviePipelinePIEExecutor`
  - `run_script`        : Execute any Agent-authored UE5 Python script with `unreal`, `O3D_PARAMS`, and `O3D_RESULT`
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import runpy
import sys
import traceback


def _import_mesh_asset(unreal: object, src_path: str, dest_dir: str) -> list[str]:
    task = unreal.AssetImportTask()  # type: ignore[attr-defined]
    task.filename = str(Path(src_path).resolve())
    task.destination_path = dest_dir
    task.replace_existing = True
    task.automated = True
    task.save = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])  # type: ignore[attr-defined]
    return list(task.imported_object_paths)


def _build_pbr_material_ue5(unreal: object, pbr_maps: dict, mat_name: str = "M_O3D_HubPBR", dest_dir: str = "/Game/Omni3D/Imports/Materials"):
    """Import unpacked PBR textures into UE5 and build a wired PBR Material asset."""
    tex_dest = f"{dest_dir}/Textures"
    imported_tex: dict[str, object] = {}
    for role in ("albedo", "normal", "roughness", "metallic", "ao"):
        fpath = pbr_maps.get(role)
        if not fpath or not Path(str(fpath)).is_file():
            continue
        paths = _import_mesh_asset(unreal, str(fpath), tex_dest)
        for opath in paths:
            asset = unreal.EditorAssetLibrary.load_asset(opath)  # type: ignore[attr-defined]
            if isinstance(asset, unreal.Texture2D):  # type: ignore[attr-defined]
                if role in {"roughness", "metallic", "ao"}:
                    asset.srgb = False
                    asset.modify()
                imported_tex[role] = asset
                break
    if not imported_tex:
        return None

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()  # type: ignore[attr-defined]
    mat_factory = unreal.MaterialFactoryNew()  # type: ignore[attr-defined]
    if unreal.EditorAssetLibrary.does_asset_exist(f"{dest_dir}/{mat_name}"):  # type: ignore[attr-defined]
        unreal.EditorAssetLibrary.delete_asset(f"{dest_dir}/{mat_name}")  # type: ignore[attr-defined]
    mat = asset_tools.create_asset(mat_name, dest_dir, unreal.Material, mat_factory)  # type: ignore[attr-defined]
    mel = unreal.MaterialEditingLibrary  # type: ignore[attr-defined]
    uv_node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -640, 0)  # type: ignore[attr-defined]
    uv_node.u_tiling = 8.0
    uv_node.v_tiling = 8.0

    def _wire_tex(role: str, prop: object, x: int, y: int) -> None:
        tex_obj = imported_tex.get(role)
        if tex_obj is None:
            return
        node = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, x, y)  # type: ignore[attr-defined]
        node.texture = tex_obj
        if role == "normal":
            node.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL  # type: ignore[attr-defined]
        elif role in {"roughness", "metallic", "ao"}:
            node.sampler_type = unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR  # type: ignore[attr-defined]
        mel.connect_material_expressions(uv_node, "", node, "UVs")
        mel.connect_material_property(node, "", prop)

    _wire_tex("albedo", unreal.MaterialProperty.MP_BASE_COLOR, -380, -240)  # type: ignore[attr-defined]
    _wire_tex("normal", unreal.MaterialProperty.MP_NORMAL, -380, 0)  # type: ignore[attr-defined]
    _wire_tex("roughness", unreal.MaterialProperty.MP_ROUGHNESS, -380, 220)  # type: ignore[attr-defined]
    _wire_tex("metallic", unreal.MaterialProperty.MP_METALLIC, -380, 420)  # type: ignore[attr-defined]
    _wire_tex("ao", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION, -380, 620)  # type: ignore[attr-defined]
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)  # type: ignore[attr-defined]
    return mat


def _setup_studio_level(unreal: object, params: dict) -> dict:
    level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)  # type: ignore[attr-defined]
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)  # type: ignore[attr-defined]

    level_path = str(params.get("level_path", "/Game/Omni3D/Maps/O3D_Stage"))
    level_sub.new_level(level_path)
    for old_act in list(actor_sub.get_all_level_actors()):
        try:
            actor_sub.destroy_actor(old_act)
        except Exception:
            pass

    # Spawn Directional Sun Light + SkyAtmosphere + SkyLight + Floor Plane
    sun = actor_sub.spawn_actor_from_class(
        unreal.DirectionalLight,  # type: ignore[attr-defined]
        unreal.Vector(0.0, 0.0, 500.0),  # type: ignore[attr-defined]
        unreal.Rotator(-38.0, -45.0, 0.0),  # type: ignore[attr-defined]
    )
    sun.set_actor_label("O3D_KeySun")

    actor_sub.spawn_actor_from_class(
        unreal.SkyAtmosphere,  # type: ignore[attr-defined]
        unreal.Vector(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
        unreal.Rotator(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
    )
    sky = actor_sub.spawn_actor_from_class(
        unreal.SkyLight,  # type: ignore[attr-defined]
        unreal.Vector(0.0, 0.0, 300.0),  # type: ignore[attr-defined]
        unreal.Rotator(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
    )
    sky.set_actor_label("O3D_SkyLight")

    # Floor plane from Engine BasicShapes (optionally bound with Hub PBR maps)
    floor_mat = None
    if isinstance(params.get("pbr_maps"), dict) and params["pbr_maps"]:
        floor_mat = _build_pbr_material_ue5(unreal, params["pbr_maps"])

    plane_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Plane")  # type: ignore[attr-defined]
    if plane_mesh:
        floor = actor_sub.spawn_actor_from_class(
            unreal.StaticMeshActor,  # type: ignore[attr-defined]
            unreal.Vector(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
            unreal.Rotator(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
        )
        floor.set_actor_label("O3D_Floor")
        floor.static_mesh_component.set_static_mesh(plane_mesh)
        floor.set_actor_scale3d(unreal.Vector(25.0, 25.0, 1.0))  # type: ignore[attr-defined]
        if floor_mat is not None:
            floor.static_mesh_component.set_material(0, floor_mat)

    imported_paths: list[str] = []
    hero_actor_label = None
    in_mesh = params.get("input_path")
    if in_mesh and Path(str(in_mesh)).is_file():
        mesh_stem = Path(str(in_mesh)).stem
        base_dest = str(params.get("dest_content_path", "/Game/Omni3D/Imports")).rstrip("/")
        dest_dir = f"{base_dest}/{mesh_stem}"
        imported_paths = _import_mesh_asset(unreal, str(in_mesh), dest_dir)
        hero_static = None
        hero_skel = None
        idle_anim = None
        for obj_path in imported_paths:
            asset = unreal.EditorAssetLibrary.load_asset(obj_path)  # type: ignore[attr-defined]
            if isinstance(asset, unreal.StaticMesh) and hero_static is None:  # type: ignore[attr-defined]
                hero_static = asset
            elif isinstance(asset, unreal.SkeletalMesh) and hero_skel is None:  # type: ignore[attr-defined]
                hero_skel = asset
            elif isinstance(asset, unreal.AnimSequence):  # type: ignore[attr-defined]
                if "idle" in obj_path.lower() or idle_anim is None:
                    idle_anim = asset
        if hero_static is not None or hero_skel is not None:
            if hero_static is not None:
                hero = actor_sub.spawn_actor_from_class(
                    unreal.StaticMeshActor,  # type: ignore[attr-defined]
                    unreal.Vector(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
                    unreal.Rotator(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
                )
                hero.static_mesh_component.set_static_mesh(hero_static)
            else:
                hero = actor_sub.spawn_actor_from_class(
                    unreal.SkeletalMeshActor,  # type: ignore[attr-defined]
                    unreal.Vector(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
                    unreal.Rotator(0.0, 0.0, 0.0),  # type: ignore[attr-defined]
                )
                comp = hero.skeletal_mesh_component
                if hasattr(comp, "set_skeletal_mesh_asset"):
                    comp.set_skeletal_mesh_asset(hero_skel)
                else:
                    comp.set_skeletal_mesh(hero_skel)
                if idle_anim is not None:
                    try:
                        comp.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)  # type: ignore[attr-defined]
                        comp.set_animation(idle_anim)
                    except Exception:
                        pass
            hero.set_actor_label("O3D_HeroAsset")
            scale = float(params.get("hero_scale", 1.0))
            hero.set_actor_scale3d(unreal.Vector(scale, scale, scale))  # type: ignore[attr-defined]
            # Snap hero bottom cleanly to Z=0 ground plane and compute framing bounds
            h_origin, h_ext = hero.get_actor_bounds(False)
            z_offset = float(params.get("hero_z_cm", 0.0)) + (float(h_ext.z) - float(h_origin.z))
            if abs(z_offset) > 0.01:
                hero.set_actor_location(unreal.Vector(0.0, 0.0, z_offset), False, False)  # type: ignore[attr-defined]
            hero_actor_label = hero.get_actor_label()

    for idx, extra in enumerate(params.get("extra_assets") or []):
        if not isinstance(extra, dict) or not extra.get("path"):
            continue
        epath = str(extra["path"])
        if not Path(epath).is_file():
            raise FileNotFoundError(f"UE5 extra_asset not found: {epath}")
        sub_dest = f"/Game/Omni3D/Imports/Extra_{idx}"
        e_objs = _import_mesh_asset(unreal, epath, sub_dest)
        imported_paths.extend(e_objs)
        e_mesh = None
        for op in e_objs:
            a = unreal.EditorAssetLibrary.load_asset(op)  # type: ignore[attr-defined]
            if isinstance(a, unreal.StaticMesh):  # type: ignore[attr-defined]
                e_mesh = a
                break
        if e_mesh is not None:
            loc = extra.get("location_cm", [0.0, 0.0, 0.0])
            rot = extra.get("rotation_deg", [0.0, 0.0, 0.0])
            sc = float(extra.get("scale", 1.0))
            ea = actor_sub.spawn_actor_from_class(
                unreal.StaticMeshActor,  # type: ignore[attr-defined]
                unreal.Vector(float(loc[0]), float(loc[1]), float(loc[2])),  # type: ignore[attr-defined]
                unreal.Rotator(float(rot[0]), float(rot[1]), float(rot[2])),  # type: ignore[attr-defined]
            )
            ea.set_actor_label(str(extra.get("label") or f"O3D_Extra_{idx}"))
            ea.static_mesh_component.set_static_mesh(e_mesh)
            ea.set_actor_scale3d(unreal.Vector(sc, sc, sc))  # type: ignore[attr-defined]

    cam_loc = params.get("camera_location")
    cam_rot = params.get("camera_rotation")
    if cam_loc is None or cam_rot is None:
        # Auto-frame CineCamera based on hero bounds if present
        target_pt = unreal.Vector(0.0, 0.0, 80.0)  # type: ignore[attr-defined]
        dist_cm = 320.0
        for act in actor_sub.get_all_level_actors():
            if act.get_actor_label() == hero_actor_label:
                h_org, h_ext = act.get_actor_bounds(False)
                target_pt = h_org
                span = max(float(h_ext.x), float(h_ext.y), float(h_ext.z), 40.0)
                dist_cm = max(220.0, span * 3.4)
                break
        if cam_loc is None:
            cam_loc = [float(target_pt.x) - dist_cm * 0.78, float(target_pt.y) - dist_cm * 0.62, float(target_pt.z) + dist_cm * 0.34]
        if cam_rot is None:
            cam_rot = unreal.MathLibrary.find_look_at_rotation(  # type: ignore[attr-defined]
                unreal.Vector(float(cam_loc[0]), float(cam_loc[1]), float(cam_loc[2])),  # type: ignore[attr-defined]
                target_pt,
            )
            cam_rot = [float(cam_rot.roll), float(cam_rot.pitch), float(cam_rot.yaw)]
    cam = actor_sub.spawn_actor_from_class(
        unreal.CineCameraActor,  # type: ignore[attr-defined]
        unreal.Vector(float(cam_loc[0]), float(cam_loc[1]), float(cam_loc[2])),  # type: ignore[attr-defined]
        unreal.Rotator(float(cam_rot[0]), float(cam_rot[1]), float(cam_rot[2])),  # type: ignore[attr-defined]
    )
    cam.set_actor_label(str(params.get("camera_name", "O3D_HeroCineCam")))
    level_sub.save_current_level()

    return {
        "level_path": level_path,
        "camera_actor": cam.get_actor_label(),
        "hero_actor": hero_actor_label,
        "imported_objects": imported_paths,
        "actor_count": len(actor_sub.get_all_level_actors()),
    }


def main() -> int:
    job_path = os.environ.get("O3D_UE5_JOB_JSON", "").strip()
    if not job_path:
        print("[o3d-ue5] Missing O3D_UE5_JOB_JSON environment variable", file=sys.stderr)
        return 2

    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    receipt_path = Path(job["receipt_path"])
    receipt_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        import unreal  # type: ignore[import-not-found]
    except ImportError as exc:
        receipt = {"ok": False, "error": "unreal_module_unavailable", "message": str(exc)}
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        return 1

    try:
        op = job.get("op", "probe")
        params = job.get("params") or {}
        result: dict[str, object] = {
            "ok": True,
            "op": op,
            "engine_version": unreal.SystemLibrary.get_engine_version(),
        }

        if op == "probe":
            result["project_dir"] = unreal.Paths.project_dir()

        elif op == "run_script":
            script_path = Path(params["script_path"]).resolve()
            if not script_path.is_file():
                raise FileNotFoundError(f"Custom UE5 script not found: {script_path}")
            user_receipt: dict[str, object] = {}
            ns = runpy.run_path(
                str(script_path),
                init_globals={
                    "O3D_PARAMS": params.get("script_params") or {},
                    "O3D_RESULT": user_receipt,
                    "unreal": unreal,
                },
                run_name="__main__",
            )
            if isinstance(ns.get("O3D_RESULT"), dict):
                result["script_result"] = ns["O3D_RESULT"]
            result["script_path"] = str(script_path)

        elif op == "import_asset":
            dest_dir = str(params.get("dest_content_path", "/Game/Omni3D/Imports"))
            result["imported_objects"] = _import_mesh_asset(unreal, str(params["input_path"]), dest_dir)
            result["dest_content_path"] = dest_dir

        elif op == "build_lumen_stage":
            result.update(_setup_studio_level(unreal, params))

        elif op == "stage_and_render":
            import time

            stage_info = _setup_studio_level(unreal, params)
            result.update(stage_info)
            out_img = Path(params.get("out_image") or params.get("out_dir") or "ue5_stage.png").resolve()
            if out_img.suffix.lower() not in {".png", ".jpg", ".exr"}:
                out_img.mkdir(parents=True, exist_ok=True)
                out_img = out_img / "ue5_stage.png"
            else:
                out_img.parent.mkdir(parents=True, exist_ok=True)
            if out_img.exists():
                out_img.unlink()
            w = int(params.get("width", 1280))
            h = int(params.get("height", 720))

            level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)  # type: ignore[attr-defined]
            actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)  # type: ignore[attr-defined]
            cam = next((a for a in actor_sub.get_all_level_actors() if a.get_actor_label() == stage_info["camera_actor"]), None)
            if cam is not None:
                vkey = level_sub.get_active_viewport_config_key()
                level_sub.set_level_viewport_camera_info(cam.get_actor_location(), cam.get_actor_rotation(), vkey)
                level_sub.editor_set_viewport_realtime(True)
                level_sub.editor_invalidate_viewports()

            # When running under UnrealEditor.exe -ExecCmds="py ...", pump Slate ticks until screenshot lands on disk
            if hasattr(unreal, "register_slate_post_tick_callback"):
                t0 = time.time()
                state: dict[str, object] = {"ticks": 0, "requested": False, "handle": None, "done": False}

                def _on_tick(_delta: float) -> None:
                    if state["done"]:
                        return
                    state["ticks"] = int(state["ticks"]) + 1  # type: ignore[arg-type]
                    if int(state["ticks"]) == 20 and not state["requested"]:  # type: ignore[arg-type]
                        state["requested"] = True
                        unreal.AutomationLibrary.take_high_res_screenshot(w, h, str(out_img), camera=cam, delay=0.2)  # type: ignore[attr-defined]
                    ready = out_img.is_file() and out_img.stat().st_size > 1000
                    timed_out = (time.time() - t0) > float(params.get("screenshot_timeout_s", 60.0))
                    if ready or timed_out:
                        state["done"] = True
                        result["ok"] = bool(ready)
                        result["out_image"] = str(out_img)
                        result["size_bytes"] = out_img.stat().st_size if out_img.is_file() else 0
                        result["ticks"] = state["ticks"]
                        result["elapsed_s"] = round(time.time() - t0, 2)
                        receipt_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
                        if state["handle"] is not None:
                            unreal.unregister_slate_post_tick_callback(state["handle"])  # type: ignore[attr-defined]
                        unreal.SystemLibrary.quit_editor()  # type: ignore[attr-defined]

                state["handle"] = unreal.register_slate_post_tick_callback(_on_tick)  # type: ignore[attr-defined]
                return 0
            unreal.AutomationLibrary.take_high_res_screenshot(w, h, str(out_img), camera=cam, delay=0.5)  # type: ignore[attr-defined]
            result["screenshot_requested"] = str(out_img)

        elif op == "render_mrq":
            seq_path = str(params["level_sequence"])
            map_path = str(params["map_path"])
            out_dir = str(Path(params["out_dir"]).resolve())
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            subsystem = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
            queue = subsystem.get_queue()
            queue.delete_all_jobs()
            mrq_job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
            mrq_job.sequence = unreal.SoftObjectPath(seq_path)
            mrq_job.map = unreal.SoftObjectPath(map_path)
            cfg = mrq_job.get_configuration()
            out_setting = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
            out_setting.output_directory = unreal.DirectoryPath(out_dir)
            out_setting.output_resolution = unreal.IntPoint(
                int(params.get("width", 1920)),
                int(params.get("height", 1080)),
            )
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutputPNG)
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
            if params.get("execute", False):
                executor = unreal.MoviePipelinePIEExecutor()
                subsystem.render_queue_with_executor_instance(executor)
                result["mrq_executed"] = True
            result["mrq_out_dir"] = out_dir
            result["mrq_queued"] = True

        else:
            raise ValueError(f"Unsupported UE5 bridge op: {op!r}")

        receipt_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        if bool(params.get("auto_quit", True)) and not result.get("_keep_alive"):
            try:
                unreal.SystemLibrary.quit_editor()  # type: ignore[attr-defined]
            except Exception:
                pass
        return 0
    except Exception as exc:
        receipt = {
            "ok": False,
            "error": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
        }
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        try:
            unreal.SystemLibrary.quit_editor()  # type: ignore[attr-defined]
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
