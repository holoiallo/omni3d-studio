"""Tier 2 MuJoCo 240Hz Multi-Body Rigid Prop Contact Solver (`bridges/physics/mujoco_rigid_contact.py`).

Zero hardcoded paths; runs inside `<O3D_HOME>/venv-physics` (`mujoco`) taking exported character
limb capsule JSON (`colliders_json`) and outputting exact 6-DOF rigid-body prop trajectories.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
import mujoco
import numpy as np


def simulate_character_prop_collisions(colliders_json: Path, out_json: Path, substeps: int = 10) -> dict:
    t0 = time.perf_counter()
    cdata = json.loads(colliders_json.read_text(encoding="utf-8"))
    frames = cdata["frames"]
    n_f = len(frames)
    steps_geo = cdata.get("terrace_steps", [])
    props_spec = cdata.get("props_spec", [])

    fps = float(cdata.get("fps", 24.0))
    dt_sub = 1.0 / (fps * substeps)

    xml_lines = [
        '<mujoco model="o3d_npr_tier2_contact">',
        f'  <option timestep="{dt_sub:.7f}" gravity="0 0 -9.81" integrator="implicitfast" cone="elliptic"/>',
        '  <default><geom friction="0.62 0.015 0.002" solref="0.024 1.0" condim="4"/></default>',
        '  <worldbody>',
        '    <geom name="ground" type="plane" pos="0 0 0" size="30 30 0.1"/>',
    ]
    for nm, cx, cy, cz0, sx, sy, hz in steps_geo:
        xml_lines.append(f'    <geom name="{nm}" type="box" pos="{cx:.4f} {cy:.4f} {cz0 + 0.5 * hz:.4f}" size="{0.5 * sx:.4f} {0.5 * sy:.4f} {0.5 * hz:.4f}"/>')

    seg_keys = list(frames[0].keys())
    for sk in seg_keys:
        s0 = frames[0][sk]
        xml_lines.append(f'    <body name="mocap_{sk}" mocap="true" pos="{s0["pos"][0]} {s0["pos"][1]} {s0["pos"][2]}">')
        xml_lines.append(f'      <geom name="g_{sk}" type="capsule" size="{s0["radius"]} {s0["half_len"]}"/>')
        xml_lines.append("    </body>")

    for pname, pshape, psize, ppos, pmass in props_spec:
        xml_lines.append(f'    <body name="{pname}" pos="{ppos[0]:.4f} {ppos[1]:.4f} {ppos[2]:.4f}"><freejoint name="fj_{pname}"/>')
        if pshape == "box":
            xml_lines.append(f'      <geom name="g_{pname}" type="box" size="{psize[0]:.4f} {psize[1]:.4f} {psize[2]:.4f}" mass="{pmass}"/>')
        else:
            xml_lines.append(f'      <geom name="g_{pname}" type="cylinder" size="{psize[0]:.4f} {psize[1]:.4f}" mass="{pmass}"/>')
        xml_lines.append("    </body>")

    xml_lines.append("  </worldbody></mujoco>")
    model = mujoco.MjModel.from_xml_string("\n".join(xml_lines))
    data = mujoco.MjData(model)

    prop_ids = [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, p[0]) for p in props_spec]
    trajs = {p[0]: [] for p in props_spec}
    max_spd = 0.0

    for fi in range(n_f):
        f_prev, f_cur = frames[max(0, fi - 1)], frames[fi]
        for s_sub in range(substeps):
            alpha = (s_sub + 1) / substeps
            for sk_i, sk in enumerate(seg_keys):
                data.mocap_pos[sk_i] = (1.0 - alpha) * np.array(f_prev[sk]["pos"]) + alpha * np.array(f_cur[sk]["pos"])
                data.mocap_quat[sk_i] = f_cur[sk]["quat_wxyz"]
            mujoco.mj_step(model, data)
        for idx_p, p in enumerate(props_spec):
            bid = prop_ids[idx_p]
            max_spd = max(max_spd, float(np.linalg.norm(data.cvel[bid, 3:])))
            trajs[p[0]].append([round(x, 5) for x in (data.xpos[bid].tolist() + data.xquat[bid].tolist())])

    out = {
        "ok": True,
        "engine": f"MuJoCo {mujoco.__version__}",
        "solve_time_s": round(time.perf_counter() - t0, 3),
        "max_prop_speed_mps": round(max_spd, 2),
        "props": [{"name": p[0], "shape": p[1], "size": p[2], "traj": trajs[p[0]]} for p in props_spec],
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--colliders", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    res = simulate_character_prop_collisions(Path(args.colliders).expanduser().resolve(), Path(args.out).expanduser().resolve())
    print(json.dumps({"ok": True, "solve_time_s": res["solve_time_s"], "max_prop_speed_mps": res["max_prop_speed_mps"]}))


if __name__ == "__main__":
    main()
