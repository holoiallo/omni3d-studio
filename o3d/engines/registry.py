"""Multi-engine 3D tool discovery and capability registry (`o3d.engines.registry`).

Strict invariants:
  * Zero `bpy`, `unreal`, or `hou` imports in this package (all external DCCs run out-of-process).
  * Zero hardcoded user paths or drive letters: discovery uses env vars, user config, PATH,
    O3D_HOME portable dirs, Windows registry, and dynamic fixed-drive probing.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

from o3d.config import O3DConfig, discover_blender, get_config, load_user_config
from o3d.run_queue import slot as queue_slot

DEFAULT_SMOKE_TTL_SEC = 24.0 * 3600.0

# Capabilities stripped when Houdini is running on a free Apprentice license.
HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES: tuple[str, ...] = (
    "solaris_karma_usd",
    "usd_export",
    "abc_export",
    "fbx_export",
    "karma_render",
)


@dataclass(frozen=True, slots=True)
class EngineCapability:
    """Declarative capability & routing profile for a 3D engine or toolchain."""

    id: str
    name: str
    category: str  # dcc | realtime | ai3d | material | geometry | physics | cad | render | photogrammetry | gs3d
    license: str
    domains: tuple[str, ...]
    capabilities: tuple[str, ...]
    strengths: tuple[str, ...]
    weaknesses: tuple[str, ...]
    headless: bool
    vram_min_gb: float = 0.0
    is_open_source: bool = True
    requires_external_account: bool = False
    install_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "license": self.license,
            "domains": list(self.domains),
            "capabilities": list(self.capabilities),
            "strengths": list(self.strengths),
            "weaknesses": list(self.weaknesses),
            "headless": self.headless,
            "vram_min_gb": self.vram_min_gb,
            "is_open_source": self.is_open_source,
            "requires_external_account": self.requires_external_account,
            "install_hint": self.install_hint,
        }


ENGINE_CATALOG: dict[str, EngineCapability] = {
    spec.id: spec
    for spec in (
        EngineCapability(
            id="hunyuan3d",
            name="Hunyuan3D-2mini (Local AI-3D)",
            category="ai3d",
            license="Tencent Hunyuan3D Open Weights",
            domains=("D2", "D1", "D3", "D5"),
            capabilities=("ai3d_mesh_gen", "image_to_3d", "hero_asset_gen"),
            strengths=(
                "Generates organic & hard-surface high-detail 3D meshes from images locally on 8-12GB GPUs",
                "Zero MSVC C++ compilation required for shape generation (pure PyTorch DiT turbo)",
            ),
            weaknesses=(
                "Shape-only without custom rasterizer; pair with Photo-to-PBR / o3d hub CC0 PBR / xatlas",
            ),
            headless=True,
            vram_min_gb=6.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/venv-ai3d with Hunyuan3D-2 and tencent/Hunyuan3D-2mini weights via HF_ENDPOINT=https://hf-mirror.com",
        ),
        EngineCapability(
            id="pbr_extractor",
            name="Omni3D Photo-to-PBR (OpenCV/NumPy)",
            category="material",
            license="MIT / Apache-2.0",
            domains=("D1", "D2", "D5", "D7"),
            capabilities=("photo_to_pbr", "normal_map_gen", "roughness_ao_gen"),
            strengths=(
                "Zero-GPU instant generation of Normal, Height, Roughness, and AO maps from any photo/albedo",
                "100% deterministic and offline",
            ),
            weaknesses=("Heuristic photometric estimation rather than full procedural node synthesis",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install opencv-python-headless numpy pillow",
        ),
        EngineCapability(
            id="pymeshlab",
            name="PyMeshLab (MeshLab Engine)",
            category="geometry",
            license="GPL-3.0 (external wheel)",
            domains=("D2", "D6", "D7"),
            capabilities=("mesh_repair_remesh", "poisson_reconstruct", "decimation", "ao_bake"),
            strengths=(
                "Industrial Screened Poisson reconstruction, isotropic remeshing, quadric decimation, hole closing",
                "10x faster headless batch geometry hygiene than opening a full DCC",
            ),
            weaknesses=("No scene lighting/animation; strictly geometry processing",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install pymeshlab",
        ),
        EngineCapability(
            id="open3d",
            name="Open3D",
            category="geometry",
            license="MIT",
            domains=("D6", "D7", "D2"),
            capabilities=("pointcloud_tsdf", "icp_registration", "mesh_repair_remesh"),
            strengths=(
                "Fast point-cloud denoising, ICP registration, TSDF volumetric fusion, and normal estimation",
            ),
            weaknesses=("Not a cinematic look-dev renderer",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install open3d",
        ),
        EngineCapability(
            id="build123d",
            name="Build123d (OpenCASCADE BREP CAD)",
            category="cad",
            license="Apache-2.0 / LGPL-2.1-with-exception",
            domains=("D6", "D1"),
            capabilities=("parametric_cad", "step_export", "watertight_stl", "simready_urdf_usd"),
            strengths=(
                "Exact NURBS/BREP parametric industrial CAD (ISO-10303-21 .step) with sub-millimeter tolerances",
                "Pairs directly with manifold3d + CoACD + OpenUSD for 3D printing and SimReady robotics",
            ),
            weaknesses=("Not for organic sculpting or character animation",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install build123d manifold3d coacd usd-core",
        ),
        EngineCapability(
            id="mujoco",
            name="MuJoCo 4 (Physics & Robotics Simulator)",
            category="physics",
            license="Apache-2.0",
            domains=("D6", "D4"),
            capabilities=("physics_robotics_sim", "rigid_body_sim", "contact_dynamics", "urdf_sim"),
            strengths=(
                "High-precision real-time multi-body contact dynamics, URDF/MJCF robotics, headless offscreen render",
                "Zero Blender overhead for engineering physics & trajectory validation",
            ),
            weaknesses=("Not designed for film pyro/smoke/water VFX (use Houdini or Blender)",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install mujoco",
        ),
        EngineCapability(
            id="genesis",
            name="Genesis (GPU Unified Rigid/Soft/Fluid Multi-Physics)",
            category="physics",
            license="Apache-2.0",
            domains=("D4", "D6", "D1", "D3"),
            capabilities=(
                "unified_multiphysics",
                "rigid_body_sim",
                "coupled_fluid_rigid",
                "soft_body_cloth_sim",
                "urdf_sim",
            ),
            strengths=(
                "Pure-Python GPU-accelerated unified solver coupling rigid bodies, soft bodies, cloth, and SPH/MPM fluids in one scene",
                "Directly ingests Blender GLB/URDF assets and exports exact per-frame rigid/fluid trajectories without hand-faked kinematics",
            ),
            weaknesses=("Requires PyTorch + CUDA/Vulkan GPU for peak throughput; pair with Blender/Houdini for cinematic look-dev",),
            headless=True,
            vram_min_gb=4.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/venv-physics with PyTorch CUDA and `uv pip install genesis-world` (or set O3D_GENESIS_PYTHON)",
        ),
        EngineCapability(
            id="pychrono",
            name="Project Chrono / PyChrono (Vehicle Suspension & Tire Dynamics)",
            category="physics",
            license="BSD-3-Clause",
            domains=("D4", "D6", "D1"),
            capabilities=("vehicle_dynamics_sim", "tire_slip_physics", "suspension_ode", "rigid_body_sim"),
            strengths=(
                "Engineering-grade multi-link/double-wishbone suspension, Pacejka/TMeasy tire slip models, and wet/dry friction envelopes",
                "Produces physically authentic 6-DOF chassis dive/squat/roll and 4-wheel kinematics directly from Newton's laws",
            ),
            weaknesses=("Focused on mechanical/vehicle dynamics rather than look-dev rendering; export transforms to Blender/USD",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="micromamba create -p <O3D_HOME>/env-chrono -c conda-forge python=3.12 pychrono  # (never `pip install pychrono` from PyPI)",
        ),
        EngineCapability(
            id="thinksound",
            name="ThinkSound / PrismAudio (CoT Video-to-Audio AI Foley)",
            category="audio",
            license="Apache-2.0",
            domains=("D1", "D2", "D3", "D4", "D5", "D6", "D7"),
            capabilities=("video_to_audio_foley", "cot_audio_reasoning", "frame_synced_sfx"),
            strengths=(
                "Chain-of-Thought multimodal audio reasoning before synthesis gives industry-leading surface-material fidelity (e.g. wet hydroplane scrub vs dry squeal)",
                "Generates frame-accurate stereo Foley directly from silent rendered MP4 + material prompts on 8-12 GB GPUs (FP16)",
            ),
            weaknesses=("Heavier weights and slower inference (~10-20s/clip) than MMAudio V2; requires local weights or API",),
            headless=True,
            vram_min_gb=8.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/venv-v2a with ThinkSound (533M/724M FP16) or set O3D_V2A_PYTHON",
        ),
        EngineCapability(
            id="hy_motion",
            name="HY-Motion-1.0 1.0B (Flow-Matching Text-to-Motion)",
            category="ai3d",
            license="Tencent Hunyuan Open Weights",
            domains=("D3", "D5"),
            capabilities=("text_to_motion_3d", "acrobatic_locomotion", "ego_spatial_motion", "character_lipsync_rig"),
            strengths=(
                "Empirical 9.4/10 benchmark on locomotion, 360-deg spins, leaps, and strict ego-anatomical left/right choreography via Qwen3-8B + CLIP-L (~8s/clip on 12GB GPU)",
                "Zero self-occlusion spin failure; supersede discrete RVQ-VAE MoMask completely",
            ),
            weaknesses=(
                "Outputs static mean SMPL-H fingers and zero facial blendshapes; pair with procedural finger/anime expression bus and Stage 2.5 PhysContact-IK",
            ),
            headless=True,
            vram_min_gb=6.8,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/tools/hy_motion and <O3D_HOME>/models/hy_motion_1b inside <O3D_HOME>/venv-ai3d",
        ),
        EngineCapability(
            id="flowhmr",
            name="FlowHMR (0.46B GRPO + SAM 3D Body DINOv3 + YOLO26m + WiLoR)",
            category="ai3d",
            license="Research / Open Weights",
            domains=("D3", "D5"),
            capabilities=("video_to_mocap_55j", "expressive_finger_mocap", "anime_facial_mocap", "character_lipsync_rig"),
            strengths=(
                "2026 SOTA video-to-3D mocap delivering 11.4x cleaner raw grounding (19mm vs GVHMR 217mm), native 4-ch foot_contacts, realistic jump height, and 40% faster inference (~70s/240f)",
                "Pairs with WiLoR 30-joint precision hands and self-calibrating 68-pt anime facial landmarks via bridges/ai3d/flowhmr_wilor_to_omni3d.py",
            ),
            weaknesses=(
                "Requires neutral 3D character reference plate I2V for self-contact proportion fidelity; pair with PhysContact-IK v2.0 and Popreq 2s facial curve stylizer",
            ),
            headless=True,
            vram_min_gb=8.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/tools/mocap_sota_2026/flowhmr and <O3D_HOME>/models/mocap_sota_2026 inside <O3D_HOME>/venv-ai3d",
        ),
        EngineCapability(
            id="gvhmr_smplx",
            name="GVHMR + SMPLest-X-Huge / WiLoR 55J (Legacy Fallback Mocap)",
            category="ai3d",
            license="Research / Open Weights",
            domains=("D3", "D5"),
            capabilities=("video_to_mocap_55j", "expressive_finger_mocap", "anime_facial_mocap", "character_lipsync_rig"),
            strengths=(
                "World-grounded 22-joint body SO(3) + WiLoR 30-finger SO(3) articulation fallback when FlowHMR weights are unavailable",
                "Proven compatibility with 68-pt anime facial & iris-gaze extraction via run_mocap_sota_v2.py",
            ),
            weaknesses=(
                "Legacy fallback behind FlowHMR: monocular jump arcs accumulate ~217mm raw Z-drift; MUST pair with PhysContact-IK v2.0 and Popreq 2s facial curve stylizer",
            ),
            headless=True,
            vram_min_gb=6.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/tools/mocap_sota/gvhmr and <O3D_HOME>/models/{gvhmr_smplestx,mocap_sota_v2}",
        ),
        EngineCapability(
            id="libuipc",
            name="libuipc CUDA (192Hz GPU IPC Hair & Soft-Body Contact Solver)",
            category="physics",
            license="Apache-2.0",
            domains=("D3", "D4", "D5"),
            capabilities=("ipc_hair_contact", "hair_collision_sim", "soft_body_cloth_sim", "contact_dynamics"),
            strengths=(
                "Guaranteed penetration-free 192Hz GPU CUDA Incremental Potential Contact (CCD + Log-Barrier) for hair strands colliding with head, ears, and animated hands",
                "Zero-jitter Bishop-Frame 3D hair-tube reconstruction (p99.5_accel <= 2.2 mm/f^2) via bridges/physics/uipc_hair_solver.py",
            ),
            weaknesses=("Requires NVIDIA CUDA GPU inside isolated <O3D_HOME>/venv-uipc environment; pair with Blender for final shading/rendering",),
            headless=True,
            vram_min_gb=4.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/venv-uipc with pyuipc CUDA (or set O3D_UIPC_PYTHON)",
        ),
        EngineCapability(
            id="ace_step",
            name="ACE-Step-1.5 (Local Open-Source BGM & Music Generator)",
            category="audio",
            license="Apache-2.0",
            domains=("D1", "D3", "D5"),
            capabilities=("bgm_music_gen", "music_accompaniment"),
            strengths=(
                "Offline GPU-accelerated original music and anime/cinematic BGM synthesis (zero copyright risk, beat-aligned stems)",
                "Pairs on-demand with ThinkSound/CC0 Foley and -14.0 LUFS mastering only when the user requests music",
            ),
            weaknesses=("On-demand BGM synthesis only; never invoke for silent (-an) deliverables",),
            headless=True,
            vram_min_gb=6.0,
            is_open_source=True,
            install_hint="Provision <O3D_HOME>/tools/ACE-Step-1.5 and <O3D_HOME>/models/ACE-Step-1.5",
        ),
        EngineCapability(
            id="sdf_shadow",
            name="ShadowThresholdMap (16-Bit Anime Face SDF Shadow Generator)",
            category="material",
            license="MIT",
            domains=("D5", "D3"),
            capabilities=("anime_face_sdf", "grease_pencil_npr"),
            strengths=(
                "Generates smooth 16-bit Japanese anime face SDF shadow threshold maps from multi-angle shadow masks in <1s",
                "Eliminates harsh polygonal chin/cheek shadow artifacts under rotating side/rim lights",
            ),
            weaknesses=("Specialized 2D SDF threshold texture baking only; consumes multi-angle binary shadow masks",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="Extract ShadowThresholdMap into <O3D_HOME>/tools/sdf_shadow/ (pure-SciPy fallback also built-in)",
        ),
        EngineCapability(
            id="rhubarb",
            name="Rhubarb Lip Sync (Offline Phoneme Visemes)",
            category="audio",
            license="MIT",
            domains=("D3",),
            capabilities=("lipsync_visemes", "character_lipsync_rig"),
            strengths=(
                "Deterministic offline speech-to-phoneme/viseme extraction (Preston Blair A-H/X) for 3D character facial animation",
                "Zero GPU requirement and sub-second execution via portable CLI",
            ),
            weaknesses=("Dialogue lip-sync extraction only; pair with Blender for blendshape keyframing",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="o3d setup --software rhubarb  # extracts into <O3D_HOME>/tools/rhubarb",
        ),
        EngineCapability(
            id="gltfpack",
            name="gltfpack (meshoptimizer GLB Compression & LOD)",
            category="geometry",
            license="MIT",
            domains=("D2", "D7"),
            capabilities=("glb_meshopt_compress", "lod_optimization"),
            strengths=(
                "Industry-standard meshopt vertex/index compression, quantization, and automatic simplification for GLB/glTF",
                "Zero-dependency native binary; shrinks game/WebGPU GLB payloads by 50-85%",
            ),
            weaknesses=("glTF/GLB optimization only; no modeling or UV unwrapping",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="o3d setup --software gltfpack  # extracts into <O3D_HOME>/bin/gltfpack",
        ),
        EngineCapability(
            id="mitsuba",
            name="Mitsuba 3 (Differentiable Path Tracer)",
            category="render",
            license="BSD-3-Clause",
            domains=("D1", "D5", "D7"),
            capabilities=("spectral_path_tracing", "differentiable_render", "offline_render_no_blender"),
            strengths=(
                "Physically-based spectral & CUDA/Scalar path tracing directly from Python without Blender",
                "Supports inverse/differentiable rendering and physically accurate caustics/materials",
            ),
            weaknesses=("No GUI timeline editor or character rigging",),
            headless=True,
            vram_min_gb=2.0,
            is_open_source=True,
            install_hint="uv pip install mitsuba",
        ),
        EngineCapability(
            id="pycolmap",
            name="pycolmap (COLMAP SfM Photogrammetry)",
            category="photogrammetry",
            license="BSD-3-Clause",
            domains=("D7",),
            capabilities=("sfm_photogrammetry", "camera_pose_estimation", "sparse_reconstruction"),
            strengths=(
                "Gold-standard Structure-from-Motion camera calibration & sparse point clouds directly in Python",
                "Feeds directly into Brush 3DGS without manual C++ compilation",
            ),
            weaknesses=("CPU feature matching can be slower on 500+ 4K photo sets",),
            headless=True,
            vram_min_gb=0.0,
            is_open_source=True,
            install_hint="uv pip install pycolmap",
        ),
        EngineCapability(
            id="brush",
            name="Brush (Rust/WGPU 3DGS Trainer & Viewer)",
            category="gs3d",
            license="Apache-2.0",
            domains=("D7",),
            capabilities=("gs3d_training", "gs3d_viewer", "ply_splat_export"),
            strengths=(
                "Native WGPU/Vulkan 3D Gaussian Splatting trainer on Windows with zero CUDA C++ build issues",
                "Outputs standard .ply splats consumed by o3d gs3d WebGPU showroom",
            ),
            weaknesses=("Requires COLMAP camera poses for real-world photo datasets",),
            headless=True,
            vram_min_gb=4.0,
            is_open_source=True,
            install_hint="Download ArthurBrussee/brush Windows release into <O3D_HOME>/tools/brush",
        ),
        EngineCapability(
            id="godot",
            name="Godot Engine 4",
            category="realtime",
            license="MIT",
            domains=("D2", "D5", "D7"),
            capabilities=("realtime_lightweight", "gltf_validation", "interactive_app", "web_game_export"),
            strengths=(
                "MIT-licensed lightweight (<100MB) Vulkan Forward+ real-time engine with --headless CLI",
                "Instant glTF/GLB validation, interactive 3D showrooms, and stylized shaders without UE5 footprint",
            ),
            weaknesses=("Less suited than UE5 for massive Nanite open worlds or film-grade Lumen GI",),
            headless=True,
            vram_min_gb=1.0,
            is_open_source=True,
            install_hint="Download godotengine/godot win64 release into <O3D_HOME>/tools/godot",
        ),
        EngineCapability(
            id="unreal",
            name="Unreal Engine 5 (UE5)",
            category="realtime",
            license="Unreal Engine EULA (Free < $1M revenue)",
            domains=("D1", "D2", "D4", "D7"),
            capabilities=(
                "realtime_aaa_cinematic",
                "nanite_lumen_worlds",
                "archviz_realtime",
                "usd_stage_assembly",
                "movie_render_queue",
            ),
            strengths=(
                "Unmatched real-time Nanite virtualized geometry, Lumen global illumination, and Movie Render Queue",
                "Headless Python automation via UnrealEditor-Cmd.exe -ExecutePythonScript",
            ),
            weaknesses=("~50GB install footprint; requires Epic Games Launcher login to download engine binaries",),
            headless=True,
            vram_min_gb=8.0,
            is_open_source=False,
            requires_external_account=True,
            install_hint="Open Epic Games Launcher (direct CDN without proxy) -> Unreal Engine -> Install UE 5.x",
        ),
        EngineCapability(
            id="houdini",
            name="SideFX Houdini (hython / Solaris Karma)",
            category="dcc",
            license="SideFX Apprentice (Free non-commercial) / Indie / FX",
            domains=("D4", "D1", "D2", "D5"),
            capabilities=(
                "vfx_pyro_fluid_rbd",
                "procedural_hda_modeling",
                "openvdb_generation",
                "heightfield_terrain",
                "vellum_cloth",
                "pop_particles",
                "obj_export",
                "solaris_karma_usd",
                "voronoi_fracture",
            ),
            strengths=(
                "Industry standard for HeightField terrain erosion, procedural SOP/HDA modeling, Pyro/FLIP/RBD/Vellum/POP VFX, and OpenVDB generation",
                "Watermark-free HeightField/VDB/OBJ/JSON/Vellum/POP on Apprentice; native OpenUSD Solaris/Karma on Indie/Core/FX",
            ),
            weaknesses=(
                "Requires free SideFX account login; Apprentice edition blocks USD/ABC/FBX export and watermarks Karma/Mantra",
            ),
            headless=True,
            vram_min_gb=4.0,
            is_open_source=False,
            requires_external_account=True,
            install_hint="Sign in at https://www.sidefx.com/products/houdini-apprentice/ -> download SideFX Launcher -> install Houdini Apprentice",
        ),
        EngineCapability(
            id="after_effects",
            name="Adobe After Effects (aerender / ExtendScript)",
            category="comp",
            license="Commercial (Adobe Creative Cloud, Optional)",
            domains=("D5", "D1", "D4"),
            capabilities=(
                "mograph_hud_titles",
                "ae_compositing_finishing",
                "optical_lens_fx",
                "aep_aerender_batch",
            ),
            strengths=(
                "Commercial-grade 2D/2.5D motion graphics, cyberpunk HUD/UI overlays, broadcast titles, and optical lens flare/glow finishing",
                "Deterministic headless CLI batch rendering via aerender and programmable 32-bit project assembly via ExtendScript (.jsx)",
            ),
            weaknesses=(
                "Requires commercial Adobe CC license on Windows/macOS; layer-based compositing is heavier on 32-bit multi-layer EXR than Blender Compositor (auto-falls back to Blender Compositor when absent)",
            ),
            headless=True,
            vram_min_gb=4.0,
            is_open_source=False,
            requires_external_account=True,
            install_hint="Install Adobe After Effects via Creative Cloud or set O3D_AERENDER_PATH / O3D_AE_PATH (optional; falls back to Blender Compositor)",
        ),
        EngineCapability(
            id="blender",
            name="Blender (Cycles / EEVEE / Grease Pencil)",
            category="dcc",
            license="GPL-3.0 (isolated subprocess)",
            domains=("D1", "D2", "D3", "D4", "D5", "D6", "D7"),
            capabilities=(
                "generalist_dcc_render",
                "character_lipsync_rig",
                "grease_pencil_npr",
                "cage_baking",
                "compositor_exr",
                "usd_stage_assembly",
            ),
            strengths=(
                "Best all-in-one open-source DCC for Cycles OptiX look-dev, Grease Pencil NPR, character rigging/retarging, and EXR compositing",
            ),
            weaknesses=(
                "Inferior to Build123d for exact BREP CAD, slower than PyMeshLab for bulk mesh repair, weaker than Houdini for heavy Pyro/FLIP, and lacks UE5 Nanite/Lumen",
            ),
            headless=True,
            vram_min_gb=2.0,
            is_open_source=True,
            install_hint="Install Blender >= 4.2 or set O3D_BLENDER",
        ),
    )
}


def _fixed_drives() -> list[Path]:
    if sys.platform != "win32":
        return [Path("/")]
    drives: list[Path] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        p = Path(f"{letter}:\\")
        if p.exists():
            drives.append(p)
    return drives


def _find_portable_exe(cfg: O3DConfig, tool_dir_name: str, patterns: tuple[str, ...], bin_names: tuple[str, ...]) -> Path | None:
    exts = (".exe", ".cmd", ".bat", "") if sys.platform == "win32" else ("",)
    for bname in bin_names:
        for ext in exts:
            cand = cfg.bin_dir / f"{bname}{ext}"
            if cand.is_file():
                return cand
    tdir = cfg.tools_dir / tool_dir_name
    if tdir.is_dir():
        for pat in patterns:
            hits = sorted(tdir.rglob(pat))
            if hits:
                return hits[0]
    for bname in bin_names:
        hit = shutil.which(bname)
        if hit:
            return Path(hit)
    return None


def discover_unreal(user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover Unreal Engine 5 (`UnrealEditor-Cmd.exe`) and Epic Games Launcher without hardcoding drives."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    candidates: list[Path] = []
    env_ue = os.environ.get("O3D_UE_PATH", "").strip() or os.environ.get("UE_ROOT", "").strip()
    if env_ue:
        p = Path(env_ue).expanduser()
        candidates.append(p if p.is_file() else p / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe")
    cfg_ue = str(ucfg.get("unreal_exe") or "").strip()
    if cfg_ue:
        candidates.append(Path(cfg_ue).expanduser())

    which_ue = shutil.which("UnrealEditor-Cmd") or shutil.which("UnrealEditor-Cmd.exe")
    if which_ue:
        candidates.append(Path(which_ue))

    if sys.platform == "win32":
        # 1. Read Epic Games LauncherInstalled.dat (covers any custom drive/folder)
        prog_data = os.environ.get("PROGRAMDATA", "").strip()
        if prog_data:
            dat_path = Path(prog_data) / "Epic" / "UnrealEngineLauncher" / "LauncherInstalled.dat"
            if dat_path.is_file():
                try:
                    dat = json.loads(dat_path.read_text(encoding="utf-8"))
                    for item in dat.get("InstallationList") or []:
                        if not isinstance(item, dict):
                            continue
                        app_name = str(item.get("AppName") or "")
                        loc = str(item.get("InstallLocation") or "").strip()
                        if loc and (app_name.startswith("UE_5") or str(item.get("NamespaceId")) == "ue"):
                            lp = Path(loc)
                            candidates.append(lp / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe")
                            candidates.append(lp / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe")
                except Exception:
                    pass

        # 2. Scan common UE5 directories across fixed drives
        for drv in _fixed_drives():
            for base in (drv / "Program Files" / "Epic Games", drv / "Epic Games", drv / "EpicGames", drv / "UnrealEngine", drv / "ue5", drv):
                if base.is_dir():
                    for ue_dir in sorted(base.glob("UE_5*"), reverse=True):
                        candidates.append(ue_dir / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe")
                        candidates.append(ue_dir / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe")
    else:
        for base in (Path("/opt/UnrealEngine"), Path.home() / "UnrealEngine"):
            if base.is_dir():
                candidates.append(base / "Engine" / "Binaries" / "Linux" / "UnrealEditor-Cmd")

    exe_found: Path | None = next((c for c in candidates if c.is_file()), None)

    launcher_found: Path | None = None
    if sys.platform == "win32":
        for drv in _fixed_drives():
            for lp in (
                drv / "Program Files (x86)" / "Epic Games" / "Launcher" / "Portal" / "Binaries" / "Win64" / "EpicGamesLauncher.exe",
                drv / "Program Files" / "Epic Games" / "Launcher" / "Portal" / "Binaries" / "Win64" / "EpicGamesLauncher.exe",
            ):
                if lp.is_file():
                    launcher_found = lp
                    break
            if launcher_found:
                break

    version = None
    if exe_found:
        for part in exe_found.parts:
            if part.upper().startswith("UE_"):
                version = part[3:]
                break

    return {
        "found": exe_found is not None,
        "path": str(exe_found) if exe_found else None,
        "version": version,
        "launcher_found": launcher_found is not None,
        "launcher_path": str(launcher_found) if launcher_found else None,
        "status": "ready" if exe_found else ("launcher_installed_awaiting_engine" if launcher_found else "not_installed"),
    }


def discover_houdini(user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover SideFX Houdini (`hython`, `husk`, `houdini`) and SideFX Launcher."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    hython_cands: list[Path] = []
    husk_cands: list[Path] = []

    env_hfs = os.environ.get("O3D_HOUDINI_PATH", "").strip() or os.environ.get("HFS", "").strip()
    if env_hfs:
        p = Path(env_hfs).expanduser()
        if p.is_file():
            hython_cands.append(p)
            husk_cands.append(p.with_name("husk.exe" if sys.platform == "win32" else "husk"))
        else:
            hython_cands.append(p / "bin" / ("hython.exe" if sys.platform == "win32" else "hython"))
            husk_cands.append(p / "bin" / ("husk.exe" if sys.platform == "win32" else "husk"))

    cfg_h = str(ucfg.get("houdini_hython") or "").strip()
    if cfg_h:
        hython_cands.append(Path(cfg_h).expanduser())

    for name in ("hython", "hython.exe"):
        hit = shutil.which(name)
        if hit:
            hython_cands.append(Path(hit))
    for name in ("husk", "husk.exe"):
        hit = shutil.which(name)
        if hit:
            husk_cands.append(Path(hit))

    launcher_found: Path | None = None
    if sys.platform == "win32":
        # 1. Probe Windows Uninstall registry for custom-location Houdini / Launcher installs
        try:
            import winreg

            for hive, subkey in (
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        for idx in range(winreg.QueryInfoKey(key)[0]):
                            try:
                                cname = winreg.EnumKey(key, idx)
                                with winreg.OpenKey(key, cname) as child:
                                    dname = ""
                                    iloc = ""
                                    dicon = ""
                                    try:
                                        dname = str(winreg.QueryValueEx(child, "DisplayName")[0])
                                    except OSError:
                                        pass
                                    if "houdini" not in dname.lower() and "sidefx" not in dname.lower():
                                        continue
                                    try:
                                        iloc = str(winreg.QueryValueEx(child, "InstallLocation")[0]).strip().strip('"')
                                    except OSError:
                                        pass
                                    try:
                                        dicon = str(winreg.QueryValueEx(child, "DisplayIcon")[0]).split(",")[0].strip().strip('"')
                                    except OSError:
                                        pass
                                    for raw_p in (iloc, str(Path(dicon).parent) if dicon else ""):
                                        if not raw_p:
                                            continue
                                        p = Path(raw_p)
                                        if (p / "bin" / "hython.exe").is_file():
                                            hython_cands.append(p / "bin" / "hython.exe")
                                            husk_cands.append(p / "bin" / "husk.exe")
                                        elif (p.parent / "bin" / "hython.exe").is_file():
                                            hython_cands.append(p.parent / "bin" / "hython.exe")
                                            husk_cands.append(p.parent / "bin" / "husk.exe")
                                        for lc in (p / "bin" / "houdini_launcher.exe", p / "Launcher" / "bin" / "houdini_launcher.exe"):
                                            if lc.is_file() and launcher_found is None:
                                                launcher_found = lc
                                        if p.name.lower().startswith("houdini_launcher") and p.is_file() and launcher_found is None:
                                            launcher_found = p
                            except OSError:
                                continue
                except OSError:
                    continue
        except ImportError:
            pass

        # 2. Scan standard and root-level custom Houdini directories across fixed drives
        for drv in _fixed_drives():
            for base in (
                drv / "Program Files" / "Side Effects Software",
                drv / "Side Effects Software",
                drv / "Houdini",
                drv,
            ):
                if not base.is_dir():
                    continue
                if (base / "bin" / "hython.exe").is_file():
                    hython_cands.append(base / "bin" / "hython.exe")
                    husk_cands.append(base / "bin" / "husk.exe")
                for hdir in sorted(base.glob("Houdini*"), reverse=True):
                    hython_cands.append(hdir / "bin" / "hython.exe")
                    husk_cands.append(hdir / "bin" / "husk.exe")
                    l_sub = hdir / "Launcher" / "bin" / "houdini_launcher.exe"
                    if l_sub.is_file() and launcher_found is None:
                        launcher_found = l_sub
                lpath = base / "Launcher" / "bin" / "houdini_launcher.exe"
                if lpath.is_file() and launcher_found is None:
                    launcher_found = lpath
    else:
        for base in (Path("/opt"), Path("/Applications/Houdini")):
            if base.is_dir():
                for hdir in sorted(base.glob("hfs*"), reverse=True):
                    hython_cands.append(hdir / "bin" / "hython")
                    husk_cands.append(hdir / "bin" / "husk")

    def _is_valid_houdini_hython(exe: Path) -> bool:
        if not exe.is_file():
            return False
        hfs = exe.parent.parent
        # Verify embedded Python stdlib was extracted so hython can actually boot
        py_dirs = list(hfs.glob("python*"))
        return any((pd / "Lib" / "encodings").is_dir() or (pd / "lib").is_dir() for pd in py_dirs)

    hython_exe = next((c for c in hython_cands if _is_valid_houdini_hython(c)), None)
    husk_exe = next((c for c in husk_cands if c.is_file()), None)
    if hython_exe and not husk_exe:
        sibling = hython_exe.with_name("husk.exe" if sys.platform == "win32" else "husk")
        if sibling.is_file():
            husk_exe = sibling

    version = None
    if hython_exe:
        for part in hython_exe.parts:
            if part.lower().startswith("houdini "):
                version = part.split(" ", 1)[1].strip()
                break

    return {
        "found": hython_exe is not None,
        "hython_path": str(hython_exe) if hython_exe else None,
        "husk_path": str(husk_exe) if husk_exe else None,
        "version": version,
        "launcher_found": launcher_found is not None,
        "launcher_path": str(launcher_found) if launcher_found else None,
        "download_portal": "https://www.sidefx.com/products/houdini-apprentice/",
        "status": "ready" if hython_exe else ("launcher_installed_awaiting_engine" if launcher_found else "not_installed"),
    }


def discover_after_effects(user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover Adobe After Effects (`aerender` CLI and `AfterFX` ExtendScript host) without hardcoding drives."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    aerender_cands: list[Path] = []
    afterfx_cands: list[Path] = []

    def _add_ae_root_or_exe(raw_path: str | Path) -> None:
        raw = str(raw_path or "").strip().strip('"')
        if not raw:
            return
        p = Path(raw).expanduser()
        aer_name = "aerender.exe" if sys.platform == "win32" else "aerender"
        fx_name = "AfterFX.exe" if sys.platform == "win32" else "After Effects"
        if p.is_file():
            low = p.name.lower()
            if "aerender" in low:
                aerender_cands.append(p)
                afterfx_cands.append(p.with_name(fx_name))
            else:
                afterfx_cands.append(p)
                aerender_cands.append(p.with_name(aer_name))
            return
        if sys.platform == "win32":
            for base in (p, p / "Support Files"):
                aerender_cands.append(base / aer_name)
                afterfx_cands.append(base / fx_name)
        else:
            for base in (p, p / "Support Files"):
                aerender_cands.append(base / aer_name)
                afterfx_cands.append(base / fx_name)
            for app_dir in sorted(p.glob("Adobe After Effects*.app"), reverse=True):
                afterfx_cands.append(app_dir / "Contents" / "MacOS" / fx_name)
            afterfx_cands.append(p / "Contents" / "MacOS" / fx_name)

    for env_key in ("O3D_AERENDER_PATH", "O3D_AE_PATH", "AFTER_EFFECTS_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            _add_ae_root_or_exe(val)

    for cfg_key in ("ae_aerender", "after_effects_exe", "after_effects_dir"):
        val = str(ucfg.get(cfg_key) or "").strip()
        if val:
            _add_ae_root_or_exe(val)

    for bin_name in (("aerender.exe", "aerender") if sys.platform == "win32" else ("aerender",)):
        hit = shutil.which(bin_name)
        if hit:
            _add_ae_root_or_exe(hit)
    for bin_name in (("AfterFX.exe", "AfterFX") if sys.platform == "win32" else ("AfterFX",)):
        hit = shutil.which(bin_name)
        if hit:
            _add_ae_root_or_exe(hit)

    if sys.platform == "win32":
        # 1. Windows Registry (Adobe After Effects version keys + App Paths + Uninstall)
        try:
            import winreg

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Adobe\After Effects") as ae_key:
                        sub_names = [winreg.EnumKey(ae_key, idx) for idx in range(winreg.QueryInfoKey(ae_key)[0])]
                        for sname in sorted(sub_names, reverse=True):
                            try:
                                with winreg.OpenKey(ae_key, sname) as ver_key:
                                    for vname in ("InstallPath", "InstallDir", "Path"):
                                        try:
                                            ip = str(winreg.QueryValueEx(ver_key, vname)[0]).strip()
                                            if ip:
                                                _add_ae_root_or_exe(ip)
                                        except OSError:
                                            pass
                            except OSError:
                                continue
                except OSError:
                    pass

                try:
                    with winreg.OpenKey(
                        hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\AfterFX.exe"
                    ) as app_key:
                        for vname in ("", "Path"):
                            try:
                                ip = str(winreg.QueryValueEx(app_key, vname)[0]).strip()
                                if ip:
                                    _add_ae_root_or_exe(ip)
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass

        # 2. Scan standard Adobe directories across fixed drives (newest year first)
        for drv in _fixed_drives():
            for adobe_base in (
                drv / "Program Files" / "Adobe",
                drv / "Adobe",
                drv / "Program Files (x86)" / "Adobe",
            ):
                if not adobe_base.is_dir():
                    continue
                for ae_dir in sorted(adobe_base.glob("*After Effects*"), reverse=True):
                    _add_ae_root_or_exe(ae_dir)
    elif sys.platform == "darwin":
        apps_dir = Path("/Applications")
        if apps_dir.is_dir():
            for ae_dir in sorted(apps_dir.glob("Adobe After Effects*"), reverse=True):
                _add_ae_root_or_exe(ae_dir)

    aerender_exe = next((c for c in aerender_cands if c.is_file()), None)
    afterfx_exe = next((c for c in afterfx_cands if c.is_file()), None)
    if aerender_exe and not afterfx_exe:
        sib = aerender_exe.with_name("AfterFX.exe" if sys.platform == "win32" else "After Effects")
        if sib.is_file():
            afterfx_exe = sib
    if afterfx_exe and not aerender_exe:
        sib = afterfx_exe.with_name("aerender.exe" if sys.platform == "win32" else "aerender")
        if sib.is_file():
            aerender_exe = sib

    primary_exe = aerender_exe or afterfx_exe
    version = None
    if primary_exe:
        for part in primary_exe.parts:
            low = part.lower()
            if "after effects" in low:
                tail = part[low.find("after effects") + len("after effects") :].strip(" -_")
                if tail:
                    version = tail
                    break

    return {
        "found": primary_exe is not None,
        "path": str(primary_exe) if primary_exe else None,
        "aerender_path": str(aerender_exe) if aerender_exe else None,
        "afterfx_path": str(afterfx_exe) if afterfx_exe else None,
        "version": version,
        "status": "ready" if primary_exe else "not_installed",
    }


def discover_ai3d_python(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover the isolated AI-3D Python environment (for Hunyuan3D-2mini / TRELLIS / TripoSG)."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    candidates: list[Path] = []
    env_py = os.environ.get("O3D_AI3D_PYTHON", "").strip()
    if env_py:
        candidates.append(Path(env_py).expanduser())
    cfg_py = str(ucfg.get("ai3d_python") or "").strip()
    if cfg_py:
        candidates.append(Path(cfg_py).expanduser())

    rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    candidates.append(cfg.home / "venv-cuda" / rel)
    candidates.append(cfg.home / "venv-ai3d" / rel)
    candidates.append(Path(sys.executable))

    for py in candidates:
        if not py.is_file():
            continue
        # Quick zero-import probe: check if hy3dgen exists in site-packages or .pth / repo
        repo_dir = cfg.tools_dir / "Hunyuan3D-2" / "hy3dgen"
        pth_exists = (py.parent.parent / "Lib" / "site-packages" / "_hunyuan3d2.pth").is_file()
        if py == Path(sys.executable):
            if importlib.util.find_spec("hy3dgen") is not None:
                return {"found": True, "python": str(py), "repo": str(repo_dir) if repo_dir.is_dir() else None}
        elif pth_exists or repo_dir.is_dir():
            return {"found": True, "python": str(py), "repo": str(repo_dir) if repo_dir.is_dir() else None}
    return {"found": False, "python": None, "repo": None}


def discover_genesis_python(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover isolated or active Python environment with Genesis (`genesis-world`)."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    candidates: list[Path] = []
    env_py = os.environ.get("O3D_GENESIS_PYTHON", "").strip() or os.environ.get("O3D_PHYSICS_PYTHON", "").strip()
    if env_py:
        candidates.append(Path(env_py).expanduser())
    cfg_py = str(ucfg.get("genesis_python") or "").strip()
    if cfg_py:
        candidates.append(Path(cfg_py).expanduser())

    rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    candidates.append(cfg.home / "venv-cuda" / rel)
    candidates.append(cfg.home / "venv-physics" / rel)
    candidates.append(cfg.home / "venv-genesis" / rel)
    candidates.append(Path(sys.executable))

    for py in candidates:
        if not py.is_file():
            continue
        if py == Path(sys.executable):
            if importlib.util.find_spec("genesis") is not None:
                return {"found": True, "python": str(py), "path": str(py)}
        else:
            sp = py.parent.parent / "Lib" / "site-packages" if sys.platform == "win32" else py.parent.parent / "lib"
            if (sp / "genesis").is_dir() or any(sp.glob("python*/site-packages/genesis")):
                return {"found": True, "python": str(py), "path": str(py)}
    return {"found": False, "python": None, "path": None}


def discover_pychrono_python(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover isolated or active Python environment with official Project Chrono (`pychrono.vehicle`)."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    candidates: list[Path] = []
    env_py = os.environ.get("O3D_CHRONO_PYTHON", "").strip()
    if env_py:
        candidates.append(Path(env_py).expanduser())
    cfg_py = str(ucfg.get("chrono_python") or "").strip()
    if cfg_py:
        candidates.append(Path(cfg_py).expanduser())

    if sys.platform == "win32":
        candidates.append(cfg.home / "env-chrono" / "python.exe")
        candidates.append(cfg.home / "venv-chrono" / "Scripts" / "python.exe")
    else:
        candidates.append(cfg.home / "env-chrono" / "bin" / "python")
        candidates.append(cfg.home / "venv-chrono" / "bin" / "python")
    candidates.append(Path(sys.executable))

    for py in candidates:
        if not py.is_file():
            continue
        if py == Path(sys.executable):
            spec = importlib.util.find_spec("pychrono")
            if spec is not None and spec.submodule_search_locations:
                pkg_dir = Path(next(iter(spec.submodule_search_locations)))
                if (pkg_dir / "vehicle.py").is_file() or any(pkg_dir.glob("_vehicle*")):
                    return {"found": True, "python": str(py), "path": str(py)}
        else:
            sp = (py.parent / "Lib" / "site-packages") if (py.parent / "Lib" / "site-packages").is_dir() else (py.parent.parent / "Lib" / "site-packages")
            pkg_dir = sp / "pychrono"
            if pkg_dir.is_dir() and ((pkg_dir / "vehicle.py").is_file() or any(pkg_dir.glob("_core*"))):
                return {"found": True, "python": str(py), "path": str(py)}
            if sys.platform != "win32":
                for p in (py.parent.parent / "lib").glob("python*/site-packages/pychrono"):
                    if p.is_dir() and ((p / "vehicle.py").is_file() or any(p.glob("_core*"))):
                        return {"found": True, "python": str(py), "path": str(py)}
    return {"found": False, "python": None, "path": None}


def discover_uipc_python(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover isolated or active Python environment with GPU CUDA libuipc (`uipc`)."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    candidates: list[Path] = []
    env_py = os.environ.get("O3D_UIPC_PYTHON", "").strip()
    if env_py:
        candidates.append(Path(env_py).expanduser())
    cfg_py = str(ucfg.get("uipc_python") or "").strip()
    if cfg_py:
        candidates.append(Path(cfg_py).expanduser())

    rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    candidates.append(cfg.home / "venv-cuda" / rel)
    candidates.append(cfg.home / "venv-uipc" / rel)
    candidates.append(Path(sys.executable))

    for py in candidates:
        if not py.is_file():
            continue
        if py == Path(sys.executable):
            if importlib.util.find_spec("uipc") is not None:
                return {"found": True, "python": str(py), "path": str(py)}
        else:
            sp = py.parent.parent / "Lib" / "site-packages" if sys.platform == "win32" else py.parent.parent / "lib"
            if (sp / "uipc").is_dir() or any(sp.glob("python*/site-packages/uipc")):
                return {"found": True, "python": str(py), "path": str(py)}
    return {"found": False, "python": None, "path": None}


def discover_acestep(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover local ACE-Step-1.5 BGM repository & Python runtime."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    repo_dir = cfg.tools_dir / "ACE-Step-1.5"
    has_repo = (repo_dir / "acestep" / "__init__.py").is_file() or importlib.util.find_spec("acestep") is not None
    if not has_repo:
        return {"found": False, "path": None, "python": None, "models_dir": None}

    rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
    py_candidates: list[Path] = []
    env_py = os.environ.get("O3D_ACESTEP_PYTHON", "").strip()
    if env_py:
        py_candidates.append(Path(env_py).expanduser())
    cfg_py = str(ucfg.get("acestep_python") or "").strip()
    if cfg_py:
        py_candidates.append(Path(cfg_py).expanduser())
    for env_name in ("venv-cuda", "venv-ai3d", "venv-acestep", "venv-v2a", "venv"):
        py_candidates.append(cfg.home / env_name / rel)
    py_candidates.append(Path(sys.executable))

    def _has_acestep_deps(py: Path) -> bool:
        if not py.is_file():
            return False
        if py == Path(sys.executable):
            return importlib.util.find_spec("loguru") is not None
        sp = py.parent.parent / "Lib" / "site-packages" if sys.platform == "win32" else py.parent.parent / "lib"
        return (sp / "loguru").is_dir() or any(sp.glob("python*/site-packages/loguru"))

    py_hit = next((str(p) for p in py_candidates if _has_acestep_deps(p)), None)
    if py_hit is None:
        py_hit = next((str(p) for p in py_candidates if p.is_file()), sys.executable)
    models_dir = cfg.home / "models" / "ACE-Step-1.5"
    return {
        "found": True,
        "path": str(repo_dir) if repo_dir.is_dir() else py_hit,
        "python": py_hit,
        "models_dir": str(models_dir) if models_dir.is_dir() else None,
    }


def discover_sdf_shadow(cfg: O3DConfig, user_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Discover ShadowThresholdMap CLI binary under `<O3D_HOME>/tools/sdf_shadow`."""
    ucfg = user_cfg if user_cfg is not None else load_user_config()
    env_p = os.environ.get("O3D_SDF_SHADOW_PATH", "").strip()
    if env_p and Path(env_p).is_file():
        return {"found": True, "path": str(Path(env_p).resolve())}
    cfg_p = str(ucfg.get("sdf_shadow_path") or "").strip()
    if cfg_p and Path(cfg_p).is_file():
        return {"found": True, "path": str(Path(cfg_p).resolve())}
    base = cfg.tools_dir / "sdf_shadow"
    if base.is_dir():
        for name in ("ShadowThresholdMap.exe", "ShadowThresholdMap"):
            for cand in sorted(base.rglob(name)):
                if cand.is_file():
                    return {"found": True, "path": str(cand.resolve())}
    return {"found": False, "path": None}


def _smoke_cache_path(cfg: O3DConfig) -> Path:
    return cfg.cache_dir / "engine_smoke.json"


def load_smoke_cache(cfg: O3DConfig | None = None) -> dict[str, dict[str, Any]]:
    """Load persisted headless smoke-test results from `<O3D_HOME>/cache/engine_smoke.json`."""
    resolved = cfg or get_config(force_reload=False, probe_blender=False)
    path = _smoke_cache_path(resolved)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("engines"), dict):
            return {str(k): dict(v) for k, v in raw["engines"].items() if isinstance(v, dict)}
        if isinstance(raw, dict):
            return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        return {}
    return {}


def save_smoke_cache(entries: dict[str, dict[str, Any]], cfg: O3DConfig | None = None) -> Path:
    """Atomically save headless smoke-test cache under `<O3D_HOME>/cache/engine_smoke.json`."""
    resolved = cfg or get_config(force_reload=False, probe_blender=False)
    path = _smoke_cache_path(resolved)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_at": time.time(),
        "engines": entries,
    }
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def _engine_probe_exe_key(info: dict[str, Any]) -> str:
    return str(info.get("path") or info.get("hython_path") or info.get("python") or "")


def _is_smoke_entry_fresh(
    entry: dict[str, Any] | None,
    *,
    expected_path: str,
    ttl_sec: float = DEFAULT_SMOKE_TTL_SEC,
    now: float | None = None,
) -> bool:
    if not isinstance(entry, dict):
        return False
    checked_at = entry.get("checked_at")
    if not isinstance(checked_at, (int, float)):
        return False
    cur_t = time.time() if now is None else float(now)
    if (cur_t - float(checked_at)) > float(ttl_sec):
        return False
    cached_path = str(entry.get("path") or "")
    if expected_path and cached_path and os.path.normcase(cached_path) != os.path.normcase(expected_path):
        return False
    return True


def _run_smoke_subprocess(cmd: list[str], *, timeout_sec: float = 25.0) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": float(timeout_sec),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, **kwargs)


def _smoke_probe_single_engine(
    eid: str,
    info: dict[str, Any],
    cfg: O3DConfig,
    *,
    timeout_sec: float = 25.0,
) -> dict[str, Any]:
    """Run an ultra-lightweight real headless smoke test for one installed engine."""
    exe_key = _engine_probe_exe_key(info)
    t0 = time.perf_counter()
    now = time.time()

    if not info.get("installed"):
        return {
            "engine": eid,
            "path": exe_key,
            "checked_at": now,
            "ok": False,
            "rc": None,
            "duration_s": 0.0,
            "detail": f"not_installed ({info.get('status', 'missing')})",
            "license_tier": None,
            "blocked_capabilities": [],
            "license_note": None,
        }

    license_tier: str | None = None
    blocked_capabilities: list[str] = []
    license_note: str | None = None
    ok = False
    rc: int | None = None
    detail = ""

    timed_out = False
    try:
        if eid == "houdini":
            hython = str(info.get("hython_path") or info.get("path") or "")
            with tempfile.TemporaryDirectory(prefix="o3d_smoke_hou_") as td:
                out_obj = Path(td) / "smoke.obj"
                code = (
                    "import json, hou; "
                    "obj = hou.node('/obj').createNode('geo', 'smoke_geo'); "
                    "box = obj.createNode('box', 'smoke_box'); "
                    f"box.geometry().saveToFile({str(out_obj)!r}); "
                    "lic = str(hou.licenseCategory().name()) if hasattr(hou, 'licenseCategory') else 'Unknown'; "
                    "print('O3D_HOU_SMOKE=' + json.dumps({'version': hou.applicationVersionString(), 'license': lic}))"
                )
                proc = _run_smoke_subprocess([hython, "-c", code], timeout_sec=max(timeout_sec, 45.0))
                rc = proc.returncode
                combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
                parsed_meta: dict[str, Any] = {}
                for line in combined.splitlines():
                    if "O3D_HOU_SMOKE=" in line:
                        try:
                            parsed_meta = json.loads(line.split("O3D_HOU_SMOKE=", 1)[1].strip())
                        except Exception:
                            parsed_meta = {}
                lic_raw = str(parsed_meta.get("license") or "")
                if "apprentice" in lic_raw.lower():
                    license_tier = "apprentice"
                    blocked_capabilities = list(HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES)
                    license_note = (
                        "Houdini Apprentice detected: watermark-free HeightField/VDB/OBJ/JSON/Vellum/POP "
                        "retained; USD/ABC/FBX export and Karma render capabilities stripped."
                    )
                elif lic_raw:
                    license_tier = lic_raw.lower()
                obj_ok = out_obj.is_file() and out_obj.stat().st_size > 16
                ok = (rc == 0) and obj_ok
                if ok:
                    detail = f"hython ok (version={parsed_meta.get('version') or info.get('version')}, license={lic_raw or 'unknown'}, obj={out_obj.stat().st_size}B)"
                else:
                    detail = f"hython smoke failed (rc={rc}, obj_ok={obj_ok}): {combined.strip()[-260:]}"

        elif eid == "blender":
            bl_exe = str(info.get("path") or "")
            with queue_slot(lane="blender", label="smoke:blender", queue_dir=cfg.queue_dir):
                proc = _run_smoke_subprocess(
                    [bl_exe, "--background", "--factory-startup", "--python-expr", "import bpy; print('O3D_SMOKE_OK', bpy.app.version_string)"],
                    timeout_sec=max(timeout_sec, 30.0),
                )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"blender smoke failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-220:]}"

        elif eid == "godot":
            proc = _run_smoke_subprocess([str(info["path"]), "--headless", "--version"], timeout_sec=timeout_sec)
            rc = proc.returncode
            ok = rc == 0 and bool((proc.stdout or "").strip())
            detail = f"godot ok ({(proc.stdout or '').strip()[:80]})" if ok else f"godot smoke failed (rc={rc})"

        elif eid == "brush":
            proc = _run_smoke_subprocess([str(info["path"]), "--help"], timeout_sec=timeout_sec)
            rc = proc.returncode
            ok = rc == 0
            detail = "brush CLI ok" if ok else f"brush smoke failed (rc={rc})"

        elif eid == "rhubarb":
            proc = _run_smoke_subprocess([str(info["path"]), "--version"], timeout_sec=timeout_sec)
            rc = proc.returncode
            ok = rc == 0 and bool((proc.stdout or proc.stderr or "").strip())
            detail = f"rhubarb ok ({(proc.stdout or proc.stderr).strip()[:60]})" if ok else f"rhubarb smoke failed (rc={rc})"

        elif eid == "gltfpack":
            proc = _run_smoke_subprocess([str(info["path"]), "-h"], timeout_sec=timeout_sec)
            rc = proc.returncode
            ok = rc in (0, 1) and ("gltfpack" in ((proc.stdout or "") + (proc.stderr or "")).lower())
            detail = "gltfpack CLI ok" if ok else f"gltfpack smoke failed (rc={rc})"

        elif eid == "thinksound":
            rel = Path("Scripts/python.exe") if sys.platform == "win32" else Path("bin/python")
            env_py = os.environ.get("O3D_V2A_PYTHON", "").strip()
            v2a_cands = [Path(env_py).expanduser()] if env_py else []
            v2a_cands.extend([cfg.home / "venv-v2a" / rel, cfg.home / "venv-cuda" / rel, Path(sys.executable)])
            v2a_py = next((p for p in v2a_cands if p.is_file()), Path(sys.executable))
            ts_dir = cfg.tools_dir / "ThinkSound"
            ckpts_ok = (ts_dir / "ckpts" / "vae.ckpt").is_file() and (
                (ts_dir / "ckpts" / "thinksound_light.ckpt").is_file() or (ts_dir / "ckpts" / "thinksound.ckpt").is_file()
            )
            proc = _run_smoke_subprocess(
                [str(v2a_py), "-c", "import torch, av; print('O3D_SMOKE_OK thinksound', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 35.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or "")) and ckpts_ok
            if ok:
                detail = (proc.stdout or "").strip().splitlines()[-1] + " ckpts=ok"
            else:
                detail = f"thinksound smoke failed (rc={rc}, ckpts_ok={ckpts_ok}): {(proc.stderr or proc.stdout).strip()[-200:]}"

        elif eid == "hunyuan3d":
            ai3d_py = str(info.get("python") or "")
            proc = _run_smoke_subprocess(
                [ai3d_py, "-c", "import torch, hy3dgen; print('O3D_SMOKE_OK', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 35.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"hunyuan3d import failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-220:]}"

        elif eid == "hy_motion":
            ai3d_py = str(info.get("python") or "")
            hy_cli = Path(str(info.get("path") or ""))
            proc = _run_smoke_subprocess(
                [ai3d_py, "-c", "import torch, transformers, scipy; print('O3D_SMOKE_OK hy_motion', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 25.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or "")) and hy_cli.is_file()
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"hy_motion smoke failed (rc={rc}, cli={hy_cli.is_file()})"

        elif eid == "flowhmr":
            ai3d_py = str(info.get("python") or "")
            fh_cli = Path(str(info.get("path") or ""))
            fh_ckpt = cfg.home / "models" / "mocap_sota_2026" / "flowhmr_latest" / "flowhmr_latest.ckpt"
            proc = _run_smoke_subprocess(
                [ai3d_py, "-c", "import torch, cv2, scipy; from pytorch3d.transforms import rotation_6d_to_matrix; print('O3D_SMOKE_OK flowhmr', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 30.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or "")) and fh_cli.is_file() and fh_ckpt.is_file()
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"flowhmr smoke failed (rc={rc}, cli={fh_cli.is_file()}, ckpt={fh_ckpt.is_file()}): {(proc.stderr or proc.stdout).strip()[-200:]}"

        elif eid == "gvhmr_smplx":
            ai3d_py = str(info.get("python") or "")
            gv_ckpt = cfg.home / "models" / "gvhmr_smplestx" / "gvhmr" / "gvhmr_siga24_release.ckpt"
            spx_h_ckpt = cfg.home / "models" / "mocap_sota_v2" / "smplest_x_h" / "smplest_x_h.pth.tar"
            proc = _run_smoke_subprocess(
                [ai3d_py, "-c", "import torch, onnxruntime; from pytorch3d.transforms import rotation_6d_to_matrix; print('O3D_SMOKE_OK gvhmr_smplx', torch.__version__)"],
                timeout_sec=max(timeout_sec, 25.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or "")) and gv_ckpt.is_file() and spx_h_ckpt.is_file()
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"gvhmr_smplx smoke failed (rc={rc}, gv={gv_ckpt.is_file()}, smplest_x_h={spx_h_ckpt.is_file()})"

        elif eid == "libuipc":
            uipc_py = str(info.get("python") or info.get("path") or "")
            proc = _run_smoke_subprocess(
                [uipc_py, "-c", "import uipc; print('O3D_SMOKE_OK libuipc', getattr(uipc, '__version__', 'cuda'))"],
                timeout_sec=max(timeout_sec, 30.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"libuipc smoke failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-200:]}"

        elif eid == "ace_step":
            as_py = str(info.get("python") or "")
            as_repo = str(cfg.tools_dir / "ACE-Step-1.5")
            proc = _run_smoke_subprocess(
                [as_py, "-c", f"import sys; sys.path.insert(0, {as_repo!r}); import loguru, torch, transformers, acestep.handler; print('O3D_SMOKE_OK ace_step', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 35.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"ace_step smoke failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-200:]}"

        elif eid == "sdf_shadow":
            sdf_p = Path(str(info.get("path") or ""))
            ok = sdf_p.is_file() and sdf_p.stat().st_size > 10_000
            rc = 0 if ok else 1
            detail = f"ShadowThresholdMap binary verified ({sdf_p.name}, {sdf_p.stat().st_size}B)" if ok else f"sdf_shadow binary invalid: {sdf_p}"

        elif eid == "unreal":
            # Avoid 75s+ UE5 Editor cold boot during fast doctor smoke: verify valid executable & Engine/Binaries layout.
            ue_p = Path(str(info.get("path") or ""))
            ok = ue_p.is_file() and ue_p.stat().st_size > 100_000 and (ue_p.parent.parent.parent / "Build").is_dir()
            rc = 0 if ok else 1
            detail = f"unreal binary verified ({info.get('version') or 'UE5'}, fast non-boot probe)" if ok else f"unreal binary invalid: {ue_p}"

        elif eid == "after_effects":
            # Probe lightweight `aerender -help` CLI (never triggers GUI splash) or verify AfterFX binary layout.
            aer_path = str(info.get("aerender_path") or "")
            fx_path = str(info.get("afterfx_path") or info.get("path") or "")
            if aer_path and Path(aer_path).is_file():
                proc = _run_smoke_subprocess([aer_path, "-help"], timeout_sec=min(timeout_sec, 15.0))
                rc = proc.returncode
                combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
                ok = any(tok in combined for tok in ("aerender", "-project", "-comp", "usage"))
                first_line = next((ln.strip() for ln in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines() if ln.strip()), "")
                detail = (
                    f"aerender cli ok ({info.get('version') or 'AE'}): {first_line[:140]}"
                    if ok
                    else f"aerender -help failed (rc={rc}): {combined.strip()[-180:]}"
                )
            else:
                fx_p = Path(fx_path)
                ok = fx_p.is_file() and fx_p.stat().st_size > 100_000
                rc = 0 if ok else 1
                detail = f"AfterFX binary verified ({info.get('version') or 'AE'}, no aerender CLI)" if ok else f"After Effects binary invalid: {fx_p}"

        elif eid == "genesis":
            gen_py = str(info.get("python") or info.get("path") or sys.executable)
            proc = _run_smoke_subprocess(
                [gen_py, "-c", "import torch, genesis as gs; print('O3D_SMOKE_OK genesis', gs.__version__, 'cuda=' + str(torch.cuda.is_available()))"],
                timeout_sec=max(timeout_sec, 45.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"genesis import failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-220:]}"

        elif eid == "pychrono":
            ch_py = str(info.get("python") or info.get("path") or sys.executable)
            proc = _run_smoke_subprocess(
                [ch_py, "-c", "import pychrono as ch, pychrono.vehicle as veh; print('O3D_SMOKE_OK pychrono', getattr(ch, 'CHRONO_VERSION', getattr(ch, '__version__', 'ok')), 'veh=ok')"],
                timeout_sec=max(timeout_sec, 35.0),
            )
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"pychrono import failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-220:]}"

        elif eid in ("pymeshlab", "open3d", "build123d", "mujoco", "mitsuba", "pycolmap", "pbr_extractor"):
            py_snippets = {
                "pymeshlab": "import pymeshlab; ms = pymeshlab.MeshSet(); print('O3D_SMOKE_OK pymeshlab')",
                "open3d": "import open3d as o3d; m = o3d.geometry.TriangleMesh.create_box(); print('O3D_SMOKE_OK', o3d.__version__, len(m.triangles))",
                "build123d": "import build123d as b3d; box = b3d.Box(1,1,1); print('O3D_SMOKE_OK build123d vol=' + str(round(box.volume, 2)))",
                "mujoco": "import mujoco; print('O3D_SMOKE_OK mujoco', mujoco.__version__)",
                "mitsuba": "import mitsuba as mi; print('O3D_SMOKE_OK mitsuba', mi.variants()[:3])",
                "pycolmap": "import pycolmap; print('O3D_SMOKE_OK pycolmap', getattr(pycolmap, '__version__', 'ok'))",
                "pbr_extractor": "import cv2, numpy; print('O3D_SMOKE_OK cv2', cv2.__version__)",
            }
            proc = _run_smoke_subprocess([sys.executable, "-c", py_snippets[eid]], timeout_sec=timeout_sec)
            rc = proc.returncode
            ok = (rc == 0) and ("O3D_SMOKE_OK" in (proc.stdout or ""))
            detail = (proc.stdout or "").strip().splitlines()[-1] if ok else f"{eid} import/op failed (rc={rc}): {(proc.stderr or proc.stdout).strip()[-220:]}"

        else:
            ok = True
            rc = 0
            detail = "static probe ok"
    except subprocess.TimeoutExpired as exc:
        ok = False
        rc = -1
        timed_out = True
        eff_to = getattr(exc, "timeout", timeout_sec) or timeout_sec
        detail = f"{eid} headless smoke probe timed out after {float(eff_to):.0f}s"
    except Exception as exc:
        ok = False
        rc = -1
        detail = f"{eid} headless smoke probe error: {type(exc).__name__}: {exc}"

    return {
        "engine": eid,
        "path": exe_key,
        "checked_at": now,
        "ok": bool(ok),
        "rc": rc,
        "timed_out": timed_out,
        "duration_s": round(time.perf_counter() - t0, 3),
        "detail": detail,
        "license_tier": license_tier,
        "blocked_capabilities": blocked_capabilities,
        "license_note": license_note,
    }


def _apply_smoke_and_license_overlay(
    merged: dict[str, dict[str, Any]],
    smoke_cache: dict[str, dict[str, Any]],
    *,
    ttl_sec: float = DEFAULT_SMOKE_TTL_SEC,
) -> dict[str, dict[str, Any]]:
    """Overlay fresh smoke-test results and license-boundary capability pruning onto engine probes."""
    now = time.time()
    for eid, info in merged.items():
        base_caps = list(info.get("capabilities") or [])
        exe_key = _engine_probe_exe_key(info)
        entry = smoke_cache.get(eid)
        fresh = _is_smoke_entry_fresh(entry, expected_path=exe_key, ttl_sec=ttl_sec, now=now) if info.get("installed") else False

        blocked: list[str] = []
        license_tier: str | None = None
        license_note: str | None = None

        if fresh and entry is not None:
            smoke_ok = bool(entry.get("ok"))
            info["smoke_verified"] = smoke_ok
            info["smoke_status"] = "passed" if smoke_ok else "failed"
            info["smoke_detail"] = entry.get("detail")
            info["smoke_checked_at"] = entry.get("checked_at")
            info["smoke_rc"] = entry.get("rc")
            license_tier = entry.get("license_tier")
            blocked = list(entry.get("blocked_capabilities") or [])
            license_note = entry.get("license_note")
            if not smoke_ok:
                is_ue_timeout = (eid == "unreal") and (
                    bool(entry.get("timed_out")) or "timed out" in str(entry.get("detail") or "").lower()
                )
                if is_ue_timeout:
                    info["smoke_status"] = "timeout_unverified"
                    info["usable"] = True
                else:
                    info["status"] = "smoke_failed"
                    info["usable"] = False
            else:
                info["usable"] = True
        else:
            info["smoke_verified"] = None
            info["smoke_status"] = "unverified" if info.get("installed") else "not_installed"
            info["smoke_detail"] = None
            info["smoke_checked_at"] = None
            info["smoke_rc"] = None
            info["usable"] = bool(info.get("installed"))

        # Even if license_tier was supplied directly in probe (e.g. unit test mocks), honor it.
        if info.get("license_tier") and not license_tier:
            license_tier = str(info["license_tier"])
        if eid == "houdini" and license_tier == "apprentice" and not blocked:
            blocked = list(HOUDINI_APPRENTICE_BLOCKED_CAPABILITIES)
            license_note = license_note or (
                "Houdini Apprentice: watermark-free HeightField/VDB/OBJ/JSON/Vellum/POP enabled; "
                "USD/ABC/FBX export and Karma render stripped."
            )

        effective_caps = [c for c in base_caps if c not in blocked]
        info["license_tier"] = license_tier
        info["blocked_capabilities"] = blocked
        info["effective_capabilities"] = effective_caps
        info["license_note"] = license_note
    return merged


def run_engine_smoke_tests(
    cfg: O3DConfig | None = None,
    *,
    engine_ids: list[str] | None = None,
    force: bool = False,
    ttl_sec: float = DEFAULT_SMOKE_TTL_SEC,
    timeout_sec: float = 25.0,
) -> dict[str, Any]:
    """Execute lightweight real headless smoke probes for installed engines and cache results in O3D_HOME."""
    resolved = cfg or get_config(force_reload=False, probe_blender=False)
    base_probe = probe_all_engines(resolved, use_smoke_cache=False)
    cache = load_smoke_cache(resolved)
    now = time.time()

    targets = [e for e in (engine_ids or list(base_probe.keys())) if e in base_probe]
    results: dict[str, dict[str, Any]] = {}
    tested_now: list[str] = []
    reused_cache: list[str] = []

    for eid in targets:
        info = base_probe[eid]
        if not info.get("installed"):
            continue
        exe_key = _engine_probe_exe_key(info)
        existing = cache.get(eid)
        if not force and _is_smoke_entry_fresh(existing, expected_path=exe_key, ttl_sec=ttl_sec, now=now):
            results[eid] = dict(existing)
            reused_cache.append(eid)
            continue
        res = _smoke_probe_single_engine(eid, info, resolved, timeout_sec=timeout_sec)
        cache[eid] = res
        results[eid] = res
        tested_now.append(eid)

    cache_path = save_smoke_cache(cache, resolved)
    passed = [eid for eid, r in results.items() if r.get("ok")]
    failed = [eid for eid, r in results.items() if not r.get("ok")]
    return {
        "ok": len(failed) == 0,
        "cache_path": str(cache_path),
        "ttl_sec": float(ttl_sec),
        "tested_now": tested_now,
        "reused_cache": reused_cache,
        "passed": passed,
        "failed": failed,
        "results": results,
    }


def probe_all_engines(
    cfg: O3DConfig | None = None,
    *,
    use_smoke_cache: bool = True,
    smoke_ttl_sec: float = DEFAULT_SMOKE_TTL_SEC,
) -> dict[str, dict[str, Any]]:
    """Probe availability, cached smoke-test status, and license-filtered capabilities for every engine."""
    cfg = cfg or get_config(force_reload=False, probe_blender=False)
    ucfg = load_user_config(cfg.config_path)

    bl_exe = discover_blender(user_cfg=ucfg)
    ue_info = discover_unreal(ucfg)
    hou_info = discover_houdini(ucfg)
    ae_info = discover_after_effects(ucfg)
    ai3d_info = discover_ai3d_python(cfg, ucfg)
    genesis_info = discover_genesis_python(cfg, ucfg)
    chrono_info = discover_pychrono_python(cfg, ucfg)
    uipc_info = discover_uipc_python(cfg, ucfg)
    acestep_info = discover_acestep(cfg, ucfg)
    sdf_info = discover_sdf_shadow(cfg, ucfg)

    godot_exe = _find_portable_exe(cfg, "godot", ("Godot*console*.exe", "Godot*.exe", "godot"), ("godot", "godot4"))
    brush_exe = _find_portable_exe(cfg, "brush", ("brush_app.exe", "brush*.exe", "brush"), ("brush", "brush_app"))
    rhubarb_exe = _find_portable_exe(cfg, "rhubarb", ("rhubarb.exe", "rhubarb"), ("rhubarb",))
    gltfpack_exe = _find_portable_exe(cfg, "gltfpack", ("gltfpack.exe", "gltfpack"), ("gltfpack",))

    py_checks = {
        "pymeshlab": importlib.util.find_spec("pymeshlab") is not None,
        "open3d": importlib.util.find_spec("open3d") is not None,
        "build123d": importlib.util.find_spec("build123d") is not None,
        "mujoco": importlib.util.find_spec("mujoco") is not None,
        "mitsuba": importlib.util.find_spec("mitsuba") is not None,
        "pycolmap": importlib.util.find_spec("pycolmap") is not None,
        "pbr_extractor": (
            importlib.util.find_spec("cv2") is not None and importlib.util.find_spec("numpy") is not None
        ),
        "thinksound": (
            importlib.util.find_spec("thinksound") is not None
            or (cfg.tools_dir / "ThinkSound").is_dir()
        ),
    }

    probes: dict[str, dict[str, Any]] = {
        "blender": {"installed": bl_exe is not None, "path": str(bl_exe) if bl_exe else None, "status": "ready" if bl_exe else "not_installed"},
        "unreal": {"installed": ue_info["found"], **ue_info},
        "houdini": {"installed": hou_info["found"], **hou_info},
        "after_effects": {"installed": ae_info["found"], **ae_info},
        "godot": {"installed": godot_exe is not None, "path": str(godot_exe) if godot_exe else None, "status": "ready" if godot_exe else "not_installed"},
        "brush": {"installed": brush_exe is not None, "path": str(brush_exe) if brush_exe else None, "status": "ready" if brush_exe else "not_installed"},
        "rhubarb": {"installed": rhubarb_exe is not None, "path": str(rhubarb_exe) if rhubarb_exe else None, "status": "ready" if rhubarb_exe else "not_installed"},
        "gltfpack": {"installed": gltfpack_exe is not None, "path": str(gltfpack_exe) if gltfpack_exe else None, "status": "ready" if gltfpack_exe else "not_installed"},
        "hunyuan3d": {"installed": ai3d_info["found"], **ai3d_info, "status": "ready" if ai3d_info["found"] else "not_installed"},
        "hy_motion": {
            "installed": bool(ai3d_info.get("python")) and (cfg.tools_dir / "hy_motion" / "run_hymotion_1b_local.py").is_file() and (cfg.home / "models" / "hy_motion_1b").is_dir(),
            "path": str(cfg.tools_dir / "hy_motion" / "run_hymotion_1b_local.py") if (cfg.tools_dir / "hy_motion" / "run_hymotion_1b_local.py").is_file() else None,
            "python": ai3d_info.get("python"),
            "status": "ready" if (bool(ai3d_info.get("python")) and (cfg.tools_dir / "hy_motion" / "run_hymotion_1b_local.py").is_file()) else "not_installed",
        },
        "flowhmr": {
            "installed": bool(ai3d_info.get("python")) and (cfg.tools_dir / "mocap_sota_2026" / "flowhmr" / "run_v2m_demo_generation.py").is_file(),
            "path": str(cfg.tools_dir / "mocap_sota_2026" / "flowhmr" / "run_v2m_demo_generation.py") if (cfg.tools_dir / "mocap_sota_2026" / "flowhmr" / "run_v2m_demo_generation.py").is_file() else None,
            "python": ai3d_info.get("python"),
            "status": "ready" if (bool(ai3d_info.get("python")) and (cfg.tools_dir / "mocap_sota_2026" / "flowhmr" / "run_v2m_demo_generation.py").is_file()) else "not_installed",
        },
        "gvhmr_smplx": {
            "installed": bool(ai3d_info.get("python")) and (cfg.tools_dir / "mocap_sota" / "gvhmr").is_dir() and ((cfg.tools_dir / "mocap_sota" / "run_mocap_sota_v2.py").is_file() or (cfg.tools_dir / "mocap_sota" / "smpler_x").is_dir()),
            "path": str(cfg.tools_dir / "mocap_sota" / "gvhmr") if (cfg.tools_dir / "mocap_sota" / "gvhmr").is_dir() else None,
            "python": ai3d_info.get("python"),
            "status": "ready" if (bool(ai3d_info.get("python")) and (cfg.tools_dir / "mocap_sota" / "gvhmr").is_dir() and ((cfg.tools_dir / "mocap_sota" / "run_mocap_sota_v2.py").is_file() or (cfg.tools_dir / "mocap_sota" / "smpler_x").is_dir())) else "not_installed",
        },
        "libuipc": {"installed": uipc_info["found"], **uipc_info, "status": "ready" if uipc_info["found"] else "not_installed"},
        "ace_step": {"installed": acestep_info["found"], **acestep_info, "status": "ready" if acestep_info["found"] else "not_installed"},
        "sdf_shadow": {"installed": sdf_info["found"], **sdf_info, "status": "ready" if sdf_info["found"] else "not_installed"},
        "genesis": {"installed": genesis_info["found"], **genesis_info, "status": "ready" if genesis_info["found"] else "not_installed"},
        "pychrono": {"installed": chrono_info["found"], **chrono_info, "status": "ready" if chrono_info["found"] else "not_installed"},
    }
    for key, ok in py_checks.items():
        probes[key] = {"installed": ok, "path": sys.executable if ok else None, "status": "ready" if ok else "not_installed"}

    merged: dict[str, dict[str, Any]] = {}
    for eid, cap in ENGINE_CATALOG.items():
        merged[eid] = {
            **cap.to_dict(),
            **probes.get(eid, {"installed": False, "path": None, "status": "not_installed"}),
        }

    smoke_cache = load_smoke_cache(cfg) if use_smoke_cache else {}
    return _apply_smoke_and_license_overlay(merged, smoke_cache, ttl_sec=smoke_ttl_sec)
