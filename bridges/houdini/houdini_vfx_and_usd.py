"""Headless SideFX Houdini (`hython.exe`) bridge for procedural SOPs, Pyro VDB sims, Voronoi RBD, USD, and custom scripts.

Runs strictly inside Houdini's embedded `hython` runtime (`import hou`), keeping `o3d/` MIT-clean.
Reads a JSON job manifest passed as `sys.argv[1]` and writes a JSON receipt.
"""

from __future__ import annotations

import json
from pathlib import Path
import runpy
import sys
import traceback


def _is_apprentice(hou: object) -> bool:
    try:
        cat = str(hou.licenseCategory()).lower()  # type: ignore[attr-defined]
        return "apprentice" in cat
    except Exception:
        return False


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("[o3d-houdini] Usage: hython houdini_vfx_and_usd.py <job.json>", file=sys.stderr)
        return 2

    job = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    receipt_path = Path(job["receipt_path"])
    receipt_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        import hou  # type: ignore[import-not-found]
    except ImportError as exc:
        receipt = {"ok": False, "error": "hou_module_unavailable", "message": str(exc)}
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        return 1

    try:
        op = job.get("op", "probe")
        params = job.get("params") or {}
        apprentice = _is_apprentice(hou)
        result: dict[str, object] = {
            "ok": True,
            "op": op,
            "houdini_version": hou.applicationVersionString(),
            "license_category": str(hou.licenseCategory()),
            "is_apprentice": apprentice,
        }

        if op == "probe":
            result["python_version"] = sys.version.split()[0]

        elif op == "run_script":
            script_path = Path(params["script_path"]).resolve()
            if not script_path.is_file():
                raise FileNotFoundError(f"Custom Houdini script not found: {script_path}")
            user_receipt: dict[str, object] = {}
            ns = runpy.run_path(
                str(script_path),
                init_globals={
                    "O3D_PARAMS": params.get("script_params") or {},
                    "O3D_RESULT": user_receipt,
                    "hou": hou,
                },
                run_name="__main__",
            )
            if isinstance(ns.get("O3D_RESULT"), dict):
                result["script_result"] = ns["O3D_RESULT"]
            result["script_path"] = str(script_path)

        elif op == "procedural_vdb_smoke":
            hou.hipFile.clear(suppress_save_prompt=True)
            obj = hou.node("/obj")
            geo = obj.createNode("geo", "o3d_vdb_cloud")
            sphere = geo.createNode("sphere", "base_sphere")
            sphere.parm("type").set("poly")
            r = float(params.get("radius", 1.2))
            sphere.parm("radx").set(r)
            sphere.parm("rady").set(r)
            sphere.parm("radz").set(r)
            vdb = geo.createNode("vdbfrompolygons", "to_vdb")
            vdb.parm("voxelsize").set(float(params.get("voxel_size", 0.05)))
            vdb.parm("buildfog").set(1)
            vdb.parm("builddistance").set(0)
            vdb.setInput(0, sphere)
            out_vdb = Path(params["out_vdb"]).resolve()
            out_vdb.parent.mkdir(parents=True, exist_ok=True)
            rop = geo.createNode("rop_geometry", "export_vdb")
            rop.parm("sopoutput").set(str(out_vdb))
            rop.setInput(0, vdb)
            rop.render()
            result["out_vdb"] = str(out_vdb)
            result["size_bytes"] = out_vdb.stat().st_size if out_vdb.is_file() else 0

        elif op == "pyro_fire_vdb_sim":
            # Real dynamic Houdini 22 Pyro Solver SOP exporting density + flame + temperature OpenVDB!
            hou.hipFile.clear(suppress_save_prompt=True)
            obj = hou.node("/obj")
            geo = obj.createNode("geo", "o3d_pyro_sim")

            # 1. Emitter geometry
            emitter = geo.createNode("sphere", "emitter_sphere")
            emitter.parm("type").set("poly")
            rad = float(params.get("emitter_radius", 0.45))
            emitter.parm("radx").set(rad)
            emitter.parm("rady").set(rad * 0.7)
            emitter.parm("radz").set(rad)
            emitter.parm("ty").set(rad * 0.7)

            # 2. Pyro Source (creates scatter points with density, temperature, burn attributes)
            psrc = geo.createNode("pyrosource", "pyro_source")
            psrc.setInput(0, emitter)
            if psrc.parm("mode"):
                psrc.parm("mode").set(2)  # Surface/Volume Scatter
            if psrc.parm("particlesep"):
                psrc.parm("particlesep").set(float(params.get("particle_sep", 0.06)))
            if psrc.parm("attributes"):
                psrc.parm("attributes").set(3)
                for idx, (aname, aval) in enumerate((("burn", 1.2), ("temperature", 1.5), ("density", 1.0)), 1):
                    if psrc.parm(f"attribute{idx}"):
                        psrc.parm(f"attribute{idx}").set(aname)
                    if psrc.parm(f"scale{idx}"):
                        psrc.parm(f"scale{idx}").set(aval)

            # 3. Attribute Noise for organic billowing variation
            noise = geo.createNode("attribnoise", "source_noise")
            noise.setInput(0, psrc)
            if noise.parm("attribs"):
                noise.parm("attribs").set("density temperature burn")
            if noise.parm("animated"):
                noise.parm("animated").set(1)

            # 4. Rasterize attributes into VDB volumes
            rast = geo.createNode("volumerasterizeattributes", "rasterize_source")
            rast.setInput(0, noise)
            if rast.parm("attributes"):
                rast.parm("attributes").set("density temperature burn")
            voxel_size = float(params.get("voxel_size", 0.06))
            if rast.parm("voxelsize"):
                rast.parm("voxelsize").set(voxel_size)

            # 5. SOP-level Pyro Solver (Houdini 19-22 standard)
            solver = geo.createNode("pyrosolver", "pyro_solver")
            solver.setInput(0, rast)
            if solver.parm("divsize"):
                solver.parm("divsize").set(voxel_size)
            if solver.parm("enable_combustion"):
                solver.parm("enable_combustion").set(1)
            if solver.parm("enable_flame"):
                solver.parm("enable_flame").set(1)
            if solver.parm("flame_height"):
                solver.parm("flame_height").set(float(params.get("flame_height", 2.0)))
            if solver.parm("turbulence"):
                solver.parm("turbulence").set(float(params.get("turbulence", 0.65)))
            if solver.parm("buoyancy"):
                solver.parm("buoyancy").set(float(params.get("buoyancy", 1.8)))

            # 6. Convert to clean 16-bit OpenVDB grids for Blender / UE5 InterchangeOpenVDB
            conv = geo.createNode("convertvdb", "to_vdb")
            conv.setInput(0, solver)
            if conv.parm("conversion"):
                conv.parm("conversion").set("vdb")
            if conv.parm("splitdisjointvolumes"):
                conv.parm("splitdisjointvolumes").set(0)

            start_f = int(params.get("start_frame", 1))
            end_f = int(params.get("end_frame", 16))
            hero_frame = int(params.get("hero_frame", end_f))
            hou.playbar.setFrameRange(start_f, end_f)

            out_vdb_raw = Path(params["out_vdb"]).resolve()
            out_vdb_raw.parent.mkdir(parents=True, exist_ok=True)
            export_sequence = bool(params.get("sequence", False))

            rop = geo.createNode("rop_geometry", "export_pyro_vdb")
            rop.setInput(0, conv)

            exported_files: list[str] = []
            if export_sequence:
                stem = out_vdb_raw.stem
                seq_pattern = str(out_vdb_raw.parent / f"{stem}.$F4.vdb")
                rop.parm("trange").set(1)
                rop.parm("f1").set(start_f)
                rop.parm("f2").set(end_f)
                rop.parm("sopoutput").set(seq_pattern)
                rop.render()
                for fr in range(start_f, end_f + 1):
                    fp = out_vdb_raw.parent / f"{stem}.{fr:04d}.vdb"
                    if fp.is_file():
                        exported_files.append(str(fp))
                # Also copy/write hero frame at exact out_vdb path for single-file consumers
                hero_src = out_vdb_raw.parent / f"{stem}.{hero_frame:04d}.vdb"
                if hero_src.is_file() and hero_src != out_vdb_raw:
                    import shutil
                    shutil.copy2(hero_src, out_vdb_raw)
            else:
                # Cook simulation sequentially up to hero_frame, then save hero_frame VDB
                for fr in range(start_f, hero_frame + 1):
                    hou.setFrame(fr)
                    conv.cook(force=True)
                rop.parm("trange").set(0)
                rop.parm("sopoutput").set(str(out_vdb_raw))
                rop.render()
                if out_vdb_raw.is_file():
                    exported_files.append(str(out_vdb_raw))

            # Inspect exported VDB grid names and bounding box
            hou.setFrame(hero_frame)
            geo_out = conv.geometry()
            grids = [p.attribValue("name") for p in geo_out.prims() if p.type() == hou.primType.VDB]
            bbox = geo_out.boundingBox()
            result.update({
                "out_vdb": str(out_vdb_raw),
                "size_bytes": out_vdb_raw.stat().st_size if out_vdb_raw.is_file() else 0,
                "hero_frame": hero_frame,
                "frame_range": [start_f, end_f],
                "vdb_grids": grids,
                "bbox_min": [round(float(v), 4) for v in bbox.minvec()],
                "bbox_max": [round(float(v), 4) for v in bbox.maxvec()],
                "exported_files": exported_files,
                "note": "Watermark-free OpenVDB ready for Blender Cycles (Blackbody Volume) or UE5 InterchangeOpenVDB.",
            })

        elif op == "voronoi_fracture_geo":
            hou.hipFile.clear(suppress_save_prompt=True)
            obj = hou.node("/obj")
            geo = obj.createNode("geo", "o3d_fracture")
            box = geo.createNode("box", "source_box")
            scatter = geo.createNode("scatter", "fracture_pts")
            scatter.parm("npts").set(int(params.get("pieces", 24)))
            scatter.setInput(0, box)
            vor = geo.createNode("voronoifracture", "fracture")
            vor.setInput(0, box)
            vor.setInput(1, scatter)

            last_node = vor
            explode = float(params.get("explode_scale", 0.0))
            if explode > 0.0:
                exp = geo.createNode("explodedview", "explode_shards")
                exp.setInput(0, vor)
                if exp.parm("scale"):
                    exp.parm("scale").set(explode)
                last_node = exp

            out_mesh = Path(params["out_mesh"]).resolve()
            out_mesh.parent.mkdir(parents=True, exist_ok=True)
            rop = geo.createNode("rop_geometry", "export_geo")
            rop.parm("sopoutput").set(str(out_mesh))
            rop.setInput(0, last_node)
            rop.render()
            result["out_mesh"] = str(out_mesh)
            result["pieces"] = int(params.get("pieces", 24))
            result["explode_scale"] = explode

        elif op == "export_usd_stage":
            if apprentice:
                raise RuntimeError(
                    "Houdini Apprentice blocks USD export (.usd/.usda/.usdc). "
                    "Use 'pyro_fire_vdb_sim' (.vdb) or 'voronoi_fracture_geo' (.obj) for watermark-free handoff to Blender/UE5."
                )
            hou.hipFile.clear(suppress_save_prompt=True)
            stage = hou.node("/stage")
            in_mesh = str(Path(params["input_mesh"]).resolve())
            sop_imp = stage.createNode("sopimport", "o3d_import")
            sop_imp.parm("filepath").set(in_mesh)
            out_usd = Path(params["out_usd"]).resolve()
            out_usd.parent.mkdir(parents=True, exist_ok=True)
            usd_rop = stage.createNode("usd_rop", "export_usd")
            usd_rop.parm("lopoutput").set(str(out_usd))
            usd_rop.setInput(0, sop_imp)
            usd_rop.render()
            result["out_usd"] = str(out_usd)

        else:
            raise ValueError(f"Unsupported Houdini bridge op: {op!r}")

        receipt_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0
    except Exception as exc:
        receipt = {
            "ok": False,
            "error": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
        }
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
