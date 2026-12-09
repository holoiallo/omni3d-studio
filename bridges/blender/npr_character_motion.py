"""Portable 52-Joint World-Space SO(3) NPR Character Retargeter (`bridges/blender/npr_character_motion.py`).

Zero hardcoded paths. Resolves `O3D_HOME` dynamically and combines:
  1. World-space `arm.location` root trajectory (immune to VRoid 0.x `use_connect=True` hips suppression).
  2. Analytical 52-joint `SO(3)` chain transfer (`G_b[j] @ R_align[j] @ B_w[b]`, including all 30 finger bones).
  3. Stage 2.5 `PhysContact-IK` (`phys_contact_ik.py`: piecewise floor detrend, ballistic jump parabola, touchdown squat, 2-bone leg IK).
  4. Unified 18-channel Anime Expression Bus (`npr_expression_bus.py`).
  5. Optional Tier 3 `192Hz` Symplectic Verlet secondary hair/ribbon solver (`npr_secondary_phys.py`).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from npr_expression_bus import (  # noqa: E402
    apply_canonical_expression_frame,
    detect_rig_profile,
    prepare_face_meshes_for_direct_keying,
)
from npr_popreq_anime import resolve_o3d_home  # noqa: E402
from npr_secondary_phys import solve_verlet_secondary_chains_192hz  # noqa: E402
from phys_contact_ik import detect_bilateral_flights_and_detrend_floor, solve_two_bone_ik_world  # noqa: E402

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Matrix, Quaternion, Vector  # type: ignore[import-not-found]
except ImportError:
    bpy = None
    Matrix = None
    Quaternion = None
    Vector = None

SMPLH_52_PARENTS = [
    -1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12,
    13, 14, 16, 17, 18, 19,
    20, 22, 23, 20, 25, 26, 20, 28, 29, 20, 31, 32, 20, 34, 35,
    21, 37, 38, 21, 40, 41, 21, 43, 44, 21, 46, 47, 21, 49, 50,
]

SMPL52_TO_VRM_ATTR: dict[int, str] = {
    0: "hips", 1: "left_upper_leg", 2: "right_upper_leg", 3: "spine",
    4: "left_lower_leg", 5: "right_lower_leg", 6: "chest",
    7: "left_foot", 8: "right_foot", 9: "upper_chest",
    10: "left_toes", 11: "right_toes", 12: "neck",
    13: "left_shoulder", 14: "right_shoulder", 15: "head",
    16: "left_upper_arm", 17: "right_upper_arm", 18: "left_lower_arm", 19: "right_lower_arm",
    20: "left_hand", 21: "right_hand",
    22: "left_index_proximal", 23: "left_index_intermediate", 24: "left_index_distal",
    25: "left_middle_proximal", 26: "left_middle_intermediate", 27: "left_middle_distal",
    28: "left_little_proximal", 29: "left_little_intermediate", 30: "left_little_distal",
    31: "left_ring_proximal", 32: "left_ring_intermediate", 33: "left_ring_distal",
    34: "left_thumb_metacarpal", 35: "left_thumb_proximal", 36: "left_thumb_distal",
    37: "right_index_proximal", 38: "right_index_intermediate", 39: "right_index_distal",
    40: "right_middle_proximal", 41: "right_middle_intermediate", 42: "right_middle_distal",
    43: "right_little_proximal", 44: "right_little_intermediate", 45: "right_little_distal",
    46: "right_ring_proximal", 47: "right_ring_intermediate", 48: "right_ring_distal",
    49: "right_thumb_metacarpal", 50: "right_thumb_proximal", 51: "right_thumb_distal",
}

SMPL52_PRIMARY_CHILD: dict[int, int] = {
    1: 4, 4: 7, 2: 5, 5: 8, 16: 18, 18: 20, 17: 19, 19: 21, 34: 35, 35: 36, 49: 50, 50: 51,
}


def resolve_smplx_rest_joints_blender(o3d_home: Path | None = None) -> np.ndarray:
    home = o3d_home or resolve_o3d_home()
    w_man = home / "models" / "gvhmr_smplestx" / "weights_manifest.json"
    if w_man.is_file():
        smplx_npz = Path(json.loads(w_man.read_text(encoding="utf-8"))["smplx_neutral"])
    else:
        smplx_npz = home / "models" / "gvhmr_smplestx" / "smplx" / "SMPLX_NEUTRAL.npz"
    smplx_m = np.load(smplx_npz, allow_pickle=True)
    j_55_s = (smplx_m["J_regressor"] @ smplx_m["v_template"]).astype(np.float64)
    idx_52 = list(range(22)) + list(range(25, 55))
    j_52_s = j_55_s[idx_52]
    return np.stack([j_52_s[:, 0], -j_52_s[:, 2], j_52_s[:, 1]], axis=-1)
