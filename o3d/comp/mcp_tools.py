"""MCP tools for 32-bit Multi-Layer OpenEXR GPU Node Compositing (`o3d comp`)."""

from __future__ import annotations

import json
from typing import Any

from o3d.comp.exr_grade import (
    batch_grade_exr_sequence,
    grade_multilayer_exr,
    grade_multilayer_exr_gpu,
)


def register_mcp_tools(server: Any) -> None:
    @server.tool(
        name="o3d_comp_exr_gpu",
        description=(
            "Composite and re-light a 32-bit Multi-Layer OpenEXR 2.0 frame or sequence in Headless Blender GPU "
            "Compositor (Light Groups relighting, Cryptomatte selective grading, Volume/Specular/Emission boosts, "
            "Mist depth haze, HDR Fog Glow/Halation, Z-Defocus, OCIO AgX) without re-rendering Cycles."
        ),
    )
    def o3d_comp_exr_gpu(
        exr_path: str,
        out_path: str,
        backend: str = "gpu",
        device: str = "gpu",
        exposure_ev: float = 0.0,
        volume_boost: float = 1.0,
        specular_boost: float = 1.0,
        emission_boost: float = 1.0,
        mist_lift: float = 0.0,
        light_groups_json: str = "{}",
        crypto_matte_ids_json: str = "[]",
        crypto_exposure_ev: float = 0.0,
        glare_threshold: float = 1.15,
        glare_mix: float = -0.75,
        vignette: float = 0.0,
        aov_plate_out: str = "",
    ) -> dict[str, Any]:
        lg = json.loads(light_groups_json) if light_groups_json.strip() else None
        cids = json.loads(crypto_matte_ids_json) if crypto_matte_ids_json.strip() else []
        if backend == "numpy":
            return grade_multilayer_exr(
                exr_path,
                out_path,
                exposure_ev=exposure_ev,
                volume_boost=volume_boost,
                specular_boost=specular_boost,
                emission_boost=emission_boost,
                mist_lift=mist_lift,
                light_groups=lg,
                glare_threshold=glare_threshold,
                vignette=vignette,
                aov_plate_out=aov_plate_out.strip() or None,
            )
        return grade_multilayer_exr_gpu(
            exr_path,
            out_path,
            device=device,
            exposure_ev=exposure_ev,
            volume_boost=volume_boost,
            specular_boost=specular_boost,
            emission_boost=emission_boost,
            mist_lift=mist_lift,
            light_groups=lg,
            crypto_matte_ids=cids,
            crypto_exposure_ev=crypto_exposure_ev,
            glare_threshold=glare_threshold,
            glare_mix=glare_mix,
            vignette=vignette,
            aov_plate_out=aov_plate_out.strip() or None,
        )

    @server.tool(
        name="o3d_comp_exr_sequence",
        description=(
            "Batch-grade an entire directory of 32-bit Multi-Layer OpenEXR frames via Blender GPU Compositor "
            "(or multi-process NumPy OIIO) with Light Groups, Mist haze, Fog Glow, and optional FFmpeg MP4 mux."
        ),
    )
    def o3d_comp_exr_sequence(
        exr_dir: str,
        out_dir: str,
        backend: str = "gpu",
        exposure_ev: float = 0.0,
        volume_boost: float = 1.0,
        specular_boost: float = 1.0,
        emission_boost: float = 1.0,
        mist_lift: float = 0.0,
        light_groups_json: str = "{}",
        mp4_out: str = "",
        audio_path: str = "",
        fps: int = 24,
    ) -> dict[str, Any]:
        lg = json.loads(light_groups_json) if light_groups_json.strip() else None
        return batch_grade_exr_sequence(
            exr_dir,
            out_dir,
            backend=backend,
            exposure_ev=exposure_ev,
            volume_boost=volume_boost,
            specular_boost=specular_boost,
            emission_boost=emission_boost,
            mist_lift=mist_lift,
            light_groups=lg,
            mp4_out=mp4_out.strip() or None,
            audio_path=audio_path.strip() or None,
            fps=int(fps),
        )
