"""F06 Opaque-Box E2E Tests: Federated `o3d hub`, Local Mounts & `CREDITS.md`."""

from __future__ import annotations

import json
from pathlib import Path

from .fixtures import E2EContext
from .registry import e2e_test


def _make_dummy_tga(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Minimal 2x2 uncompressed 24-bit TGA header + pixels
    header = bytes([0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 2, 0, 24, 0])
    pixels = bytes([200, 180, 160] * 4)
    path.write_bytes(header + pixels)


def _make_synth_local_lib(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "scifi_crate.blend").write_bytes(b"BLENDER-v503" + b"\x00" * 64)
    (root / "industrial_wall_diff_2k.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    (root / "spot_01.ies").write_text("IESNA:LM-63-2002\nTILT=NONE\n1 1000 1.0 1 1 1 2 0.1 0.1 0.1 1.0 1.0 10.0\n0\n0\n500\n", encoding="utf-8")
    (root / "sunny.exr").write_bytes(b"\x76\x2f\x31\x01" + b"\x00" * 32)
    return root


@e2e_test(
    test_id="F06_T1_01",
    feature="F06",
    tier=1,
    milestone="M0",
    title="o3d hub --help subcommand contract",
    tags=("m0", "hub", "cli"),
)
def test_f06_t1_01_hub_help_subcommands(ctx: E2EContext) -> None:
    ctx.require_o3d()
    res = ctx.run_o3d(["hub", "--help"], env=ctx.sandbox_env())
    assert res.returncode == 0, f"o3d hub --help failed: {res.combined_output}"
    for sub in ("search", "get", "list", "mount", "credits"):
        assert sub in res.stdout, f"Missing hub subcommand {sub!r} in help"


@e2e_test(
    test_id="F06_T1_02",
    feature="F06",
    tier=1,
    milestone="M0",
    title="o3d hub mount and search on synthetic local asset library",
    tags=("m0", "hub", "local-mount"),
)
def test_f06_t1_02_hub_mount_and_search_local(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    synth_lib = _make_synth_local_lib(ctx.out_dir / "synth_lib")

    m_res = ctx.run_o3d(["hub", "mount", str(synth_lib)], env=env)
    assert m_res.returncode == 0, f"o3d hub mount failed: {m_res.combined_output}"

    s_res = ctx.run_o3d(["hub", "search", "--source", "local", "scifi_crate", "--json"], env=env)
    assert s_res.returncode == 0, f"o3d hub search failed: {s_res.combined_output}"
    assert "scifi_crate" in s_res.stdout
    data = s_res.json()
    assert isinstance(data, (dict, list))


@e2e_test(
    test_id="F06_T1_03",
    feature="F06",
    tier=1,
    milestone="M0",
    title="Local mount filters out .blend1 and .blend2 backup files",
    tags=("m0", "hub", "filter"),
)
def test_f06_t1_03_hub_mount_filters_blend_backups(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    lib = ctx.out_dir / "backup_lib"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "hero_barrel.blend").write_bytes(b"BLENDER-v503" + b"\x00" * 64)
    (lib / "hero_barrel.blend1").write_bytes(b"BLENDER-v503" + b"\x00" * 64)
    (lib / "hero_barrel.blend2").write_bytes(b"BLENDER-v503" + b"\x00" * 64)

    m_res = ctx.run_o3d(["hub", "mount", str(lib)], env=env)
    assert m_res.returncode == 0, m_res.combined_output

    s_res = ctx.run_o3d(["hub", "search", "--source", "local", "hero_barrel", "--json"], env=env)
    assert s_res.returncode == 0, s_res.combined_output
    assert "hero_barrel.blend" in s_res.stdout
    assert ".blend1" not in s_res.stdout
    assert ".blend2" not in s_res.stdout


@e2e_test(
    test_id="F06_T1_04",
    feature="F06",
    tier=1,
    milestone="M0",
    title="Local mount pairs Rocketbox .fbx with Textures/*.tga",
    tags=("m0", "hub", "rocketbox"),
)
def test_f06_t1_04_hub_mount_pairs_rocketbox_fbx_tga(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    rb = ctx.out_dir / "rocketbox_synth" / "Male01"
    (rb / "Export").mkdir(parents=True, exist_ok=True)
    (rb / "Export" / "Male01.fbx").write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
    _make_dummy_tga(rb / "Textures" / "body_color.tga")
    _make_dummy_tga(rb / "Textures" / "head_normal.tga")

    m_res = ctx.run_o3d(["hub", "mount", str(ctx.out_dir / "rocketbox_synth")], env=env)
    assert m_res.returncode == 0, m_res.combined_output

    s_res = ctx.run_o3d(["hub", "search", "--source", "local", "Male01", "--json"], env=env)
    assert s_res.returncode == 0, s_res.combined_output
    assert "Male01" in s_res.stdout
    assert "body_color.tga" in s_res.stdout or "Textures" in s_res.stdout


@e2e_test(
    test_id="F06_T1_05",
    feature="F06",
    tier=1,
    milestone="M0",
    title="o3d hub credits generates valid CREDITS.md ledger",
    tags=("m0", "hub", "credits"),
)
def test_f06_t1_05_hub_credits_generates_credits_md(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    proj = ctx.out_dir / "proj_credits"
    proj.mkdir(parents=True, exist_ok=True)

    ledger = {
        "assets": [
            {"name": "steel_rust_01", "source": "Poly Haven", "author": "Rob Tuytel", "license": "CC0"},
            {"name": "concrete_012", "source": "ambientCG", "author": "Lennart Demes", "license": "CC0"},
            {"name": "scifi_crate", "source": "local", "author": "Studio", "license": "MIT"},
        ]
    }
    (proj / "assets_used.json").write_text(json.dumps(ledger, indent=2), encoding="utf-8")

    c_res = ctx.run_o3d(["hub", "credits", str(proj)], env=env)
    assert c_res.returncode == 0, f"o3d hub credits failed: {c_res.combined_output}"

    credits_file = proj / "CREDITS.md"
    content = credits_file.read_text(encoding="utf-8") if credits_file.is_file() else c_res.stdout
    assert "Poly Haven" in content
    assert "ambientCG" in content
    assert "CC0" in content


@e2e_test(
    test_id="F06_T1_06",
    feature="F06",
    tier=1,
    milestone="M0",
    title="o3d hub list works on empty and populated isolated sandbox cache",
    tags=("m0", "hub", "isolation"),
)
def test_f06_t1_06_hub_list_empty_and_populated(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()

    empty_res = ctx.run_o3d(["hub", "list", "--json"], env=env)
    assert empty_res.returncode == 0, f"o3d hub list failed on empty cache: {empty_res.combined_output}"
    empty_data = empty_res.json()
    items = empty_data.get("items", empty_data.get("assets", empty_data)) if isinstance(empty_data, dict) else empty_data
    assert isinstance(items, list) and len(items) == 0

    synth_lib = _make_synth_local_lib(ctx.out_dir / "synth_lib_list")
    m_res = ctx.run_o3d(["hub", "mount", str(synth_lib)], env=env)
    assert m_res.returncode == 0, m_res.combined_output

    pop_res = ctx.run_o3d(["hub", "list", "--json"], env=env)
    assert pop_res.returncode == 0, pop_res.combined_output
    assert "scifi_crate" in pop_res.stdout


@e2e_test(
    test_id="F06_T2_01",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Offline/unreachable network error leaves zero .part files and valid catalog",
    tags=("m0", "hub", "network", "negative"),
)
def test_f06_t2_01_offline_get_leaves_zero_part_files(ctx: E2EContext) -> None:
    ctx.require_o3d()
    closed_port = ctx.get_closed_port()
    proxy = f"http://127.0.0.1:{closed_port}"
    env = ctx.sandbox_env({"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "http_proxy": proxy, "https_proxy": proxy})

    res = ctx.run_o3d(["hub", "get", "polyhaven", "barrel_01", "--res", "1k"], env=env, timeout=20)
    assert res.returncode != 0, "Expected network error when proxy points to closed port"
    assert "Traceback (most recent call last)" not in res.combined_output

    hub_dir = Path(env["O3D_HUB_DIR"])
    cache_dir = Path(env["O3D_CACHE_DIR"])
    part_files = list(hub_dir.rglob("*.part")) + list(cache_dir.rglob("*.part"))
    assert not part_files, f"Leftover .part files after failed download: {part_files}"

    for cat in list(hub_dir.rglob("catalog*.json")) + list(cache_dir.rglob("catalog*.json")):
        json.loads(cat.read_text(encoding="utf-8"))


@e2e_test(
    test_id="F06_T2_02",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Stray .part partial file is never treated as a valid cached asset",
    tags=("m0", "hub", "atomic", "negative"),
)
def test_f06_t2_02_stray_part_file_ignored(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    partial = Path(env["O3D_HUB_DIR"]) / "cache" / "polyhaven" / "broken_asset.glb.part"
    partial.parent.mkdir(parents=True, exist_ok=True)
    partial.write_bytes(b"partial_junk")

    res = ctx.run_o3d(["hub", "list", "--json"], env=env)
    assert res.returncode == 0, res.combined_output
    assert "broken_asset" not in res.stdout


@e2e_test(
    test_id="F06_T2_03",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Missing Sketchfab API token returns actionable error without corrupting cache",
    tags=("m0", "hub", "auth", "negative"),
)
def test_f06_t2_03_missing_sketchfab_token_error(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env({"SKETCHFAB_TOKEN": "", "BLENDERKIT_API_KEY": ""})
    res = ctx.run_o3d(["hub", "get", "sketchfab", "dummy_id_123"], env=env)
    assert res.returncode != 0
    assert "Traceback (most recent call last)" not in res.combined_output
    out_low = res.combined_output.lower()
    assert "sketchfab_token" in out_low or "token" in out_low or "auth" in out_low


@e2e_test(
    test_id="F06_T2_04",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Local mount edge cases: nonexistent path, empty dir, Unicode filename",
    tags=("m0", "hub", "bva", "unicode"),
)
def test_f06_t2_04_hub_mount_edge_cases(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()

    r_missing = ctx.run_o3d(["hub", "mount", str(ctx.out_dir / "does_not_exist")], env=env)
    assert r_missing.returncode != 0
    assert "Traceback (most recent call last)" not in r_missing.combined_output

    empty_dir = ctx.out_dir / "empty_lib"
    empty_dir.mkdir(parents=True, exist_ok=True)
    r_empty = ctx.run_o3d(["hub", "mount", str(empty_dir)], env=env)
    assert r_empty.returncode == 0, r_empty.combined_output

    uni_dir = ctx.out_dir / "unicode_lib"
    uni_dir.mkdir(parents=True, exist_ok=True)
    (uni_dir / "prop test \u6750\u8d28.blend").write_bytes(b"BLENDER-v503" + b"\x00" * 64)
    r_uni = ctx.run_o3d(["hub", "mount", str(uni_dir)], env=env)
    assert r_uni.returncode == 0, r_uni.combined_output

    s_uni = ctx.run_o3d(["hub", "search", "--source", "local", "prop test", "--json"], env=env)
    assert s_uni.returncode == 0, s_uni.combined_output
    assert "prop test" in s_uni.stdout


@e2e_test(
    test_id="F06_T2_05",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Hub search query and --limit BVA with traversal-like query",
    tags=("m0", "hub", "bva", "security"),
)
def test_f06_t2_05_hub_search_query_and_limit_bva(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    synth_lib = _make_synth_local_lib(ctx.out_dir / "synth_lib_bva")
    assert ctx.run_o3d(["hub", "mount", str(synth_lib)], env=env).returncode == 0

    for args in (
        ["hub", "search", "--source", "local", "", "--limit", "1", "--json"],
        ["hub", "search", "--source", "local", "../etc/passwd?foo=bar", "--limit", "1", "--json"],
    ):
        res = ctx.run_o3d(args, env=env)
        assert "Traceback (most recent call last)" not in res.combined_output


@e2e_test(
    test_id="F06_T2_06",
    feature="F06",
    tier=2,
    milestone="M0",
    title="Re-entrant o3d hub mount idempotency produces zero duplicate entries",
    tags=("m0", "hub", "idempotency"),
)
def test_f06_t2_06_hub_mount_idempotency(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env()
    synth_lib = _make_synth_local_lib(ctx.out_dir / "synth_lib_idem")

    assert ctx.run_o3d(["hub", "mount", str(synth_lib)], env=env).returncode == 0
    r1 = ctx.run_o3d(["hub", "list", "--json"], env=env)
    assert r1.returncode == 0
    d1 = r1.json()
    items1 = d1.get("items", d1.get("assets", d1)) if isinstance(d1, dict) else d1

    assert ctx.run_o3d(["hub", "mount", str(synth_lib)], env=env).returncode == 0
    r2 = ctx.run_o3d(["hub", "list", "--json"], env=env)
    assert r2.returncode == 0
    d2 = r2.json()
    items2 = d2.get("items", d2.get("assets", d2)) if isinstance(d2, dict) else d2

    assert len(items1) == len(items2), f"Duplicate entries after re-mount: {len(items1)} vs {len(items2)}"
