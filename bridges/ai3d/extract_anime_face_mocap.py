"""Portable Self-Calibrating 68-pt Anime Facial Mocap & Iris Gaze Extractor (`bridges/ai3d/extract_anime_face_mocap.py`).

Resolves `O3D_HOME` dynamically without hardcoded machine paths.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort
from rtmlib import RTMPose3d, YOLOX
from scipy.signal import savgol_filter

_BRIDGES_BLENDER = Path(__file__).resolve().parents[1] / "blender"
if str(_BRIDGES_BLENDER) not in sys.path:
    sys.path.insert(0, str(_BRIDGES_BLENDER))

from npr_expression_bus import CANONICAL_CHANNELS, stylize_mocap_curves_popreq  # noqa: E402


def resolve_o3d_home() -> Path:
    env_home = os.environ.get("O3D_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    cfg_file = Path.home() / ".omni3d" / "config.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("home"):
                return Path(str(data["home"])).expanduser().resolve()
        except Exception:
            pass
    return (Path.home() / ".omni3d").resolve()


def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))


def _eye_ear_and_gaze(gray: np.ndarray, pts6: np.ndarray) -> tuple[float, float, float]:
    horiz = max(1.5, _dist(pts6[0], pts6[3]))
    vert = 0.5 * (_dist(pts6[1], pts6[5]) + _dist(pts6[2], pts6[4]))
    ear = vert / horiz
    h_img, w_img = gray.shape[:2]
    x0 = max(0, int(np.floor(pts6[:, 0].min())) + 1)
    x1 = min(w_img, int(np.ceil(pts6[:, 0].max())) - 1)
    y0 = max(0, int(np.floor(pts6[:, 1].min())) + 1)
    y1 = min(h_img, int(np.ceil(pts6[:, 1].max())) - 1)
    if x1 - x0 < 4 or y1 - y0 < 3 or ear < 0.14:
        return ear, 0.0, 0.0
    patch = gray[y0:y1, x0:x1].astype(np.float32)
    p75 = float(np.percentile(patch, 75))
    weights = np.maximum(0.0, p75 - patch) ** 2
    w_sum = float(weights.sum())
    if w_sum < 1e-3:
        return ear, 0.0, 0.0
    ys, xs = np.mgrid[y0:y1, x0:x1]
    cx_iris = float((xs * weights).sum() / w_sum)
    cy_iris = float((ys * weights).sum() / w_sum)
    cx_box = 0.5 * (pts6[0, 0] + pts6[3, 0])
    cy_box = 0.5 * (pts6[1:3, 1].mean() + pts6[4:6, 1].mean())
    gx = float(np.clip((cx_iris - cx_box) / (0.35 * horiz), -1.0, 1.0))
    gy = float(np.clip(-(cy_iris - cy_box) / max(1.5, 0.45 * vert), -1.0, 1.0))
    return ear, gx, gy


def smooth_1d(arr: np.ndarray, win: int = 7, poly: int = 2) -> np.ndarray:
    return savgol_filter(arr, window_length=win, polyorder=poly, mode="interp") if len(arr) >= win else arr.copy()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--v2m-models", default="")
    ap.add_argument("--max-frames", type=int, default=144)
    args = ap.parse_args()

    t0 = time.perf_counter()
    home = resolve_o3d_home()
    v2m_dir = Path(args.v2m_models).expanduser().resolve() if args.v2m_models else (home / "models" / "video2mocap")
    video_path = Path(args.video).expanduser().resolve()
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(video_path))
    frames_bgr = []
    while len(frames_bgr) < args.max_frames:
        ok, frm = cap.read()
        if not ok:
            break
        frames_bgr.append(frm)
    cap.release()
    n_f = len(frames_bgr)
    h_img, w_img = frames_bgr[0].shape[:2]

    ort_dev = "cuda" if "CUDAExecutionProvider" in ort.get_available_providers() else "cpu"
    det_model = YOLOX(str(v2m_dir / "yolox_m_humanart.onnx"), model_input_size=(640, 640), backend="onnxruntime", device=ort_dev)
    pose_model = RTMPose3d(str(v2m_dir / "rtmw3d-x_384x288.onnx"), model_input_size=(288, 384), backend="onnxruntime", device=ort_dev)

    face68_2d = np.zeros((n_f, 68, 2), dtype=np.float32)
    prev_bb = None
    cx_img = 0.5 * w_img
    for fi, bgr in enumerate(frames_bgr):
        if fi % 4 == 0 or prev_bb is None:
            bbs = det_model(bgr)
            if len(bbs) > 0:
                sc_b = [(b[3] - b[1]) - abs(0.5 * (b[0] + b[2]) - cx_img) * 0.45 for b in bbs]
                prev_bb = bbs[int(np.argmax(sc_b))][:4]
            elif prev_bb is None:
                prev_bb = np.array([w_img * 0.18, h_img * 0.04, w_img * 0.82, h_img * 0.98], dtype=np.float32)
        _, _, _, uv_all = pose_model(bgr, bboxes=[prev_bb])
        face68_2d[fi] = uv_all[0, 23:91]

    ear_l_arr, ear_r_arr, gx_arr, gy_arr = np.zeros(n_f), np.zeros(n_f), np.zeros(n_f), np.zeros(n_f)
    brow_h_arr, brow_pinch_arr, brow_sad_arr = np.zeros(n_f), np.zeros(n_f), np.zeros(n_f)
    mar_arr, mwr_arr, smile_arr = np.zeros(n_f), np.zeros(n_f), np.zeros(n_f)
    head_pitch, head_roll, head_yaw = np.zeros(n_f), np.zeros(n_f), np.zeros(n_f)

    for fi in range(n_f):
        gray = cv2.cvtColor(frames_bgr[fi], cv2.COLOR_BGR2GRAY)
        p = face68_2d[fi]
        r_eye, l_eye = p[36:42], p[42:48]
        r_c, l_c = r_eye.mean(axis=0), l_eye.mean(axis=0)
        iod = max(8.0, _dist(l_c, r_c))
        ear_r, gx_r, gy_r = _eye_ear_and_gaze(gray, r_eye)
        ear_l, gx_l, gy_l = _eye_ear_and_gaze(gray, l_eye)
        ear_r_arr[fi], ear_l_arr[fi] = ear_r, ear_l
        gx_arr[fi], gy_arr[fi] = 0.5 * (gx_l + gx_r), 0.5 * (gy_l + gy_r)

        r_br, l_br = p[17:22], p[22:27]
        brow_h_arr[fi] = 0.5 * ((r_c[1] - r_br.mean(axis=0)[1]) + (l_c[1] - l_br.mean(axis=0)[1])) / iod
        brow_pinch_arr[fi] = _dist(r_br[4], l_br[0]) / iod
        brow_sad_arr[fi] = 0.5 * ((r_br[0, 1] - r_br[4, 1]) + (l_br[4, 1] - l_br[0, 1])) / iod

        mwr_arr[fi] = _dist(p[48], p[54]) / iod
        mar_arr[fi] = max(_dist(p[62], p[66]) / iod, max(0.0, _dist(p[51], p[57]) / iod - 0.08) * 0.75)
        smile_arr[fi] = (0.5 * (p[51, 1] + p[57, 1]) - 0.5 * (p[48, 1] + p[54, 1])) / iod

        eye_vec = l_c - r_c
        head_roll[fi] = math.degrees(math.atan2(float(eye_vec[1]), float(max(1.0, eye_vec[0]))))
        dr, dl = _dist(p[30], p[0]), _dist(p[30], p[16])
        head_yaw[fi] = float(np.clip((dr - dl) / max(8.0, dr + dl) * 68.0, -32.0, 32.0))
        head_pitch[fi] = (p[30, 1] - 0.5 * (l_c[1] + r_c[1])) / iod

    ear_l_s = savgol_filter(ear_l_arr, 3, 1, mode="interp") if n_f >= 5 else ear_l_arr
    ear_r_s = savgol_filter(ear_r_arr, 3, 1, mode="interp") if n_f >= 5 else ear_r_arr
    brow_h_s, brow_pinch_s, brow_sad_s = smooth_1d(brow_h_arr), smooth_1d(brow_pinch_arr), smooth_1d(brow_sad_arr)
    mar_s, mwr_s, smile_s = smooth_1d(mar_arr, 5), smooth_1d(mwr_arr, 5), smooth_1d(smile_arr, 5)
    gx_s, gy_s = smooth_1d(gx_arr, 5), smooth_1d(gy_arr, 5)

    n_cal = min(4, n_f)
    ear_l_0 = max(float(np.median(ear_l_s[:n_cal])), float(np.percentile(ear_l_s, 70)) * 0.92)
    ear_r_0 = max(float(np.median(ear_r_s[:n_cal])), float(np.percentile(ear_r_s, 70)) * 0.92)
    bh_0, bp_0, bsad_0 = float(np.median(brow_h_s[:n_cal])), float(np.median(brow_pinch_s[:n_cal])), float(np.median(brow_sad_s[:n_cal]))
    mar_0, mwr_0, sm_0 = float(np.median(mar_s[:n_cal])), max(0.18, float(np.median(mwr_s[:n_cal]))), float(np.median(smile_s[:n_cal]))
    gx_0, gy_0 = float(np.median(gx_s[:n_cal])), float(np.median(gy_s[:n_cal]))

    head_deg = np.stack([
        np.clip((smooth_1d(head_pitch, 9) - float(np.median(head_pitch[:n_cal]))) * 62.0, -20.0, 20.0),
        np.clip(smooth_1d(head_roll, 9) - float(np.median(head_roll[:n_cal])), -22.0, 22.0),
        np.clip(smooth_1d(head_yaw, 9) - float(np.median(head_yaw[:n_cal])), -28.0, 28.0),
    ], axis=-1)

    raw_seq = []
    for fi in range(n_f):
        ch = {k: 0.0 for k in CANONICAL_CHANNELS}
        rl, rr = ear_l_s[fi] / max(0.08, ear_l_0), ear_r_s[fi] / max(0.08, ear_r_0)
        ch["blink_l"] = float(np.clip((0.72 - rl) / 0.42, 0.0, 1.0))
        ch["blink_r"] = float(np.clip((0.72 - rr) / 0.42, 0.0, 1.0))
        ch["eye_wide"] = float(np.clip((0.5 * (rl + rr) - 1.05) / 0.22, 0.0, 1.0))

        dbh, dbp, dbsad = brow_h_s[fi] - bh_0, bp_0 - brow_pinch_s[fi], brow_sad_s[fi] - bsad_0
        ch["brow_up"] = float(np.clip(dbh / 0.075, 0.0, 1.0))
        ch["brow_angry"] = float(np.clip((-dbh * 0.8 + max(0.0, dbp) * 1.1) / 0.075, 0.0, 1.0))
        ch["brow_sad"] = float(np.clip(dbsad / 0.065, 0.0, 1.0)) * (1.0 - ch["brow_angry"] * 0.7)

        d_mar = max(0.0, mar_s[fi] - mar_0 * 0.85)
        w_ratio = mwr_s[fi] / mwr_0
        d_smile = smile_s[fi] - sm_0
        if w_ratio < 0.995:
            smile_score = 0.0
        else:
            w_gate = float(np.clip((w_ratio - 0.995) / 0.055, 0.0, 1.0))
            smile_score = float(np.clip(((d_smile * 8.5) + max(0.0, w_ratio - 1.02) * 4.2) * w_gate, 0.0, 1.0))
            if ch["brow_angry"] > 0.28 and w_ratio < 1.06:
                smile_score *= 0.15
        ch["mouth_smile"] = smile_score
        if smile_score > 0.48 and 0.5 * (rl + rr) < 0.88:
            ch["eye_smile"] = float(np.clip((0.92 - 0.5 * (rl + rr)) * 2.3, 0.35, 1.0))
            ch["blink_l"] *= 0.15
            ch["blink_r"] *= 0.15

        open_norm = float(np.clip(d_mar / 0.20, 0.0, 1.0))
        if open_norm > 0.08:
            if w_ratio < 0.985:
                ch["mouth_surprise"] = open_norm if (ch["eye_wide"] > 0.18 or ch["brow_up"] > 0.22 or smile_score < 0.15) else 0.0
                ch["oh"] = open_norm * 0.80
            elif w_ratio > 1.07 and open_norm < 0.52:
                ch["ee"], ch["ih"] = open_norm * 0.85, open_norm * 0.35
            else:
                ch["aa"] = open_norm
        if ch["brow_angry"] > 0.35 and smile_score < 0.15 and open_norm < 0.35:
            ch["mouth_angry"] = float(np.clip(ch["brow_angry"] * 0.85 + max(0.0, -d_smile * 6.0), 0.0, 1.0))

        ch["gaze_x"] = float(np.clip((gx_s[fi] - gx_0) * 1.35, -1.0, 1.0))
        ch["gaze_y"] = float(np.clip((gy_s[fi] - gy_0) * 1.35, -1.0, 1.0))
        raw_seq.append(ch)

    stylized_seq = stylize_mocap_curves_popreq(raw_seq, hold_step=2)
    out_json = out_dir / "anime_face_mocap.json"
    out_json.write_text(
        json.dumps({"ok": True, "n_frames": n_f, "elapsed_s": round(time.perf_counter() - t0, 2), "head_euler_xyz_deg": np.round(head_deg, 3).tolist(), "raw_24fps": raw_seq, "popreq_stylized": stylized_seq}, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({"ok": True, "out_json": str(out_json), "n_frames": n_f}))


if __name__ == "__main__":
    main()
