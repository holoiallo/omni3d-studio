"""Real executable runners for non-Blender 3D engines (`o3d.engines.runners`).

Every runner works out-of-process or via pure-Python wheels with zero `bpy` imports and zero hardcoded paths.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

from o3d.config import get_config
from o3d.engines.registry import (
    discover_after_effects,
    discover_ai3d_python,
    discover_houdini,
    discover_unreal,
    probe_all_engines,
)
from o3d.run_queue import slot as queue_acquire


class EngineRunError(RuntimeError):
    """Structured error raised when an external 3D engine invocation fails."""


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _decode_subprocess_bytes(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _run_subprocess(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    cwd: str | Path | None = None,
    timeout: float = 600.0,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    kwargs: dict[str, Any] = {
        "cwd": str(cwd) if cwd else None,
        "env": merged_env,
        "capture_output": True,
        "timeout": timeout,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    raw_proc = subprocess.run(cmd, **kwargs)
    return subprocess.CompletedProcess(
        args=raw_proc.args,
        returncode=raw_proc.returncode,
        stdout=_decode_subprocess_bytes(raw_proc.stdout),
        stderr=_decode_subprocess_bytes(raw_proc.stderr),
    )


# --------------------------------------------------------------------------------------
# 1. Mitsuba 3 Physically-Based Path Tracer (No Blender Required)
# --------------------------------------------------------------------------------------


def run_mitsuba_render(
    input_mesh: str | Path | None,
    out_image: str | Path,
    *,
    width: int = 1024,
    height: int = 768,
    spp: int = 64,
    variant: str = "auto",
    fov: float = 38.0,
) -> dict[str, Any]:
    """Render a 3D mesh (OBJ/PLY/GLB) or test sphere using Mitsuba 3 path tracing without Blender."""
    import mitsuba as mi
    import numpy as np
    from PIL import Image

    out_p = Path(out_image).expanduser().resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    avail = list(mi.variants())
    chosen = variant
    if variant == "auto":
        for pref in ("cuda_ad_rgb", "scalar_rgb"):
            if pref in avail:
                chosen = pref
                break
        else:
            chosen = avail[0]
    try:
        mi.set_variant(chosen)
    except Exception:
        chosen = "scalar_rgb"
        mi.set_variant(chosen)

    temp_obj: Path | None = None
    shape_dict: dict[str, Any]
    camera_origin = [2.2, 1.5, 2.2]
    camera_target = [0.0, 0.35, 0.0]

    if input_mesh is not None:
        src = Path(input_mesh).expanduser().resolve()
        if not src.is_file():
            raise EngineRunError(f"Input mesh not found: {src}")
        if src.suffix.lower() in {".obj", ".ply"}:
            mesh_file = src
            import trimesh

            m = trimesh.load(str(src), force="mesh")
        else:
            import trimesh

            m = trimesh.load(str(src), force="mesh")
            # Normalize to unit height centered on Y=0 ground plane for Mitsuba (Y-up studio)
            bounds = m.bounds
            ext = bounds[1] - bounds[0]
            max_dim = float(max(ext)) or 1.0
            m.apply_translation(-bounds.mean(axis=0))
            m.apply_scale(1.2 / max_dim)
            m.apply_translation([0.0, -float(m.bounds[0][1]), 0.0])
            temp_obj = out_p.with_suffix(".mitsuba_tmp.obj")
            m.export(str(temp_obj))
            mesh_file = temp_obj

        b = m.bounds
        center = b.mean(axis=0)
        radius = float(np.linalg.norm(b[1] - b[0])) * 0.5 or 0.8
        camera_target = [float(center[0]), float(center[1]), float(center[2])]
        camera_origin = [
            float(center[0] + radius * 2.1),
            float(center[1] + radius * 1.15),
            float(center[2] + radius * 2.1),
        ]
        shape_type = "ply" if mesh_file.suffix.lower() == ".ply" else "obj"
        shape_dict = {
            "type": shape_type,
            "filename": str(mesh_file),
            "bsdf": {
                "type": "roughconductor",
                "material": "Ag",
                "alpha": 0.16,
            },
        }
    else:
        shape_dict = {
            "type": "sphere",
            "center": [0.0, 0.55, 0.0],
            "radius": 0.55,
            "bsdf": {
                "type": "roughdielectric",
                "int_ior": 1.52,
                "alpha": 0.04,
            },
        }

    scene_dict: dict[str, Any] = {
        "type": "scene",
        "integrator": {"type": "path", "max_depth": 8},
        "sensor": {
            "type": "perspective",
            "fov": float(fov),
            "to_world": mi.ScalarTransform4f().look_at(
                origin=camera_origin,
                target=camera_target,
                up=[0.0, 1.0, 0.0],
            ),
            "sampler": {"type": "independent", "sample_count": int(spp)},
            "film": {
                "type": "hdrfilm",
                "width": int(width),
                "height": int(height),
                "pixel_format": "rgb",
            },
        },
        "env": {
            "type": "constant",
            "radiance": {"type": "rgb", "value": [0.18, 0.21, 0.26]},
        },
        "key_light": {
            "type": "rectangle",
            "to_world": mi.ScalarTransform4f().translate([2.5, 3.2, 2.0]).look_at(
                origin=[2.5, 3.2, 2.0], target=camera_target, up=[0.0, 1.0, 0.0]
            ).scale([1.4, 1.4, 1.0]),
            "emitter": {"type": "area", "radiance": {"type": "rgb", "value": [14.0, 12.6, 10.8]}},
        },
        "rim_light": {
            "type": "rectangle",
            "to_world": mi.ScalarTransform4f().translate([-2.8, 2.0, -2.2]).look_at(
                origin=[-2.8, 2.0, -2.2], target=camera_target, up=[0.0, 1.0, 0.0]
            ).scale([1.8, 1.2, 1.0]),
            "emitter": {"type": "area", "radiance": {"type": "rgb", "value": [6.0, 8.5, 13.0]}},
        },
        "ground": {
            "type": "rectangle",
            "to_world": mi.ScalarTransform4f().translate([0.0, 0.0, 0.0]).rotate([1.0, 0.0, 0.0], -90.0).scale([8.0, 8.0, 1.0]),
            "bsdf": {
                "type": "roughplastic",
                "diffuse_reflectance": {"type": "rgb", "value": [0.12, 0.13, 0.15]},
                "alpha": 0.28,
            },
        },
        "hero": shape_dict,
    }

    try:
        cfg = get_config(probe_blender=False)
        lane = "gpu" if "cuda" in str(chosen).lower() else "cpu"
        with queue_acquire(lane, queue_dir=cfg.queue_dir, label="mitsuba_render"):
            scene = mi.load_dict(scene_dict)
            img = mi.render(scene, spp=int(spp))
        arr = np.asarray(img, dtype=np.float32)
        # ACES-like filmic tone-map for clean LDR PNG output
        mapped = np.clip((arr * (2.51 * arr + 0.03)) / (arr * (2.43 * arr + 0.59) + 0.14), 0.0, 1.0)
        srgb = np.power(mapped, 1.0 / 2.2)
        Image.fromarray((srgb * 255.0).astype(np.uint8)).save(str(out_p))
    finally:
        if temp_obj and temp_obj.is_file():
            temp_obj.unlink(missing_ok=True)

    return {
        "ok": True,
        "engine": "mitsuba",
        "variant": chosen,
        "out_image": str(out_p),
        "width": int(width),
        "height": int(height),
        "spp": int(spp),
        "size_bytes": out_p.stat().st_size,
    }


# --------------------------------------------------------------------------------------
# 2. MuJoCo 4 Physics & Robotics Simulation (No Blender Required)
# --------------------------------------------------------------------------------------


def run_mujoco_sim(
    model_xml: str | Path | None,
    out_json: str | Path,
    *,
    steps: int = 240,
    timestep: float = 0.002,
) -> dict[str, Any]:
    """Run a MuJoCo rigid-body/URDF physics simulation and export trajectory telemetry."""
    import mujoco

    out_p = Path(out_json).expanduser().resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    if model_xml is not None:
        src = Path(model_xml).expanduser().resolve()
        if not src.is_file():
            raise EngineRunError(f"MuJoCo XML/URDF not found: {src}")
        model = mujoco.MjModel.from_xml_path(str(src))
        source_label = str(src)
    else:
        default_xml = f"""
        <mujoco model="o3d_drop_verify">
          <option timestep="{timestep}" gravity="0 0 -9.81"/>
          <worldbody>
            <geom name="floor" type="plane" size="5 5 0.1" rgba="0.2 0.2 0.2 1"/>
            <body name="drop_cube" pos="0 0 1.2">
              <joint type="free"/>
              <geom name="cube_geom" type="box" size="0.15 0.15 0.15" density="1200"/>
            </body>
          </worldbody>
        </mujoco>
        """
        model = mujoco.MjModel.from_xml_string(default_xml)
        source_label = "<builtin_drop_verify>"

    data = mujoco.MjData(model)
    samples: list[dict[str, Any]] = []
    max_contacts = 0
    for step in range(int(steps)):
        mujoco.mj_step(model, data)
        max_contacts = max(max_contacts, int(data.ncon))
        if step % max(1, int(steps) // 24) == 0 or step == int(steps) - 1:
            samples.append({
                "step": step,
                "time_s": round(float(data.time), 5),
                "ncon": int(data.ncon),
                "qpos": [round(float(v), 5) for v in data.qpos[:7]],
            })

    report = {
        "ok": True,
        "engine": "mujoco",
        "mujoco_version": mujoco.__version__,
        "model": source_label,
        "nbody": int(model.nbody),
        "njnt": int(model.njnt),
        "ngeom": int(model.ngeom),
        "steps": int(steps),
        "sim_time_s": round(float(data.time), 5),
        "max_contacts": max_contacts,
        "final_qpos": [round(float(v), 5) for v in data.qpos[:7]],
        "samples": samples,
    }
    out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    report["out_json"] = str(out_p)
    return report


# --------------------------------------------------------------------------------------
# 3. PyMeshLab Geometry Processing (Remesh / Decimate / Repair / Poisson)
# --------------------------------------------------------------------------------------


def run_pymeshlab_process(
    input_mesh: str | Path,
    out_mesh: str | Path,
    *,
    op: str = "clean_remesh",
    target_faces: int = 12000,
) -> dict[str, Any]:
    """Process a 3D mesh headlessly using PyMeshLab (clean, isotropic remesh, decimate, poisson)."""
    import pymeshlab

    src = Path(input_mesh).expanduser().resolve()
    dst = Path(out_mesh).expanduser().resolve()
    if not src.is_file():
        raise EngineRunError(f"Input mesh not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    ms = pymeshlab.MeshSet()
    tmp_in: Path | None = None
    tmp_out: Path | None = None
    try:
        load_target = src
        if src.suffix.lower() in {".glb", ".gltf"}:
            import trimesh

            tmp_in = dst.with_name(f".{src.stem}_pml_in.ply")
            m_in = trimesh.load(str(src), force="mesh")
            m_in.export(str(tmp_in))
            load_target = tmp_in

        ms.load_new_mesh(str(load_target))
        in_verts = ms.current_mesh().vertex_number()
        in_faces = ms.current_mesh().face_number()

        ms.meshing_remove_duplicate_vertices()
        ms.meshing_remove_duplicate_faces()
        ms.meshing_remove_unreferenced_vertices()
        ms.meshing_repair_non_manifold_edges()

        if op == "decimate":
            ms.meshing_decimation_quadric_edge_collapse(
                targetfacenum=int(target_faces),
                preservenormal=True,
                preservetopology=True,
            )
        elif op == "isotropic_remesh":
            ms.meshing_isotropic_explicit_remeshing(iterations=3)
        elif op == "poisson":
            ms.compute_normal_for_point_clouds()
            ms.generate_surface_reconstruction_screened_poisson(depth=8)
        elif op == "clean_remesh":
            if in_faces > int(target_faces) and int(target_faces) > 0:
                ms.meshing_decimation_quadric_edge_collapse(
                    targetfacenum=int(target_faces),
                    preservenormal=True,
                )
        else:
            raise EngineRunError(
                f"Unknown pymeshlab op '{op}'. Expected: clean_remesh | decimate | isotropic_remesh | poisson"
            )

        out_verts = ms.current_mesh().vertex_number()
        out_faces = ms.current_mesh().face_number()

        if dst.suffix.lower() in {".glb", ".gltf"}:
            import trimesh

            tmp_out = dst.with_name(f".{dst.stem}_pml_out.ply")
            ms.save_current_mesh(str(tmp_out))
            m_out = trimesh.load(str(tmp_out), force="mesh")
            m_out.export(str(dst))
        else:
            ms.save_current_mesh(str(dst))
    finally:
        if tmp_in and tmp_in.is_file():
            tmp_in.unlink(missing_ok=True)
        if tmp_out and tmp_out.is_file():
            tmp_out.unlink(missing_ok=True)
    return {
        "ok": True,
        "engine": "pymeshlab",
        "op": op,
        "input_mesh": str(src),
        "out_mesh": str(dst),
        "in_vertices": in_verts,
        "in_faces": in_faces,
        "out_vertices": out_verts,
        "out_faces": out_faces,
        "size_bytes": dst.stat().st_size,
    }


# --------------------------------------------------------------------------------------
# 4. Photo-to-PBR Extractor (OpenCV + NumPy, Offline)
# --------------------------------------------------------------------------------------


def run_photo_to_pbr(
    input_image: str | Path,
    out_dir: str | Path,
    *,
    normal_strength: float = 2.4,
) -> dict[str, Any]:
    """Generate Albedo, Height, Normal (OpenGL +Y), Roughness, and AO PNG maps from a single image."""
    import cv2
    import numpy as np

    src = Path(input_image).expanduser().resolve()
    dst_dir = Path(out_dir).expanduser().resolve()
    if not src.is_file():
        raise EngineRunError(f"Input image not found: {src}")
    dst_dir.mkdir(parents=True, exist_ok=True)

    bgr = cv2.imread(str(src), cv2.IMREAD_COLOR)
    if bgr is None:
        raise EngineRunError(f"Failed to decode image: {src}")
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0

    # Smooth base height
    height_map = cv2.GaussianBlur(gray, (5, 5), 0.8)
    dx = cv2.Sobel(height_map, cv2.CV_32F, 1, 0, ksize=3) * float(normal_strength)
    dy = cv2.Sobel(height_map, cv2.CV_32F, 0, 1, ksize=3) * float(normal_strength)
    nz = np.ones_like(dx, dtype=np.float32)
    norm_len = np.sqrt(dx * dx + dy * dy + nz * nz) + 1e-8
    nx, ny, nz = -dx / norm_len, -dy / norm_len, nz / norm_len
    normal_bgr = np.stack([
        ((nz * 0.5 + 0.5) * 255.0),
        ((ny * 0.5 + 0.5) * 255.0),
        ((nx * 0.5 + 0.5) * 255.0),
    ], axis=-1).clip(0, 255).astype(np.uint8)

    # Roughness from inverted local variance + luminance floor
    local_mean = cv2.GaussianBlur(gray, (9, 9), 2.0)
    local_var = np.abs(gray - local_mean)
    roughness = np.clip(0.32 + (1.0 - gray) * 0.35 + local_var * 1.4, 0.08, 0.96)
    ao = np.clip(0.55 + height_map * 0.45 - local_var * 0.5, 0.15, 1.0)

    stem = src.stem
    paths = {
        "albedo": dst_dir / f"{stem}_albedo.png",
        "height": dst_dir / f"{stem}_height.png",
        "normal": dst_dir / f"{stem}_normal.png",
        "roughness": dst_dir / f"{stem}_roughness.png",
        "ao": dst_dir / f"{stem}_ao.png",
    }
    cv2.imwrite(str(paths["albedo"]), bgr)
    cv2.imwrite(str(paths["height"]), (height_map * 255.0).clip(0, 255).astype(np.uint8))
    cv2.imwrite(str(paths["normal"]), normal_bgr)
    cv2.imwrite(str(paths["roughness"]), (roughness * 255.0).clip(0, 255).astype(np.uint8))
    cv2.imwrite(str(paths["ao"]), (ao * 255.0).clip(0, 255).astype(np.uint8))

    return {
        "ok": True,
        "engine": "pbr_extractor",
        "resolution": [int(bgr.shape[1]), int(bgr.shape[0])],
        "maps": {k: str(v) for k, v in paths.items()},
    }


# --------------------------------------------------------------------------------------
# 5. Material Maker Headless CLI Export
# --------------------------------------------------------------------------------------


def run_material_maker_export(
    ptex_file: str | Path,
    out_dir: str | Path,
    *,
    target: str = "Blender",
    size: int = 1024,
) -> dict[str, Any]:
    """Export PBR textures from a Material Maker `.ptex` graph headlessly (legacy shim)."""
    engines = probe_all_engines()
    mm_info = engines.get("material_maker") or {}
    mm_path = mm_info.get("path")
    if not mm_path:
        hint = mm_info.get(
            "install_hint",
            "Material Maker has been pruned due to headless GPU crashes. Use `o3d engines run pbr` (`pbr_extractor`) or `o3d hub` CC0 PBR textures instead.",
        )
        raise EngineRunError("Material Maker is not available. " + str(hint))

    src = Path(ptex_file).expanduser().resolve()
    dst = Path(out_dir).expanduser().resolve()
    if not src.is_file():
        raise EngineRunError(f"Material Maker .ptex file not found: {src}")
    dst.mkdir(parents=True, exist_ok=True)

    cmd = [str(mm_path), "--export-material", "--target", target, "--size", str(int(size)), "-o", str(dst), str(src)]
    proc = _run_subprocess(cmd, timeout=180.0)
    if proc.returncode != 0:
        raise EngineRunError(f"Material Maker export failed ({proc.returncode}): {proc.stderr[-600:]}")
    exported = sorted(str(p) for p in dst.glob("*") if p.is_file())
    return {
        "ok": True,
        "engine": "material_maker",
        "target": target,
        "size": int(size),
        "out_dir": str(dst),
        "files": exported,
    }


# --------------------------------------------------------------------------------------
# 6. Godot 4 Headless GLB Validator / Runner
# --------------------------------------------------------------------------------------


def run_godot_validate(input_glb: str | Path) -> dict[str, Any]:
    """Validate a glTF/GLB asset inside Godot Engine 4 (`godot --headless`)."""
    engines = probe_all_engines()
    godot_path = engines["godot"].get("path")
    if not godot_path:
        raise EngineRunError("Godot 4 is not installed. " + engines["godot"]["install_hint"])

    src = Path(input_glb).expanduser().resolve()
    if not src.is_file():
        raise EngineRunError(f"Input GLB not found: {src}")

    script = _repo_root() / "bridges" / "godot" / "validate_and_preview.gd"
    with tempfile.TemporaryDirectory(prefix="o3d_godot_") as td:
        receipt = Path(td) / "receipt.json"
        cmd = [str(godot_path), "--headless", "--no-window", "--script", str(script)]
        proc = _run_subprocess(
            cmd,
            env={
                "O3D_GODOT_INPUT_GLB": str(src),
                "O3D_GODOT_RECEIPT_JSON": str(receipt),
            },
            timeout=120.0,
        )
        if receipt.is_file():
            data = json.loads(receipt.read_text(encoding="utf-8"))
            data["engine"] = "godot"
            return data
        raise EngineRunError(f"Godot validation failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-600:]}")


# --------------------------------------------------------------------------------------
# 7. Hunyuan3D-2mini Local AI-3D Shape Generator (CUDA, Queued)
# --------------------------------------------------------------------------------------


def run_hunyuan3d_shape(
    input_image: str | Path,
    out_mesh: str | Path,
    *,
    steps: int = 20,
    octree_resolution: int = 256,
    seed: int = 42,
    remove_bg: bool = True,
) -> dict[str, Any]:
    """Generate a high-resolution 3D mesh from an image via local Hunyuan3D-2mini turbo."""
    cfg = get_config(probe_blender=False)
    ai3d = discover_ai3d_python(cfg)
    if not ai3d["found"] or not ai3d["python"]:
        raise EngineRunError("Local Hunyuan3D-2mini environment not found. Set O3D_AI3D_PYTHON or provision <O3D_HOME>/venv-ai3d.")

    src = Path(input_image).expanduser().resolve()
    dst = Path(out_mesh).expanduser().resolve()
    if not src.is_file():
        raise EngineRunError(f"Input image not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    worker_code = """
import json, os, sys, time
from pathlib import Path
import torch
from PIL import Image
from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline

cfg = json.loads(sys.argv[1])
t0 = time.perf_counter()
img = Image.open(cfg["input_image"]).convert("RGBA")
if cfg.get("remove_bg", True):
    # Only run hy3dgen's bria-rmbg if already cached locally or input lacks transparency, avoiding multi-hundred-MB surprise downloads
    bria_cached = (Path.home() / ".rembg" / "models" / "bria-rmbg" / "bria-rmbg.onnx").is_file()
    if bria_cached:
        try:
            from hy3dgen.rembg import BackgroundRemover
            img = BackgroundRemover()(img)
        except Exception:
            pass
    else:
        # Border-connected BFS flood-fill alpha matting (zero interior garment holes!)
        from collections import deque
        import numpy as np
        arr = np.array(img)
        alpha = arr[:, :, 3]
        if int(alpha.min()) == 255:
            h_i, w_i = arr.shape[:2]
            corners = np.array([arr[0, 0, :3], arr[0, w_i - 1, :3], arr[h_i - 1, 0, :3], arr[h_i - 1, w_i - 1, :3]], dtype=np.int16)
            bg = np.median(corners, axis=0)
            cand = np.abs(arr[:, :, :3].astype(np.int16) - bg[None, None, :]).sum(axis=-1) < 30
            vis = np.zeros((h_i, w_i), dtype=bool)
            q = deque()
            for x in range(w_i):
                for y in (0, h_i - 1):
                    if cand[y, x] and not vis[y, x]:
                        vis[y, x] = True
                        q.append((y, x))
            for y in range(h_i):
                for x in (0, w_i - 1):
                    if cand[y, x] and not vis[y, x]:
                        vis[y, x] = True
                        q.append((y, x))
            while q:
                cy, cx = q.popleft()
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h_i and 0 <= nx < w_i and cand[ny, nx] and not vis[ny, nx]:
                        vis[ny, nx] = True
                        q.append((ny, nx))
            arr[vis, 3] = 0
            img = Image.fromarray(arr, "RGBA")

device = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.float16 if device == "cuda" else torch.float32
model_root = cfg.get("local_model_dir") or "tencent/Hunyuan3D-2mini"
pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
    model_root,
    subfolder="hunyuan3d-dit-v2-mini-turbo",
    device=device,
    dtype=dtype,
    use_safetensors=True,
)
mesh = pipe(
    image=img,
    num_inference_steps=int(cfg.get("steps", 20)),
    octree_resolution=int(cfg.get("octree_resolution", 256)),
    generator=torch.manual_seed(int(cfg.get("seed", 42))),
)[0]
out_path = Path(cfg["out_mesh"])
mesh.export(str(out_path))
receipt = {
    "ok": True,
    "engine": "hunyuan3d",
    "model": "tencent/Hunyuan3D-2mini (hunyuan3d-dit-v2-mini-turbo)",
    "device": device,
    "out_mesh": str(out_path),
    "vertices": int(len(mesh.vertices)),
    "faces": int(len(mesh.faces)),
    "elapsed_s": round(time.perf_counter() - t0, 2),
    "size_bytes": out_path.stat().st_size,
}
Path(cfg["receipt_path"]).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
"""
    with tempfile.TemporaryDirectory(prefix="o3d_hy3d_") as td:
        receipt = Path(td) / "receipt.json"
        local_model_dir = cfg.home / "models" / "Hunyuan3D-2mini"
        payload = {
            "input_image": str(src),
            "out_mesh": str(dst),
            "steps": int(steps),
            "octree_resolution": int(octree_resolution),
            "seed": int(seed),
            "remove_bg": bool(remove_bg),
            "local_model_dir": str(local_model_dir) if (local_model_dir / "hunyuan3d-dit-v2-mini-turbo").is_dir() else "",
            "receipt_path": str(receipt),
        }
        env = {
            "HF_HOME": str(cfg.hf_home),
            "HF_ENDPOINT": os.environ.get("HF_ENDPOINT", "https://hf-mirror.com"),
        }
        with queue_acquire("gpu", queue_dir=cfg.queue_dir, label="hunyuan3d_shape"):
            proc = _run_subprocess([str(ai3d["python"]), "-c", worker_code, json.dumps(payload)], env=env, timeout=600.0)
        if receipt.is_file():
            return json.loads(receipt.read_text(encoding="utf-8"))
        raise EngineRunError(f"Hunyuan3D-2mini failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")


# --------------------------------------------------------------------------------------
# 8. pycolmap SfM & Brush 3DGS Training
# --------------------------------------------------------------------------------------


def run_pycolmap_sfm(image_dir: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """Run COLMAP Structure-from-Motion via pycolmap on a directory of images."""
    import pycolmap

    img_dir = Path(image_dir).expanduser().resolve()
    dst = Path(out_dir).expanduser().resolve()
    if not img_dir.is_dir():
        raise EngineRunError(f"Image directory not found: {img_dir}")
    dst.mkdir(parents=True, exist_ok=True)
    db_path = dst / "database.db"
    sparse_dir = dst / "sparse"
    sparse_dir.mkdir(exist_ok=True)

    pycolmap.extract_features(str(db_path), str(img_dir))
    pycolmap.match_exhaustive(str(db_path))
    maps = pycolmap.incremental_mapping(str(db_path), str(img_dir), str(sparse_dir))
    return {
        "ok": True,
        "engine": "pycolmap",
        "pycolmap_version": pycolmap.__version__,
        "image_dir": str(img_dir),
        "sparse_dir": str(sparse_dir),
        "reconstructions": len(maps),
    }


def run_brush_train(
    dataset_dir: str | Path,
    out_ply: str | Path,
    *,
    total_steps: int = 5000,
) -> dict[str, Any]:
    """Train a 3D Gaussian Splatting `.ply` using Brush CLI on GPU (WGPU/Vulkan)."""
    engines = probe_all_engines()
    brush_path = engines["brush"].get("path")
    if not brush_path:
        raise EngineRunError("Brush 3DGS is not installed. " + engines["brush"]["install_hint"])
    src = Path(dataset_dir).expanduser().resolve()
    dst = Path(out_ply).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(brush_path),
        str(src),
        "--total-steps",
        str(int(total_steps)),
        "--export-path",
        str(dst.parent),
        "--export-name",
        dst.name,
    ]
    cfg = get_config(probe_blender=False)
    with queue_acquire("gpu", queue_dir=cfg.queue_dir, label="brush_3dgs_train"):
        proc = _run_subprocess(cmd, timeout=1800.0)
    if proc.returncode != 0:
        raise EngineRunError(f"Brush 3DGS training failed ({proc.returncode}): {(proc.stderr or proc.stdout)[-600:]}")
    return {
        "ok": True,
        "engine": "brush",
        "dataset_dir": str(src),
        "out_ply": str(dst),
        "total_steps": int(total_steps),
    }


# --------------------------------------------------------------------------------------
# 9. Unreal Engine 5 & Houdini Headless Runners + Universal Programmable Script Exec
# --------------------------------------------------------------------------------------


def ensure_ue5_template_project(template_dir: str | Path | None = None) -> Path:
    """Create (or reuse) a minimal UE 5.x `.uproject` shell with Python/MRQ/USD/VDB plugins enabled."""
    cfg = get_config(probe_blender=False)
    root = Path(template_dir).expanduser().resolve() if template_dir else (cfg.home / "templates" / "ue5_studio")
    root.mkdir(parents=True, exist_ok=True)
    (root / "Content" / "Omni3D" / "Maps").mkdir(parents=True, exist_ok=True)
    (root / "Config").mkdir(parents=True, exist_ok=True)

    uproject = root / "O3DStudioTemplate.uproject"
    if not uproject.is_file():
        payload = {
            "FileVersion": 3,
            "EngineAssociation": "",
            "Category": "Omni3DStudio",
            "Description": "Omni3D Studio headless UE5 Lumen/Nanite/USD/VDB/MRQ template",
            "Plugins": [
                {"Name": "PythonScriptPlugin", "Enabled": True},
                {"Name": "EditorScriptingUtilities", "Enabled": True},
                {"Name": "MovieRenderPipeline", "Enabled": True},
                {"Name": "USDImporter", "Enabled": True},
                {"Name": "InterchangeOpenUSD", "Enabled": True},
                {"Name": "InterchangeOpenVDB", "Enabled": True},
                {"Name": "GLTFExporter", "Enabled": True},
            ],
        }
        uproject.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    default_engine = root / "Config" / "DefaultEngine.ini"
    if not default_engine.is_file():
        default_engine.write_text(
            "[/Script/Engine.RendererSettings]\n"
            "r.DynamicGlobalIlluminationMethod=1\n"
            "r.ReflectionMethod=1\n"
            "r.Nanite=True\n"
            "r.Shadow.Virtual.Enable=1\n"
            "[/Script/PythonScriptPlugin.PythonScriptPluginSettings]\n"
            "bRemoteExecution=True\n",
            encoding="utf-8",
        )
    return uproject


def run_unreal_job(
    op: str,
    params: dict[str, Any],
    *,
    uproject: str | Path | None = None,
    render_offscreen: bool | None = None,
) -> dict[str, Any]:
    """Execute a headless Unreal Engine 5 Python bridge job via `UnrealEditor-Cmd`."""
    ue = discover_unreal()
    if not ue["found"] or not ue["path"]:
        raise EngineRunError(
            f"Unreal Engine 5 executable not found (status={ue['status']}). "
            "Finish downloading UE 5.x in Epic Games Launcher or set O3D_UE_PATH."
        )
    proj_path = Path(uproject).expanduser().resolve() if uproject else ensure_ue5_template_project()
    script = _repo_root() / "bridges" / "unreal" / "ue5_stage_builder.py"
    use_offscreen = (
        bool(render_offscreen)
        if render_offscreen is not None
        else op in ("stage_and_render", "render_mrq")
    )
    with tempfile.TemporaryDirectory(prefix="o3d_ue5_") as td:
        job_path = Path(td) / "job.json"
        receipt_path = Path(td) / "receipt.json"
        job_path.write_text(
            json.dumps({"op": op, "params": params, "receipt_path": str(receipt_path)}, indent=2),
            encoding="utf-8",
        )
        cmd_exe = Path(ue["path"])
        if use_offscreen:
            gui_exe = cmd_exe.with_name("UnrealEditor.exe" if sys.platform == "win32" else "UnrealEditor")
            run_exe = gui_exe if gui_exe.is_file() else cmd_exe
            script_posix = script.as_posix()
            cmd = [
                str(run_exe),
                str(proj_path),
                f"-ExecCmds=py {script_posix}",
                "-RenderOffScreen",
                "-unattended",
                "-nop4",
                "-nosplash",
            ]
        else:
            cmd = [
                str(cmd_exe),
                str(proj_path),
                f"-ExecutePythonScript={script}",
                "-NullRHI",
                "-unattended",
                "-nop4",
                "-nosplash",
            ]
        cfg = get_config(probe_blender=False)
        with queue_acquire("blender", queue_dir=cfg.queue_dir, label=f"ue5_{op}"):
            proc = _run_subprocess(cmd, env={"O3D_UE5_JOB_JSON": str(job_path)}, timeout=900.0)
        if receipt_path.is_file():
            data = json.loads(receipt_path.read_text(encoding="utf-8"))
            data["uproject"] = str(proj_path)
            data["render_offscreen"] = use_offscreen
            return data
        raise EngineRunError(f"UE5 job failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")


def run_houdini_job(op: str, params: dict[str, Any]) -> dict[str, Any]:
    """Execute a headless SideFX Houdini (`hython`) job for SOP/Pyro VDB/Fracture/USD/custom scripts."""
    hou = discover_houdini()
    if not hou["found"] or not hou["hython_path"]:
        raise EngineRunError(
            f"Houdini hython not found (status={hou['status']}). "
            f"Install Houdini via SideFX Launcher ({hou['download_portal']}) or set O3D_HOUDINI_PATH."
        )
    script = _repo_root() / "bridges" / "houdini" / "houdini_vfx_and_usd.py"
    with tempfile.TemporaryDirectory(prefix="o3d_houdini_") as td:
        job_path = Path(td) / "job.json"
        receipt_path = Path(td) / "receipt.json"
        job_path.write_text(
            json.dumps({"op": op, "params": params, "receipt_path": str(receipt_path)}, indent=2),
            encoding="utf-8",
        )
        cfg = get_config(probe_blender=False)
        with queue_acquire("blender", queue_dir=cfg.queue_dir, label=f"houdini_{op}"):
            proc = _run_subprocess([str(hou["hython_path"]), str(script), str(job_path)], timeout=900.0)
        if receipt_path.is_file():
            return json.loads(receipt_path.read_text(encoding="utf-8"))
        raise EngineRunError(f"Houdini job failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")


def _count_rendered_sequence_outputs(dst_p: Path) -> int:
    """Count rendered files for an AE sequence output path like `frame_[####].tif`."""
    name = dst_p.name
    if "[" in name and "#" in name and "]" in name:
        import re

        glob_name = re.sub(r"\[#+\]", "*", name)
        return sum(1 for p in dst_p.parent.glob(glob_name) if p.is_file() and p.stat().st_size > 0)
    return 1 if (dst_p.is_file() and dst_p.stat().st_size > 0) else 0


def run_after_effects_render(
    project_aep: str | Path,
    out_path: str | Path,
    *,
    comp_name: str | None = None,
    start_frame: int | None = None,
    end_frame: int | None = None,
    rs_template: str | None = None,
    om_template: str | None = None,
    sound: bool = True,
    mfr: bool = True,
    mfr_max_cpu: int = 100,
    mem_cache_pct: int = 30,
    mem_max_pct: int = 60,
    timeout: float = 1800.0,
) -> dict[str, Any]:
    """Render an Adobe After Effects `.aep` composition headlessly via `aerender`."""
    ae = discover_after_effects()
    aer_exe = ae.get("aerender_path")
    if not ae.get("found") or not aer_exe:
        raise EngineRunError(
            "Adobe After Effects `aerender` executable not found. "
            "Install After Effects or set O3D_AERENDER_PATH / O3D_AE_PATH "
            "(or fall back to headless Blender Compositor `o3d comp`)."
        )
    aep_p = Path(project_aep).expanduser().resolve()
    if not aep_p.is_file():
        raise EngineRunError(f"After Effects project file not found: {aep_p}")
    dst_p = Path(out_path).expanduser().resolve()
    dst_p.parent.mkdir(parents=True, exist_ok=True)

    cmd = [str(aer_exe), "-project", str(aep_p)]
    if comp_name:
        cmd.extend(["-comp", str(comp_name)])
    if start_frame is not None:
        cmd.extend(["-s", str(int(start_frame))])
    if end_frame is not None:
        cmd.extend(["-e", str(int(end_frame))])
    if rs_template:
        cmd.extend(["-RStemplate", str(rs_template)])
    if om_template:
        cmd.extend(["-OMtemplate", str(om_template)])
    if mfr:
        cmd.extend(["-mfr", "ON", str(max(10, min(100, int(mfr_max_cpu))))])
    else:
        cmd.extend(["-mfr", "OFF", "100"])
    if mem_cache_pct and mem_max_pct:
        cmd.extend([
            "-mem_usage",
            str(max(10, min(90, int(mem_cache_pct)))),
            str(max(20, min(95, int(mem_max_pct)))),
        ])
    cmd.extend(["-sound", "ON" if sound else "OFF", "-output", str(dst_p)])

    cfg = get_config(probe_blender=False)
    with queue_acquire("blender", queue_dir=cfg.queue_dir, label=f"after_effects_render:{aep_p.stem}"):
        proc = _run_subprocess(cmd, timeout=float(timeout))
    if proc.returncode != 0:
        raise EngineRunError(
            f"aerender failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}"
        )
    rendered_count = _count_rendered_sequence_outputs(dst_p)
    return {
        "ok": True,
        "engine": "after_effects",
        "op": "aerender",
        "aerender_path": str(aer_exe),
        "project_aep": str(aep_p),
        "comp_name": comp_name,
        "out_path": str(dst_p),
        "out_exists": rendered_count > 0,
        "rendered_frame_count": rendered_count,
        "mfr": bool(mfr),
        "mem_usage": [int(mem_cache_pct), int(mem_max_pct)],
        "returncode": proc.returncode,
        "stdout_tail": (proc.stdout or "")[-1000:],
        "stderr_tail": (proc.stderr or "")[-600:],
    }


def run_after_effects_job(
    op: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 900.0,
) -> dict[str, Any]:
    """Execute a headless Adobe After Effects bridge job (`probe`, `assemble_finishing`, `build_and_render`, `aerender`, `run_script`)."""
    norm_op = str(op or "probe").strip().lower()
    job_params = dict(params or {})

    if norm_op in ("aerender", "render_aep", "render_comp"):
        aep = job_params.get("aep_path") or job_params.get("project_aep") or job_params.get("input_path")
        out_p = job_params.get("out_path") or job_params.get("out_video")
        if not aep or not out_p:
            raise EngineRunError("`aerender` requires `aep_path` (or `input_path`) and `out_path`.")
        return run_after_effects_render(
            aep,
            out_p,
            comp_name=job_params.get("comp_name"),
            start_frame=job_params.get("start_frame"),
            end_frame=job_params.get("end_frame"),
            rs_template=job_params.get("rs_template"),
            om_template=job_params.get("om_template"),
            sound=bool(job_params.get("sound", True)),
            mfr=bool(job_params.get("mfr", True)),
            mfr_max_cpu=int(job_params.get("mfr_max_cpu", 100)),
            mem_cache_pct=int(job_params.get("mem_cache_pct", 30)),
            mem_max_pct=int(job_params.get("mem_max_pct", 60)),
            timeout=timeout,
        )

    ae = discover_after_effects()
    fx_exe = ae.get("afterfx_path")
    if not ae.get("found") or not fx_exe:
        raise EngineRunError(
            "Adobe After Effects (`AfterFX`) executable not found. "
            "Install Adobe After Effects or set O3D_AE_PATH / O3D_AERENDER_PATH "
            "(optional engine; falls back to Blender Compositor when absent)."
        )

    bridge_jsx = _repo_root() / "bridges" / "after_effects" / "ae_finishing_bridge.jsx"
    if not bridge_jsx.is_file():
        raise EngineRunError(f"After Effects ExtendScript bridge missing: {bridge_jsx}")

    with tempfile.TemporaryDirectory(prefix="o3d_ae_") as td:
        job_path = Path(td) / "job.json"
        receipt_path = Path(td) / "receipt.json"
        if norm_op in ("assemble_finishing", "assemble_satsuei_multipass", "build_and_render") and not (
            job_params.get("out_aep") or job_params.get("aep_path")
        ):
            out_ref = Path(str(job_params.get("out_path") or Path(td) / "finishing.aep")).expanduser().resolve()
            aep_name = out_ref.name.replace("[####]", "satsuei")
            job_params["out_aep"] = str(out_ref.with_name(aep_name).with_suffix(".aep"))

        job_path.write_text(
            json.dumps({"op": norm_op, "params": job_params, "receipt_path": str(receipt_path)}, indent=2),
            encoding="utf-8",
        )
        # Empirically verified on AE 2026 Windows: `-noui -r <file>` exits rc=1 without executing script,
        # whereas `-noui -s "$.evalFile('<posix_path>');"` runs headlessly in ~6s with zero UI or Safe-Mode popups.
        jsx_posix = bridge_jsx.resolve().as_posix().replace("'", "\\'")
        cmd = [str(fx_exe), "-noui", "-s", f"$.evalFile('{jsx_posix}');"]
        cfg = get_config(probe_blender=False)
        with queue_acquire("blender", queue_dir=cfg.queue_dir, label=f"after_effects_{norm_op}"):
            proc = _run_subprocess(
                cmd,
                env={
                    "O3D_AE_JOB_JSON": str(job_path),
                    "O3D_RECEIPT_JSON": str(receipt_path),
                },
                timeout=float(timeout),
            )
        if not receipt_path.is_file():
            raise EngineRunError(
                f"After Effects job '{norm_op}' failed to write receipt (rc={proc.returncode}): "
                f"{(proc.stderr or proc.stdout)[-800:]}"
            )
        data = json.loads(receipt_path.read_text(encoding="utf-8"))
        if not data.get("ok"):
            raise EngineRunError(f"After Effects bridge error ({norm_op}): {data.get('error')}")

        if norm_op == "build_and_render":
            aep_built = data.get("aep_path") or job_params.get("out_aep")
            out_render = job_params.get("out_path") or job_params.get("out_video")
            if not aep_built or not out_render:
                raise EngineRunError("`build_and_render` requires `out_path` for aerender output.")
            ren = run_after_effects_render(
                aep_built,
                out_render,
                comp_name=data.get("comp_name") or job_params.get("comp_name"),
                start_frame=job_params.get("start_frame"),
                end_frame=job_params.get("end_frame"),
                rs_template=job_params.get("rs_template"),
                om_template=job_params.get("om_template"),
                sound=bool(job_params.get("sound", True)),
                mfr=bool(job_params.get("mfr", True)),
                mfr_max_cpu=int(job_params.get("mfr_max_cpu", 100)),
                mem_cache_pct=int(job_params.get("mem_cache_pct", 30)),
                mem_max_pct=int(job_params.get("mem_max_pct", 60)),
                timeout=timeout,
            )
            data["render"] = ren
            data["out_path"] = ren["out_path"]
        return data


def run_vdb_cycles_render(
    vdb_path: str | Path,
    out_image: str | Path,
    *,
    width: int = 1280,
    height: int = 720,
    samples: int = 48,
    source_up: str = "y",
    density_scale: float = 4.5,
    blackbody_intensity: float = 3.5,
) -> dict[str, Any]:
    """Render a Houdini/external OpenVDB volume watermark-free in Blender Cycles with Blackbody AgX shading."""
    from o3d.core.blender_runner import run_blender_job

    bridge = _repo_root() / "bridges" / "blender" / "vdb_render.py"
    out_p = Path(out_image).expanduser().resolve()
    return run_blender_job(
        bridge,
        op="vdb_cycles_render",
        params={
            "vdb_path": str(Path(vdb_path).expanduser().resolve()),
            "out_image": str(out_p),
            "width": int(width),
            "height": int(height),
            "samples": int(samples),
            "source_up": source_up,
            "density_scale": float(density_scale),
            "blackbody_intensity": float(blackbody_intensity),
        },
        output_dir=out_p.parent / "vdb_render_job",
        label="blender:vdb_cycles_render",
    )


def run_houdini_pyro_to_cycles(
    out_dir: str | Path,
    *,
    hero_frame: int = 14,
    voxel_size: float = 0.06,
    width: int = 1280,
    height: int = 720,
    samples: int = 48,
) -> dict[str, Any]:
    """Cross-engine VFX handoff: Houdini 22 Pyro Solver (.vdb) -> Blender Cycles watermark-free AgX render."""
    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    vdb_file = dst / f"pyro_f{int(hero_frame):04d}.vdb"
    png_file = dst / f"pyro_f{int(hero_frame):04d}_cycles.png"

    hou_res = run_houdini_job(
        "pyro_fire_vdb_sim",
        {
            "out_vdb": str(vdb_file),
            "start_frame": 1,
            "end_frame": int(hero_frame),
            "hero_frame": int(hero_frame),
            "voxel_size": float(voxel_size),
            "sequence": False,
        },
    )
    if not hou_res.get("ok") or not vdb_file.is_file():
        raise EngineRunError(f"Houdini Pyro VDB step failed: {hou_res}")

    ren_res = run_vdb_cycles_render(
        vdb_file,
        png_file,
        width=width,
        height=height,
        samples=samples,
        source_up="y",
    )
    return {
        "ok": bool(ren_res.get("ok")),
        "pipeline": "houdini_pyro_vdb -> blender_cycles_blackbody",
        "houdini": hou_res,
        "render": ren_res,
        "vdb_path": str(vdb_file),
        "out_image": str(png_file),
    }


def exec_engine_script(
    engine: str,
    script_path: str | Path,
    *,
    params: dict[str, Any] | None = None,
    uproject: str | Path | None = None,
    render_offscreen: bool = False,
    blend_path: str | Path | None = None,
    silent_ecores: int = 4,
) -> dict[str, Any]:
    """Universal programmable script executor across Blender, Houdini, UE5, Godot, Mitsuba, MuJoCo, and Python 3D engines."""
    eng = engine.strip().lower()
    sp = Path(script_path).expanduser().resolve()
    if not sp.is_file():
        raise EngineRunError(f"Script file not found: {sp}")
    script_params = dict(params or {})

    if eng == "blender":
        from o3d.config import get_config
        from o3d.run_queue import run as queue_run

        cfg = get_config(probe_blender=True)
        bl_exe = getattr(cfg, "blender_exe", None)
        if not bl_exe or not Path(bl_exe).is_file():
            raise EngineRunError("Blender >= 4.2 is not installed or configured.")
        with tempfile.TemporaryDirectory(prefix="o3d_blender_exec_") as td:
            receipt = Path(td) / "receipt.json"
            cmd = [str(bl_exe), "--background", "--factory-startup"]
            if blend_path:
                bp = Path(blend_path).expanduser().resolve()
                if not bp.is_file():
                    raise EngineRunError(f"Blend file not found: {bp}")
                cmd.append(str(bp))
            cmd.extend(["--python-exit-code", "1", "--python", str(sp)])
            env = dict(os.environ)
            env["O3D_PARAMS_JSON"] = json.dumps(script_params)
            env["O3D_RECEIPT_JSON"] = str(receipt)
            proc = queue_run(
                cmd,
                lane="blender",
                label=f"blender:exec:{sp.name}",
                env=env,
                capture=True,
                timeout=1800.0,
                silent_ecores=max(0, int(silent_ecores)),
            )
            data = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else None
            ok = (proc.returncode == 0) and not (isinstance(data, dict) and data.get("ok") is False)
            return {
                "ok": ok,
                "engine": "blender",
                "returncode": proc.returncode,
                "script_path": str(sp),
                "blend_path": str(Path(blend_path).expanduser().resolve()) if blend_path else None,
                "script_result": data,
                "stdout_tail": (proc.stdout or "")[-1200:],
                "stderr_tail": (proc.stderr or "")[-1200:],
            }
    if eng == "houdini":
        return run_houdini_job("run_script", {"script_path": str(sp), "script_params": script_params})
    if eng in ("after_effects", "ae"):
        return run_after_effects_job("run_script", {"script_path": str(sp), "script_params": script_params})
    if eng == "unreal":
        return run_unreal_job(
            "run_script",
            {"script_path": str(sp), "script_params": script_params},
            uproject=uproject,
            render_offscreen=render_offscreen,
        )
    if eng == "godot":
        engines = probe_all_engines()
        g_exe = engines["godot"].get("path")
        if not g_exe:
            raise EngineRunError("Godot 4 is not installed.")
        with tempfile.TemporaryDirectory(prefix="o3d_godot_exec_") as td:
            receipt = Path(td) / "receipt.json"
            proc = _run_subprocess(
                [str(g_exe), "--headless", "--no-window", "--script", str(sp)],
                env={
                    "O3D_PARAMS_JSON": json.dumps(script_params),
                    "O3D_RECEIPT_JSON": str(receipt),
                },
                timeout=300.0,
            )
            if receipt.is_file():
                data = json.loads(receipt.read_text(encoding="utf-8"))
                return {"ok": proc.returncode == 0, "engine": "godot", "script_result": data}
            return {
                "ok": proc.returncode == 0,
                "engine": "godot",
                "returncode": proc.returncode,
                "stdout_tail": (proc.stdout or "")[-1000:],
                "stderr_tail": (proc.stderr or "")[-1000:],
            }
    if eng in ("genesis", "pychrono", "libuipc", "ai3d", "flowhmr", "ace_step"):
        from o3d.config import get_config
        from o3d.engines.registry import (
            discover_acestep,
            discover_ai3d_python,
            discover_genesis_python,
            discover_pychrono_python,
            discover_uipc_python,
        )

        cfg = get_config(probe_blender=False)
        if eng == "pychrono":
            info = discover_pychrono_python(cfg)
            venv_hint = "env-chrono"
            lane = "cpu"
        elif eng == "libuipc":
            info = discover_uipc_python(cfg)
            venv_hint = "venv-cuda or venv-uipc"
            lane = "gpu"
        elif eng in ("ai3d", "flowhmr"):
            info = discover_ai3d_python(cfg)
            venv_hint = "venv-cuda or venv-ai3d"
            lane = "gpu"
        elif eng == "ace_step":
            info = discover_acestep(cfg)
            venv_hint = "venv-cuda or venv-ai3d"
            lane = "gpu"
        else:
            info = discover_genesis_python(cfg)
            venv_hint = "venv-cuda or venv-physics"
            lane = "gpu"
        py_exe = info.get("python") or info.get("path")
        if not info.get("found") or not py_exe or not Path(py_exe).is_file():
            raise EngineRunError(
                f"{eng} isolated Python environment not found. Provision `<O3D_HOME>/{venv_hint}`."
            )
        with tempfile.TemporaryDirectory(prefix=f"o3d_{eng}_exec_") as td:
            receipt = Path(td) / "receipt.json"
            with queue_acquire(lane, queue_dir=cfg.queue_dir, label=f"{eng}:exec:{sp.name}"):
                proc = _run_subprocess(
                    [str(py_exe), str(sp)],
                    env={
                        "O3D_PARAMS_JSON": json.dumps(script_params),
                        "O3D_RECEIPT_JSON": str(receipt),
                    },
                    timeout=900.0,
                )
            data = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else None
            return {
                "ok": proc.returncode == 0,
                "engine": eng,
                "python": str(py_exe),
                "returncode": proc.returncode,
                "script_result": data,
                "stdout_tail": (proc.stdout or "")[-1200:],
                "stderr_tail": (proc.stderr or "")[-1200:],
            }
    if eng in ("mitsuba", "mujoco", "pymeshlab", "open3d", "build123d", "pycolmap"):
        with tempfile.TemporaryDirectory(prefix=f"o3d_{eng}_exec_") as td:
            receipt = Path(td) / "receipt.json"
            proc = _run_subprocess(
                [sys.executable, str(sp)],
                env={
                    "O3D_PARAMS_JSON": json.dumps(script_params),
                    "O3D_RECEIPT_JSON": str(receipt),
                },
                timeout=600.0,
            )
            data = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else None
            return {
                "ok": proc.returncode == 0,
                "engine": eng,
                "returncode": proc.returncode,
                "script_result": data,
                "stdout_tail": (proc.stdout or "")[-1000:],
                "stderr_tail": (proc.stderr or "")[-1000:],
            }
    raise EngineRunError(
        f"Unsupported exec engine '{engine}'. Expected: blender | houdini | unreal | after_effects | godot | pychrono | genesis | libuipc | mitsuba | mujoco | pymeshlab | open3d | build123d | pycolmap"
    )
