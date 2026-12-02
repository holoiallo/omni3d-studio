"""D2 Cinema Spec Builder: Environment, ArchViz & Worldbuilding.

Produces a deterministic, physically calibrated Blender/OpenPBR world specification
featuring a misty dawn ancient stone forest ruins push-in shot with:
  - Eroded valley terrain mesh with triplanar anti-tiling soil/rock/moss shading
  - Moss-covered broken temple columns, carved stone archway & weathered shrine altar
  - Instanced conifer pines and mossy boulders with distance LOD & anti-tiling variation
  - Nishita physical dawn sky + volumetric god-ray fog domain
  - Warm architectural IES lantern beacons (2700K) and smooth cinema dolly push-in
"""

from __future__ import annotations

import hashlib
from typing import Any


def _tier_render_settings(tier: str, resolution: tuple[int, int] | None) -> dict[str, Any]:
    norm = (tier or "pro").strip().lower()
    if norm == "lite":
        res = list(resolution or (1280, 720))
        return {
            "engine": "cycles",
            "samples": 32,
            "adaptive_threshold": 0.035,
            "max_bounces": 8,
            "volume_bounces": 1,
            "volume_step_rate": 2.0,
            "resolution": res,
            "output_format": "PNG",
            "exr_codec": "ZIP",
            "aovs": ["Beauty", "Mist", "Depth", "Normal"],
        }
    if norm == "ultra":
        res = list(resolution or (2560, 1440))
        return {
            "engine": "cycles",
            "samples": 192,
            "adaptive_threshold": 0.01,
            "max_bounces": 12,
            "volume_bounces": 2,
            "volume_step_rate": 0.75,
            "resolution": res,
            "output_format": "OPEN_EXR_MULTILAYER",
            "exr_codec": "DWAA",
            "aovs": [
                "Beauty",
                "DiffDir",
                "DiffInd",
                "GlossDir",
                "VolumeDir",
                "VolumeInd",
                "Mist",
                "Depth",
                "Normal",
                "CryptoObject",
            ],
        }
    # Default: Pro
    res = list(resolution or (1920, 1080))
    return {
        "engine": "cycles",
        "samples": 64,
        "adaptive_threshold": 0.02,
        "max_bounces": 10,
        "volume_bounces": 1,
        "volume_step_rate": 1.25,
        "resolution": res,
        "output_format": "PNG",
        "exr_codec": "ZIP",
        "aovs": ["Beauty", "VolumeDir", "Mist", "Depth", "Normal"],
    }


def build_d2_world_spec(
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
    """Build a complete D2 Environment / ArchViz / Worldbuilding scene specification."""
    fps = max(12, int(fps))
    duration_s = max(2.0, float(duration_s))
    total_frames = max(24, int(round(duration_s * fps)))
    frame_start = 1
    frame_end = total_frames
    seed = int(hashlib.sha256(f"D2:{prompt}".encode("utf-8")).hexdigest()[:8], 16) % 100000
    render_cfg = _tier_render_settings(tier, resolution)

    f_mid = max(frame_start + 8, int(round(total_frames * 0.50)))
    f_reveal = max(f_mid + 6, int(round(total_frames * 0.78)))

    materials: list[dict[str, Any]] = [
        {
            "id": "mat_eroded_forest_terrain",
            "name": "ErodedForestFloorAntiTile",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.11, 0.095, 0.072, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.88,
                "Specular IOR Level": 0.28,
            },
            "procedural": {
                "anti_tiling_voronoi_blend": True,
                "triplanar_world_scale": 0.35,
                "moss_slope_threshold": 0.68,
                "moss_color": [0.09, 0.17, 0.06],
                "wet_puddle_roughness": 0.14,
            },
        },
        {
            "id": "mat_ancient_mossy_stone",
            "name": "AncientCarvedStoneMoss",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.24, 0.245, 0.225, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.82,
                "Specular IOR Level": 0.32,
            },
            "procedural": {
                "anti_tiling_macro_noise": True,
                "top_face_moss_weight": 0.62,
                "moss_color": [0.08, 0.19, 0.055],
                "ao_crevice_darkening": 0.45,
                "bevel_weathering_m": 0.025,
            },
        },
        {
            "id": "mat_flagstone_plaza",
            "name": "WeatheredFlagstonePlaza",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.18, 0.185, 0.175, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.65,
                "Coat Weight": 0.18,
                "Coat Roughness": 0.22,
            },
            "procedural": {
                "anti_tiling_voronoi_blend": True,
                "moss_grout_color": [0.07, 0.15, 0.05],
                "morning_dew_coat": True,
            },
        },
        {
            "id": "mat_pine_bark",
            "name": "ConiferBarkWeathered",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.14, 0.095, 0.068, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.90,
            },
        },
        {
            "id": "mat_pine_needles",
            "name": "DawnMistPineFoliage",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [0.055, 0.125, 0.058, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.62,
                "Subsurface Weight": 0.18,
                "Subsurface Scale": 0.04,
            },
            "procedural": {
                "per_instance_hue_jitter": 0.04,
                "per_instance_value_jitter": 0.15,
            },
        },
        {
            "id": "mat_lantern_glass_warm",
            "name": "WarmIESLanternCore",
            "shader": "openpbr_principled",
            "sockets": {
                "Base Color": [1.0, 0.72, 0.36, 1.0],
                "Metallic": 0.0,
                "Roughness": 0.25,
                "Emission Color": [1.0, 0.68, 0.30, 1.0],
                "Emission Strength": 8.5,
            },
        },
        {
            "id": "mat_volumetric_dawn_fog",
            "name": "PrincipledDawnMistVolume",
            "shader": "principled_volume",
            "volume": {
                "color": [0.84, 0.88, 0.94],
                "density": 0.016,
                "anisotropy": 0.68,
                "height_falloff_z_m": 12.0,
                "noise_scale": 0.08,
                "noise_detail": 4.0,
            },
        },
    ]

    objects: list[dict[str, Any]] = [
        {
            "id": "terrain_valley",
            "name": "Terrain_Eroded_Valley",
            "role": "terrain",
            "archetype": "eroded_terrain",
            "material_id": "mat_eroded_forest_terrain",
            "dimensions_m": [90.0, 110.0, 8.5],
            "transform": {"location": [0.0, 12.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {
                "size_x": 90.0,
                "size_y": 110.0,
                "subdivisions": 96,
                "path_flat_half_width_m": 4.5,
                "ridge_height_m": 7.5,
                "erosion_seed": seed,
            },
            "grounded": True,
            "static": True,
        },
        {
            "id": "ruin_plaza_floor",
            "name": "Ruins_Flagstone_Plaza",
            "role": "support",
            "archetype": "flagstone_plaza",
            "material_id": "mat_flagstone_plaza",
            "dimensions_m": [11.0, 26.0, 0.18],
            "transform": {"location": [0.0, 6.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"width": 11.0, "length": 26.0, "thickness": 0.18, "bevel": 0.02},
            "grounded": True,
            "static": True,
        },
        {
            "id": "temple_archway_hero",
            "name": "Temple_Broken_Archway_Hero",
            "role": "hero_subject",
            "archetype": "stone_archway",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [6.8, 1.9, 6.2],
            "transform": {"location": [0.0, 14.5, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {
                "span_width": 4.4,
                "pillar_width": 1.2,
                "depth": 1.8,
                "height": 6.2,
                "broken_lintel": True,
                "moss_coverage": 0.65,
            },
            "grounded": True,
            "static": True,
        },
        {
            "id": "stone_altar_pedestal",
            "name": "Ruins_Stone_Altar_Shrine",
            "role": "hero_focal",
            "archetype": "stepped_altar",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [2.2, 2.2, 1.5],
            "transform": {"location": [0.0, 17.8, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"base_width": 2.2, "height": 1.5, "tiers": 3},
            "grounded": True,
            "static": True,
        },
        {
            "id": "temple_column_left_01",
            "name": "Temple_Column_Left_01",
            "role": "architecture",
            "archetype": "broken_fluted_column",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [1.1, 1.1, 4.8],
            "transform": {"location": [-4.2, 4.5, 0.0], "rotation_deg": [0.0, 0.0, 12.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.48, "height": 4.8, "flutes": 16, "broken_top_angle_deg": 18.0},
            "grounded": True,
            "static": True,
        },
        {
            "id": "temple_column_left_02",
            "name": "Temple_Column_Left_02",
            "role": "architecture",
            "archetype": "broken_fluted_column",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [1.1, 1.1, 3.3],
            "transform": {"location": [-4.2, 9.8, 0.0], "rotation_deg": [0.0, 0.0, -25.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.48, "height": 3.3, "flutes": 16, "broken_top_angle_deg": 28.0},
            "grounded": True,
            "static": True,
        },
        {
            "id": "temple_column_right_01",
            "name": "Temple_Column_Right_01",
            "role": "architecture",
            "archetype": "broken_fluted_column",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [1.1, 1.1, 5.1],
            "transform": {"location": [4.2, 4.5, 0.0], "rotation_deg": [0.0, 0.0, -15.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.48, "height": 5.1, "flutes": 16, "broken_top_angle_deg": 12.0},
            "grounded": True,
            "static": True,
        },
        {
            "id": "temple_column_right_02",
            "name": "Temple_Column_Right_02",
            "role": "architecture",
            "archetype": "broken_fluted_column",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [1.1, 1.1, 3.9],
            "transform": {"location": [4.2, 9.8, 0.0], "rotation_deg": [0.0, 0.0, 32.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"radius": 0.48, "height": 3.9, "flutes": 16, "broken_top_angle_deg": 22.0},
            "grounded": True,
            "static": True,
        },
        {
            "id": "lantern_beacon_left",
            "name": "Architectural_IES_Lantern_Left",
            "role": "prop_luminaire",
            "archetype": "stone_lantern",
            "material_id": "mat_ancient_mossy_stone",
            "emissive_material_id": "mat_lantern_glass_warm",
            "dimensions_m": [0.65, 0.65, 1.75],
            "transform": {"location": [-2.8, 12.2, 0.0], "rotation_deg": [0.0, 0.0, 8.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"height": 1.75, "lantern_chamber_z": 1.28},
            "grounded": True,
            "static": True,
        },
        {
            "id": "lantern_beacon_right",
            "name": "Architectural_IES_Lantern_Right",
            "role": "prop_luminaire",
            "archetype": "stone_lantern",
            "material_id": "mat_ancient_mossy_stone",
            "emissive_material_id": "mat_lantern_glass_warm",
            "dimensions_m": [0.65, 0.65, 1.75],
            "transform": {"location": [2.8, 12.2, 0.0], "rotation_deg": [0.0, 0.0, -8.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"height": 1.75, "lantern_chamber_z": 1.28},
            "grounded": True,
            "static": True,
        },
        {
            "id": "pine_forest_scatter",
            "name": "Instanced_Pine_Forest_LOD",
            "role": "foliage_scatter",
            "archetype": "instanced_pine_cluster",
            "material_id": "mat_pine_needles",
            "trunk_material_id": "mat_pine_bark",
            "dimensions_m": [70.0, 90.0, 16.0],
            "transform": {"location": [0.0, 16.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {
                "instance_count": 48 if tier != "lite" else 24,
                "min_height_m": 8.5,
                "max_height_m": 16.5,
                "corridor_clearance_x_m": 6.2,
                "seed": seed + 11,
            },
            "lod": {
                "enabled": True,
                "distances_m": {"LOD0": 22.0, "LOD1": 48.0, "LOD2": 95.0},
            },
            "grounded": True,
            "static": True,
        },
        {
            "id": "boulder_scatter",
            "name": "Instanced_Mossy_Boulders",
            "role": "prop_scatter",
            "archetype": "instanced_rock_cluster",
            "material_id": "mat_ancient_mossy_stone",
            "dimensions_m": [40.0, 50.0, 2.2],
            "transform": {"location": [0.0, 10.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {
                "instance_count": 32 if tier != "lite" else 16,
                "min_radius_m": 0.35,
                "max_radius_m": 1.25,
                "corridor_clearance_x_m": 3.4,
                "seed": seed + 29,
            },
            "lod": {
                "enabled": True,
                "distances_m": {"LOD0": 18.0, "LOD1": 40.0},
            },
            "grounded": True,
            "static": True,
        },
        {
            "id": "volumetric_mist_domain",
            "name": "Volumetric_GodRay_Mist_Domain",
            "role": "atmosphere_volume",
            "archetype": "volume_box",
            "material_id": "mat_volumetric_dawn_fog",
            "dimensions_m": [68.0, 88.0, 16.0],
            "transform": {"location": [0.0, 18.0, 8.0], "rotation_deg": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            "geometry_params": {"width": 68.0, "length": 88.0, "height": 16.0},
            "grounded": False,
            "static": True,
            "collision_exempt": True,
        },
    ]

    spatial_graph: dict[str, Any] = {
        "coordinate_frame": {"up": "+Z", "forward": "-Y", "units": "meters"},
        "nodes": [
            {
                "id": obj["id"],
                "role": obj["role"],
                "grounded": bool(obj.get("grounded", False)),
                "static": bool(obj.get("static", False)),
                "collision_exempt": bool(obj.get("collision_exempt", False)),
            }
            for obj in objects
        ],
        "constraints": [
            {"type": "stands_on", "subject": "ruin_plaza_floor", "target": "terrain_valley", "offset_z_m": -0.02, "align_normal": False},
            {"type": "stands_on", "subject": "temple_archway_hero", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "stone_altar_pedestal", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "temple_column_left_01", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "temple_column_left_02", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "temple_column_right_01", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "temple_column_right_02", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "lantern_beacon_left", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "stands_on", "subject": "lantern_beacon_right", "target": "ruin_plaza_floor", "offset_z_m": 0.0, "align_normal": False},
            {"type": "beside", "subject": "lantern_beacon_left", "target": "temple_archway_hero", "distance_m": 3.6, "direction_xy": [-0.78, -0.62], "clearance_m": 0.5},
            {"type": "beside", "subject": "lantern_beacon_right", "target": "temple_archway_hero", "distance_m": 3.6, "direction_xy": [0.78, -0.62], "clearance_m": 0.5},
            {
                "type": "scatter_around",
                "subject": "pine_forest_scatter",
                "target": "temple_archway_hero",
                "min_radius_m": 7.2,
                "max_radius_m": 42.0,
                "avoid_ids": ["ruin_plaza_floor", "temple_archway_hero", "stone_altar_pedestal"],
                "count": 48 if tier != "lite" else 24,
                "seed": seed + 11,
                "align_to_surface": False,
            },
            {
                "type": "scatter_around",
                "subject": "boulder_scatter",
                "target": "ruin_plaza_floor",
                "min_radius_m": 4.8,
                "max_radius_m": 24.0,
                "avoid_ids": ["temple_archway_hero", "lantern_beacon_left", "lantern_beacon_right"],
                "count": 32 if tier != "lite" else 16,
                "seed": seed + 29,
                "align_to_surface": True,
            },
            {"type": "face_toward", "subject": "stone_altar_pedestal", "target": "ruin_plaza_floor", "axis": "-Y", "up_axis": "+Z"},
        ],
    }

    lighting: dict[str, Any] = {
        "style": "nishita_dawn_godrays_with_ies_lanterns",
        "world": {
            "type": "nishita_sky",
            "sun_disc": True,
            "sun_size_deg": 0.545,
            "sun_intensity": 1.15,
            "sun_elevation_deg": 7.5,
            "sun_rotation_deg": 32.0,
            "altitude_m": 420.0,
            "air_density": 1.35,
            "dust_density": 1.85,
            "ozone_density": 1.25,
            "strength": 0.9,
        },
        "lights": [
            {
                "id": "ies_lantern_left",
                "name": "IES_Warm_Lantern_Left",
                "type": "POINT",
                "energy_w": 180.0,
                "radius_m": 0.14,
                "color_rgb": [1.0, 0.66, 0.30],
                "temperature_k": 2700,
                "ies_profile": "warm_architectural_lantern",
                "location": [-2.8, 12.2, 1.35],
            },
            {
                "id": "ies_lantern_right",
                "name": "IES_Warm_Lantern_Right",
                "type": "POINT",
                "energy_w": 180.0,
                "radius_m": 0.14,
                "color_rgb": [1.0, 0.66, 0.30],
                "temperature_k": 2700,
                "ies_profile": "warm_architectural_lantern",
                "location": [2.8, 12.2, 1.35],
            },
            {
                "id": "dawn_godray_rim_sun",
                "name": "Dawn_GodRay_Key_Assist",
                "type": "SUN",
                "energy_w": 2.4,
                "angle_deg": 1.2,
                "color_rgb": [1.0, 0.78, 0.56],
                "temperature_k": 3900,
                "rotation_deg": [81.5, 0.0, 32.0],
            },
        ],
        "negative_fill": [],
        "light_linking": [],
    }

    camera_rig: dict[str, Any] = {
        "preset": "ANAMORPHIC_WIDE_35MM_DOLLY_PUSHIN",
        "sensor_width_mm": 36.0,
        "focal_length_mm": 35.0,
        "fstop": 2.8,
        "dof_enabled": True,
        "focus_target": "temple_archway_hero",
        "focus_distance_m": 16.0,
        "motion_blur_shutter": 0.5,
        "rig_type": "stabilized_steadicam_pushin",
        "easing": "smooth_quintic_glide",
        "keyframes": [
            {
                "frame": frame_start,
                "location": [0.0, -5.5, 1.9],
                "target": [0.0, 14.5, 2.6],
                "focal_length_mm": 32.0,
            },
            {
                "frame": f_mid,
                "location": [0.25, 2.5, 1.85],
                "target": [0.0, 15.0, 2.5],
                "focal_length_mm": 35.0,
            },
            {
                "frame": f_reveal,
                "location": [0.0, 7.8, 2.1],
                "target": [0.0, 16.5, 2.3],
                "focal_length_mm": 38.0,
            },
            {
                "frame": frame_end,
                "location": [-0.15, 10.6, 2.35],
                "target": [0.0, 17.8, 1.8],
                "focal_length_mm": 40.0,
            },
        ],
    }

    shots: list[dict[str, Any]] = [
        {
            "shot_id": "SH010",
            "name": "Misty_Forest_Approach_PushIn",
            "frame_start": frame_start,
            "frame_end": f_mid,
            "duration_frames": f_mid - frame_start + 1,
            "duration_s": round((f_mid - frame_start + 1) / fps, 3),
            "camera_name": "MainCamera",
            "lens_mm": 32.0,
            "fstop": 2.8,
            "movement": "slow_dolly_pushin",
            "focus_target": "temple_archway_hero",
            "description": "Low stabilized push-in along the moss-cracked flagstone corridor between broken temple columns as dawn god rays pierce the pine canopy.",
            "markers": [
                {"name": "BEAT_GODRAY_BREACH", "frame": max(frame_start + 4, int(f_mid * 0.45)), "color": "YELLOW"},
            ],
        },
        {
            "shot_id": "SH020",
            "name": "Archway_Lantern_Sanctum_Reveal",
            "frame_start": f_mid + 1,
            "frame_end": frame_end,
            "duration_frames": frame_end - f_mid,
            "duration_s": round((frame_end - f_mid) / fps, 3),
            "camera_name": "MainCamera",
            "lens_mm": 38.0,
            "fstop": 2.8,
            "movement": "glide_crane_rise",
            "focus_target": "stone_altar_pedestal",
            "description": "Continuous glide past warm 2700K IES stone lanterns framing the broken archway and mossy central shrine altar.",
            "markers": [
                {"name": "BEAT_LANTERN_PASS", "frame": f_reveal, "color": "ORANGE"},
            ],
        },
    ]

    asset_manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "domain": "D2",
        "archetype": "misty_dawn_forest_ruins",
        "assets": [
            {
                "asset_id": "kit_geonodes_scatter",
                "name": "Geometry Nodes Pine & Boulder Distance-LOD Scatter Kit",
                "category": "geonodes_kit",
                "source_strategy": "procedural_kit",
                "kit_blend": "assets/kits/kit_geonodes.blend",
                "license_preference": "CC0",
            },
            {
                "asset_id": "kit_openpbr_stone_moss",
                "name": "OpenPBR Anti-Tiling Mossy Stone & Terrain Kit",
                "category": "material_kit",
                "source_strategy": "procedural_kit",
                "kit_blend": "assets/kits/kit_openpbr.blend",
                "license_preference": "CC0",
            },
            {
                "asset_id": "ies_lantern_profiles",
                "name": "Warm Architectural Lantern IES Profiles",
                "category": "lighting_ies",
                "source_strategy": "procedural_kit",
                "kit_blend": "assets/kits/kit_cameras_lights.blend",
                "license_preference": "CC0",
            },
        ],
    }

    return {
        "schema_version": "1.0.0",
        "project": {
            "id": project_id or f"o3d_d2_{seed}",
            "title": "D2 Misty Dawn Ancient Stone Forest Ruins Push-In",
            "prompt": prompt,
            "domain": "D2",
            "domain_label": "Environment / ArchViz / Worldbuilding",
            "archetype": "misty_dawn_forest_ruins",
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
            "look": "AgX - Medium High Contrast",
            "working_space": "ACEScg",
            "exposure": 0.0,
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
                {"name": "dawn_forest_wind_ambience", "start_s": 0.0, "end_s": duration_s},
                {"name": "distant_birdsong_reverb", "start_s": round(duration_s * 0.25, 3)},
                {"name": "stone_lantern_crackle_spatial", "start_s": round(f_mid / fps, 3)},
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
            "expected_hero_diagonal_m": 9.4,
            "hero_subject_ids": ["temple_archway_hero", "stone_altar_pedestal"],
        },
    }
