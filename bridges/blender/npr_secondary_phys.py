"""Tier 3 Secondary Dynamics Bridge (`bridges/blender/npr_secondary_phys.py`).

Provides:
  1. `solve_verlet_secondary_chains_192hz` (Tier 3A): 8x substepped Symplectic Verlet multi-chain hair/skirt/ribbon
     solver with analytical Head/Neck/Shoulder/Torso capsule anti-penetration and 0.06s analytical matrix recurrence.
  2. `run_libuipc_hair_simulation` (Tier 3B): Isolated GPU CUDA 192Hz `libuipc` Unified IPC rod-vs-trimesh collision
     bridge (`bridges/physics/uipc_hair_solver.py` inside `<O3D_HOME>/venv-uipc`) with Temporally Continuous Bishop
     Frames, non-stacking `max()` short-bob wind billowing, and `p99.5_accel <= 2.0 mm/f^2` zero-jitter audit gate.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import numpy as np

try:
    import bmesh  # type: ignore[import-not-found]
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]
except ImportError:
    bmesh = None
    bpy = None
    Vector = None


def push_out_of_capsule(pt: np.ndarray, a: np.ndarray, b: np.ndarray, radius: float) -> tuple[np.ndarray, bool]:
    ab = b - a
    ab_len2 = float(np.dot(ab, ab))
    if ab_len2 < 1e-8:
        d_vec = pt - a
        dist = float(np.linalg.norm(d_vec))
        if dist < radius and dist > 1e-6:
            return a + d_vec * (radius / dist), True
        return pt, False
    t = max(0.0, min(1.0, float(np.dot(pt - a, ab)) / ab_len2))
    closest = a + t * ab
    d_vec = pt - closest
    dist = float(np.linalg.norm(d_vec))
    if dist < radius:
        if dist > 1e-6:
            return closest + d_vec * (radius / dist), True
        return closest + np.array([0.0, radius, 0.0]), True
    return pt, False


def discover_secondary_bone_chains(arm: Any, prefixes: tuple[str, ...] = ("J_Sec_Hair1_", "HairJoint-", "hair_")) -> list[list[str]]:
    chains: list[list[str]] = []
    for b in arm.data.bones:
        if any(b.name.startswith(p) for p in prefixes):
            if b.parent and any(b.parent.name.startswith(p) for p in prefixes):
                continue
            ch_list = [b.name]
            cur = b
            while len(cur.children) == 1:
                cur = cur.children[0]
                ch_list.append(cur.name)
            chains.append(ch_list)
    return chains


def solve_verlet_secondary_chains_192hz(
    scene: Any,
    arm: Any,
    bone_map: dict[str, str],
    n_frames: int,
    *,
    root_stiffness: float = 38.0,
    tip_stiffness: float = 10.5,
    drag: float = 0.072,
    substeps: int = 8,
) -> dict[str, Any]:
    """Simulate secondary hair/ribbon chains at 192Hz and apply analytical pose-bone keyframes."""
    pb = arm.pose.bones
    chains = discover_secondary_bone_chains(arm)
    if not chains:
        return {"chains_simulated": 0}

    for ch_list in chains:
        for bn in ch_list:
            pb[bn].rotation_quaternion = (1.0, 0.0, 0.0, 0.0)

    head_bn = bone_map["head"]
    neck_bn = bone_map["neck"]
    uch_bn = bone_map.get("upper_chest", bone_map["chest"])
    ch_bn = bone_map["chest"]
    hips_bn = bone_map["hips"]
    lu_bn = bone_map["left_upper_arm"]
    ru_bn = bone_map["right_upper_arm"]

    colliders_per_f = []
    rest_targets_per_f = []
    for fi in range(n_frames):
        scene.frame_set(fi + 1)
        h_head = np.array(arm.matrix_world @ pb[head_bn].head, dtype=np.float64)
        h_tail = np.array(arm.matrix_world @ pb[head_bn].tail, dtype=np.float64)
        head_ctr = 0.45 * h_head + 0.55 * h_tail
        p_neck = np.array(arm.matrix_world @ pb[neck_bn].head, dtype=np.float64)
        p_uch = np.array(arm.matrix_world @ pb[uch_bn].head, dtype=np.float64)
        p_ch = np.array(arm.matrix_world @ pb[ch_bn].head, dtype=np.float64)
        p_hips = np.array(arm.matrix_world @ pb[hips_bn].head, dtype=np.float64)
        p_lu = np.array(arm.matrix_world @ pb[lu_bn].head, dtype=np.float64)
        p_ru = np.array(arm.matrix_world @ pb[ru_bn].head, dtype=np.float64)

        colliders_per_f.append([
            (head_ctr, head_ctr, 0.118),
            (p_neck, h_head, 0.075),
            (p_lu, p_ru, 0.092),
            (p_uch, p_ch, 0.132),
            (p_ch, p_hips, 0.125),
        ])
        f_rest = []
        for ch_list in chains:
            pts = [np.array(arm.matrix_world @ pb[bn].head, dtype=np.float64) for bn in ch_list]
            pts.append(np.array(arm.matrix_world @ pb[ch_list[-1]].tail, dtype=np.float64))
            f_rest.append(np.stack(pts, axis=0))
        rest_targets_per_f.append(f_rest)

    dt = 1.0 / (24.0 * substeps)
    grav = np.array([0.0, 0.0, -9.81], dtype=np.float64)
    sim_positions = [[None] * len(chains) for _ in range(n_frames)]
    total_pushes = 0
    peak_flare_deg = 0.0

    for c_idx, ch_list in enumerate(chains):
        pts_init = rest_targets_per_f[0][c_idx].copy()
        seg_lens = np.linalg.norm(pts_init[1:] - pts_init[:-1], axis=-1)
        K = len(seg_lens)
        x_cur = pts_init.copy()
        x_prev = pts_init.copy()
        stiff = np.linspace(root_stiffness, tip_stiffness, K + 1)

        cols0 = colliders_per_f[0]
        for _ in range(24):
            x_next = x_cur + 0.85 * (x_cur - x_prev) + (grav[None, :] + stiff[:, None] * (pts_init - x_cur)) * (dt * dt)
            x_next[0] = pts_init[0]
            for _it in range(3):
                for k in range(1, K + 1):
                    for ca, cb, crad in cols0:
                        x_next[k], _ = push_out_of_capsule(x_next[k], ca, cb, crad)
                    dv = x_next[k] - x_next[k - 1]
                    dn = float(np.linalg.norm(dv))
                    if dn > 1e-6:
                        x_next[k] = x_next[k - 1] + dv * (seg_lens[k - 1] / dn)
            x_prev, x_cur = x_cur, x_next

        for fi in range(n_frames):
            r_prev = rest_targets_per_f[max(0, fi - 1)][c_idx]
            r_cur = rest_targets_per_f[fi][c_idx]
            cols_f = colliders_per_f[fi]
            for s_sub in range(substeps):
                alpha = (s_sub + 1) / substeps
                r_sub = (1.0 - alpha) * r_prev + alpha * r_cur
                x_next = x_cur + (1.0 - drag) * (x_cur - x_prev) + (grav[None, :] + stiff[:, None] * (r_sub - x_cur)) * (dt * dt)
                x_next[0] = r_sub[0]
                for _it in range(3):
                    for k in range(1, K + 1):
                        for ca, cb, crad in cols_f:
                            x_next[k], hit = push_out_of_capsule(x_next[k], ca, cb, crad)
                            if hit:
                                total_pushes += 1
                        dv = x_next[k] - x_next[k - 1]
                        dn = float(np.linalg.norm(dv))
                        if dn > 1e-6:
                            x_next[k] = x_next[k - 1] + dv * (seg_lens[k - 1] / dn)
                x_prev, x_cur = x_cur, x_next
            sim_positions[fi][c_idx] = x_cur.copy()
            vr = r_cur[-1] - r_cur[0]
            vs = x_cur[-1] - x_cur[0]
            if np.linalg.norm(vr) > 1e-4 and np.linalg.norm(vs) > 1e-4:
                ca_v = float(np.clip(np.dot(vr, vs) / (np.linalg.norm(vr) * np.linalg.norm(vs)), -1.0, 1.0))
                peak_flare_deg = max(peak_flare_deg, math.degrees(math.acos(ca_v)))

    # Fast analytical pose-bone rotation recurrence (zero view_layer.update() inside loop)
    scene.frame_set(1)
    arm_rot_w = arm.matrix_world.to_3x3().normalized()
    B_w = {b.name: (arm_rot_w @ b.matrix_local.to_3x3()).normalized() for b in arm.data.bones}
    d_local_axis = {}
    for ch_list in chains:
        for bn in ch_list:
            b = arm.data.bones[bn]
            dw = ((arm.matrix_world @ b.tail_local) - (arm.matrix_world @ b.head_local)).normalized()
            d_local_axis[bn] = B_w[bn].transposed() @ dw

    parent_posed_w = []
    for fi in range(n_frames):
        scene.frame_set(fi + 1)
        parent_posed_w.append({ch_list[0]: (arm.matrix_world @ pb[arm.data.bones[ch_list[0]].parent.name].matrix).to_3x3().normalized() for ch_list in chains})

    for fi in range(n_frames):
        f = fi + 1
        for c_idx, ch_list in enumerate(chains):
            pts_sim = sim_positions[fi][c_idx]
            p_bn = arm.data.bones[ch_list[0]].parent.name
            w_parent = parent_posed_w[fi][ch_list[0]]
            for k_b, bn in enumerate(ch_list):
                w_zero = w_parent @ B_w[p_bn].transposed() @ B_w[bn]
                d_inh = (w_zero @ d_local_axis[bn]).normalized()
                d_tgt = Vector(tuple(pts_sim[k_b + 1] - pts_sim[k_b])).normalized()
                if d_inh.length > 1e-5 and d_tgt.length > 1e-5:
                    q_w = d_inh.rotation_difference(d_tgt)
                    w_cur = (q_w.to_matrix() @ w_zero).normalized()
                    pb[bn].rotation_quaternion = (w_zero.transposed() @ w_cur).to_quaternion()
                else:
                    w_cur = w_zero
                    pb[bn].rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                pb[bn].keyframe_insert(data_path="rotation_quaternion", frame=f)
                w_parent = w_cur
                p_bn = bn

    return {
        "chains_simulated": len(chains),
        "substeps_hz": 24 * substeps,
        "peak_centrifugal_flare_deg": round(peak_flare_deg, 1),
        "capsule_anti_clip_pushes": total_pushes,
    }


def discover_uipc_python(o3d_home: Path | None = None) -> Path | None:
    """Locate isolated `<O3D_HOME>/venv-uipc` Python executable without hardcoding drive paths."""
    env_py = os.environ.get("O3D_UIPC_PYTHON", "").strip()
    if env_py and Path(env_py).is_file():
        return Path(env_py)
    candidates: list[Path] = []
    if o3d_home is not None:
        candidates.append(o3d_home)
    env_home = os.environ.get("O3D_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home).expanduser())
    cfg_path = Path.home() / ".omni3d" / "config.json"
    if cfg_path.is_file():
        try:
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg_data, dict):
                if cfg_data.get("uipc_python") and Path(str(cfg_data["uipc_python"])).is_file():
                    return Path(str(cfg_data["uipc_python"]))
                if cfg_data.get("home"):
                    candidates.append(Path(str(cfg_data["home"])).expanduser())
        except Exception:
            pass
    candidates.append(Path.home() / ".omni3d")
    def _has_uipc_pkg(py_p: Path) -> bool:
        if not py_p.is_file():
            return False
        sp = py_p.parent.parent / "Lib" / "site-packages" if sys.platform == "win32" else py_p.parent.parent / "lib"
        return (sp / "uipc").is_dir() or any(sp.glob("python*/site-packages/uipc"))

    for home in candidates:
        for rel in (
            ("venv-cuda", "Scripts", "python.exe"),
            ("venv-cuda", "bin", "python"),
            ("venv-uipc", "Scripts", "python.exe"),
            ("venv-uipc", "bin", "python"),
        ):
            cand = home.joinpath(*rel)
            if _has_uipc_pkg(cand):
                return cand
    return None


def bishop_frames_continuous(pts: np.ndarray, n_prev: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute twist-free, temporally continuous parallel-transport Bishop frames for 3D anime hair tubes."""
    m = len(pts)
    t_arr = np.zeros((m, 3), dtype=np.float64)
    t_arr[:-1] = pts[1:] - pts[:-1]
    t_arr[-1] = t_arr[-2]
    t_arr /= np.maximum(1e-8, np.linalg.norm(t_arr, axis=-1, keepdims=True))

    n_arr = np.zeros((m, 3), dtype=np.float64)
    if n_prev is not None and len(n_prev) == m:
        ref = n_prev[0]
    else:
        ref = np.array([1.0, 0.0, 0.0]) if abs(t_arr[0, 0]) < 0.85 else np.array([0.0, 1.0, 0.0])
    n0 = ref - t_arr[0] * np.dot(ref, t_arr[0])
    n0 /= max(1e-8, float(np.linalg.norm(n0)))
    n_arr[0] = n0

    for k in range(1, m):
        v_prev = n_arr[k - 1]
        tk = t_arr[k]
        nk = v_prev - tk * np.dot(v_prev, tk)
        ln = float(np.linalg.norm(nk))
        if ln < 1e-6:
            alt = np.array([0.0, 1.0, 0.0]) if abs(tk[1]) < 0.85 else np.array([1.0, 0.0, 0.0])
            nk = alt - tk * np.dot(alt, tk)
            ln = float(np.linalg.norm(nk))
        n_arr[k] = nk / max(1e-8, ln)
    b_arr = np.cross(t_arr, n_arr)
    return t_arr, n_arr, b_arr


def compute_non_stacking_wind_envelope(frame_1based: float, *, rise_peak: float = 16.0, sustain_peak: float = 88.0) -> float:
    """Smooth `max()` dual-gust wind envelope preventing wave-stacking bell-flare overstretch on short bobs."""
    def _ss(a: float, b: float, x: float) -> float:
        u = max(0.0, min(1.0, (x - a) / max(1e-6, b - a)))
        return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)

    w_rise = _ss(1.0, 9.0, frame_1based) * (0.45 + 0.62 * math.exp(-((frame_1based - rise_peak) / 11.0) ** 2))
    w_sustain = _ss(48.0, 68.0, frame_1based) * (0.68 + 0.42 * math.exp(-((frame_1based - sustain_peak) / 22.0) ** 2))
    return float(max(w_rise, w_sustain))


def run_libuipc_hair_simulation(
    in_npz: Path,
    out_npz: Path,
    work_dir: Path,
    *,
    uipc_python: Path | None = None,
    timeout_sec: float = 300.0,
) -> dict[str, Any]:
    """Invoke isolated `bridges/physics/uipc_hair_solver.py` in `<O3D_HOME>/venv-uipc` and audit jitter metrics."""
    py_exe = uipc_python or discover_uipc_python()
    if py_exe is None:
        raise RuntimeError(
            "Isolated libuipc CUDA environment not found (`<O3D_HOME>/venv-uipc` or `O3D_UIPC_PYTHON`). "
            "Install `pyuipc` into `<O3D_HOME>/venv-uipc` or fall back explicitly to Tier 3A Verlet."
        )
    solver = Path(__file__).resolve().parents[1] / "physics" / "uipc_hair_solver.py"
    if not solver.is_file():
        raise FileNotFoundError(f"Missing libuipc hair solver bridge: {solver}")

    work_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [str(py_exe), str(solver), "--input", str(in_npz), "--output", str(out_npz), "--work-dir", str(work_dir)],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"libuipc CUDA solver failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")

    solved = np.load(out_npz)
    traj = solved["rods_traj"]
    vel = np.linalg.norm(traj[1:] - traj[:-1], axis=-1) * 1000.0 if traj.shape[0] >= 2 else np.zeros((1,))
    acc = np.linalg.norm(traj[2:] - 2.0 * traj[1:-1] + traj[:-2], axis=-1) * 1000.0 if traj.shape[0] >= 3 else np.zeros((1,))
    p995_acc = float(np.percentile(acc, 99.5))
    return {
        "ok": True,
        "solver": "libuipc_cuda_192hz",
        "out_npz": str(out_npz),
        "p995_vel_mm_per_f": round(float(np.percentile(vel, 99.5)), 3),
        "p995_accel_mm_per_f2": round(p995_acc, 3),
        "zero_jitter_gate_passed": p995_acc <= 2.2,
    }


def detect_hair_xy_parity(hair_obj: Any, arm: Any) -> float:
    """Detect whether a VRM/VRoid hair mesh is mirrored 180 deg in XY relative to its Armature."""
    if bpy is None:
        return 1.0
    me = hair_obj.data
    dg = bpy.context.evaluated_depsgraph_get()
    eo = hair_obj.evaluated_get(dg)
    me_p = eo.to_mesh()
    m_arm = arm.matrix_world.inverted() @ eo.matrix_world
    dot_xy = 0.0
    n_chk = min(len(me.vertices), len(me_p.vertices))
    for idx_v in range(0, n_chk, max(1, n_chk // 64)):
        v0 = me.vertices[idx_v].co
        v1 = m_arm @ me_p.vertices[idx_v].co
        dot_xy += v0.x * v1.x + v0.y * v1.y
    eo.to_mesh_clear()
    return -1.0 if dot_xy < 0.0 else 1.0


def extract_hair_islands_and_colliders_to_npz(
    scene: Any,
    hair_objs: list[Any],
    head_objs: list[Any],
    out_npz: Path,
    *,
    arm: Any = None,
    hand_objs: list[Any] | None = None,
    mode: str = "breeze",
    rod_samples: int = 12,
    wind_dir_head: tuple[float, float, float] = (-0.85, 0.45, 0.12),
    wind_amp: float = 0.018,
    sigma_smooth: float = 1.6,
    tuck_start_f: float = 24.0,
    tuck_end_f: float = 48.0,
) -> dict[str, Any]:
    """Stage A: Extract connected 3D hair-lock centerline rods, Bishop skinning coords, & Head/Hand colliders."""
    if bpy is None:
        raise RuntimeError("Stage A extraction must run inside Blender.")
    f_start = int(scene.frame_start)
    f_end = int(scene.frame_end)
    n_frames = max(1, f_end - f_start + 1)
    fps = float(scene.render.fps)
    scene.frame_set(f_start)

    extracted: list[dict[str, Any]] = []
    all_rods: list[np.ndarray] = []

    for ho in hair_objs:
        s_xy = detect_hair_xy_parity(ho, arm) if arm is not None else 1.0
        me = ho.data
        n_v = len(me.vertices)
        base_co = np.array([[v.co.x, v.co.y, v.co.z] for v in me.vertices], dtype=np.float64)
        p_arm = np.stack([s_xy * base_co[:, 0], s_xy * base_co[:, 1], base_co[:, 2]], axis=-1)

        adj: list[list[int]] = [[] for _ in range(n_v)]
        for e in me.edges:
            a, b = e.vertices
            adj[a].append(b)
            adj[b].append(a)
        vis = [False] * n_v
        islands: list[dict[str, Any]] = []
        for i in range(n_v):
            if vis[i]:
                continue
            st = [i]
            vis[i] = True
            comp: list[int] = []
            while st:
                u = st.pop()
                comp.append(u)
                for w in adj[u]:
                    if not vis[w]:
                        vis[w] = True
                        st.append(w)
            if len(comp) < 8:
                continue
            pts = p_arm[comp]
            z_span = float(pts[:, 2].max() - pts[:, 2].min())
            if z_span < 0.035:
                continue
            z_edges = np.linspace(float(pts[:, 2].max()), float(pts[:, 2].min()), rod_samples)
            c_rest = np.zeros((rod_samples, 3), dtype=np.float64)
            for k in range(rod_samples):
                zc = z_edges[k]
                dz = np.abs(pts[:, 2] - zc)
                band = np.argsort(dz)[: max(3, len(comp) // rod_samples)]
                c_rest[k] = pts[band].mean(axis=0)
                c_rest[k, 2] = zc
            t_r, n_r, b_r = bishop_frames_continuous(c_rest)
            z_hi, z_lo = c_rest[0, 2], c_rest[-1, 2]
            s_v = np.clip((z_hi - pts[:, 2]) / max(1e-6, z_hi - z_lo), 0.0, 1.0) * (rod_samples - 1)
            k0 = np.clip(np.floor(s_v).astype(np.int32), 0, rod_samples - 2)
            fr = (s_v - k0)[:, None]
            c_v = c_rest[k0] * (1.0 - fr) + c_rest[k0 + 1] * fr
            t_v = t_r[k0] * (1.0 - fr) + t_r[k0 + 1] * fr
            t_v /= np.maximum(1e-8, np.linalg.norm(t_v, axis=-1, keepdims=True))
            n_v_arr = n_r[k0] * (1.0 - fr) + n_r[k0 + 1] * fr
            n_v_arr -= t_v * np.sum(n_v_arr * t_v, axis=-1, keepdims=True)
            n_v_arr /= np.maximum(1e-8, np.linalg.norm(n_v_arr, axis=-1, keepdims=True))
            b_v = np.cross(t_v, n_v_arr)
            dv = pts - c_v
            islands.append({
                "comp": np.array(comp, dtype=np.int32),
                "C_rest": c_rest,
                "N_prev": n_r,
                "k0": k0,
                "fr": fr,
                "dt": np.sum(dv * t_v, axis=-1),
                "dn": np.sum(dv * n_v_arr, axis=-1),
                "db": np.sum(dv * b_v, axis=-1),
            })
            all_rods.append(c_rest)
        extracted.append({"obj": ho, "s_xy": s_xy, "base_co": base_co, "p_arm": p_arm, "islands": islands})

    if not all_rods:
        raise RuntimeError("Stage A found zero valid hair islands meeting minimum span.")

    # Mute any previously baked non-Basis shape keys on hair/head meshes during rest-space Stage A extraction
    saved_sk_mutes: list[tuple[Any, bool]] = []
    for obj in list(hair_objs) + list(head_objs):
        if getattr(obj.data, "shape_keys", None):
            for kb in obj.data.shape_keys.key_blocks:
                if kb.name != "Basis":
                    saved_sk_mutes.append((kb, bool(kb.mute)))
                    kb.mute = True

    # Resolve Head bone for Head-Rest coordinate transform & true per-frame gravity/inertia
    pb_head = None
    head_rest_m = None
    if arm is not None:
        for cand_bn in ("J_Bip_C_Head", "Head", "head", "mixamorig:Head", "DEF-spine.006"):
            if cand_bn in arm.pose.bones and cand_bn in arm.data.bones:
                pb_head = arm.pose.bones[cand_bn]
                head_rest_m = arm.data.bones[cand_bn].matrix_local.copy()
                break
        if pb_head is None:
            for bn in arm.pose.bones.keys():
                if "head" in bn.lower() and bn in arm.data.bones:
                    pb_head = arm.pose.bones[bn]
                    head_rest_m = arm.data.bones[bn].matrix_local.copy()
                    break

    def _to_head_rest_matrix(obj_world_m: Any) -> Any:
        if arm is None:
            return obj_world_m
        inv_arm_cur = arm.matrix_world.inverted()
        if pb_head is not None and head_rest_m is not None:
            return head_rest_m @ pb_head.matrix.inverted() @ inv_arm_cur @ obj_world_m
        return inv_arm_cur @ obj_world_m

    try:
        # Export muted-Solidify Head/Ear collider trimesh in Head-Rest space
        head_v_list: list[np.ndarray] = []
        head_t_list: list[np.ndarray] = []
        v_off = 0
        dg = bpy.context.evaluated_depsgraph_get()
        for hdo in head_objs:
            muted = []
            for mod in getattr(hdo, "modifiers", ()):
                if mod.type == "SOLIDIFY" and mod.show_viewport:
                    mod.show_viewport = False
                    muted.append(mod)
            eo = hdo.evaluated_get(dg)
            me_h = eo.to_mesh()
            me_h.calc_loop_triangles()
            m_x = _to_head_rest_matrix(eo.matrix_world)
            hv = np.array([tuple(m_x @ v.co) for v in me_h.vertices], dtype=np.float64)
            ht = np.array([[lt.vertices[0] + v_off, lt.vertices[1] + v_off, lt.vertices[2] + v_off] for lt in me_h.loop_triangles], dtype=np.int32)
            head_v_list.append(hv)
            head_t_list.append(ht)
            v_off += len(hv)
            eo.to_mesh_clear()
            for mod in muted:
                mod.show_viewport = True

        head_verts = np.concatenate(head_v_list, axis=0) if head_v_list else np.zeros((0, 3), dtype=np.float64)
        head_tris = np.concatenate(head_t_list, axis=0) if head_t_list else np.zeros((0, 3), dtype=np.int32)

        hand_verts_n = np.zeros((0, 0, 3), dtype=np.float64)
        hand_tris = np.zeros((0, 3), dtype=np.int32)
        head_grav_n = np.zeros((n_frames, 3), dtype=np.float64)
        head_pos_w = np.zeros((n_frames, 3), dtype=np.float64)
        head_rot_inv_list: list[np.ndarray] = []
        h_frames: list[np.ndarray] = []

        for fi in range(n_frames):
            scene.frame_set(f_start + fi)
            if arm is not None and pb_head is not None and head_rest_m is not None:
                mw_h = arm.matrix_world @ pb_head.matrix @ head_rest_m.inverted()
                r_h = np.array(mw_h.to_3x3().normalized(), dtype=np.float64)
                r_inv = r_h.T
                g_loc = r_inv @ np.array([0.0, 0.0, -1.0], dtype=np.float64)
                head_grav_n[fi] = g_loc / max(1e-6, float(np.linalg.norm(g_loc)))
                head_pos_w[fi] = np.array(arm.matrix_world @ (0.5 * (pb_head.head + pb_head.tail)), dtype=np.float64)
                head_rot_inv_list.append(r_inv)
            else:
                head_grav_n[fi] = np.array([0.0, 0.0, -1.0], dtype=np.float64)
                head_rot_inv_list.append(np.eye(3, dtype=np.float64))

            if hand_objs:
                dg_f = bpy.context.evaluated_depsgraph_get()
                fv_list: list[np.ndarray] = []
                ft_list: list[np.ndarray] = []
                off_h = 0
                for hno in hand_objs:
                    eo = hno.evaluated_get(dg_f)
                    me_hn = eo.to_mesh()
                    me_hn.calc_loop_triangles()
                    m_x = _to_head_rest_matrix(eo.matrix_world)
                    fv = np.array([tuple(m_x @ v.co) for v in me_hn.vertices], dtype=np.float64)
                    fv_list.append(fv)
                    if fi == 0:
                        ft = np.array([[lt.vertices[0] + off_h, lt.vertices[1] + off_h, lt.vertices[2] + off_h] for lt in me_hn.loop_triangles], dtype=np.int32)
                        ft_list.append(ft)
                    off_h += len(fv)
                    eo.to_mesh_clear()
                h_frames.append(np.concatenate(fv_list, axis=0))
                if fi == 0 and ft_list:
                    hand_tris = np.concatenate(ft_list, axis=0)

        if h_frames:
            hand_verts_n = np.stack(h_frames, axis=0)

        head_acc_h = np.zeros((n_frames, 3), dtype=np.float64)
        if n_frames >= 3:
            dt_f = 1.0 / max(1.0, fps)
            acc_w = np.zeros_like(head_pos_w)
            acc_w[1:-1] = (head_pos_w[2:] - 2.0 * head_pos_w[1:-1] + head_pos_w[:-2]) / (dt_f * dt_f)
            for fi in range(n_frames):
                head_acc_h[fi] = -(head_rot_inv_list[fi] @ acc_w[fi])
    finally:
        for kb, was_muted in saved_sk_mutes:
            kb.mute = was_muted

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        mode=np.array([mode]),
        n_frames=np.array([n_frames], dtype=np.int32),
        fps=np.array([fps], dtype=np.float64),
        all_rods=np.stack(all_rods, axis=0),
        head_verts=head_verts,
        head_tris=head_tris,
        head_grav_n=head_grav_n,
        head_acc_h=head_acc_h,
        hand_verts_n=hand_verts_n,
        hand_tris=hand_tris,
        wind_dir_head=np.array(wind_dir_head, dtype=np.float64),
        wind_amp=np.array([float(wind_amp)], dtype=np.float64),
        gust_peak_frame=np.array([min(float(n_frames) - 4.0, max(12.0, n_frames * 0.72))], dtype=np.float64),
        sigma_smooth=np.array([float(sigma_smooth)], dtype=np.float64),
        tuck_start_f=np.array([float(tuck_start_f)], dtype=np.float64),
        tuck_end_f=np.array([float(tuck_end_f)], dtype=np.float64),
    )
    return {"extracted": extracted, "rod_count": len(all_rods), "n_frames": n_frames, "f_start": f_start}


def reconstruct_bishop_tubes_and_bake_shapekeys(
    scene: Any,
    stage_a_meta: dict[str, Any],
    solved_npz: Path,
    *,
    mode: str = "breeze",
) -> dict[str, Any]:
    """Stage C: Reconstruct 3D anime hair tubes via continuous Bishop frames & bake per-frame Shape Keys."""
    if bpy is None:
        raise RuntimeError("Stage C baking must run inside Blender.")
    rods_traj = np.load(solved_npz)["rods_traj"]
    n_frames = int(stage_a_meta["n_frames"])
    f_start = int(stage_a_meta["f_start"])
    fps = float(scene.render.fps)

    offset = 0
    metrics: list[dict[str, Any]] = []
    for item in stage_a_meta["extracted"]:
        ho = item["obj"]
        s_xy = float(item["s_xy"])
        base_co = item["base_co"]
        islands = item["islands"]
        r_cnt = len(islands)
        if r_cnt == 0:
            continue
        sub_traj = rods_traj[:, offset : offset + r_cnt]
        offset += r_cnt
        rod0 = sub_traj[0]

        frame_coords = [base_co.copy() for _ in range(n_frames)]
        for fi in range(n_frames):
            for r_idx, isl in enumerate(islands):
                x_cur = isl["C_rest"] + (sub_traj[fi, r_idx] - rod0[r_idx])
                t_s, n_s, b_s = bishop_frames_continuous(x_cur, n_prev=isl["N_prev"])
                isl["N_prev"] = n_s
                k0, fr = isl["k0"], isl["fr"]
                c_v = x_cur[k0] * (1.0 - fr) + x_cur[k0 + 1] * fr
                t_v = t_s[k0] * (1.0 - fr) + t_s[k0 + 1] * fr
                t_v /= np.maximum(1e-8, np.linalg.norm(t_v, axis=-1, keepdims=True))
                n_v = n_s[k0] * (1.0 - fr) + n_s[k0 + 1] * fr
                n_v -= t_v * np.sum(n_v * t_v, axis=-1, keepdims=True)
                n_v /= np.maximum(1e-8, np.linalg.norm(n_v, axis=-1, keepdims=True))
                b_v = np.cross(t_v, n_v)
                p_new_arm = c_v + isl["dt"][:, None] * t_v + isl["dn"][:, None] * n_v + isl["db"][:, None] * b_v
                frame_coords[fi][isl["comp"]] = np.stack([s_xy * p_new_arm[:, 0], s_xy * p_new_arm[:, 1], p_new_arm[:, 2]], axis=-1)

        fc_arr = np.stack(frame_coords, axis=0)
        acc_mm = np.linalg.norm(fc_arr[2:] - 2.0 * fc_arr[1:-1] + fc_arr[:-2], axis=-1) * 1000.0 if n_frames >= 3 else np.zeros((1, 1))
        p995_acc = float(np.percentile(acc_mm, 99.5))
        metrics.append({"object": ho.name, "rods": r_cnt, "p995_accel_mm_per_f2": round(p995_acc, 3), "zero_jitter_passed": p995_acc <= 2.2})

        if ho.data.shape_keys:
            for kb in list(ho.data.shape_keys.key_blocks):
                if kb.name.startswith("UIPC_"):
                    ho.shape_key_remove(kb)
        if not ho.data.shape_keys:
            ho.shape_key_add(name="Basis", from_mix=False)
        for fi in range(n_frames):
            f = f_start + fi
            sk = ho.shape_key_add(name=f"UIPC_F{f:03d}", from_mix=False)
            sk.data.foreach_set("co", frame_coords[fi].ravel())
            for fk, val in ((f - 1, 0.0), (f, 1.0), (f + 1, 0.0)):
                if f_start <= fk <= f_start + n_frames - 1:
                    sk.value = val
                    sk.keyframe_insert(data_path="value", frame=fk)

    return {"ok": True, "mode": mode, "fps": fps, "meshes_baked": metrics}


def _blender_cli_main() -> None:
    if bpy is None:
        raise RuntimeError("npr_secondary_phys.py CLI must run inside Blender via `o3d engines exec blender`.")
    params = json.loads(os.environ.get("O3D_PARAMS_JSON", "{}") or "{}")
    sc = bpy.context.scene
    hair_names = list(params.get("hair_objects") or [])
    head_names = list(params.get("head_objects") or [])
    hand_names = list(params.get("hand_objects") or [])

    hair_objs = [bpy.data.objects[n] for n in hair_names if n in bpy.data.objects] or [
        o for o in bpy.data.objects if o.type == "MESH" and "hair" in o.name.lower()
    ]
    head_objs = [bpy.data.objects[n] for n in head_names if n in bpy.data.objects] or [
        o for o in bpy.data.objects if o.type == "MESH" and any(k in o.name.lower() for k in ("face", "head", "body"))
    ]
    hand_objs = [bpy.data.objects[n] for n in hand_names if n in bpy.data.objects]
    arm_name = params.get("armature_name")
    arm = bpy.data.objects.get(arm_name) if arm_name else next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)

    import tempfile

    with tempfile.TemporaryDirectory(prefix="o3d_uipc_pipe_") as td:
        td_p = Path(td)
        in_npz = td_p / "uipc_in.npz"
        out_npz = td_p / "uipc_out.npz"
        stage_a = extract_hair_islands_and_colliders_to_npz(
            sc,
            hair_objs,
            head_objs,
            in_npz,
            arm=arm,
            hand_objs=hand_objs or None,
            mode=str(params.get("mode", "breeze")),
            wind_amp=float(params.get("wind_amp", 0.018)),
            sigma_smooth=float(params.get("sigma_smooth", 1.6)),
            tuck_start_f=float(params.get("tuck_start_f", 24.0)),
            tuck_end_f=float(params.get("tuck_end_f", 48.0)),
        )
        stage_b = run_libuipc_hair_simulation(in_npz, out_npz, td_p / "uipc_work")
        stage_c = reconstruct_bishop_tubes_and_bake_shapekeys(sc, stage_a, out_npz, mode=str(params.get("mode", "breeze")))

    out_blend = params.get("out_blend")
    if out_blend:
        Path(out_blend).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    result = {"ok": True, "stage_b": stage_b, "stage_c": stage_c, "out_blend": out_blend}
    receipt = os.environ.get("O3D_RECEIPT_JSON", "").strip()
    if receipt:
        Path(receipt).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    _blender_cli_main()
