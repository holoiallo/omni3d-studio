"""Tier 1 & Tier 2 Physics Contact, Ballistic Jump Parabola & Closed-Form 2-Bone Leg IK (`bridges/blender/phys_contact_ik.py`).

Zero hardcoded paths. Pure-NumPy trajectory solver (`detect_bilateral_flights_and_detrend_floor`) is safely
importable outside Blender for unit testing, while Blender armature IK isolates `bpy`/`mathutils` lazily.
"""

from __future__ import annotations

import math
from typing import Any, Callable
import numpy as np

try:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Matrix, Quaternion, Vector  # type: ignore[import-not-found]
except ImportError:
    bpy = None
    Matrix = None
    Quaternion = None
    Vector = None


def detect_bilateral_flights_and_detrend_floor(
    z_sole_l: np.ndarray,
    z_sole_r: np.ndarray,
    pel_z: np.ndarray,
    fps: float = 24.0,
) -> dict[str, Any]:
    """Piecewise pre/post-flight floor detrend + Newtonian ballistic parabola (`z'' = -g_eff`) + 2nd-order landing squat."""
    n = len(pel_z)
    min_sole = np.minimum(z_sole_l, z_sole_r)

    b_roll = np.zeros(n, dtype=np.float64)
    half_w = 22
    for i in range(n):
        s = max(0, i - half_w)
        e = min(n, i + half_w + 1)
        b_roll[i] = float(np.percentile(min_sole[s:e], 12))

    elev_raw = min_sole - b_roll
    flights: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if elev_raw[i] > 0.062:
            j = i
            while j < n and elev_raw[j] > 0.048:
                j += 1
            if (j - i) >= 5 and float(elev_raw[i:j].max()) >= 0.15:
                flights.append((max(0, i - 1), min(n - 1, j)))
            i = j
        else:
            i += 1

    is_airborne = np.zeros(n, dtype=bool)
    for f_to, f_land in flights:
        is_airborne[f_to + 1 : f_land] = True

    cuts = [0]
    for f_to, f_land in flights:
        cuts.extend([f_to + 1, f_land])
    cuts.append(n)

    anchor_idx, anchor_val = [], []
    for k in range(0, len(cuts) - 1, 2):
        s_g, e_g = cuts[k], cuts[k + 1]
        if e_g <= s_g:
            continue
        seg = min_sole[s_g:e_g]
        for loc_i in range(len(seg)):
            a0 = max(0, loc_i - 3)
            a1 = min(len(seg), loc_i + 4)
            anchor_idx.append(s_g + loc_i)
            anchor_val.append(float(np.percentile(seg[a0:a1], 25)))

    floor_base = np.interp(np.arange(n), anchor_idx, anchor_val) if anchor_idx else np.zeros(n, dtype=np.float64)
    min_sole_det = np.minimum(z_sole_l - floor_base, z_sole_r - floor_base)

    ballistic_delta_z = np.zeros(n, dtype=np.float64)
    squat_delta_z = np.zeros(n, dtype=np.float64)
    flight_telemetry = []

    for f_to, f_land in flights:
        dt_flight = (f_land - f_to) / fps
        if dt_flight <= 0.12:
            continue
        raw_flight_h = np.maximum(0.0, min_sole_det[f_to : f_land + 1])
        h_peak_raw = float(np.clip(raw_flight_h.max(), 0.18, 0.68))
        g_eff = float(np.clip(8.0 * h_peak_raw / (dt_flight ** 2), 5.2, 10.5))
        v_impact = 0.5 * g_eff * dt_flight

        for f_i in range(f_to + 1, f_land):
            t_rel = (f_i - f_to) / fps
            h_newton = 0.5 * g_eff * t_rel * (dt_flight - t_rel)
            ballistic_delta_z[f_i] = (0.85 * h_newton + 0.15 * float(min_sole_det[f_i])) - float(min_sole_det[f_i])

        for off_pre, w_pre in [(-3, 0.35), (-2, 0.85), (-1, 1.0), (0, 0.45)]:
            idx_p = f_to + off_pre
            if 0 <= idx_p < n and not is_airborne[idx_p]:
                squat_delta_z[idx_p] -= 0.022 * w_pre

        a_squat = float(np.clip(0.021 * v_impact, 0.045, 0.082))
        tau_peak = 3.0 / fps
        for f_s in range(f_land, min(n, f_land + 14)):
            if f_s > f_land and is_airborne[f_s]:
                break
            tau = (f_s - f_land) / fps
            env = (tau / tau_peak) * math.exp(1.0 - tau / tau_peak) * math.cos(2.1 * tau)
            squat_delta_z[f_s] -= a_squat * max(0.0, env)

        flight_telemetry.append({
            "f_takeoff": int(f_to + 1),
            "f_land": int(f_land + 1),
            "duration_s": round(dt_flight, 3),
            "g_eff_mps2": round(g_eff, 2),
            "h_peak_m": round(0.125 * g_eff * (dt_flight ** 2), 3),
            "v_impact_mps": round(v_impact, 2),
            "landing_squat_cm": round(a_squat * 100.0, 2),
        })

    grounded_clamp = np.where(~is_airborne, -min_sole_det, 0.0)
    total_pelvis_dz = -floor_base + ballistic_delta_z + grounded_clamp + squat_delta_z
    return {
        "is_airborne": is_airborne,
        "flights": flights,
        "flight_telemetry": flight_telemetry,
        "floor_base": floor_base,
        "squat_delta_z": squat_delta_z,
        "total_pelvis_dz": total_pelvis_dz,
    }


def solve_two_bone_ik_world(
    hip_w: Any,
    knee_fk_w: Any,
    ank_fk_w: Any,
    ank_target_w: Any,
    fwd_hint_w: Any,
) -> tuple[Any, Any]:
    """Closed-form Law-of-Cosines 2-Bone Analytical Leg IK in Blender world space."""
    u_fk = knee_fk_w - hip_w
    l_fk = ank_fk_w - knee_fk_w
    L1 = float(u_fk.length)
    L2 = float(l_fk.length)
    if L1 < 1e-5 or L2 < 1e-5:
        return Quaternion(), Quaternion()

    reach_vec = ank_target_w - hip_w
    raw_d = float(reach_vec.length)
    if raw_d < 1e-5:
        return Quaternion(), Quaternion()

    d = max(max(0.08, abs(L1 - L2) + 0.02), min(0.996 * (L1 + L2), raw_d))
    u_axis = reach_vec.normalized()

    fk_chord = ank_fk_w - hip_w
    pole_fk = (u_fk - fk_chord.normalized() * u_fk.dot(fk_chord.normalized())) if fk_chord.length > 1e-4 else Vector((0.0, 0.0, 0.0))
    pole_cand = pole_fk + fwd_hint_w * (0.28 * L1)
    pole_perp = pole_cand - u_axis * pole_cand.dot(u_axis)
    if pole_perp.length < 1e-5:
        fb = fwd_hint_w - u_axis * fwd_hint_w.dot(u_axis)
        pole_perp = fb if fb.length > 1e-5 else Vector((0.0, -1.0, 0.0))
    pole_dir = pole_perp.normalized()

    cos_a = max(-1.0, min(1.0, (L1 * L1 + d * d - L2 * L2) / (2.0 * L1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    knee_ik_w = hip_w + (u_axis * cos_a + pole_dir * sin_a) * L1
    ank_ik_w = hip_w + u_axis * d

    q_du = u_fk.normalized().rotation_difference((knee_ik_w - hip_w).normalized())
    q_dl = (q_du @ l_fk).normalized().rotation_difference((ank_ik_w - knee_ik_w).normalized())
    return q_du, q_dl
