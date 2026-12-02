"""F05 Opaque-Box E2E Tests: Built-in Kits, 10 Bibles, 20 IES Profiles & WebGPU Base."""

from __future__ import annotations

import re
from pathlib import Path

from .assertions import assert_valid_blend_header, assert_valid_ies_file
from .fixtures import E2EContext
from .registry import e2e_test

_DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]" + chr(58) + r"(?:/|\\)")


@e2e_test(
    test_id="F05_T1_01",
    feature="F05",
    tier=1,
    milestone="M0",
    title="10+ distilled references/*.md bibles and D1-D7 domain coverage",
    tags=("m0", "docs", "references"),
)
def test_f05_t1_01_ten_bibles_and_d1_d7_coverage(ctx: E2EContext) -> None:
    refs_dir = ctx.require_repo_path("references")
    md_files = sorted(refs_dir.rglob("*.md"))
    assert len(md_files) >= 10, f"Expected >= 10 reference markdown files, found {len(md_files)}"

    names = {p.name.lower() for p in md_files}
    for required in (
        "cinematography-bible.md",
        "lighting-color-science.md",
        "spatial-physics-rules.md",
        "blender5-api-pitfalls.md",
    ):
        assert required in names, f"Missing required reference bible: {required}"

    domains_dir = refs_dir / "domains"
    assert domains_dir.is_dir(), "Missing references/domains/ directory"
    domain_files = [p.name.upper() for p in domains_dir.glob("*.md")]
    for d in ("D1", "D2", "D3", "D4", "D5", "D6", "D7"):
        assert any(d in fname for fname in domain_files), f"Missing domain reference for {d}"


@e2e_test(
    test_id="F05_T1_02",
    feature="F05",
    tier=1,
    milestone="M0",
    title="Three pure-node .blend kits present, valid, and under 15 MB total",
    tags=("m0", "kits", "blend"),
)
def test_f05_t1_02_three_blend_kits_valid_and_compact(ctx: E2EContext) -> None:
    kits_dir = ctx.require_repo_path("assets/kits")
    expected = ("kit_geonodes.blend", "kit_openpbr.blend", "kit_cameras_lights.blend")
    total_bytes = 0
    for name in expected:
        kpath = kits_dir / name
        assert kpath.is_file(), f"Missing kit file: {kpath}"
        assert_valid_blend_header(kpath)
        total_bytes += kpath.stat().st_size

    assert total_bytes < 15 * 1024 * 1024, (
        f"Combined .blend kits size {total_bytes / (1024*1024):.2f} MB >= 15 MB"
    )


@e2e_test(
    test_id="F05_T1_03",
    feature="F05",
    tier=1,
    milestone="M0",
    title="20+ CC0 .ies photometric profiles valid IESNA format",
    tags=("m0", "ies", "lighting"),
)
def test_f05_t1_03_twenty_ies_profiles_valid(ctx: E2EContext) -> None:
    ies_dir = ctx.require_repo_path("assets/ies")
    ies_files = sorted(ies_dir.glob("*.ies"))
    assert len(ies_files) >= 20, f"Expected >= 20 .ies files, found {len(ies_files)}"
    for ies in ies_files:
        assert_valid_ies_file(ies)


@e2e_test(
    test_id="F05_T1_04",
    feature="F05",
    tier=1,
    milestone="M0",
    title="assets/webgpu_viewer template presence and WebGPU/Three.js structure",
    tags=("m0", "webgpu", "template"),
)
def test_f05_t1_04_webgpu_viewer_template_present(ctx: E2EContext) -> None:
    viewer_dir = ctx.require_repo_path("assets/webgpu_viewer")
    index_html = viewer_dir / "index.html"
    assert index_html.is_file(), f"Missing {index_html}"

    combined = "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(viewer_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in {".html", ".js", ".mjs", ".ts"}
    )
    assert any(tok in combined for tok in ("navigator.gpu", "WebGPURenderer", "webgpu", "THREE")), (
        "assets/webgpu_viewer must reference WebGPU or Three.js renderer"
    )


@e2e_test(
    test_id="F05_T1_05",
    feature="F05",
    tier=1,
    milestone="M0",
    title="blender5-api-pitfalls.md and spatial-physics-rules.md key directives",
    tags=("m0", "docs", "blender5"),
)
def test_f05_t1_05_key_reference_directives(ctx: E2EContext) -> None:
    pitfalls = ctx.require_repo_path("references/blender5-api-pitfalls.md").read_text(encoding="utf-8")
    spatial = ctx.require_repo_path("references/spatial-physics-rules.md").read_text(encoding="utf-8")

    assert "BLENDER_EEVEE" in pitfalls
    assert "compositor_effects" in pitfalls or "NodeGroupOutput" in pitfalls
    assert "MULTI_LAYER_IMAGE" in pitfalls
    assert "Principled BSDF" in pitfalls

    assert "Z-up" in spatial or "Z up" in spatial
    assert "1m" in spatial or "1 meter" in spatial.lower() or "1 unit = 1" in spatial.lower()


@e2e_test(
    test_id="F05_T1_06",
    feature="F05",
    tier=1,
    milestone="M0",
    title="assets/ free of .blend1 backups and under 25 MB budget",
    tags=("m0", "assets", "hygiene"),
)
def test_f05_t1_06_assets_clean_and_compact(ctx: E2EContext) -> None:
    assets_dir = ctx.require_repo_path("assets")
    total_bytes = 0
    backups: list[str] = []
    for p in assets_dir.rglob("*"):
        if p.is_file():
            if p.suffix.lower() in {".blend1", ".blend2"}:
                backups.append(str(p.relative_to(assets_dir)))
            total_bytes += p.stat().st_size

    assert not backups, f"Backup files found in assets/: {backups}"
    assert total_bytes < 25 * 1024 * 1024, f"assets/ size {total_bytes / (1024*1024):.2f} MB >= 25 MB"


@e2e_test(
    test_id="F05_T2_01",
    feature="F05",
    tier=2,
    milestone="M0",
    title="Photometric BVA consistency on all .ies profiles",
    tags=("m0", "ies", "bva"),
)
def test_f05_t2_01_ies_photometric_bva(ctx: E2EContext) -> None:
    ies_dir = ctx.require_repo_path("assets/ies")
    ies_files = sorted(ies_dir.glob("*.ies"))
    assert len(ies_files) >= 20
    for ies in ies_files:
        info = assert_valid_ies_file(ies)
        assert info["n_vert"] >= 1
        assert info["n_horiz"] >= 1
        assert info["multiplier"] > 0.0
        assert info["candela_count"] == info["n_vert"] * info["n_horiz"]


@e2e_test(
    test_id="F05_T2_02",
    feature="F05",
    tier=2,
    milestone="M0",
    title=".blend kit binary integrity and non-stub size BVA",
    tags=("m0", "kits", "bva"),
)
def test_f05_t2_02_blend_kits_non_stub_bva(ctx: E2EContext) -> None:
    kits_dir = ctx.require_repo_path("assets/kits")
    for name in ("kit_geonodes.blend", "kit_openpbr.blend", "kit_cameras_lights.blend"):
        kpath = kits_dir / name
        assert kpath.is_file(), f"Missing kit {name}"
        sz = kpath.stat().st_size
        assert 10_240 <= sz < 10 * 1024 * 1024, f"Kit {name} size {sz} outside [10KB, 10MB)"
        assert_valid_blend_header(kpath)


@e2e_test(
    test_id="F05_T2_03",
    feature="F05",
    tier=2,
    milestone="M0",
    title="references/*.md non-stub length and zero placeholder markers BVA",
    tags=("m0", "docs", "bva"),
)
def test_f05_t2_03_references_non_stub_no_todos(ctx: E2EContext) -> None:
    refs_dir = ctx.require_repo_path("references")
    placeholder_re = re.compile(r"\b(?:TODO|TBD|FIXME)\b")
    md_files = sorted(refs_dir.rglob("*.md"))
    assert md_files
    for md in md_files:
        raw = md.read_bytes()
        assert len(raw) >= 500, f"Stub reference doc (< 500 bytes): {md.relative_to(refs_dir)}"
        text = raw.decode("utf-8", errors="strict")
        m = placeholder_re.search(text)
        assert m is None, f"Placeholder {m.group(0)!r} found in {md.relative_to(refs_dir)}"


@e2e_test(
    test_id="F05_T2_04",
    feature="F05",
    tier=2,
    milestone="M0",
    title="assets/webgpu_viewer static HTML/JS hygiene and relative asset check",
    tags=("m0", "webgpu", "hygiene"),
)
def test_f05_t2_04_webgpu_viewer_static_hygiene(ctx: E2EContext) -> None:
    index_html = ctx.require_repo_path("assets/webgpu_viewer/index.html")
    viewer_dir = index_html.parent

    html_text = index_html.read_text(encoding="utf-8", errors="strict")
    low = html_text.lower()
    assert "<!doctype html>" in low or "<html" in low

    for asset_file in sorted(viewer_dir.rglob("*")):
        if not asset_file.is_file() or asset_file.suffix.lower() not in {".html", ".js", ".mjs", ".css"}:
            continue
        txt = asset_file.read_text(encoding="utf-8", errors="strict")
        assert not _DRIVE_PATH_RE.search(txt), f"Hardcoded drive path in {asset_file}"
        assert "file://" not in txt.lower(), f"Hardcoded file:// URI in {asset_file}"

    for m in re.finditer(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", html_text, re.IGNORECASE):
        ref = m.group(1).strip()
        if ref.startswith(("http://", "https://", "data:", "#", "//")):
            continue
        clean_ref = ref.split("?", 1)[0].split("#", 1)[0].lstrip("/")
        if clean_ref:
            assert (viewer_dir / clean_ref).exists(), f"Broken local asset reference {ref!r} in index.html"


@e2e_test(
    test_id="F05_T2_05",
    feature="F05",
    tier=2,
    milestone="M0",
    title="assets/ies filename uniqueness and zero binary/null-byte corruption",
    tags=("m0", "ies", "hygiene"),
)
def test_f05_t2_05_ies_filename_uniqueness_and_encoding(ctx: E2EContext) -> None:
    ies_dir = ctx.require_repo_path("assets/ies")
    ies_files = sorted(ies_dir.glob("*.ies"))
    seen: set[str] = set()
    for ies in ies_files:
        key = ies.name.lower()
        assert key not in seen, f"Case-insensitive duplicate IES filename: {ies.name}"
        seen.add(key)
        raw = ies.read_bytes()
        assert len(raw) > 0 and b"\x00" not in raw
        raw.decode("utf-8", errors="strict")


@e2e_test(
    test_id="F05_T2_06",
    feature="F05",
    tier=2,
    milestone="M0",
    title="references/ zero null-byte and UTF-8 replacement character check",
    tags=("m0", "docs", "encoding"),
)
def test_f05_t2_06_references_encoding_hygiene(ctx: E2EContext) -> None:
    refs_dir = ctx.require_repo_path("references")
    for md in sorted(refs_dir.rglob("*.md")):
        raw = md.read_bytes()
        assert b"\x00" not in raw, f"Null byte found in {md}"
        text = raw.decode("utf-8", errors="strict")
        assert "\ufffd" not in text, f"Unicode replacement char U+FFFD found in {md}"
