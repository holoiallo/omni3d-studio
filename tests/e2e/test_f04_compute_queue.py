"""F04 Opaque-Box E2E Tests: Compute Router, `o3d doctor` & `run_queue.py`."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from .fixtures import E2EContext
from .registry import e2e_test


@e2e_test(
    test_id="F04_T1_01",
    feature="F04",
    tier=1,
    milestone="M0",
    title="o3d doctor --json schema and hardware probe",
    tags=("m0", "doctor", "compute-router"),
)
def test_f04_t1_01_doctor_json_hardware_probe(ctx: E2EContext) -> None:
    ctx.require_o3d()
    res = ctx.run_o3d(["doctor", "--json"], env=ctx.sandbox_env())
    assert res.returncode == 0, f"o3d doctor --json failed: {res.combined_output}"
    data = res.json()
    assert isinstance(data, dict)

    assert any(k in data for k in ("os", "platform")), f"Missing OS info: {data}"
    assert "python" in data, f"Missing python info: {data}"
    assert "blender" in data, f"Missing blender probe: {data}"
    tier = data.get("tier") or (data.get("compute", {}) if isinstance(data.get("compute"), dict) else {}).get("tier")
    assert tier in ("Tier-S", "Tier-A", "Tier-B"), f"Unexpected compute tier {tier!r} in {data}"


@e2e_test(
    test_id="F04_T1_02",
    feature="F04",
    tier=1,
    milestone="M0",
    title="O3D_SIMULATE_CPU=1 forces Tier-B CPU fallback and downgrades texture cap",
    tags=("m0", "doctor", "cpu-fallback"),
)
def test_f04_t1_02_simulate_cpu_forces_tier_b(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env({"O3D_SIMULATE_CPU": "1"})
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert res.returncode == 0, f"o3d doctor --json failed under O3D_SIMULATE_CPU=1: {res.combined_output}"
    data = res.json()

    tier = data.get("tier") or (data.get("compute", {}) if isinstance(data.get("compute"), dict) else {}).get("tier")
    assert tier == "Tier-B", f"Expected Tier-B under O3D_SIMULATE_CPU=1, got {tier!r}"

    tex_limit = (
        data.get("texture_limit")
        or data.get("max_tex_res")
        or (data.get("compute", {}) if isinstance(data.get("compute"), dict) else {}).get("max_tex_res")
    )
    if tex_limit is not None:
        assert int(tex_limit) <= 2048, f"Expected CPU texture cap <= 2048, got {tex_limit}"


@e2e_test(
    test_id="F04_T1_03",
    feature="F04",
    tier=1,
    milestone="M0",
    title="Blender discovery ignores stale CHIAKI_BLENDER environment variable",
    tags=("m0", "doctor", "isolation"),
)
def test_f04_t1_03_doctor_ignores_stale_chiaki_blender(ctx: E2EContext) -> None:
    ctx.require_o3d()
    stale_path = ctx.out_dir / "stale_35" / "blender.exe"
    env = ctx.sandbox_env({"CHIAKI_BLENDER": str(stale_path)})
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert res.returncode == 0, f"o3d doctor --json failed: {res.combined_output}"
    assert "stale_35" not in res.stdout, "o3d doctor must ignore stale CHIAKI_BLENDER"
    data = res.json()
    assert isinstance(data, dict)


@e2e_test(
    test_id="F04_T1_04",
    feature="F04",
    tier=1,
    milestone="M0",
    title="run_queue.py isolated child execution and --status reporting",
    tags=("m0", "run_queue"),
)
def test_f04_t1_04_run_queue_isolated_exec_and_status(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env()

    res = ctx.run_python(
        ["-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", "print('QUEUED_OK')"],
        env=env,
    )
    assert res.returncode == 0, f"run_queue child failed: {res.combined_output}"
    assert "QUEUED_OK" in res.stdout

    st = ctx.run_python(["-m", "o3d.run_queue", "--status"], env=env)
    assert st.returncode == 0, f"run_queue --status failed: {st.combined_output}"
    assert st.stdout.strip()


@e2e_test(
    test_id="F04_T1_05",
    feature="F04",
    tier=1,
    milestone="M0",
    title="run_queue.py enforces slot=1 serialization across concurrent processes",
    tags=("m0", "run_queue", "concurrency"),
)
def test_f04_t1_05_run_queue_slot_serialization(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env({"O3D_BLENDER_SLOTS": "1"})
    log_path = ctx.out_dir / "intervals.jsonl"
    if log_path.exists():
        log_path.unlink()

    child_code = (
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "t0 = time.monotonic()\n"
        "time.sleep(0.6)\n"
        "t1 = time.monotonic()\n"
        "with Path(sys.argv[1]).open('a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps({'id': sys.argv[2], 'start': t0, 'end': t1}) + '\\n')\n"
    )

    p1 = subprocess.Popen(
        [ctx.python_executable, "-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", child_code, str(log_path), "job1"],
        env=env,
        cwd=str(ctx.repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.08)
    p2 = subprocess.Popen(
        [ctx.python_executable, "-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", child_code, str(log_path), "job2"],
        env=env,
        cwd=str(ctx.repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    out1, err1 = p1.communicate(timeout=30)
    out2, err2 = p2.communicate(timeout=30)
    assert p1.returncode == 0, f"job1 failed: {out1}\n{err1}"
    assert p2.returncode == 0, f"job2 failed: {out2}\n{err2}"

    records = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(records) == 2, f"Expected 2 interval records, got {records}"
    records.sort(key=lambda r: r["start"])
    assert records[0]["end"] <= records[1]["start"] + 0.02, (
        f"Overlapping execution under O3D_BLENDER_SLOTS=1: {records}"
    )


@e2e_test(
    test_id="F04_T1_06",
    feature="F04",
    tier=1,
    milestone="M0",
    title="Zero taskkill blender.exe and zero tar.exe hard dependency in codebase",
    tags=("m0", "guard", "cross-platform"),
)
def test_f04_t1_06_no_taskkill_no_tar_exe(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d")
    taskkill_re = re.compile(r"taskkill\s+.*blender\.exe", re.IGNORECASE)
    tar_re = re.compile(r"""["']tar\.exe["']""")

    hits: list[str] = []
    targets = [ctx.repo_root / "install.py"] + [
        p
        for folder in ("o3d", "bridges", "hooks")
        if (ctx.repo_root / folder).is_dir()
        for p in (ctx.repo_root / folder).rglob("*.py")
    ]
    for path in targets:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = str(path.relative_to(ctx.repo_root))
        for idx, line in enumerate(text.splitlines(), start=1):
            if taskkill_re.search(line) and "hooks" not in path.parts:
                hits.append(f"{rel}:{idx}: forbidden taskkill blender.exe")
            if tar_re.search(line):
                hits.append(f"{rel}:{idx}: hardcoded tar.exe dependency")
    assert not hits, "Forbidden process/archive invocations:\n" + "\n".join(hits)


@e2e_test(
    test_id="F04_T2_01",
    feature="F04",
    tier=2,
    milestone="M0",
    title="run_queue.py propagates non-zero child exit code and releases lock",
    tags=("m0", "run_queue", "error-contract"),
)
def test_f04_t2_01_run_queue_nonzero_exit_releases_lock(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env({"O3D_BLENDER_SLOTS": "1"})

    r1 = ctx.run_python(
        ["-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", "import sys; sys.exit(42)"],
        env=env,
    )
    assert r1.returncode == 42, f"Expected exit code 42, got {r1.returncode}: {r1.combined_output}"

    r2 = ctx.run_python(
        ["-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", "print('LOCK_RELEASED')"],
        env=env,
    )
    assert r2.returncode == 0, f"Second run deadlocked or failed: {r2.combined_output}"
    assert "LOCK_RELEASED" in r2.stdout


@e2e_test(
    test_id="F04_T2_02",
    feature="F04",
    tier=2,
    milestone="M0",
    title="run_queue.py enforces --min-free-gb RAM floor before spawning child",
    tags=("m0", "run_queue", "bva"),
)
def test_f04_t2_02_run_queue_ram_floor_blocks(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env()
    marker = ctx.out_dir / "ram_floor_marker.txt"
    if marker.exists():
        marker.unlink()

    child_cmd = f"from pathlib import Path; Path({str(marker)!r}).write_text('RAN', encoding='utf-8')"
    proc = subprocess.Popen(
        [
            ctx.python_executable,
            "-m",
            "o3d.run_queue",
            "blender",
            "--min-free-gb",
            "99999",
            "--",
            ctx.python_executable,
            "-c",
            child_cmd,
        ],
        env=env,
        cwd=str(ctx.repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)

    assert not marker.exists(), "Child executed despite impossible --min-free-gb 99999 RAM floor"


@e2e_test(
    test_id="F04_T2_03",
    feature="F04",
    tier=2,
    milestone="M0",
    title="o3d doctor --json handles invalid O3D_BLENDER path gracefully",
    tags=("m0", "doctor", "negative"),
)
def test_f04_t2_03_doctor_invalid_o3d_blender_json(ctx: E2EContext) -> None:
    ctx.require_o3d()
    bad_blender = ctx.out_dir / "no_such_blender.exe"
    env = ctx.sandbox_env({"O3D_BLENDER": str(bad_blender)})
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert "Traceback (most recent call last)" not in res.combined_output
    payload = res.json()
    assert isinstance(payload, dict)
    blender = payload.get("blender", {})
    assert isinstance(blender, dict)
    if "available" in blender:
        assert blender["available"] is False


@e2e_test(
    test_id="F04_T2_04",
    feature="F04",
    tier=2,
    milestone="M0",
    title="Compute Router / doctor handles missing cloud MCP config cleanly",
    tags=("m0", "doctor", "cloud"),
)
def test_f04_t2_04_doctor_missing_cloud_config(ctx: E2EContext) -> None:
    ctx.require_o3d()
    env = ctx.sandbox_env(
        {
            "O3D_SIMULATE_CPU": "1",
            "O3D_COLAB_MCP_CONFIG": str(ctx.out_dir / "missing_mcp.json"),
        }
    )
    res = ctx.run_o3d(["doctor", "--json"], env=env)
    assert res.returncode == 0, f"o3d doctor failed with missing cloud config: {res.combined_output}"
    payload = res.json()
    assert isinstance(payload, dict)


@e2e_test(
    test_id="F04_T2_05",
    feature="F04",
    tier=2,
    milestone="M0",
    title="run_queue.py recovers cleanly from stale/orphan slot lock file",
    tags=("m0", "run_queue", "recovery"),
)
def test_f04_t2_05_run_queue_stale_lock_recovery(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env({"O3D_BLENDER_SLOTS": "1"})
    q_dir = Path(env["O3D_QUEUE_DIR"])
    q_dir.mkdir(parents=True, exist_ok=True)
    for stale_name in ("blender_slot0.lock", "slot0.lock", "blender.0.lock"):
        (q_dir / stale_name).write_text("999999\n", encoding="utf-8")

    res = ctx.run_python(
        ["-m", "o3d.run_queue", "blender", "--", ctx.python_executable, "-c", "print('RECOVERED')"],
        env=env,
        timeout=15,
    )
    assert res.returncode == 0, f"run_queue failed to recover from stale lock: {res.combined_output}"
    assert "RECOVERED" in res.stdout


@e2e_test(
    test_id="F04_T2_06",
    feature="F04",
    tier=2,
    milestone="M0",
    title="run_queue.py invalid lane and missing command error contract",
    tags=("m0", "run_queue", "negative"),
)
def test_f04_t2_06_run_queue_invalid_lane_and_missing_cmd(ctx: E2EContext) -> None:
    ctx.require_repo_path("o3d/run_queue.py")
    env = ctx.sandbox_env()

    r1 = ctx.run_python(["-m", "o3d.run_queue", "invalid_lane", "--", "echo", "hi"], env=env)
    assert r1.returncode != 0
    assert "Traceback (most recent call last)" not in r1.combined_output

    r2 = ctx.run_python(["-m", "o3d.run_queue", "blender"], env=env)
    assert r2.returncode != 0
    assert "Traceback (most recent call last)" not in r2.combined_output
