"""Regression tests for Omni3D Studio upgrades distilled from the independent
Woodland Elder Fox Sage cross-DCC audit:
  1. audit_scene.py compositor OUTPUT_FILE muting (prevents silent EXR overwrite EP-06)
     + default Wireframe-on-Shaded & UV Checker engineering diagnostic passes.
  2. o3d audit --exr --match-image & --require-camera resolution/metadata parity gate.
  3. o3d route organic_character_deformable policy (quad retopo, UDIM/32f EXR disp,
     cross-DCC groom curves, 4-part tear-meniscus eyes, backlit thin-skin ear SSS).
  4. Skill docs, guardrails, playbooks, and read-only o3d-supervisor checklist sync.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from o3d.audit.checks import audit_multilayer_exr
from o3d.engines.router import route_task

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_test_exr(path: Path, width: int, height: int, *, camera_attr: str | None = "Cam_Hero") -> None:
    oiio = pytest.importorskip("OpenImageIO")
    spec = oiio.ImageSpec(width, height, 4, oiio.FLOAT)
    spec.channelnames = ("Beauty.R", "Beauty.G", "Beauty.B", "Beauty.A")
    spec.attribute("name", "Beauty")
    spec.attribute("colorInteropID", "lin_ap1_scene")
    if camera_attr is not None:
        spec.attribute("Camera", camera_attr)
    out = oiio.ImageOutput.create(str(path))
    assert out is not None
    arr = np.full((height, width, 4), 0.35, dtype=np.float32)
    arr[:, :, 3] = 1.0
    assert out.open(str(path), spec)
    assert out.write_image(arr)
    out.close()


def test_audit_multilayer_exr_catches_resolution_mismatch_against_beauty(tmp_path: Path):
    """Reproduces the exact 1280x720 EXR vs 1536x2048 Beauty PNG mismatch bug and ensures hard-fail."""
    exr_p = tmp_path / "hero_aov.exr"
    _write_test_exr(exr_p, 128, 72, camera_attr="Cam_Hero_Portrait")

    # Mismatched beauty image (96x128 portrait vs 128x72 landscape EXR) -> MUST hard-fail!
    wrong_png = tmp_path / "beauty_portrait.png"
    Image.new("RGB", (96, 128), (90, 80, 70)).save(wrong_png)
    res_fail = audit_multilayer_exr(
        exr_p,
        expect_layers=["Beauty"],
        match_image=wrong_png,
        require_camera=True,
    )
    assert res_fail["ok"] is True
    assert res_fail["passed"] is False
    assert any("does not match" in iss for iss in res_fail["issues"])
    assert res_fail["expected_size"] == [96, 128]
    assert res_fail["metadata"]["camera"] == "Cam_Hero_Portrait"

    # Matching beauty image (128x72) + valid Camera -> MUST pass!
    ok_png = tmp_path / "beauty_match.png"
    Image.new("RGB", (128, 72), (90, 80, 70)).save(ok_png)
    res_ok = audit_multilayer_exr(
        exr_p,
        expect_layers=["Beauty"],
        match_image=ok_png,
        require_camera=True,
    )
    assert res_ok["passed"] is True
    assert res_ok["issues"] == []


def test_audit_multilayer_exr_require_camera_flags_none_camera(tmp_path: Path):
    """Empty or '<none>' Camera metadata warns by default and hard-fails when require_camera=True."""
    exr_p = tmp_path / "nocam_aov.exr"
    _write_test_exr(exr_p, 64, 64, camera_attr="<none>")

    res_warn = audit_multilayer_exr(exr_p, expect_layers=["Beauty"], require_camera=False)
    assert res_warn["passed"] is True
    assert any("Camera" in w for w in res_warn["warnings"])

    res_hard = audit_multilayer_exr(exr_p, expect_layers=["Beauty"], require_camera=True)
    assert res_hard["passed"] is False
    assert any("Camera" in iss for iss in res_hard["issues"])


def test_audit_scene_mutes_and_restores_compositor_file_outputs():
    """Verify _mute_compositor_file_outputs mutes Blender 4.x/5.x & nested OUTPUT_FILE nodes and restores state."""
    src_path = REPO_ROOT / "bridges" / "blender" / "audit_scene.py"
    src_text = src_path.read_text(encoding="utf-8")

    # Execute only the pure helper definitions without importing bpy
    import ast

    tree = ast.parse(src_text)
    fn_sources = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in {
            "_mute_compositor_file_outputs",
            "_restore_compositor_file_outputs",
        }:
            fn_sources.append(ast.get_source_segment(src_text, node))
    assert len(fn_sources) == 2

    ns: dict = {"Any": object}
    exec("\n\n".join(fn_sources), ns)

    n_top = SimpleNamespace(type="OUTPUT_FILE", bl_idname="CompositorNodeOutputFile", mute=False, node_tree=None)
    n_already = SimpleNamespace(type="OUTPUT_FILE", bl_idname="CompositorNodeOutputFile", mute=True, node_tree=None)
    n_nested = SimpleNamespace(type="OUTPUT_FILE", bl_idname="CompositorNodeOutputFile", mute=False, node_tree=None)
    n_group = SimpleNamespace(type="GROUP", bl_idname="CompositorNodeGroup", mute=False, node_tree=SimpleNamespace(nodes=[n_nested]))
    n_other = SimpleNamespace(type="GLARE", bl_idname="CompositorNodeGlare", mute=False, node_tree=None)
    n_legacy = SimpleNamespace(type="OUTPUT_FILE", bl_idname="CompositorNodeOutputFile", mute=False, node_tree=None)

    fake_scene = SimpleNamespace(
        compositing_node_group=SimpleNamespace(nodes=[n_top, n_already, n_group, n_other]),
        node_tree=SimpleNamespace(nodes=[n_legacy]),
        compositor_effects=[],
    )

    saved = ns["_mute_compositor_file_outputs"](fake_scene)
    assert n_top.mute is True
    assert n_already.mute is True
    assert n_nested.mute is True
    assert n_legacy.mute is True
    assert n_other.mute is False  # Non-file-output nodes untouched

    ns["_restore_compositor_file_outputs"](saved)
    assert n_top.mute is False
    assert n_already.mute is True
    assert n_nested.mute is False
    assert n_legacy.mute is False


def test_audit_scene_and_cli_support_wireframe_uv_checker_and_exr_match_flags():
    audit_scene_src = (REPO_ROOT / "bridges" / "blender" / "audit_scene.py").read_text(encoding="utf-8")
    audit_cli_src = (REPO_ROOT / "o3d" / "audit" / "cli.py").read_text(encoding="utf-8")

    assert 'kind == "wireframe"' in audit_scene_src
    assert 'kind == "uv_checker"' in audit_scene_src
    assert 'passes["wireframe"]' in audit_scene_src
    assert 'passes["uv_checker"]' in audit_scene_src
    assert "_mute_compositor_file_outputs(scene)" in audit_scene_src
    assert "_restore_compositor_file_outputs(muted_file_outputs)" in audit_scene_src

    assert "--match-image" in audit_cli_src
    assert "--require-camera" in audit_cli_src
    assert '"wireframe"' in audit_cli_src
    assert '"uv_checker"' in audit_cli_src


def test_router_triggers_organic_character_deformable_policy():
    """Organic character/creature bust prompts must emit organic_character_deformable routing guardrails."""
    fake_probe = {
        eid: {"installed": True, "status": "ready"}
        for eid in (
            "hunyuan3d",
            "material_maker",
            "pbr_extractor",
            "pymeshlab",
            "open3d",
            "build123d",
            "freecad",
            "mujoco",
            "mitsuba",
            "pycolmap",
            "brush",
            "godot",
            "unreal",
            "houdini",
            "blender",
        )
    }
    res_zh = route_task(
        "设计写实风格的林地年长狐狸贤者胸像级3D资产，包含分层毛发、胡须、粗麻刺绣披肩，3/4逆光人像与微距眼部特写",
        vram_gb=12.0,
        engines_probe=fake_probe,
    )
    assert "organic_character_deformable" in res_zh["shot_scales"]
    assert "macro_closeup" in res_zh["shot_scales"]
    pol = res_zh["asset_sourcing_policy"]["organic_character_deformable"]
    assert "quad_retopo_houdini_quadremesh_or_quadriflow" in pol["preferred_sources"]
    assert "udim_32bit_exr_displacement_bake" in pol["preferred_sources"]
    assert "cross_dcc_groom_curves_alembic_or_usd_basiscurves" in pol["preferred_sources"]
    assert "verify_facial_edge_loop_flow_on_wireframe_on_shaded_plate" in pol["mandatory_checks"]
    assert "bind_thin_skin_sss_thickness_mask_for_backlit_ears_and_nostrils" in pol["mandatory_checks"]


def test_docs_guardrails_and_supervisor_codify_all_four_upgrades():
    playbook = (REPO_ROOT / "references" / "visual-pitfall-playbook.md").read_text(encoding="utf-8")
    lighting = (REPO_ROOT / "references" / "lighting-color-science.md").read_text(encoding="utf-8")
    b5 = (REPO_ROOT / "references" / "blender5-api-pitfalls.md").read_text(encoding="utf-8")
    method = (REPO_ROOT / "references" / "production-methodology.md").read_text(encoding="utf-8")
    skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    agents = (REPO_ROOT / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    sup = (REPO_ROOT / "agents" / "o3d-supervisor.md").read_text(encoding="utf-8")

    assert "### VP-13:" in playbook and "Tear Meniscus Mesh" in playbook
    assert "### EP-06:" in playbook and "--match-image" in playbook
    assert "Tear Meniscus Mesh" in lighting and "Thin-Skin SSS Thickness Mask" in lighting
    assert "CompositorNodeOutputFile" in b5 and "--match-image" in b5
    assert "organic_character_deformable" in method and "wireframe.png" in method
    assert "organic_character_deformable" in skill and "--match-image" in skill
    assert "wireframe.png" in agents and "--match-image" in agents
    assert "wireframe.png" in sup and "uv_checker.png" in sup and "--match-image" in sup
