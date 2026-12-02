"""D1 Cinema Spec Builder: Hard-Surface, Luxury Product CGI & Mecha.

Produces a deterministic, physically calibrated Blender/OpenPBR scene specification
featuring dark studio luxury mechanical wristwatch exploded/reassembled macro
cinematography (or adapted hard-surface product CGI) with:
  - Brushed Grade-5 anodized titanium case & bezel
  - Synthetic ruby jewel bearings & machined brass escapement gears
  - Domed sapphire crystal with physical dispersion (IOR 1.77, Abbe 72)
  - Gradient studio softboxes, black velvet negative fill, and Light Linking
  - Damped ARRI Signature Macro orbit & vertical reveal choreography
"""

from __future__ import annotations

import hashlib
import math
from typing import Any


def _tier_render_settings(tier: str, resolution: tuple[int, int] | None) -> dict[str, Any]:
    norm = (tier or "pro").strip().lower()
    if norm == "lite":
        res = list(resolution or (1280, 720))
        return {
            "engine": "cycles",
            "samples": 32,
            "adaptive_threshold": 0.03,
            "max_bounces": 8,
            "glossy_bounces": 4,
            "transmission_bounces": 8,
            "resolution": res,
            "output_format": "PNG",
            "exr_codec": "ZIP",
            "aovs": ["Beauty", "Depth", "Normal"],
        }
    if norm == "ultra":
        res = list(resolution or (2560, 1440))
        return {
            "engine": "cycles",
            "samples": 256,
            "adaptive_threshold": 0.008,
            "max_bounces": 12,
            "glossy_bounces": 8,
            "transmission_bounces": 12,
            "resolution": res,
            "output_format": "OPEN_EXR_MULTILAYER",
            "exr_codec": "DWAA",
            "aovs": [
                "Beauty",
                "DiffDir",
                "DiffInd",
                "GlossDir",
                "GlossInd",
                "TransDir",
                "Emit",
                "Depth",
                "Normal",
                "CryptoObject",
            ],
        }
    # Default: Pro
    res = list(resolution or (1920, 1080))
    return {
        "engine": "cycles",
        "samples": 96,
        "adaptive_threshold": 0.015,
        "max_bounces": 10,
        "glossy_bounces": 6,
        "transmission_bounces": 10,
        "resolution": res,
        "output_format": "PNG",
        "exr_codec": "ZIP",
        "aovs": ["Beauty", "GlossDir", "TransDir", "Depth", "Normal"],
    }


def _detect_subject_archetype(prompt: str) -> str:
    low = (prompt or "").lower()
    if any(k in low for k in ("mecha", "robot", "机甲", "高达", "外骨骼")):
        return "precision_mecha_bust"
    if any(k in low for k in ("camera", "lens", "相机", "镜头")):
        return "cinema_camera_macro"
    if any(k in low for k in ("car", "supercar", "跑车", "汽车", "超跑")):
        return "studio_automotive_hero"
    return "luxury_mechanical_watch"


def build_d1_hard_surface_spec(
    prompt: str,
    *,
    mode: str = "film",
    tier: str = "pro",
    duration_s: float = 12.0,
    fps: int = 24,
    resolution: tuple[int, int] | None = None,
    director_gate: bool = False,
    project_id: str = "",
) -> dict[str, Any]:
    """Build a complete D1 Hard-Surface / Product CGI scene specification."""
    fps = max(12, int(fps))
    duration_s = max(2.0, float(duration_s))
    total_frames = max(24, int(round(duration_s * fps)))
    frame_start = 1
    frame_end = total_frames
    seed = int(hashlib.sha256(f"D1:{prompt}".encode("utf-8")).hexdigest()[:8], 16) % 100000
    archetype = _detect_subject_archetype(prompt)
    render_cfg = _tier_render_settings(tier, resolution)

    # Key editorial timing fractions for exploded -> macro inspect -> reassembly lock
    f_explode_start = max(frame_start + 4, int(round(total_frames * 0.12)))
    f_explode_peak = max(f_explode_start + 8, int(round(total_frames * 0.42)))
    f_inspect_end = max(f_explode_peak + 8, int(round(total_frames * 0.68)))
    f_reassemble_lock = max(f_inspect_end + 8, int(round(total_frames * 0.88)))

    # 1:10 scale-up watch (or real-world macro 0.044 m case diameter with macro lens)
    # Using exact real-world metric dimensions (44 mm watch diameter = 0.044 m, pedestal 0.18 m)
    # ensures authentic macro DoF (85mm f/4.0 at 0.24 m focus distance) and accurate dispersion!
    pedestal_top_z = 0.025
    case_base_z = pedestal_top_z
    case_h = 0.011
    dial_z = case_base_z + 0.0045
    gear_z = case_base_z + 0.0062
    jewel_z = case_base_z + 0.0074
    hands_z = case_base_z + 0.0086
    bezel_z = case_base_z + 0.0092
    crystal_z = case_base_z + 0.0108

    materials: list[dict[str, Any]] = [
        {
            "id": "mat_basalt_pedestal",
            "name": "DarkMatteBasalt",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.022, 0.024, 0.028, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.72,
                "Specular IOR Level": 0.35,
                "Coat Weight": 0.08,
                "Coat Roughness": 0.45,
            },
            "procedural": {
                "micro_bump_scale": 140.0,
                "micro_bump_strength": 0.06,
                "edge_wear": False,
            },
        },
        {
            "id": "mat_anodized_titanium",
            "name": "BrushedAnodizedTitanium",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.34, 0.36, 0.39, 1.0],
                "Metallic": 1.0,
                "Roughness": 0.23,
                "Anisotropic": 0.78,
                "Anisotropic Rotation": 0.25,
                "Coat Weight": 0.15,
                "Coat Roughness": 0.09,
            },
            "procedural": {
                "brushed_grain_scale": 320.0,
                "brushed_axis": "radial",
                "bevel_width_m": 0.00045,
            },
        },
        {
            "id": "mat_ceramic_bezel",
            "name": "PolishedDarkCeramic",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.035, 0.038, 0.044, 1.0],
                "Metallic": 0.15,
                "Roughness": 0.08,
                "IOR": 1.62,
                "Coat Weight": 0.85,
                "Coat Roughness": 0.03,
            },
        },
        {
            "id": "mat_guilloche_dial",
            "name": "ObsidianGuillocheDial",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.018, 0.022, 0.032, 1.0],
                "Metallic": 0.65,
                "Roughness": 0.28,
                "Anisotropic": 0.62,
                "Specular IOR Level": 0.55,
            },
            "procedural": {
                "guilloche_rings": 48,
                "micro_bump_strength": 0.04,
            },
        },
        {
            "id": "mat_brass_escapement",
            "name": "MachinedHorologyBrass",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.84, 0.64, 0.26, 1.0],
                "Metallic": 1.0,
                "Roughness": 0.17,
                "Anisotropic": 0.55,
                "Coat Weight": 0.12,
                "Coat Roughness": 0.08,
            },
            "procedural": {
                "brushed_axis": "circular",
                "brushed_grain_scale": 260.0,
            },
        },
        {
            "id": "mat_blued_steel",
            "name": "ThermalBluedSteel",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.07, 0.18, 0.52, 1.0],
                "Metallic": 1.0,
                "Roughness": 0.12,
                "Coat Weight": 0.3,
                "Coat Roughness": 0.05,
            },
        },
        {
            "id": "mat_ruby_jewel",
            "name": "SyntheticCorundumRuby",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.88, 0.04, 0.16, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.02,
                "IOR": 1.77,
                "Transmission Weight": 0.92,
                "Transmission Dispersion Scale": 0.12,
                "Transmission Dispersion Abbe Number": 72.2,
                "Coat Weight": 0.4,
                "Coat Roughness": 0.01,
            },
        },
        {
            "id": "mat_sapphire_crystal",
            "name": "SapphireDispersionCrystal",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.96, 0.98, 1.0, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.01,
                "IOR": 1.77,
                "Transmission Weight": 0.98,
                "Transmission Dispersion Scale": 0.18,
                "Transmission Dispersion Abbe Number": 72.0,
                "Thin Film Thickness": 260.0,
                "Thin Film IOR": 1.38,
                "Coat Weight": 0.25,
                "Coat Roughness": 0.01,
            },
        },
        {
            "id": "mat_rhodium_hands",
            "name": "FacetedRhodium",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.90, 0.92, 0.94, 1.0],
                "Metallic": 1.0,
                "Roughness": 0.07,
                "Emission Color": [0.55, 0.92, 1.0, 1.0],
                "Emission Strength": 0.15,
            },
        },
        {
            "id": "mat_negative_fill",
            "name": "BlackVelvetFlag",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.004, 0.004, 0.005, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.98,
                "Specular IOR Level": 0.02,
            },
        },
    ]

    objects: list[dict[str, Any]] = [
        {
            "id": "studio_cyclorama",
            "name": "Studio_Cyclorama_Dark",
            "role": "backdrop",
            "archetype": "cyclorama_plane",
            "material_id": "mat_basalt_pedestal",
            "dimensions_m": [1.6, 1.6, 0.01],
            "transform": {"location": [0.0, 0.0, -0.005], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"width": 1.6, "depth": 1.6, "curve_radius": 0.35},
            "grounded": True,
            "static": True,
        },
        {
            "id": "studio_pedestal",
            "name": "Studio_Basalt_Pedestal",
            "role": "support",
            "archetype": "beveled_cylinder",
            "material_id": "mat_basalt_pedestal",
            "dimensions_m": [0.16, 0.16, pedestal_top_z],
            "transform": {"location": [0.0, 0.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.08, "height": pedestal_top_z, "segments": 96, "bevel": 0.002},
            "grounded": True,
            "static": True,
        },
        {
            "id": "watch_case",
            "name": "Watch_Titanium_Case",
            "role": "hero_subject",
            "archetype": "watch_case",
            "material_id": "mat_anodized_titanium",
            "dimensions_m": [0.046, 0.052, case_h],
            "transform": {"location": [0.0, 0.0, case_base_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {
                "outer_radius": 0.022,
                "inner_radius": 0.0185,
                "height": case_h,
                "lug_length": 0.008,
                "crown_radius": 0.0032,
                "bevel_width": 0.0005,
                "segments": 96,
            },
            "grounded": True,
            "static": False,
            "animation": [
                {"frame": frame_start, "location_z": case_base_z, "rotation_z_deg": 0.0},
                {"frame": f_explode_peak, "location_z": case_base_z + 0.004, "rotation_z_deg": 12.0},
                {"frame": f_reassemble_lock, "location_z": case_base_z, "rotation_z_deg": 0.0},
            ],
        },
        {
            "id": "watch_dial",
            "name": "Watch_Guilloche_Dial",
            "role": "hero_part",
            "archetype": "watch_dial",
            "material_id": "mat_guilloche_dial",
            "dimensions_m": [0.036, 0.036, 0.0014],
            "transform": {"location": [0.0, 0.0, dial_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.018, "thickness": 0.0014, "index_markers": 12},
            "animation": [
                {"frame": frame_start, "location_z": dial_z},
                {"frame": f_explode_start, "location_z": dial_z},
                {"frame": f_explode_peak, "location_z": dial_z + 0.014},
                {"frame": f_inspect_end, "location_z": dial_z + 0.014},
                {"frame": f_reassemble_lock, "location_z": dial_z},
            ],
        },
        {
            "id": "escapement_gear_main",
            "name": "Escapement_Gear_Main",
            "role": "hero_part",
            "archetype": "horology_gear",
            "material_id": "mat_brass_escapement",
            "dimensions_m": [0.022, 0.022, 0.0012],
            "transform": {"location": [0.0, 0.0, gear_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"outer_radius": 0.0108, "inner_radius": 0.0032, "teeth": 36, "spokes": 5, "thickness": 0.0012},
            "animation": [
                {"frame": frame_start, "location_z": gear_z, "rotation_z_deg": 0.0},
                {"frame": f_explode_start, "location_z": gear_z, "rotation_z_deg": 24.0},
                {"frame": f_explode_peak, "location_z": gear_z + 0.026, "rotation_z_deg": 180.0},
                {"frame": f_inspect_end, "location_z": gear_z + 0.026, "rotation_z_deg": 290.0},
                {"frame": f_reassemble_lock, "location_z": gear_z, "rotation_z_deg": 360.0},
            ],
        },
        {
            "id": "escapement_gear_secondary",
            "name": "Escapement_Gear_Secondary",
            "role": "hero_part",
            "archetype": "horology_gear",
            "material_id": "mat_brass_escapement",
            "dimensions_m": [0.013, 0.013, 0.0010],
            "transform": {"location": [0.0112, 0.0064, gear_z + 0.0005], "rotation_deg": [0.0, 0.0, 10.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"outer_radius": 0.0062, "inner_radius": 0.0018, "teeth": 22, "spokes": 4, "thickness": 0.0010},
            "animation": [
                {"frame": frame_start, "location_z": gear_z + 0.0005, "rotation_z_deg": 10.0},
                {"frame": f_explode_start, "location_z": gear_z + 0.0005, "rotation_z_deg": -28.0},
                {"frame": f_explode_peak, "location_z": gear_z + 0.032, "rotation_z_deg": -270.0},
                {"frame": f_inspect_end, "location_z": gear_z + 0.032, "rotation_z_deg": -450.0},
                {"frame": f_reassemble_lock, "location_z": gear_z + 0.0005, "rotation_z_deg": -560.0},
            ],
        },
        {
            "id": "balance_wheel",
            "name": "Balance_Wheel_BluedSteel",
            "role": "hero_part",
            "archetype": "horology_gear",
            "material_id": "mat_blued_steel",
            "dimensions_m": [0.014, 0.014, 0.0010],
            "transform": {"location": [-0.0082, -0.0062, gear_z + 0.0008], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"outer_radius": 0.0068, "inner_radius": 0.0046, "teeth": 16, "spokes": 3, "thickness": 0.0010},
            "animation": [
                {"frame": frame_start, "location_z": gear_z + 0.0008, "rotation_z_deg": 0.0},
                {"frame": f_explode_peak, "location_z": gear_z + 0.036, "rotation_z_deg": 240.0},
                {"frame": f_reassemble_lock, "location_z": gear_z + 0.0008, "rotation_z_deg": 0.0},
            ],
        },
        {
            "id": "ruby_jewel_center",
            "name": "Ruby_Jewel_Center",
            "role": "hero_detail",
            "archetype": "faceted_jewel",
            "material_id": "mat_ruby_jewel",
            "dimensions_m": [0.0042, 0.0042, 0.0016],
            "transform": {"location": [0.0, 0.0, jewel_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.0021, "height": 0.0016, "facets": 16},
            "animation": [
                {"frame": frame_start, "location_z": jewel_z},
                {"frame": f_explode_start, "location_z": jewel_z},
                {"frame": f_explode_peak, "location_z": jewel_z + 0.041},
                {"frame": f_inspect_end, "location_z": jewel_z + 0.041},
                {"frame": f_reassemble_lock, "location_z": jewel_z},
            ],
        },
        {
            "id": "ruby_jewel_pivot_a",
            "name": "Ruby_Jewel_Pivot_A",
            "role": "hero_detail",
            "archetype": "faceted_jewel",
            "material_id": "mat_ruby_jewel",
            "dimensions_m": [0.0030, 0.0030, 0.0014],
            "transform": {"location": [0.0112, 0.0064, jewel_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.0015, "height": 0.0014, "facets": 12},
            "animation": [
                {"frame": frame_start, "location_z": jewel_z},
                {"frame": f_explode_peak, "location_z": jewel_z + 0.043},
                {"frame": f_reassemble_lock, "location_z": jewel_z},
            ],
        },
        {
            "id": "ruby_jewel_pivot_b",
            "name": "Ruby_Jewel_Pivot_B",
            "role": "hero_detail",
            "archetype": "faceted_jewel",
            "material_id": "mat_ruby_jewel",
            "dimensions_m": [0.0030, 0.0030, 0.0014],
            "transform": {"location": [-0.0082, -0.0062, jewel_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.0015, "height": 0.0014, "facets": 12},
            "animation": [
                {"frame": frame_start, "location_z": jewel_z},
                {"frame": f_explode_peak, "location_z": jewel_z + 0.043},
                {"frame": f_reassemble_lock, "location_z": jewel_z},
            ],
        },
        {
            "id": "watch_hands_assembly",
            "name": "Watch_Rhodium_Hands",
            "role": "hero_part",
            "archetype": "watch_hands",
            "material_id": "mat_rhodium_hands",
            "dimensions_m": [0.030, 0.030, 0.0012],
            "transform": {"location": [0.0, 0.0, hands_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"hour_len": 0.011, "minute_len": 0.0155, "second_len": 0.0165},
            "animation": [
                {"frame": frame_start, "location_z": hands_z, "rotation_z_deg": 0.0},
                {"frame": f_explode_peak, "location_z": hands_z + 0.050, "rotation_z_deg": -35.0},
                {"frame": f_reassemble_lock, "location_z": hands_z, "rotation_z_deg": -72.0},
            ],
        },
        {
            "id": "watch_bezel",
            "name": "Watch_Ceramic_Bezel",
            "role": "hero_part",
            "archetype": "beveled_ring",
            "material_id": "mat_ceramic_bezel",
            "dimensions_m": [0.044, 0.044, 0.0032],
            "transform": {"location": [0.0, 0.0, bezel_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"outer_radius": 0.0218, "inner_radius": 0.0182, "height": 0.0032, "segments": 96},
            "animation": [
                {"frame": frame_start, "location_z": bezel_z},
                {"frame": f_explode_start, "location_z": bezel_z},
                {"frame": f_explode_peak, "location_z": bezel_z + 0.058},
                {"frame": f_inspect_end, "location_z": bezel_z + 0.058},
                {"frame": f_reassemble_lock, "location_z": bezel_z},
            ],
        },
        {
            "id": "sapphire_crystal",
            "name": "Watch_Sapphire_Crystal",
            "role": "hero_optical",
            "archetype": "domed_crystal",
            "material_id": "mat_sapphire_crystal",
            "dimensions_m": [0.0364, 0.0364, 0.0035],
            "transform": {"location": [0.0, 0.0, crystal_z], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.0182, "dome_height": 0.0028, "thickness": 0.0014, "segments": 96},
            "animation": [
                {"frame": frame_start, "location_z": crystal_z},
                {"frame": f_explode_start, "location_z": crystal_z},
                {"frame": f_explode_peak, "location_z": crystal_z + 0.072},
                {"frame": f_inspect_end, "location_z": crystal_z + 0.072},
                {"frame": f_reassemble_lock, "location_z": crystal_z},
            ],
        },
        {
            "id": "negative_fill_left",
            "name": "Negative_Fill_Flag_Left",
            "role": "light_shaper",
            "archetype": "studio_flag",
            "material_id": "mat_negative_fill",
            "dimensions_m": [0.01, 0.35, 0.35],
            "transform": {"location": [-0.26, 0.04, 0.18], "rotation_deg": [0.0, 0.0, 14.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"width": 0.35, "height": 0.35},
            "grounded": False,
            "static": True,
            "camera_visible": False,
        },
        {
            "id": "negative_fill_right",
            "name": "Negative_Fill_Flag_Right",
            "role": "light_shaper",
            "archetype": "studio_flag",
            "material_id": "mat_negative_fill",
            "dimensions_m": [0.01, 0.32, 0.32],
            "transform": {"location": [0.28, -0.06, 0.16], "rotation_deg": [0.0, 0.0, -18.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"width": 0.32, "height": 0.32},
            "grounded": False,
            "static": True,
            "camera_visible": False,
        },
    ]

    spatial_graph: dict[str, Any] = {
        "coordinate_frame": {"up": "+Z", "forward": "-Y", "units": "meters"},
        "nodes": [
            {"id": obj["id"], "role": obj["role"], "grounded": bool(obj.get("grounded", False)), "static": bool(obj.get("static", False))}
            for obj in objects
        ],
        "constraints": [
            {"type": "stands_on", "subject": "studio_pedestal", "target": "studio_cyclorama", "offset_z_m": 0.0, "align_normal": True},
            {"type": "stands_on", "subject": "watch_case", "target": "studio_pedestal", "offset_z_m": 0.0, "align_normal": True},
            {"type": "face_toward", "subject": "negative_fill_left", "target": "watch_case", "axis": "+X", "up_axis": "+Z"},
            {"type": "face_toward", "subject": "negative_fill_right", "target": "watch_case", "axis": "-X", "up_axis": "+Z"},
            {"type": "beside", "subject": "negative_fill_left", "target": "studio_pedestal", "distance_m": 0.26, "direction_xy": [-1.0, 0.15], "clearance_m": 0.05},
            {"type": "beside", "subject": "negative_fill_right", "target": "studio_pedestal", "distance_m": 0.28, "direction_xy": [1.0, -0.2], "clearance_m": 0.05},
        ],
    }

    lighting: dict[str, Any] = {
        "style": "dark_studio_product_chiaroscuro",
        "world": {
            "type": "studio_gradient_dark",
            "background_color": [0.006, 0.008, 0.012],
            "strength": 0.12,
        },
        "lights": [
            {
                "id": "key_softbox_grad",
                "name": "Key_Gradient_Softbox",
                "type": "AREA",
                "shape": "RECTANGLE",
                "size_x": 0.28,
                "size_y": 0.14,
                "energy_w": 18.0,
                "color_rgb": [1.0, 0.96, 0.90],
                "temperature_k": 5400,
                "spread_deg": 65.0,
                "gradient_falloff": True,
                "location": [0.18, -0.22, 0.26],
                "target": [0.0, 0.0, case_base_z + 0.012],
            },
            {
                "id": "rim_strip_cool",
                "name": "Rim_Strip_Titanium",
                "type": "AREA",
                "shape": "RECTANGLE",
                "size_x": 0.06,
                "size_y": 0.34,
                "energy_w": 14.0,
                "color_rgb": [0.76, 0.88, 1.0],
                "temperature_k": 7400,
                "spread_deg": 48.0,
                "gradient_falloff": True,
                "location": [-0.19, 0.21, 0.19],
                "target": [0.0, 0.0, case_base_z + 0.015],
            },
            {
                "id": "macro_kicker_warm",
                "name": "Kicker_Escapement_Brass",
                "type": "AREA",
                "shape": "DISK",
                "size_x": 0.09,
                "size_y": 0.09,
                "energy_w": 8.5,
                "color_rgb": [1.0, 0.84, 0.62],
                "temperature_k": 3800,
                "spread_deg": 42.0,
                "location": [0.22, 0.16, 0.12],
                "target": [0.0, 0.0, gear_z + 0.015],
            },
            {
                "id": "jewel_sparkle_spot",
                "name": "Spot_Ruby_Sapphire_Sparkle",
                "type": "SPOT",
                "energy_w": 6.5,
                "spot_size_deg": 24.0,
                "spot_blend": 0.35,
                "color_rgb": [1.0, 0.98, 1.0],
                "temperature_k": 6000,
                "location": [-0.05, -0.18, 0.28],
                "target": [0.0, 0.0, jewel_z + 0.02],
            },
        ],
        "negative_fill": ["negative_fill_left", "negative_fill_right"],
        "light_linking": [
            {
                "light_id": "jewel_sparkle_spot",
                "mode": "INCLUDE",
                "targets": ["ruby_jewel_center", "ruby_jewel_pivot_a", "ruby_jewel_pivot_b", "sapphire_crystal", "watch_hands_assembly"],
            },
            {
                "light_id": "rim_strip_cool",
                "mode": "INCLUDE",
                "targets": ["watch_case", "watch_bezel", "sapphire_crystal", "studio_pedestal"],
            },
            {
                "light_id": "macro_kicker_warm",
                "mode": "EXCLUDE",
                "targets": ["studio_cyclorama"],
            },
        ],
    }

    camera_rig: dict[str, Any] = {
        "preset": "ARRI_ALEXA_35_SIGNATURE_MACRO_85MM",
        "sensor_width_mm": 28.0,
        "focal_length_mm": 85.0,
        "fstop": 4.0,
        "dof_enabled": True,
        "focus_target": "watch_case",
        "focus_distance_m": 0.24,
        "motion_blur_shutter": 0.5,
        "rig_type": "damped_macro_orbit",
        "easing": "cubic_ease_in_out",
        "keyframes": [
            {
                "frame": frame_start,
                "location": [0.0, -0.22, 0.13],
                "target": [0.0, 0.0, case_base_z + 0.008],
                "focal_length_mm": 85.0,
            },
            {
                "frame": f_explode_peak,
                "location": [0.16, -0.17, 0.16],
                "target": [0.0, 0.0, case_base_z + 0.036],
                "focal_length_mm": 95.0,
            },
            {
                "frame": f_inspect_end,
                "location": [-0.14, -0.15, 0.14],
                "target": [0.0, 0.0, case_base_z + 0.034],
                "focal_length_mm": 105.0,
            },
            {
                "frame": frame_end,
                "location": [0.04, -0.20, 0.145],
                "target": [0.0, 0.0, case_base_z + 0.010],
                "focal_length_mm": 85.0,
            },
        ],
    }

    # Editorial shot breakdown (3 continuous macro beats totaling total_frames)
    s1_end = f_explode_peak
    s2_end = f_inspect_end
    shots: list[dict[str, Any]] = [
        {
            "shot_id": "SH010",
            "name": "Hero_Reveal_Exploded_Lift",
            "frame_start": frame_start,
            "frame_end": s1_end,
            "duration_frames": s1_end - frame_start + 1,
            "duration_s": round((s1_end - frame_start + 1) / fps, 3),
            "camera_name": "MainCamera",
            "lens_mm": 85.0,
            "fstop": 4.0,
            "movement": "damped_orbit_lift",
            "focus_target": "watch_case",
            "description": "Low-key rim reveal on brushed titanium case as sapphire crystal, bezel, and brass escapement lift cleanly into exploded assembly.",
            "markers": [
                {"name": "BEAT_EXPLODE_START", "frame": f_explode_start, "color": "CYAN"},
                {"name": "BEAT_EXPLODE_PEAK", "frame": f_explode_peak, "color": "ORANGE"},
            ],
        },
        {
            "shot_id": "SH020",
            "name": "Macro_Escapement_Ruby_Inspection",
            "frame_start": s1_end + 1,
            "frame_end": s2_end,
            "duration_frames": s2_end - s1_end,
            "duration_s": round((s2_end - s1_end) / fps, 3),
            "camera_name": "MainCamera",
            "lens_mm": 105.0,
            "fstop": 3.5,
            "movement": "macro_arc_sweep",
            "focus_target": "escapement_gear_main",
            "description": "Tight 105mm macro sweep across meshing brass escapement teeth, synthetic ruby pivots, and sapphire dispersion caustic rim.",
            "markers": [
                {"name": "BEAT_RUBY_GLINT", "frame": int((s1_end + s2_end) / 2), "color": "RED"},
            ],
        },
        {
            "shot_id": "SH030",
            "name": "Precision_Reassembly_Lock",
            "frame_start": s2_end + 1,
            "frame_end": frame_end,
            "duration_frames": frame_end - s2_end,
            "duration_s": round((frame_end - s2_end) / fps, 3),
            "camera_name": "MainCamera",
            "lens_mm": 85.0,
            "fstop": 4.5,
            "movement": "damped_settle_hero",
            "focus_target": "watch_dial",
            "description": "Precision damped snap-reassembly back onto the dark basalt pedestal with subtle negative-fill specular sweep.",
            "markers": [
                {"name": "BEAT_REASSEMBLE_LOCK", "frame": f_reassemble_lock, "color": "GREEN"},
            ],
        },
    ]

    asset_manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "domain": "D1",
        "archetype": archetype,
        "assets": [
            {
                "asset_id": "kit_openpbr_metals",
                "name": "OpenPBR Anodized Metal & Sapphire Kit",
                "category": "material_kit",
                "source_strategy": "procedural_kit",
                "kit_blend": "assets/kits/kit_openpbr.blend",
                "license_preference": "CC0",
            },
            {
                "asset_id": "kit_studio_lighting",
                "name": "ARRI Macro Camera & Gradient Softbox Rig",
                "category": "camera_light_kit",
                "source_strategy": "procedural_kit",
                "kit_blend": "assets/kits/kit_cameras_lights.blend",
                "license_preference": "CC0",
            },
            {
                "asset_id": "hero_watch_assembly",
                "name": "Procedural Mechanical Wristwatch Assembly",
                "category": "hero_mesh",
                "source_strategy": "procedural_kit",
                "target_polycount": 48000,
                "lod_levels": ["LOD0"],
                "license_preference": "MIT",
            },
        ],
    }

    return {
        "schema_version": "1.0.0",
        "project": {
            "id": project_id or f"o3d_d1_{seed}",
            "title": "D1 Dark Studio Luxury Mechanical Watch Macro",
            "prompt": prompt,
            "domain": "D1",
            "domain_label": "Hard-Surface / Product CGI / Mecha",
            "archetype": archetype,
            "delivery_mode": mode,
            "tier": tier,
            "director_gate": bool(director_gate),
            "seed": seed,
        },
        "coordinate_system": {
            "units": "metric",
            "up_axis": "+Z",
            "forward_axis": "-Y",
            "scale_meters_per_unit": 1.0,
        },
        "color_management": {
            "display_device": "sRGB",
            "view_transform": "AgX",
            "look": "AgX - Punchy",
            "working_space": "ACEScg",
            "exposure": -0.25,
            "gamma": 1.0,
        },
        "render_profile": {
            **render_cfg,
            "fps": fps,
            "frame_start": frame_start,
            "frame_end": frame_end,
            "duration_s": round(total_frames / fps, 3),
        },
        "camera_rig": camera_rig,
        "lighting": lighting,
        "materials": materials,
        "objects": objects,
        "spatial_graph": spatial_graph,
        "shots": shots,
        "asset_manifest": asset_manifest,
        "audio_plan": {
            "target_lufs": -14.0,
            "sample_rate": 48000,
            "cues": [
                {"name": "mechanical_escapement_tick", "start_s": 0.0, "end_s": duration_s},
                {"name": "precision_pneumatic_lift", "start_s": round(f_explode_start / fps, 3)},
                {"name": "sapphire_chime_lock", "start_s": round(f_reassemble_lock / fps, 3)},
            ],
        },
        "audit_thresholds": {
            "max_floating_objects": 0,
            "max_interpenetrations": 0,
            "max_missing_textures_ff00ff": 0,
            "max_subject_occlusion_ratio": 0.25,
            "max_agx_highlight_clipping_pct": 1.5,
            "max_non_manifold_fatal": 0,
        },
        "metrics_hint": {
            "expected_hero_diagonal_m": round(math.hypot(0.046, 0.052), 4),
            "hero_subject_ids": ["watch_case", "watch_dial", "escapement_gear_main", "sapphire_crystal"],
        },
    }
