"""Cross-environment compatibility, 8-harness installation & repository index integrity tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import wave

import numpy as np
from PIL import Image

from o3d.audio.bgm import align_events_to_bpm, detect_bgm_drop_and_beats
from o3d.comp.satsuei_post import generate_video_covers, grade_satsuei_linear
from o3d.installers.harnesses import HARNESS_ORDER, install_harnesses
from o3d.npr.satsuei import generate_anime_face_sdf

REPO = Path(__file__).resolve().parents[1]


def test_repo_plugin_json_and_all_references_indexed() -> None:
    """Both repo-root direct-clone plugin usage AND installed Antigravity plugin must have 100% valid indexes."""
    pj = json.loads((REPO / "plugin.json").read_text(encoding="utf-8"))
    for key in ("skills", "commands", "agents", "rules"):
        entries = pj.get(key) or []
        assert entries, f"Empty {key} in repo plugin.json"
        for rel in entries:
            assert (REPO / rel).is_file(), f"Repo plugin.json {key} -> {rel!r} does not exist!"
    assert (REPO / pj["hooks"]).is_file(), f"Repo plugin.json hooks -> {pj['hooks']!r} missing!"

    # Every single references/**/*.md file must be explicitly indexed in SKILL.md (zero orphan docs)
    skill_txt = (REPO / "SKILL.md").read_text(encoding="utf-8")
    all_refs = sorted(p.relative_to(REPO / "references").as_posix() for p in (REPO / "references").rglob("*.md"))
    assert len(all_refs) >= 20
    for rel in all_refs:
        stem = Path(rel).stem
        fname = Path(rel).name
        assert (rel in skill_txt) or (fname in skill_txt) or (stem in skill_txt), (
            f"Reference doc {rel!r} is NOT indexed in SKILL.md!"
        )

    # Every brace-expanded path in SKILL.md must resolve to a real file
    brace_re = re.compile(r"<SKILL_DIR>/([A-Za-z0-9_./-]*)\{([^}]+)\}([A-Za-z0-9_./-]*)")
    expanded_count = 0
    for m in brace_re.finditer(skill_txt):
        pre, body, suf = m.group(1), m.group(2), m.group(3)
        for item in body.split(","):
            cand = pre + item.strip() + suf
            assert (REPO / cand).is_file(), f"Broken brace-expanded index path in SKILL.md: {cand}"
            expanded_count += 1
    assert expanded_count >= 15

    # Every markdown link across repo docs must resolve cleanly (zero broken relative links)
    md_link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for md in sorted(REPO.rglob("*.md")):
        if ".git" in md.parts or "tests" in md.parts:
            continue
        txt = md.read_text(encoding="utf-8", errors="ignore")
        for m in md_link_re.finditer(txt):
            target = m.group(1).strip()
            if target.startswith(("http://", "https://", "#", "mailto:", "file://", "sidecar://")):
                continue
            clean = target.split("#", 1)[0]
            if not clean:
                continue
            assert (md.parent / clean).resolve().exists(), f"Broken link in {md.relative_to(REPO)}: {target}"


def test_all_8_harnesses_install_cleanly_with_unicode_and_spaces(tmp_path: Path) -> None:
    """Verify all 8 harnesses install valid JSON/TOML/YAML/SKILL indexes under non-ASCII paths with spaces."""
    unicode_home = tmp_path / "用户 目录 space"
    unicode_home.mkdir(parents=True)

    res = install_harnesses(targets="all", dest=unicode_home, dry_run=False, force=True)
    assert res["ok"] is True
    assert set(res["harnesses"]) == set(HARNESS_ORDER)

    # Every JSON & TOML config must parse cleanly
    for jf in unicode_home.rglob("*.json"):
        json.loads(jf.read_text(encoding="utf-8"))
    for tf in unicode_home.rglob("*.toml"):
        tomllib.loads(tf.read_text(encoding="utf-8"))

    # Exactly 8 SKILL.md files (1 unified omni3d skill per harness), zero unexpanded <SKILL_DIR>, zero bare refs
    skill_mds = sorted(unicode_home.rglob("SKILL.md"))
    assert len(skill_mds) == len(HARNESS_ORDER)
    for sf in skill_mds:
        txt = sf.read_text(encoding="utf-8")
        assert "<SKILL_DIR>" not in txt, f"Unexpanded <SKILL_DIR> in {sf}"
        assert "name: omni3d" in txt[:220], f"Missing unified name: omni3d in {sf}"
        for m in re.finditer(r"(?:references|bridges)/[A-Za-z0-9_./-]+\.(?:md|py|jsx)", txt):
            prev = txt[max(0, m.start() - 2) : m.start()]
            assert prev.endswith("/"), f"Bare relative path {m.group(0)!r} without expanded SKILL_DIR in {sf}"

    # Antigravity installed plugin must be 100% self-consistent
    agy_plug = unicode_home / ".gemini" / "config" / "plugins" / "omni3d-studio"
    agy_pj = json.loads((agy_plug / "plugin.json").read_text(encoding="utf-8"))
    for key in ("skills", "commands", "agents", "rules"):
        for rel in agy_pj.get(key, []):
            assert (agy_plug / rel).is_file(), f"Missing {rel} inside installed Antigravity plugin"
    assert (agy_plug / agy_pj["hooks"]).is_file()


def test_clean_env_unicode_paths_and_zero_optional_deps_fallback(tmp_path: Path) -> None:
    """Verify core CLI, routing, SDF, Satsuei grade, covers & WAV beat-analysis work without optional packages."""
    clean_dir = tmp_path / "洁净 空间"
    clean_dir.mkdir(parents=True)

    # Create a tiny synthetic 120 BPM WAV
    wav_p = clean_dir / "beat120.wav"
    sr = 16000
    sig = np.zeros(sr * 2, dtype=np.float32)
    for b_s in (0.0, 0.5, 1.0, 1.5):
        i0 = int(b_s * sr)
        sig[i0 : i0 + 800] = 0.7 * np.sin(2.0 * np.pi * 440.0 * np.arange(800) / sr)
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(wav_p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    # Subprocess with ALL optional third-party packages hidden (tests base install compatibility!)
    code = r"""
import sys
from pathlib import Path
import numpy as np
from PIL import Image

BLOCKED = {
    "scipy", "cv2", "trimesh", "soundfile", "pyloudnorm", "build123d",
    "manifold3d", "coacd", "xatlas", "pymeshlab", "open3d", "mujoco",
    "mitsuba", "pycolmap", "OpenImageIO", "opentimelineio", "playwright", "torch", "uipc",
}
orig_meta = list(sys.meta_path)
class _HideOptional:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".", 1)[0] in BLOCKED:
            return None
        for f in orig_meta:
            if hasattr(f, "find_spec"):
                spec = f.find_spec(fullname, path, target)
                if spec is not None:
                    return spec
        return None
sys.meta_path = [_HideOptional()]

td = Path(sys.argv[1])
wav_p = Path(sys.argv[2])
from o3d.engines.registry import probe_all_engines
from o3d.engines.router import route_task
from o3d.npr.character_router import route_npr_character_shot
from o3d.npr.satsuei import generate_anime_face_sdf
from o3d.comp.satsuei_post import grade_satsuei_linear, generate_video_covers
from o3d.audio.bgm import align_events_to_bpm, detect_bgm_drop_and_beats

probe = probe_all_engines(use_smoke_cache=False)
r = route_task("anime girl hair tuck behind ear", enrich=True, engines_probe=probe)
assert r["domain"] == "D5" and r["active_pitfalls"]
assert route_npr_character_shot("anime girl hair tuck behind ear")["ok"] is True

sdf = generate_anime_face_sdf(td / "sdf.png", size=64, use_binary=False)
assert sdf["ok"] is True and (td / "sdf.png").is_file()

im = td / "in.png"
Image.fromarray(np.full((64, 64, 3), 120, dtype=np.uint8)).save(im)
assert grade_satsuei_linear(im, td / "out.png")["ok"] is True
assert generate_video_covers(im, td / "cov", title="测试封面", aspects=("16:9",))["count"] == 2
assert align_events_to_bpm([0.74, 1.51], bpm=80.0)["aligned_times_s"] == [0.75, 1.5]
det = detect_bgm_drop_and_beats(wav_p)
assert det["ok"] is True and 115.0 <= det["estimated_bpm"] <= 125.0
print("ZERO_OPT_DEPS_PASS")
"""
    env = dict(os.environ)
    env["O3D_HOME"] = str(clean_dir / "o3d_home")
    env["PYTHONPATH"] = str(REPO)
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code, str(clean_dir), str(wav_p)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        check=False,
    )
    assert proc.returncode == 0 and "ZERO_OPT_DEPS_PASS" in proc.stdout, (
        f"Base-only compatibility check failed (rc={proc.returncode}): {proc.stdout}\n{proc.stderr}"
    )


def test_manifold3d_v3_exception_and_cp1252_cli_utf8_compatibility(tmp_path: Path) -> None:
    """Verify `_safe_construct_manifold` handles manifold3d>=3.3 ManifoldError & CLI handles cp1252 locale."""
    import types
    from o3d.cad.mesh_hygiene import _safe_construct_manifold

    class _FakeManifoldError(RuntimeError):
        pass

    class _RaisingManifold:
        def __init__(self, _mesh):
            raise _FakeManifoldError("Not manifold")

    fake_m3 = types.SimpleNamespace(Manifold=_RaisingManifold)
    mf, ok, status = _safe_construct_manifold(fake_m3, object())
    assert mf is None and ok is False and "Not manifold" in status

    # Simulate English Windows cp1252 console encoding without `-X utf8`
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp1252"
    env.pop("PYTHONUTF8", None)
    proc = subprocess.run(
        [sys.executable, "-m", "o3d", "npr", "char-route", "二次元少女腾空星跳比耶欢呼", "--json"],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"CLI failed under cp1252: {proc.stderr}"
    assert "flowhmr_sam3d_wilor_v3" in proc.stdout

