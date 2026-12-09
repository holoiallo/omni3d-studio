"""Portable 2026 SOTA FlowHMR (0.46B GRPO + SAM 3D Body) + WiLoR -> Omni3D 55-Joint SO(3) NPZ Bridge.

Runs inside `<O3D_HOME>/venv-ai3d` (zero `bpy` imports, zero hardcoded local drive paths).
Converts FlowHMR's 52-joint SMPL-H output (`poses`, `trans`, `betas`, 4-ch `foot_contacts`) and optional
100%-recall WiLoR 30-joint precision hands into Omni3D's canonical 55-joint Blender-basis `SO(3)` NPZ
consumed directly by `bridges/blender/npr_character_motion.py` and `bridges/blender/phys_contact_ik.py`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import numpy as np
from scipy.interpolate import interp1d


def resolve_o3d_home() -> Path:
    """Resolve `O3D_HOME` dynamically from env -> `~/.omni3d/config.json` -> `~/.omni3d`."""
    env_home = os.environ.get("O3D_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    cfg_path = Path.home() / ".omni3d" / "config.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("home"):
                return Path(str(data["home"])).expanduser()
        except Exception:
            pass
    return Path.home() / ".omni3d"


def resolve_default_smplx_model() -> Path:
    """Resolve `SMPLX_NEUTRAL.npz` dynamically from `O3D_HOME` without hardcoding any drive letter."""
    return resolve_o3d_home() / "models" / "gvhmr_smplestx" / "smplx" / "SMPLX_NEUTRAL.npz"


def resample_arr(a: np.ndarray, n_dst: int) -> np.ndarray:
    n_src = a.shape[0]
    if n_src == n_dst:
        return a.copy()
    fn = interp1d(np.linspace(0.0, 1.0, n_src), a.reshape(n_src, -1), axis=0, kind="linear")
    return fn(np.linspace(0.0, 1.0, n_dst)).reshape(n_dst, *a.shape[1:]).astype(a.dtype)


def main() -> None:
    import torch
    from pytorch3d.transforms import (
        axis_angle_to_matrix,
        matrix_to_quaternion,
        matrix_to_rotation_6d,
        quaternion_to_matrix,
        rotation_6d_to_matrix,
    )

    def _resample_rotmat(rot: torch.Tensor, n_dst: int) -> torch.Tensor:
        n_src = rot.shape[0]
        if n_src == n_dst:
            return rot
        r6 = matrix_to_rotation_6d(rot).cpu().numpy().reshape(n_src, -1)
        fn = interp1d(np.linspace(0.0, 1.0, n_src), r6, axis=0, kind="linear")
        r6d = torch.from_numpy(fn(np.linspace(0.0, 1.0, n_dst))).float().reshape(n_dst, *rot.shape[1:-2], 6)
        return rotation_6d_to_matrix(r6d)

    ap = argparse.ArgumentParser()
    ap.add_argument("--flowhmr-npz", required=True)
    ap.add_argument("--out-npz", required=True)
    ap.add_argument("--smplx-model", default=str(resolve_default_smplx_model()))
    ap.add_argument("--wilor-smplx55", default="", help="Optional WiLoR smplx55.npz to graft 30-joint precision hands")
    ap.add_argument("--target-fps", type=int, default=24)
    ap.add_argument("--target-frames", type=int, default=192)
    ap.add_argument("--no-align-yaw", action="store_true", help="Preserve original world yaw instead of aligning frame 0 toward -Y")
    args = ap.parse_args()

    d = np.load(args.flowhmr_npz, allow_pickle=True)
    poses_30 = torch.from_numpy(d["poses"].astype(np.float32)).reshape(-1, 52, 3)
    trans_30 = torch.from_numpy(d["trans"].astype(np.float32))
    betas = torch.from_numpy(d["betas"].astype(np.float32))
    if betas.ndim == 1:
        betas = betas[None]
    fc_30 = d["foot_contacts"].astype(np.float32) if "foot_contacts" in d.files else np.ones((len(poses_30), 4), dtype=np.float32)

    n_dst = int(args.target_frames)
    r_52_s = _resample_rotmat(axis_angle_to_matrix(poses_30), n_dst)
    trans_s = torch.from_numpy(resample_arr(trans_30.numpy(), n_dst)).float()
    fc_24 = resample_arr(fc_30, n_dst)

    # Optionally align frame-0 horizontal facing cleanly to +Z_smpl (-Y_blender toward camera)
    if args.no_align_yaw:
        r_yaw = torch.eye(3, dtype=torch.float32)
    else:
        r0 = r_52_s[0, 0]
        fwd0 = (r0 @ torch.tensor([0.0, 0.0, 1.0])).numpy()
        yaw0 = math.atan2(float(fwd0[0]), float(fwd0[2]))
        c_y, s_y = math.cos(-yaw0), math.sin(-yaw0)
        r_yaw = torch.tensor([[c_y, 0.0, s_y], [0.0, 1.0, 0.0], [-s_y, 0.0, c_y]], dtype=torch.float32)

    smplx_p = Path(args.smplx_model)
    if not smplx_p.is_file():
        raise FileNotFoundError(f"SMPL-X neutral model not found: {smplx_p} (set --smplx-model or O3D_HOME)")
    m = np.load(smplx_p, allow_pickle=True)
    v_t = torch.from_numpy(m["v_template"]).float()
    s_d = torch.from_numpy(m["shapedirs"][:, :, :10]).float()
    j_reg = torch.from_numpy(m["J_regressor"]).float()
    parents_55 = m["kintree_table"][0].astype(np.int32)
    parents_55[0] = -1
    b10 = betas[0, :10] if betas.shape[-1] >= 10 else torch.cat([betas[0], torch.zeros(10 - betas.shape[-1])])
    j_rest_55_s = (j_reg @ (v_t + torch.einsum("vcd,d->vc", s_d, b10))).float()
    j0 = j_rest_55_s[0]

    r_glob_s = torch.matmul(r_yaw[None], r_52_s[:, 0])
    trans_aligned = torch.matmul(r_yaw[None], (trans_s + j0[None])[..., None]).squeeze(-1) - j0[None]

    r_body_s = r_52_s[:, 1:22]
    r_lhand_s = r_52_s[:, 22:37]
    r_rhand_s = r_52_s[:, 37:52]
    r_face_s = torch.eye(3)[None, None].expand(n_dst, 3, 3, 3)

    m_s2b = torch.tensor([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]], dtype=torch.float32)
    r_55_s = torch.cat([r_glob_s[:, None], r_body_s, r_face_s, r_lhand_s, r_rhand_s], dim=1)
    r_55_b = torch.matmul(m_s2b[None, None], torch.matmul(r_55_s, m_s2b.T[None, None]))

    wilor_grafted = False
    if args.wilor_smplx55 and Path(args.wilor_smplx55).is_file():
        dw = np.load(args.wilor_smplx55)
        qw = torch.from_numpy(dw["quats_55_b"].astype(np.float32))
        rw_h = _resample_rotmat(quaternion_to_matrix(qw[:, 25:55]), n_dst) if len(qw) != n_dst else quaternion_to_matrix(qw[:, 25:55])
        r6_fh = matrix_to_rotation_6d(r_55_b[:, 25:55])
        r6_wi = matrix_to_rotation_6d(rw_h)
        blended_hands_b = rotation_6d_to_matrix(0.15 * r6_fh + 0.85 * r6_wi)
        r_55_b[:, 25:55] = blended_hands_b
        # Sync grafted WiLoR hand rotations back into SMPL-space BEFORE FK so J_posed_b matches quats_55_b!
        r_55_s[:, 25:55] = torch.matmul(m_s2b.T[None, None], torch.matmul(blended_hands_b, m_s2b[None, None]))
        wilor_grafted = True

    rel_j = j_rest_55_s.clone()
    rel_j[1:] -= j_rest_55_s[parents_55[1:]]
    t_loc = torch.zeros((n_dst, 55, 4, 4), dtype=torch.float32)
    t_loc[:, :, :3, :3] = r_55_s
    t_loc[:, :, :3, 3] = rel_j[None]
    t_loc[:, :, 3, 3] = 1.0
    chain = [t_loc[:, 0]]
    for j_i in range(1, 55):
        chain.append(torch.matmul(chain[parents_55[j_i]], t_loc[:, j_i]))
    j_posed_s = torch.stack(chain, dim=1)[:, :, :3, 3] + trans_aligned[:, None, :]

    min_y = float(np.percentile(j_posed_s[:, [7, 8, 10, 11], 1].numpy(), 2.0))
    j_posed_s[:, :, 1] -= min_y

    j_rest_b = (m_s2b @ j_rest_55_s.T).T.numpy()
    j_posed_b = np.stack([j_posed_s[:, :, 0].numpy(), -j_posed_s[:, :, 2].numpy(), j_posed_s[:, :, 1].numpy()], axis=-1)
    quats_55_b = matrix_to_quaternion(r_55_b).numpy()

    sc_6 = np.zeros((n_dst, 6), dtype=np.float32)
    sc_6[:, :4] = np.clip(fc_24, 0.0, 1.0)

    out_p = Path(args.out_npz)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_p,
        quats_55_b=quats_55_b.astype(np.float32),
        pelvis_pos_b=j_posed_b[:, 0, :].astype(np.float32),
        J_rest_b=j_rest_b.astype(np.float32),
        J_posed_b=j_posed_b.astype(np.float32),
        parents_55=parents_55.astype(np.int32),
        static_conf=sc_6,
        fps=np.array([int(args.target_fps)], dtype=np.int32),
    )
    print(f"[FlowHMR->Omni3D] Saved 55J NPZ -> {out_p} (wilor_grafted={wilor_grafted}, foot_contact_mean={sc_6[:, :4].mean():.3f})", flush=True)


if __name__ == "__main__":
    main()
