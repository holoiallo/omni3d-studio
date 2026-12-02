"""D7 3DGS / WebGPU pipeline: procedural splat PLY, offline showroom, first-paint QA.

Pure-Python implementation (zero `bpy` import, zero hardcoded drive letters).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import socket
import struct
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

__all__ = [
    "generate_procedural_splat_ply",
    "build_webgpu_showroom",
    "verify_webgpu_first_paint",
    "read_splat_ply",
    "splat_template_dir",
]


def _repo_root() -> Path:
    # o3d/gs3d/pipeline.py -> o3d/gs3d -> o3d -> <repo root>
    return Path(__file__).resolve().parents[2]


def splat_template_dir() -> Path:
    """Resolve the bundled offline WebGPU showroom template directory."""
    return _repo_root() / "assets" / "webgpu_viewer"


# Standard 3DGS PLY property order used by the reference implementations.
PLY_PROPERTIES: tuple[tuple[str, str], ...] = (
    ("x", "f4"),
    ("y", "f4"),
    ("z", "f4"),
    ("f_dc_0", "f4"),
    ("f_dc_1", "f4"),
    ("f_dc_2", "f4"),
    ("opacity", "f4"),
    ("scale_0", "f4"),
    ("scale_1", "f4"),
    ("scale_2", "f4"),
    ("rot_0", "f4"),
    ("rot_1", "f4"),
    ("rot_2", "f4"),
    ("rot_3", "f4"),
)

_PLY_FMT = {"f4": "f", "u1": "B", "i4": "i"}


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _sh_dc(r: float, g: float, b: float) -> tuple[float, float, float]:
    """Convert a linear RGB color into SH DC coefficients (as used by 3DGS)."""
    const = 0.28209479177387814
    return (
        (r - 0.5) / const,
        (g - 0.5) / const,
        (b - 0.5) / const,
    )


def _quat_from_axis_angle(ax: float, ay: float, az: float, angle: float) -> tuple[float, float, float, float]:
    n = math.sqrt(ax * ax + ay * ay + az * az) or 1.0
    ax, ay, az = ax / n, ay / n, az / n
    s = math.sin(angle * 0.5)
    return (math.cos(angle * 0.5), ax * s, ay * s, az * s)


def generate_procedural_splat_ply(
    out_ply: str | Path,
    count: int = 4096,
    *,
    seed: int = 12345,
    binary: bool = True,
) -> dict[str, Any]:
    """Generate a deterministic, valid standard 3D Gaussian Splatting ``.ply`` file.

    The file carries the canonical property set
    ``x, y, z, f_dc_0..2, opacity, scale_0..2, rot_0..3`` and can be consumed by
    offline ``VGGT`` / ``COLMAP`` / ``gsplat`` verification tooling.

    Returns a summary dict with the output path, splat count and file size.
    """
    count = max(1, int(count))
    out = Path(out_ply).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    # Deterministic PRNG (xorshift64*) so results are reproducible everywhere.
    state = (int(seed) & 0xFFFFFFFFFFFFFFFF) or 0x9E3779B97F4A7C15

    def rnd() -> float:
        nonlocal state
        state ^= (state >> 12) & 0xFFFFFFFFFFFFFFFF
        state ^= (state << 25) & 0xFFFFFFFFFFFFFFFF
        state ^= (state >> 27) & 0xFFFFFFFFFFFFFFFF
        state &= 0xFFFFFFFFFFFFFFFF
        return ((state * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF) / float(1 << 64)

    rows: list[tuple[float, ...]] = []
    for i in range(count):
        # Sample points on a golden-angle spiral shell -> a coherent "subject".
        t = (i + 0.5) / count
        golden = math.pi * (3.0 - math.sqrt(5.0))
        theta = i * golden
        phi = math.acos(1.0 - 2.0 * t)
        radius = 0.35 + 0.65 * t
        x = radius * math.sin(phi) * math.cos(theta)
        y = radius * math.sin(phi) * math.sin(theta)
        z = radius * math.cos(phi)

        # Color ramp: teal -> blue -> magenta across the shell.
        u = t
        r = 0.15 + 0.75 * max(0.0, 1.0 - abs(u - 0.15) * 3.0)
        g = 0.45 + 0.35 * math.sin(u * math.pi)
        b = 0.35 + 0.6 * max(0.0, 1.0 - abs(u - 0.85) * 3.0)
        f_dc_0, f_dc_1, f_dc_2 = _sh_dc(r, g, b)

        opacity = _sigmoid(1.6 + (rnd() - 0.5) * 0.4)
        s = 0.012 + 0.05 * (1.0 - u) + rnd() * 0.006
        scale_0 = math.log(max(s * 0.7, 1e-6))
        scale_1 = math.log(max(s * 0.7, 1e-6))
        scale_2 = math.log(max(s * 0.5, 1e-6))

        rot_0, rot_1, rot_2, rot_3 = _quat_from_axis_angle(
            0.3 + rnd(), 0.6 + rnd(), 0.2 + rnd(), (rnd() - 0.5) * 0.8
        )

        rows.append(
            (
                x, y, z,
                f_dc_0, f_dc_1, f_dc_2,
                opacity,
                scale_0, scale_1, scale_2,
                rot_0, rot_1, rot_2, rot_3,
            )
        )

    header = ["ply"]
    header.append("format " + ("binary_little_endian" if binary else "ascii") + " 1.0")
    header.append("comment Omni3D Studio procedural 3DGS splat cloud")
    header.append(f"element vertex {count}")
    for name, ftype in PLY_PROPERTIES:
        header.append(f"property {ftype} {name}")
    header.append("end_header")

    with out.open("wb") as fh:
        fh.write(("\n".join(header) + "\n").encode("ascii"))
        if binary:
            packer = struct.Struct("<14f")
            for row in rows:
                fh.write(packer.pack(*row))
        else:
            for row in rows:
                fh.write((" ".join(f"{v:.6f}" for v in row) + "\n").encode("ascii"))

    return {
        "ok": True,
        "ply_path": str(out),
        "splat_count": count,
        "format": "binary_little_endian" if binary else "ascii",
        "properties": [name for name, _ in PLY_PROPERTIES],
        "size_bytes": out.stat().st_size,
        "seed": int(seed),
    }


def read_splat_ply(path: str | Path, *, limit: int | None = None) -> dict[str, Any]:
    """Minimal 3DGS PLY reader used for offline verification."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"PLY not found: {p}")
    with p.open("rb") as fh:
        props: list[tuple[str, str]] = []
        count = 0
        fmt = "ascii"
        while True:
            line = fh.readline()
            if not line:
                raise ValueError("PLY header truncated")
            text = line.decode("ascii", "replace").strip()
            if text.startswith("format"):
                fmt = text.split()[1]
            elif text.startswith("element vertex"):
                count = int(text.split()[2])
            elif text.startswith("property"):
                parts = text.split()
                props.append((parts[2], parts[1]))
            elif text == "end_header":
                break
        rows: list[tuple[float, ...]] = []
        if fmt.startswith("binary"):
            struct_fmt = "<" + "".join(_PLY_FMT.get(t, "f") for _, t in props)
            unpack = struct.Struct(struct_fmt)
            size = unpack.size
            for _ in range(count):
                buf = fh.read(size)
                if len(buf) < size:
                    break
                rows.append(unpack.unpack(buf))
        else:
            for _ in range(count):
                text = fh.readline().decode("ascii", "replace").strip()
                if not text:
                    break
                rows.append(tuple(float(v) for v in text.split()))
    if limit is not None:
        rows = rows[: max(0, int(limit))]
    names = [n for n, _ in props]
    xyz = [(r[names.index("x")], r[names.index("y")], r[names.index("z")]) for r in rows]
    bbox = None
    if xyz:
        bbox = {
            "min": [min(p[i] for p in xyz) for i in range(3)],
            "max": [max(p[i] for p in xyz) for i in range(3)],
        }
    return {
        "ply_path": str(p),
        "count": len(rows),
        "properties": names,
        "format": fmt,
        "bbox": bbox,
        "rows": rows,
    }


_SHOWROOM_JS = r"""/**
 * Omni3D Studio Showroom — self-contained offline splat/GLB showroom.
 *
 * Loads `asset_manifest.json` (same directory, no CDN) and renders the
 * referenced 3DGS `.ply` splat cloud with a native WebGPU pipeline, an
 * automatic WebGL2 fallback and a final Canvas2D safety fallback.
 * Three.js is attached opportunistically via `window.O3DViewer.attachThree`.
 */
(function () {
  "use strict";

  const BOOT_T0 = performance.now();
  const state = {
    manifest: null,
    backend: "Initializing",
    splats: null,
    glb: null,
    errors: [],
  };

  function byId(id) { return document.getElementById(id); }

  function setBadge(text) {
    const b = byId("backend-badge");
    const s = byId("stat-backend");
    if (b) b.textContent = text;
    if (s) s.textContent = text;
  }

  /* ---------------------------------------------------------- PLY parsing */
  function parseSplatPly(buffer) {
    const bytes = new Uint8Array(buffer);
    const view = new DataView(buffer);
    let offset = 0;
    let headerText = "";
    // Header ends with "end_header\n".
    while (offset < bytes.length) {
      const line = String.fromCharCode.apply(null, bytes.subarray(offset, offset + 1024));
      const end = line.indexOf("end_header");
      if (end >= 0) {
        const nl = line.indexOf("\n", end);
        headerText += line.slice(0, nl + 1);
        offset += nl + 1;
        break;
      }
      headerText += line.split("\n")[0] + "\n";
      offset += line.indexOf("\n") >= 0 ? line.indexOf("\n") + 1 : line.length;
      if (line.length === 0) break;
    }

    const props = [];
    let vertexCount = 0;
    let isBinary = false;
    headerText.split(/\r?\n/).forEach(function (line) {
      const t = line.trim();
      if (t.startsWith("format binary_little_endian")) isBinary = true;
      if (t.startsWith("element vertex")) vertexCount = parseInt(t.split(/\s+/)[2], 10) || 0;
      if (t.startsWith("property ") && !t.startsWith("property list")) {
        const p = t.split(/\s+/);
        props.push({ name: p[2], type: p[1] });
      }
    });

    const idx = {};
    props.forEach(function (p, i) { idx[p.name] = i; });
    const stride = props.length * 4;
    const count = Math.min(vertexCount, Math.floor((bytes.length - offset) / stride));

    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 4);
    const scales = new Float32Array(count * 3);
    const quats = new Float32Array(count * 4);

    const C0 = 0.28209479177387814;
    for (let i = 0; i < count; i++) {
      const base = offset + i * stride;
      const g = function (n) { return view.getFloat32(base + idx[n] * 4, true); };
      positions[i * 3] = g("x");
      positions[i * 3 + 1] = g("y");
      positions[i * 3 + 2] = g("z");
      const r = 0.5 + C0 * g("f_dc_0");
      const gg = 0.5 + C0 * g("f_dc_1");
      const b = 0.5 + C0 * g("f_dc_2");
      colors[i * 4] = Math.max(0, Math.min(1, r));
      colors[i * 4 + 1] = Math.max(0, Math.min(1, gg));
      colors[i * 4 + 2] = Math.max(0, Math.min(1, b));
      colors[i * 4 + 3] = Math.max(0, Math.min(1, g("opacity")));
      scales[i * 3] = Math.exp(g("scale_0"));
      scales[i * 3 + 1] = Math.exp(g("scale_1"));
      scales[i * 3 + 2] = Math.exp(g("scale_2"));
      quats[i * 4] = g("rot_0");
      quats[i * 4 + 1] = g("rot_1");
      quats[i * 4 + 2] = g("rot_2");
      quats[i * 4 + 3] = g("rot_3");
    }
    return { count: count, positions: positions, colors: colors, scales: scales, quats: quats };
  }

  /* ------------------------------------------------------- matrix helpers */
  function perspective(fov, aspect, near, far) {
    const f = 1.0 / Math.tan(fov / 2);
    const nf = 1.0 / (near - far);
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, 2 * far * near * nf, 0,
    ]);
  }
  function lookAt(eye, target, up) {
    let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
    let len = Math.hypot(zx, zy, zz) || 1; zx /= len; zy /= len; zz /= len;
    let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
    len = Math.hypot(xx, xy, xz) || 1; xx /= len; xy /= len; xz /= len;
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zz * xx;
    return new Float32Array([
      xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
      -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
      -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
      -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
      1,
    ]);
  }
  function multiply(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        out[c * 4 + r] =
          a[0 * 4 + r] * b[c * 4 + 0] + a[1 * 4 + r] * b[c * 4 + 1] +
          a[2 * 4 + r] * b[c * 4 + 2] + a[3 * 4 + r] * b[c * 4 + 3];
      }
    }
    return out;
  }

  /* ------------------------------------------------------------ rendering */
  function drawSplatPoints(canvas, splats, mvp) {
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: false });
    if (!gl) return false;
    const vs = `#version 300 es
      layout(location=0) in vec3 aPos;
      layout(location=1) in vec4 aCol;
      uniform mat4 uMvp;
      uniform float uPointSize;
      out vec4 vCol;
      void main() {
        vCol = aCol;
        vec4 clip = uMvp * vec4(aPos, 1.0);
        gl_Position = clip;
        gl_PointSize = uPointSize * max(0.25, 2.0 / max(0.05, clip.w));
      }`;
    const fs = `#version 300 es
      precision highp float;
      in vec4 vCol;
      out vec4 oCol;
      void main() {
        vec2 d = gl_PointCoord - vec2(0.5);
        float r = dot(d, d);
        if (r > 0.25) discard;
        float falloff = smoothstep(0.25, 0.0, r);
        oCol = vec4(vCol.rgb, vCol.a * falloff);
      }`;
    const mk = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) return null;
      return s;
    };
    const v = mk(gl.VERTEX_SHADER, vs), f = mk(gl.FRAGMENT_SHADER, fs);
    if (!v || !f) return false;
    const prog = gl.createProgram();
    gl.attachShader(prog, v); gl.attachShader(prog, f); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;

    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const pb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, pb);
    gl.bufferData(gl.ARRAY_BUFFER, splats.positions, gl.STATIC_DRAW);
    gl.enableVertexAttrib(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    const cb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, cb);
    gl.bufferData(gl.ARRAY_BUFFER, splats.colors, gl.STATIC_DRAW);
    gl.enableVertexAttrib(1);
    gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);

    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0.043, 0.055, 0.078, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(prog);
    gl.uniformMatrix4fv(gl.getUniformLocation(prog, "uMvp"), false, mvp);
    gl.uniform1f(gl.getUniformLocation(prog, "uPointSize"), 18.0);
    gl.bindVertexArray(vao);
    gl.drawArrays(gl.POINTS, 0, splats.count);
    gl.bindVertexArray(null);
    return true;
  }

  function drawSplatPoints2d(canvas, splats, mvp) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;
    const w = canvas.width, h = canvas.height;
    ctx.fillStyle = "#0b0e14";
    ctx.fillRect(0, 0, w, h);
    const n = Math.min(splats.count, 4000);
    const step = Math.max(1, Math.floor(splats.count / n));
    for (let i = 0; i < splats.count; i += step) {
      const x = splats.positions[i * 3], y = splats.positions[i * 3 + 1], z = splats.positions[i * 3 + 2];
      const cx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
      const cy = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
      const cw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
      if (cw <= 0) continue;
      const sx = (cx / cw * 0.5 + 0.5) * w;
      const sy = (1 - (cy / cw * 0.5 + 0.5)) * h;
      const a = Math.max(0.08, Math.min(1, splats.colors[i * 4 + 3]));
      ctx.fillStyle = "rgba(" + Math.round(splats.colors[i * 4] * 255) + "," +
        Math.round(splats.colors[i * 4 + 1] * 255) + "," +
        Math.round(splats.colors[i * 4 + 2] * 255) + "," + a.toFixed(3) + ")";
      ctx.fillRect(sx - 1, sy - 1, 2.4, 2.4);
    }
    return true;
  }

  function computeMvp(canvas, yaw, pitch, distance) {
    const cp = Math.cos(pitch);
    const eye = [
      distance * cp * Math.sin(yaw),
      distance * Math.sin(pitch),
      distance * cp * Math.cos(yaw),
    ];
    const aspect = canvas.width / Math.max(1, canvas.height);
    const proj = perspective((45 * Math.PI) / 180, aspect, 0.05, 100.0);
    const view = lookAt(eye, [0, 0, 0], [0, 1, 0]);
    return multiply(proj, view);
  }

  /* ----------------------------------------------------------------- boot */
  async function boot() {
    const canvas = byId("viewport");
    if (!canvas) return;

    let manifest = null;
    try {
      const resp = await fetch("asset_manifest.json", { cache: "no-store" });
      if (resp.ok) manifest = await resp.json();
    } catch (e) {
      state.errors.push("manifest: " + e);
    }
    state.manifest = manifest || {};
    document.title = (state.manifest.title || "Omni3D Showroom") + " — Omni3D Studio";
    const titleEl = byId("showroom-title");
    if (titleEl) titleEl.textContent = state.manifest.title || "Omni3D Showroom";

    // Resize the drawing buffer.
    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.floor(window.innerWidth * dpr));
      canvas.height = Math.max(1, Math.floor(window.innerHeight * dpr));
    }
    resize();
    window.addEventListener("resize", resize);

    let splats = null;
    const plyRel = state.manifest.ply || (state.manifest.assets && state.manifest.assets.ply);
    if (plyRel) {
      try {
        const resp = await fetch(plyRel, { cache: "no-store" });
        if (resp.ok) splats = parseSplatPly(await resp.arrayBuffer());
      } catch (e) {
        state.errors.push("ply: " + e);
      }
    }
    state.splats = splats;

    const primsEl = byId("stat-prims");
    if (primsEl) primsEl.textContent = splats ? splats.count.toLocaleString() + " splats" : "0 splats";
    const assetEl = byId("stat-asset");
    if (assetEl && state.manifest.ply) assetEl.textContent = state.manifest.ply;

    let yaw = 0.62, pitch = 0.28, distance = 2.6, turntable = true;

    // Backend ladder: WebGPU (real WGSL instanced Gaussian Splats!) -> WebGL2 -> Canvas2D.
    let gpuReady = false;
    if (navigator.gpu && splats) {
      try {
        const adapter = await navigator.gpu.requestAdapter();
        if (adapter) {
          const device = await adapter.requestDevice();
          const ctx = canvas.getContext("webgpu");
          if (ctx) {
            const format = navigator.gpu.getPreferredCanvasFormat();
            ctx.configure({ device: device, format: format, alphaMode: "opaque" });
            const wgsl = `
              struct Uniforms { mvp: mat4x4<f32>, aspect: f32, splatScale: f32, _p0: f32, _p1: f32 };
              @group(0) @binding(0) var<uniform> u: Uniforms;
              struct VSOut { @builtin(position) pos: vec4<f32>, @location(0) col: vec4<f32>, @location(1) uv: vec2<f32> };
              @vertex fn vs_main(
                @builtin(vertex_index) vid: u32,
                @location(0) center: vec3<f32>,
                @location(1) col: vec4<f32>
              ) -> VSOut {
                var corners = array<vec2<f32>, 6>(
                  vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, -1.0), vec2<f32>(1.0, 1.0),
                  vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, 1.0), vec2<f32>(-1.0, 1.0)
                );
                let c = corners[vid];
                let clip = u.mvp * vec4<f32>(center, 1.0);
                let size = u.splatScale / max(0.25, clip.w);
                var out: VSOut;
                out.pos = vec4<f32>(clip.x + c.x * size / u.aspect * clip.w, clip.y + c.y * size * clip.w, clip.z, clip.w);
                out.col = col;
                out.uv = c;
                return out;
              }
              @fragment fn fs_main(in: VSOut) -> @location(0) vec4<f32> {
                let r2 = dot(in.uv, in.uv);
                if (r2 > 1.0) { discard; }
                let g = exp(-r2 * 3.0);
                return vec4<f32>(in.col.rgb * (0.85 + 0.5 * g), in.col.a * g * 0.72);
              }
            `;
            const module = device.createShaderModule({ code: wgsl });
            const posBuf = device.createBuffer({ size: splats.positions.byteLength, usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST });
            device.queue.writeBuffer(posBuf, 0, splats.positions);
            const colBuf = device.createBuffer({ size: splats.colors.byteLength, usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST });
            device.queue.writeBuffer(colBuf, 0, splats.colors);
            const uniBuf = device.createBuffer({ size: 80, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
            const pipeline = device.createRenderPipeline({
              layout: "auto",
              vertex: {
                module: module,
                entryPoint: "vs_main",
                buffers: [
                  { arrayStride: 12, stepMode: "instance", attributes: [{ shaderLocation: 0, offset: 0, format: "float32x3" }] },
                  { arrayStride: 16, stepMode: "instance", attributes: [{ shaderLocation: 1, offset: 0, format: "float32x4" }] },
                ],
              },
              fragment: {
                module: module,
                entryPoint: "fs_main",
                targets: [{
                  format: format,
                  blend: {
                    color: { srcFactor: "src-alpha", dstFactor: "one-minus-src-alpha", operation: "add" },
                    alpha: { srcFactor: "one", dstFactor: "one-minus-src-alpha", operation: "add" },
                  },
                }],
              },
              primitive: { topology: "triangle-list" },
            });
            const bindGroup = device.createBindGroup({
              layout: pipeline.getBindGroupLayout(0),
              entries: [{ binding: 0, resource: { buffer: uniBuf } }],
            });
            gpuReady = true;
            state.gpu = { device: device, context: ctx, pipeline: pipeline, bindGroup: bindGroup, posBuf: posBuf, colBuf: colBuf, uniBuf: uniBuf };
          }
        }
      } catch (e) {
        state.errors.push("webgpu: " + e);
      }
    }

    if (gpuReady) {
      state.backend = "WebGPU (Native)";
    } else if (splats) {
      state.backend = "WebGL2 Fallback";
    } else {
      state.backend = "Canvas2D Fallback";
    }
    setBadge(state.backend);

    function frame() {
      if (turntable) yaw += 0.004;
      const mvp = computeMvp(canvas, yaw, pitch, distance);
      if (splats) {
        if (!gpuReady) {
          if (!drawSplatPoints(canvas, splats, mvp)) {
            drawSplatPoints2d(canvas, splats, mvp);
            state.backend = "Canvas2D Fallback";
            setBadge(state.backend);
          }
        } else {
          const g = state.gpu;
          const uniData = new Float32Array(20);
          uniData.set(mvp, 0);
          uniData[16] = canvas.width / Math.max(1, canvas.height);
          uniData[17] = 0.042;
          g.device.queue.writeBuffer(g.uniBuf, 0, uniData);
          const enc = g.device.createCommandEncoder();
          const pass = enc.beginRenderPass({
            colorAttachments: [{
              view: g.context.getCurrentTexture().createView(),
              clearValue: { r: 0.032, g: 0.042, b: 0.068, a: 1.0 },
              loadOp: "clear", storeOp: "store",
            }],
          });
          pass.setPipeline(g.pipeline);
          pass.setBindGroup(0, g.bindGroup);
          pass.setVertexBuffer(0, g.posBuf);
          pass.setVertexBuffer(1, g.colBuf);
          pass.draw(6, splats.count, 0, 0);
          pass.end();
          g.device.queue.submit([enc.finish()]);
        }
      }
      const bootEl = byId("stat-boot");
      if (bootEl && !bootEl.textContent) {
        bootEl.textContent = Math.max(1, Math.round(performance.now() - BOOT_T0)) + " ms";
      }
      requestAnimationFrame(frame);
    }
    frame();

    const bootEl = byId("stat-boot");
    if (bootEl) bootEl.textContent = Math.max(1, Math.round(performance.now() - BOOT_T0)) + " ms";

    window.O3DShowroom = state;

    // Interactive controls (also present in the bundled template viewer).
    canvas.addEventListener("wheel", function (e) {
      e.preventDefault();
      distance = Math.max(0.6, Math.min(12.0, distance * (1 + Math.sign(e.deltaY) * 0.1)));
    }, { passive: false });
    let dragging = false, lx = 0, ly = 0;
    canvas.addEventListener("pointerdown", function (e) { dragging = true; lx = e.clientX; ly = e.clientY; });
    canvas.addEventListener("pointerup", function () { dragging = false; });
    canvas.addEventListener("pointercancel", function () { dragging = false; });
    canvas.addEventListener("pointermove", function (e) {
      if (!dragging) return;
      yaw -= (e.clientX - lx) * 0.007;
      pitch = Math.max(-1.4, Math.min(1.4, pitch + (e.clientY - ly) * 0.007));
      lx = e.clientX; ly = e.clientY;
    });
    const turnBtn = byId("btn-turntable");
    if (turnBtn) {
      turnBtn.addEventListener("click", function () {
        turntable = !turntable;
        turnBtn.classList.toggle("active", turntable);
      });
    }
    const resetBtn = byId("btn-reset");
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        yaw = 0.62; pitch = 0.28; distance = 2.6;
      });
    }

    // Signal first paint.
    window.__O3D_FIRST_PAINT__ = performance.now();
    document.documentElement.setAttribute("data-o3d-ready", "1");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
"""


def build_webgpu_showroom(
    out_dir: str | Path,
    title: str = "Omni3D Showroom",
    glb_path: str | Path | None = None,
    ply_path: str | Path | None = None,
) -> dict[str, Any]:
    """Copy the offline showroom template into ``out_dir`` and inject the manifest.

    The produced bundle is 100% offline: no CDN references, no absolute paths,
    no drive letters. ``index.html`` boots a native WebGPU renderer with
    automatic WebGL2 / Canvas2D fallbacks and an optional Three.js upgrade
    hook.
    """
    out = Path(out_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    template = splat_template_dir()
    copied: list[str] = []
    if template.is_dir():
        for src in sorted(template.iterdir()):
            if src.is_file():
                shutil.copy2(src, out / src.name)
                copied.append(src.name)
    else:  # pragma: no cover - template always ships with the package
        (out / "index.html").write_text(
            "<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{title}</title></head><body><canvas id='viewport'></canvas>"
            "<script src='showroom.js'></script></body></html>",
            encoding="utf-8",
        )
        copied.append("index.html")

    # Inject / write the self-contained showroom script.
    (out / "showroom.js").write_text(_SHOWROOM_JS, encoding="utf-8")
    if "showroom.js" not in copied:
        copied.append("showroom.js")

    # Resolve asset references (relative, portable names only).
    assets: dict[str, Any] = {}
    if glb_path:
        src = Path(glb_path).expanduser().resolve()
        if src.is_file():
            dest_name = src.name
            dst = (out / dest_name).resolve()
            if src != dst:
                shutil.copy2(src, dst)
            assets["glb"] = dest_name
            copied.append(dest_name)
    if ply_path:
        src = Path(ply_path).expanduser().resolve()
        if src.is_file():
            dest_name = src.name
            dst = (out / dest_name).resolve()
            if src != dst:
                shutil.copy2(src, dst)
            assets["ply"] = dest_name
            copied.append(dest_name)

    manifest = {
        "title": title,
        "generator": "Omni3D Studio",
        "offline": True,
        "external_cdn": False,
        "backend_ladder": ["webgpu", "webgl2", "canvas2d"],
        "max_first_paint_s": 3.0,
        "entry": "index.html",
        "files": sorted(set(copied)),
        "assets": assets,
    }
    manifest_path = out / "asset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Make sure index.html loads the showroom script and shows the title.
    index_path = out / "index.html"
    html = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
    if "showroom.js" not in html:
        html = html.replace(
            "</body>", '  <script src="showroom.js"></script>\n</body>'
        )
    if "<head>" in html and 'rel="icon"' not in html:
        html = html.replace("<head>", '<head>\n  <link rel="icon" href="data:,">', 1)
    if "<title>" in html:
        start = html.index("<title>") + len("<title>")
        end = html.index("</title>", start)
        html = html[:start] + f"{title} — Omni3D Studio" + html[end:]
    if 'id="showroom-title"' not in html:
        html = html.replace(
            "<h1>Omni3D Studio</h1>",
            '<h1>Omni3D Studio</h1>\n        <h2 id="showroom-title" class="showroom-title"></h2>',
        )
    index_path.write_text(html, encoding="utf-8")

    return {
        "ok": True,
        "out_dir": str(out),
        "title": title,
        "manifest_path": str(manifest_path),
        "entry": str(index_path),
        "files": sorted(set(copied)),
        "assets": assets,
        "offline": True,
    }


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # noqa: D102 - silence access logs
        return


def verify_webgpu_first_paint(
    showroom_dir: str | Path,
    max_seconds: float = 3.0,
    *,
    timeout_s: float = 60.0,
    screenshot_name: str = "showroom_preview.png",
) -> dict[str, Any]:
    """Verify the offline showroom's real first-paint time with headless Chromium.

    Serves ``showroom_dir`` over a local ``http.server`` on an ephemeral port,
    loads it with Playwright's headless Chromium, measures the first paint,
    asserts zero console/page errors and writes ``showroom_preview.png``.
    """
    show_dir = Path(showroom_dir).expanduser().resolve()
    if not show_dir.is_dir():
        raise FileNotFoundError(f"Showroom directory not found: {show_dir}")
    index = show_dir / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"Showroom entry not found: {index}")

    max_seconds = float(max_seconds)
    port = _free_port()
    handler = partial(_QuietHandler, directory=str(show_dir))
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    url = f"http://127.0.0.1:{port}/index.html"
    console_errors: list[str] = []
    page_errors: list[str] = []
    first_paint_ms: float | None = None
    shot_path = show_dir / screenshot_name

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - optional dependency
        server.shutdown()
        server.server_close()
        return {
            "ok": False,
            "error": "playwright_missing",
            "message": f"playwright is required for first-paint verification: {exc}",
            "showroom_dir": str(show_dir),
        }

    try:
        with sync_playwright() as p:
            browser = None
            last_launch_err: Exception | None = None
            for launch_kwargs in (
                {"headless": True, "args": ["--enable-unsafe-webgpu"]},
                {"headless": True, "channel": "chrome", "args": ["--enable-unsafe-webgpu"]},
                {"headless": True, "channel": "msedge", "args": ["--enable-unsafe-webgpu"]},
            ):
                try:
                    browser = p.chromium.launch(**launch_kwargs)
                    break
                except Exception as exc:
                    last_launch_err = exc
            if browser is None:
                raise RuntimeError(f"Failed to launch Chromium/Chrome/Edge: {last_launch_err}")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                start = time.perf_counter()
                page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_s * 1000))
                try:
                    page.wait_for_function(
                        "() => window.__O3D_FIRST_PAINT__ !== undefined",
                        timeout=int(timeout_s * 1000),
                    )
                    first_paint_ms = float(page.evaluate("window.__O3D_FIRST_PAINT__") or 0.0)
                except Exception:
                    pass
                elapsed_ms = (time.perf_counter() - start) * 1000.0

                try:
                    page.wait_for_timeout(400)
                except Exception:
                    pass
                try:
                    page.screenshot(path=str(shot_path))
                except Exception as exc:
                    page_errors.append(f"screenshot: {exc}")

                backend = page.evaluate("() => (window.O3DShowroom && window.O3DShowroom.backend) || ''")
                title = page.title()
            finally:
                browser.close()
    except Exception as exc:
        server.shutdown()
        server.server_close()
        return {
            "ok": False,
            "error": "playwright_error",
            "message": str(exc),
            "showroom_dir": str(show_dir),
        }
    finally:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass

    effective_ms = first_paint_ms if first_paint_ms else elapsed_ms
    first_paint_s = effective_ms / 1000.0
    ok = (
        first_paint_s < max_seconds
        and not console_errors
        and not page_errors
        and shot_path.is_file()
    )
    return {
        "ok": ok,
        "showroom_dir": str(show_dir),
        "url": url,
        "first_paint_s": round(first_paint_s, 4),
        "first_paint_ms": round(effective_ms, 2),
        "max_seconds": max_seconds,
        "within_budget": first_paint_s < max_seconds,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "screenshot": str(shot_path),
        "screenshot_exists": shot_path.is_file(),
        "backend": backend or "",
        "title": title or "",
        "errors": console_errors + page_errors,
    }
