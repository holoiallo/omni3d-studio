"""Bidirectional /chiaki <-> /omni3d plate, GLB, audio, and cue bridge."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_to_chiaki(
    chiaki_project_dir: str | Path,
    shot_id: str,
    *,
    frames_dir: str | Path | None = None,
    exr_dir: str | Path | None = None,
    glb_path: str | Path | None = None,
    wav_path: str | Path | None = None,
    credits: list[dict[str, Any]] | None = None,
    fps: int = 30,
    retime_sine: bool = False,
) -> dict[str, Any]:
    """Export Omni3D plates, Y-up GLB, 48kHz WAV, and credits into a /chiaki project."""
    proj = Path(chiaki_project_dir).expanduser().resolve()
    safe_shot = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in shot_id).strip("_") or "shot_01"
    sub_root = "rel" if retime_sine else "b3d"
    plate_out = proj / "web" / "assets" / sub_root / safe_shot
    plate_out.mkdir(parents=True, exist_ok=True)

    exported_pngs: list[str] = []
    if frames_dir:
        src = Path(frames_dir).expanduser().resolve()
        if not src.is_dir():
            raise FileNotFoundError(f"Frames directory not found: {src}")
        pngs = sorted(src.glob("*.png"))
        for idx, p in enumerate(pngs, start=1):
            dst = plate_out / f"f{idx:03d}.png"
            shutil.copy2(p, dst)
            exported_pngs.append(str(dst))

    exported_exrs: list[str] = []
    if exr_dir:
        esrc = Path(exr_dir).expanduser().resolve()
        if esrc.is_dir():
            exr_out = plate_out / "exr"
            exr_out.mkdir(parents=True, exist_ok=True)
            for idx, p in enumerate(sorted(esrc.glob("*.exr")), start=1):
                dst = exr_out / f"f{idx:03d}.exr"
                shutil.copy2(p, dst)
                exported_exrs.append(str(dst))

    exported_glb: str | None = None
    if glb_path:
        gsrc = Path(glb_path).expanduser().resolve()
        if not gsrc.is_file():
            raise FileNotFoundError(f"GLB file not found: {gsrc}")
        glb_dir = proj / "web" / "assets" / "models"
        glb_dir.mkdir(parents=True, exist_ok=True)
        gdst = glb_dir / f"{safe_shot}.glb"
        shutil.copy2(gsrc, gdst)
        exported_glb = str(gdst)

    exported_wav: str | None = None
    if wav_path:
        wsrc = Path(wav_path).expanduser().resolve()
        if not wsrc.is_file():
            raise FileNotFoundError(f"WAV file not found: {wsrc}")
        work_dir = proj / "work"
        work_dir.mkdir(parents=True, exist_ok=True)
        wdst = work_dir / f"{safe_shot}_48k.wav"
        shutil.copy2(wsrc, wdst)
        exported_wav = str(wdst)

    # Emit assets3d_used.json matching chiakis-video-skill assets3d.py credits schema
    used_records: list[dict[str, Any]] = []
    for item in credits or []:
        used_records.append(
            {
                "id": str(item.get("id", safe_shot)),
                "name": str(item.get("name", safe_shot)),
                "provider": str(item.get("provider", "omni3d-studio")),
                "author": str(item.get("author", "Omni3D Studio / CC0")),
                "license": str(item.get("license", "CC0-1.0")),
                "url": str(item.get("url", "")),
                "file": str(item.get("file", exported_glb or "")),
                "sha256": str(item.get("sha256", "")),
            }
        )
    if exported_glb and not used_records:
        used_records.append(
            {
                "id": safe_shot,
                "name": f"{safe_shot}.glb",
                "provider": "omni3d-studio",
                "author": "Omni3D Studio Procedural / CC0",
                "license": "MIT",
                "url": "",
                "file": exported_glb,
                "sha256": _sha256_file(Path(exported_glb)),
            }
        )
    credits_path = proj / "assets3d_used.json"
    credits_path.write_text(json.dumps(used_records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    manifest = {
        "schema": "omni3d-chiaki-bridge/v1",
        "direction": "omni3d_to_chiaki",
        "shot_id": safe_shot,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fps": fps,
        "retime_sine": retime_sine,
        "plate_dir": str(plate_out),
        "png_count": len(exported_pngs),
        "exr_count": len(exported_exrs),
        "glb": {
            "path": exported_glb,
            "up_axis": "Y",
            "tone_mapping": "NoToneMapping",
            "color_space": "SRGBColorSpace",
            "three_kit_compatible": True,
        },
        "audio": {
            "path": exported_wav,
            "sample_rate": 48000,
            "target_lufs": -14.0,
        },
        "credits_json": str(credits_path),
    }
    manifest_path = plate_out / "bridge_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "manifest_path": str(manifest_path),
        "credits_path": str(credits_path),
        "plate_dir": str(plate_out),
        "png_count": len(exported_pngs),
        "exr_count": len(exported_exrs),
        "glb_path": exported_glb,
        "wav_path": exported_wav,
    }


def import_from_chiaki(
    out_spec_path: str | Path,
    *,
    cutout_pngs: list[str | Path] | None = None,
    depth_maps: list[str | Path] | None = None,
    cues_csv: str | Path | None = None,
    grade_matched_exr: bool = False,
    contact_sink_m: float = 0.03,
) -> dict[str, Any]:
    """Import /chiaki RGBA cutouts, 16-bit depth maps, and cues.csv into an Omni3D scene spec."""
    sink = max(0.02, min(0.04, float(contact_sink_m)))
    cards: list[dict[str, Any]] = []
    depth_list = [Path(d).expanduser().resolve() for d in (depth_maps or [])]

    for idx, cpath in enumerate(cutout_pngs or []):
        cp = Path(cpath).expanduser().resolve()
        if not cp.is_file():
            raise FileNotFoundError(f"Cutout PNG not found: {cp}")
        depth_p = depth_list[idx] if idx < len(depth_list) else None
        cards.append(
            {
                "id": f"chiaki_card_{idx + 1:02d}",
                "type": "emissive_card",
                "texture_rgba": str(cp),
                "depth_map_16bit": str(depth_p) if (depth_p and depth_p.is_file()) else None,
                "contact_shadow": True,
                "ground_sink_m": sink,
                "position": [round((idx - 0.5 * max(0, len(cutout_pngs or []) - 1)) * 1.4, 3), 0.0, -sink],
                "height_m": 1.7,
                "emission_strength": 1.0,
            }
        )

    cues: list[dict[str, Any]] = []
    if cues_csv:
        csv_p = Path(cues_csv).expanduser().resolve()
        if not csv_p.is_file():
            raise FileNotFoundError(f"cues.csv not found: {csv_p}")
        with csv_p.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                cues.append({k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k})

    spec = {
        "schema": "omni3d-scene-spec/v1",
        "source": "chiaki_bridge_import",
        "domain": "D5",
        "delivery_mode": "film",
        "color_management": {
            "view_transform": "AgX" if grade_matched_exr else "Standard",
            "grade_matched_exr": bool(grade_matched_exr),
        },
        "chiaki_cards": cards,
        "cues": cues,
        "spatial_constraints": [
            {"subject": card["id"], "relation": "stands_on", "target": "ground_plane", "sink_m": sink}
            for card in cards
        ],
    }

    out_p = Path(out_spec_path).expanduser().resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "spec_path": str(out_p),
        "card_count": len(cards),
        "cue_count": len(cues),
        "view_transform": spec["color_management"]["view_transform"],
        "ground_sink_m": sink,
    }
