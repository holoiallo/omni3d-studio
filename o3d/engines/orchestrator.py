"""End-to-end Multi-Engine Artwork Orchestrator (`o3d.engines.orchestrator`).

Connects `plan_production` -> online Hub on-demand search/fetch -> AI-3D/PyMeshLab ->
Houdini Pyro VDB -> Blender Cycles / UE5 Lumen / Mitsuba 3 assembly -> `o3d audit` ->
render -> `CREDITS.md` in one auditable execution pipeline.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from o3d.audit.cli import audit_scene
from o3d.director.build_cli import build_scene
from o3d.director.render_cli import render_scene
from o3d.engines.planner import plan_production
from o3d.engines.registry import discover_houdini
from o3d.engines.runners import (
    run_houdini_job,
    run_hunyuan3d_shape,
    run_mitsuba_render,
    run_pymeshlab_process,
    run_unreal_job,
)
from o3d.hub.credits import generate_credits
from o3d.hub.providers import HubRuntime

_STOPWORDS = frozenset({
    "a", "an", "the", "with", "and", "or", "in", "on", "at", "by", "of", "for", "to", "from",
    "create", "make", "render", "build", "scene", "3d", "style", "cinematic", "shot", "artwork",
    "ue5", "unreal", "blender", "cycles", "houdini", "pyro", "vdb", "fire", "smoke", "pbr", "hdri",
    "ground", "floor", "stone", "rocky", "forest", "night", "dawn", "dusk", "studio", "dramatic",
    "一个", "制作", "创建", "渲染", "场景", "风格", "电影感", "火焰", "烟雾", "地面", "森林",
})

_GROUND_CUES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("snow", "ice", "winter", "雪", "冰"), "snow"),
    (("sand", "desert", "beach", "沙", "沙漠"), "sand"),
    (("wood", "plank", "cabin", "table", "木", "木板"), "wood"),
    (("concrete", "asphalt", "urban", "street", "city", "水泥", "混凝土", "街道"), "concrete"),
    (("cobble", "brick", "ruins", "stone", "rock", "石", "岩石", "遗迹"), "rock"),
    (("grass", "moss", "forest", "meadow", "草", "森林", "苔藓"), "ground"),
)

_HDRI_CUES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("night", "dark", "neon", "camp", "dusk", "夜", "暗", "黄昏", "篝火"), "night"),
    (("sunset", "dawn", "sunrise", "golden", "清晨", "日落"), "sunset"),
    (("studio", "product", "turntable", "影棚", "产品"), "studio"),
    (("indoor", "room", "interior", "室内"), "indoor"),
    (("forest", "wood", "meadow", "nature", "森林", "自然"), "forest"),
)


def _extract_subject_keywords(prompt: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z0-9_]+", (prompt or "").lower())
    return [t for t in tokens if len(t) >= 3 and t not in _STOPWORDS]


def _select_online_hub_assets(
    runtime: HubRuntime,
    prompt: str,
    *,
    need_model: bool = True,
) -> dict[str, Any]:
    """Lazily search & fetch only the single best matching model, PBR ground, and HDRI."""
    low = (prompt or "").lower()
    selected: dict[str, Any] = {"model": None, "ground": None, "hdri": None}

    # 1. HDRI selection (Poly Haven CC0 1K)
    is_night = any(c in low for c in ("night", "dark", "camp", "dusk", "夜", "暗", "黄昏", "篝火"))
    hdri_query = "forest"
    for cues, q in _HDRI_CUES:
        if q == "night":
            continue
        if any(c in low for c in cues):
            hdri_query = q
            break
    if is_night and hdri_query == "forest" and "forest" not in low and "森林" not in low:
        hdri_query = "night"
    hdri_hits = runtime.registry.search(hdri_query, domain="hdri", provider="polyhaven", limit=3).get("items") or []
    if not hdri_hits:
        hdri_hits = runtime.registry.search("", domain="hdri", provider="polyhaven", limit=1).get("items") or []
    if hdri_hits:
        h_rec = hdri_hits[0]
        h_dl = runtime.fetch_asset(asset_id=h_rec["id"], domain="hdri", provider="polyhaven", res="1k")
        selected["hdri"] = {
            "provider": "polyhaven",
            "asset_id": h_rec["id"],
            "path": h_dl.cache_path or h_dl.path,
            "strength": 0.22 if is_night else 1.0,
            "license": h_dl.license,
            "author": h_dl.author,
        }

    # 2. PBR Ground Material selection (ambientCG CC0 1K auto-unpacked)
    ground_query = "ground"
    for cues, q in _GROUND_CUES:
        if any(c in low for c in cues):
            ground_query = q
            break
    mat_hits = runtime.registry.search(ground_query, domain="materials", provider="ambientcg", limit=3).get("items") or []
    if not mat_hits:
        mat_hits = runtime.registry.search("ground", domain="materials", provider="ambientcg", limit=1).get("items") or []
    if mat_hits:
        m_rec = mat_hits[0]
        m_dl = runtime.fetch_asset(asset_id=m_rec["id"], domain="materials", provider="ambientcg", res="1k")
        selected["ground"] = {
            "provider": "ambientcg",
            "asset_id": m_rec["id"],
            "path": m_dl.cache_path or m_dl.path,
            "pbr_maps": dict(m_dl.pbr_maps),
            "uv_scale": 8.0,
            "license": m_dl.license,
            "author": m_dl.author,
        }

    # 3. Hero 3D Model selection (Quaternius CC0 -> Poly Haven -> Khronos)
    if need_model:
        kws = _extract_subject_keywords(prompt)
        m_pick = None
        prov_used = "quaternius"
        for kw in kws[:5]:
            for prov in ("quaternius", "khronos", "polyhaven"):
                hits = runtime.registry.search(kw, domain="models", provider=prov, limit=2).get("items") or []
                if hits:
                    m_pick = hits[0]
                    prov_used = prov
                    break
            if m_pick:
                break
        if m_pick is None:
            fallback_hits = runtime.registry.search("fox", domain="models", provider="quaternius", limit=1).get("items") or []
            if fallback_hits:
                m_pick = fallback_hits[0]
                prov_used = "quaternius"
        if m_pick is not None:
            dl = runtime.fetch_asset(asset_id=m_pick["id"], domain="models", provider=prov_used, res="1k")
            selected["model"] = {
                "provider": prov_used,
                "asset_id": m_pick["id"],
                "name": m_pick["name"],
                "path": dl.cache_path or dl.path,
                "license": dl.license,
                "author": dl.author,
            }

    return selected


def produce_artwork(
    prompt: str,
    *,
    out_dir: str | Path,
    target_engine: str = "auto",
    input_image: str | Path | None = None,
    input_mesh: str | Path | None = None,
    width: int = 1280,
    height: int = 720,
    samples: int = 48,
    prefer_open_source: bool = False,
) -> dict[str, Any]:
    """Execute a complete multi-engine 3D artwork pipeline from creative brief to audited render."""
    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)

    plan = plan_production(
        prompt,
        prefer_open_source=prefer_open_source,
        out_json=dst / "plan.json",
    )
    stage_ids = {s["id"] for s in plan["stages"]}

    runtime = HubRuntime()
    need_online_model = (input_image is None and input_mesh is None)
    hub_pick = _select_online_hub_assets(runtime, prompt, need_model=need_online_model)

    hero_mesh_path: str | None = None
    ai3d_receipt: dict[str, Any] | None = None
    hygiene_receipt: dict[str, Any] | None = None

    if input_mesh is not None:
        raw_m = Path(input_mesh).expanduser().resolve()
        if not raw_m.is_file():
            raise FileNotFoundError(f"Input mesh not found: {raw_m}")
        clean_m = dst / "hero_clean.glb"
        hygiene_receipt = run_pymeshlab_process(raw_m, clean_m, op="clean_remesh", target_faces=16000)
        hero_mesh_path = str(clean_m)
    elif input_image is not None:
        raw_m = dst / "hero_raw.glb"
        ai3d_receipt = run_hunyuan3d_shape(input_image, raw_m, steps=20, octree_resolution=256)
        clean_m = dst / "hero_clean.glb"
        hygiene_receipt = run_pymeshlab_process(raw_m, clean_m, op="clean_remesh", target_faces=16000)
        hero_mesh_path = str(clean_m)
    elif hub_pick.get("model"):
        hero_mesh_path = str(hub_pick["model"]["path"])

    # Optional Houdini 22 Pyro VDB simulation if VFX stage is active
    vdb_path: str | None = None
    vfx_receipt: dict[str, Any] | None = None
    if "vfx_sim" in stage_ids and discover_houdini()["found"]:
        vdb_file = dst / "vfx_pyro.vdb"
        vfx_receipt = run_houdini_job(
            "pyro_fire_vdb_sim",
            {"out_vdb": str(vdb_file), "start_frame": 1, "end_frame": 14, "hero_frame": 14, "voxel_size": 0.06},
        )
        if vdb_file.is_file():
            vdb_path = str(vdb_file)

    # Decide final renderer
    chosen_target = target_engine.strip().lower()
    if chosen_target == "auto":
        if vdb_path is not None:
            # Unified Cycles OptiX compositing handles GLB + PBR + HDRI + Blackbody OpenVDB cleanly
            chosen_target = "blender"
        else:
            asm_stage = next((s for s in plan["stages"] if s["id"] == "stage_assembly_render"), None)
            chosen_target = asm_stage["engine"] if asm_stage else "blender"

    final_image: str | None = None
    render_receipt: dict[str, Any] = {}
    audit_receipt: dict[str, Any] | None = None

    if chosen_target == "unreal":
        out_png = dst / "ue5_final.png"
        pbr_maps = (hub_pick.get("ground") or {}).get("pbr_maps") or {}
        render_receipt = run_unreal_job(
            "stage_and_render",
            {
                "input_path": hero_mesh_path or "",
                "pbr_maps": pbr_maps,
                "out_image": str(out_png),
                "width": int(width),
                "height": int(height),
            },
            render_offscreen=True,
        )
        final_image = str(out_png) if out_png.is_file() else render_receipt.get("out_image")
    elif chosen_target == "mitsuba":
        out_png = dst / "mitsuba_final.png"
        render_receipt = run_mitsuba_render(hero_mesh_path, out_png, width=int(width), height=int(height), spp=int(samples))
        final_image = str(out_png)
    else:
        chosen_target = "blender"
        spec: dict[str, Any] = {
            "schema_version": "1.0.0",
            "project": {"id": f"o3d_prod_{dst.name}", "title": prompt[:64], "domain": plan["primary_domain"], "tier": "pro"},
            "resolution": [int(width), int(height)],
            "fps": 24,
            "render_profile": {"engine": "cycles", "samples": int(samples), "resolution": [int(width), int(height)], "fps": 24, "frame_start": 1, "frame_end": 24},
            "color_management": {"view_transform": "AgX", "look": "AgX - Medium High Contrast", "exposure": -0.2},
            "hub_assets": [],
        }
        if hub_pick.get("hdri"):
            spec["hub_hdri"] = {
                "provider": "polyhaven",
                "asset_id": hub_pick["hdri"]["asset_id"],
                "res": "1k",
                "strength": hub_pick["hdri"]["strength"],
            }
        if hub_pick.get("ground"):
            spec["hub_ground_material"] = {
                "provider": "ambientcg",
                "asset_id": hub_pick["ground"]["asset_id"],
                "res": "1k",
                "uv_scale": 8.0,
            }
        if hero_mesh_path:
            spec["hub_assets"].append({
                "local_path": hero_mesh_path,
                "domain": "models",
                "name": "Hero_Subject",
                "location": [0.0, 0.0, 0.0],
                "rotation_deg": [0.0, 0.0, 22.0],
                "target_height_m": 1.2,
            })
        if vdb_path:
            spec["hub_assets"].append({
                "local_path": vdb_path,
                "domain": "vdb",
                "name": "Houdini_Pyro_Fire",
                "location": [1.45, 0.95, -0.08],
                "source_up": "y",
                "scale": 0.28,
                "density_scale": 5.5,
                "blackbody_intensity": 2.2,
                "temperature_k": 1650.0,
                "glow_energy_w": 120.0,
            })
        spec_path = dst / "spec.json"
        spec_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        build_res = build_scene(spec_path, out_dir=dst)
        audit_receipt = audit_scene(build_res["scene_blend"], out_dir=dst / "audit", preview_frames=0)
        render_receipt = render_scene(
            build_res["scene_blend"],
            engine="cycles",
            frames_spec="1",
            res=f"{int(width)}x{int(height)}",
            samples=int(samples),
            encode_mp4=False,
            out_dir=dst / "renders",
        )
        frames_dir = dst / "renders" / "frames"
        rendered = sorted(frames_dir.glob("*.png")) if frames_dir.is_dir() else []
        final_image = str(rendered[0]) if rendered else None

    credits_info = generate_credits(project_or_ledger=dst, hub_ledger=runtime.credits)
    credits_path = credits_info.get("output_path") or str(dst / "CREDITS.md")
    receipt = {
        "ok": bool(final_image and Path(final_image).is_file()),
        "prompt": prompt,
        "target_engine": chosen_target,
        "plan_json": str(dst / "plan.json"),
        "hub_selection": hub_pick,
        "ai3d": ai3d_receipt,
        "mesh_hygiene": hygiene_receipt,
        "vfx": vfx_receipt,
        "audit_passed": audit_receipt.get("passed") if audit_receipt else None,
        "final_image": final_image,
        "credits_md": str(credits_path),
        "render": render_receipt,
    }
    (dst / "production_receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return receipt
