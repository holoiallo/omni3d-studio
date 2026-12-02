/**
 * Omni3D Studio — Self-Contained WebGPU / WebGL2 / Three.js Showroom Viewer.
 *
 * Boots offline with zero network dependencies (< 3s first paint) using native
 * WebGPU (`navigator.gpu`) with automatic WebGL2 / Canvas2D fallback.
 * Optionally upgrades to Three.js `WebGPURenderer` when a local `THREE` module
 * is injected via `window.O3DViewer.attachThree(THREE, { OrbitControls, GLTFLoader })`.
 */

const BOOT_T0 = performance.now();

class OrbitState {
  constructor() {
    this.reset();
  }
  reset() {
    this.yaw = 0.62;
    this.pitch = 0.34;
    this.distance = 3.8;
    this.target = [0, 0, 0];
  }
}

function buildHeroShowroomMesh(rings = 24, sectors = 36) {
  // Procedural faceted studio torus-knot / showroom sculpture
  const positions = [];
  const normals = [];
  const indices = [];
  const R = 0.92;
  const r = 0.32;

  for (let i = 0; i <= rings; i++) {
    const u = (i / rings) * Math.PI * 2;
    const cu = Math.cos(u);
    const su = Math.sin(u);
    for (let j = 0; j <= sectors; j++) {
      const v = (j / sectors) * Math.PI * 2;
      const cv = Math.cos(v);
      const sv = Math.sin(v);
      const radial = R + r * cv * (1.0 + 0.14 * Math.cos(3 * u));
      const x = radial * cu;
      const y = r * sv * (1.0 + 0.14 * Math.sin(2 * u));
      const z = radial * su;
      positions.push(x, y, z);

      const nx = cv * cu;
      const ny = sv;
      const nz = cv * su;
      const invLen = 1.0 / (Math.hypot(nx, ny, nz) || 1.0);
      normals.push(nx * invLen, ny * invLen, nz * invLen);
    }
  }

  const stride = sectors + 1;
  for (let i = 0; i < rings; i++) {
    for (let j = 0; j < sectors; j++) {
      const a = i * stride + j;
      const b = (i + 1) * stride + j;
      const c = (i + 1) * stride + (j + 1);
      const d = i * stride + (j + 1);
      indices.push(a, b, d, b, c, d);
    }
  }

  return {
    positions: new Float32Array(positions),
    normals: new Float32Array(normals),
    indices: new Uint16Array(indices),
    triangleCount: indices.length / 3,
  };
}

function mat4Perspective(fovRad, aspect, near, far) {
  const f = 1.0 / Math.tan(fovRad / 2);
  const nf = 1.0 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}

function mat4LookAt(eye, target, up) {
  let zx = eye[0] - target[0];
  let zy = eye[1] - target[1];
  let zz = eye[2] - target[2];
  let len = Math.hypot(zx, zy, zz) || 1;
  zx /= len; zy /= len; zz /= len;

  let xx = up[1] * zz - up[2] * zy;
  let xy = up[2] * zx - up[0] * zz;
  let xz = up[0] * zy - up[1] * zx;
  len = Math.hypot(xx, xy, xz) || 1;
  xx /= len; xy /= len; xz /= len;

  const yx = zy * xz - zz * xy;
  const yy = zz * xx - zx * xz;
  const yz = zx * xy - zy * xx;

  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1,
  ]);
}

function mat4Multiply(a, b) {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      out[col * 4 + row] =
        a[0 * 4 + row] * b[col * 4 + 0] +
        a[1 * 4 + row] * b[col * 4 + 1] +
        a[2 * 4 + row] * b[col * 4 + 2] +
        a[3 * 4 + row] * b[col * 4 + 3];
    }
  }
  return out;
}

class O3DShowroomViewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.orbit = new OrbitState();
    this.mesh = buildHeroShowroomMesh();
    this.turntable = true;
    this.wireframe = false;
    this.backendName = "Initializing";
    this.assetName = "Procedural Showroom";
    this.threeState = null;
    this.gpuState = null;
    this.glState = null;
    this.ctx2d = null;
    this.frameCount = 0;
    this.lastFpsTick = performance.now();
    this.assetHooks = [];

    this._bindControls();
  }

  async init() {
    this._resize();
    window.addEventListener("resize", () => this._resize());

    // 1. Prefer native WebGPU (`navigator.gpu`) when available
    if (await this._initWebGPU()) {
      this.backendName = "WebGPU (Native)";
    } else if (this._initWebGL2()) {
      this.backendName = "WebGL2 Fallback";
    } else {
      this.ctx2d = this.canvas.getContext("2d");
      this.backendName = "Canvas2D Fallback";
    }

    this._updateHudStatic();
    const bootMs = Math.max(1, Math.round(performance.now() - BOOT_T0));
    const bootEl = document.getElementById("stat-boot");
    if (bootEl) bootEl.textContent = `${bootMs} ms`;

    // Render first frame synchronously before RAF loop so first paint is immediate
    this._renderFrame(0.016);
    this._loop(performance.now());
  }

  async _initWebGPU() {
    if (typeof navigator === "undefined" || !navigator.gpu) return false;
    try {
      const adapter = await navigator.gpu.requestAdapter();
      if (!adapter) return false;
      const device = await adapter.requestDevice();
      const context = this.canvas.getContext("webgpu");
      if (!context) return false;
      const format = navigator.gpu.getPreferredCanvasFormat();
      context.configure({ device, format, alphaMode: "premultiplied" });

      const wgsl = /* wgsl */ `
        struct Uniforms { mvp: mat4x4<f32>, lightDir: vec4<f32> };
        @group(0) @binding(0) var<uniform> u: Uniforms;
        struct VIn { @location(0) pos: vec3<f32>, @location(1) nrm: vec3<f32> };
        struct VOut { @builtin(position) clip: vec4<f32>, @location(0) nrm: vec3<f32> };
        @vertex fn vs(in: VIn) -> VOut {
          var out: VOut;
          out.clip = u.mvp * vec4<f32>(in.pos, 1.0);
          out.nrm = in.nrm;
          return out;
        }
        @fragment fn fs(in: VOut) -> @location(0) vec4<f32> {
          let n = normalize(in.nrm);
          let l = normalize(u.lightDir.xyz);
          let diff = max(dot(n, l), 0.0);
          let rim = pow(1.0 - abs(n.z), 2.5) * 0.45;
          let col = vec3<f32>(0.10, 0.16, 0.24) + vec3<f32>(0.22, 0.62, 0.92) * diff + vec3<f32>(0.55, 0.85, 1.0) * rim;
          return vec4<f32>(col, 1.0);
        }
      `;
      const module = device.createShaderModule({ code: wgsl });
      const pipeline = device.createRenderPipeline({
        layout: "auto",
        vertex: {
          module,
          entryPoint: "vs",
          buffers: [
            { arrayStride: 12, attributes: [{ shaderLocation: 0, offset: 0, format: "float32x3" }] },
            { arrayStride: 12, attributes: [{ shaderLocation: 1, offset: 0, format: "float32x3" }] },
          ],
        },
        fragment: { module, entryPoint: "fs", targets: [{ format }] },
        primitive: { topology: "triangle-list", cullMode: "none" },
        depthStencil: { format: "depth24plus", depthWriteEnabled: true, depthCompare: "less" },
      });

      const posBuf = device.createBuffer({
        size: this.mesh.positions.byteLength,
        usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST,
      });
      device.queue.writeBuffer(posBuf, 0, this.mesh.positions);

      const nrmBuf = device.createBuffer({
        size: this.mesh.normals.byteLength,
        usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST,
      });
      device.queue.writeBuffer(nrmBuf, 0, this.mesh.normals);

      const idxBuf = device.createBuffer({
        size: (this.mesh.indices.byteLength + 3) & ~3,
        usage: GPUBufferUsage.INDEX | GPUBufferUsage.COPY_DST,
      });
      device.queue.writeBuffer(idxBuf, 0, this.mesh.indices);

      const uniBuf = device.createBuffer({
        size: 80,
        usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST,
      });
      const bindGroup = device.createBindGroup({
        layout: pipeline.getBindGroupLayout(0),
        entries: [{ binding: 0, resource: { buffer: uniBuf } }],
      });

      this.gpuState = { device, context, format, pipeline, posBuf, nrmBuf, idxBuf, uniBuf, bindGroup, depthTex: null };
      this._ensureDepthTexture();
      return true;
    } catch {
      return false;
    }
  }

  _ensureDepthTexture() {
    if (!this.gpuState) return;
    const w = Math.max(1, this.canvas.width);
    const h = Math.max(1, this.canvas.height);
    if (this.gpuState.depthTex) this.gpuState.depthTex.destroy();
    this.gpuState.depthTex = this.gpuState.device.createTexture({
      size: [w, h],
      format: "depth24plus",
      usage: GPUTextureUsage.RENDER_ATTACHMENT,
    });
  }

  _initWebGL2() {
    const gl = this.canvas.getContext("webgl2", { antialias: true, alpha: true });
    if (!gl) return false;
    const vsSrc = `#version 300 es
      layout(location=0) in vec3 aPos;
      layout(location=1) in vec3 aNrm;
      uniform mat4 uMvp;
      out vec3 vNrm;
      void main() { vNrm = aNrm; gl_Position = uMvp * vec4(aPos, 1.0); }`;
    const fsSrc = `#version 300 es
      precision highp float;
      in vec3 vNrm;
      out vec4 oCol;
      void main() {
        vec3 n = normalize(vNrm);
        float d = max(dot(n, normalize(vec3(0.55, 0.78, 0.45))), 0.0);
        float rim = pow(1.0 - abs(n.z), 2.4) * 0.42;
        vec3 col = vec3(0.09, 0.14, 0.22) + vec3(0.24, 0.65, 0.94) * d + vec3(0.55, 0.86, 1.0) * rim;
        oCol = vec4(col, 1.0);
      }`;
    const compile = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return gl.getShaderParameter(s, gl.COMPILE_STATUS) ? s : null;
    };
    const vs = compile(gl.VERTEX_SHADER, vsSrc);
    const fs = compile(gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return false;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;

    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const pBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, pBuf);
    gl.bufferData(gl.ARRAY_BUFFER, this.mesh.positions, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);

    const nBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, nBuf);
    gl.bufferData(gl.ARRAY_BUFFER, this.mesh.normals, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 0, 0);

    const iBuf = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, iBuf);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, this.mesh.indices, gl.STATIC_DRAW);
    gl.bindVertexArray(null);

    this.glState = { gl, prog, vao, uMvp: gl.getUniformLocation(prog, "uMvp") };
    return true;
  }

  /**
   * Optional Three.js WebGPURenderer / WebGLRenderer upgrade hook.
   * Callers with bundled Three.js can attach `THREE` and `OrbitControls` here.
   */
  attachThree(THREE, extras = {}) {
    if (!THREE) return false;
    const RendererCtor =
      typeof THREE.WebGPURenderer === "function"
        ? THREE.WebGPURenderer
        : THREE.WebGLRenderer;
    if (!RendererCtor) return false;
    const renderer = new RendererCtor({ canvas: this.canvas, antialias: true, alpha: true });
    renderer.setSize(window.innerWidth, window.innerHeight, false);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, window.innerWidth / Math.max(1, window.innerHeight), 0.05, 500);
    camera.position.set(0, 1.5, 3.8);
    const controls = extras.OrbitControls ? new extras.OrbitControls(camera, this.canvas) : null;
    this.threeState = { THREE, renderer, scene, camera, controls, gltfLoader: extras.GLTFLoader || null };
    this.backendName = RendererCtor === THREE.WebGPURenderer ? "Three.js WebGPURenderer" : "Three.js WebGLRenderer";
    this._updateHudStatic();
    return true;
  }

  registerAssetLoader(callback) {
    if (typeof callback === "function") this.assetHooks.push(callback);
  }

  handleAssetFile(file) {
    if (!file) return;
    this.assetName = file.name;
    const el = document.getElementById("stat-asset");
    if (el) el.textContent = file.name;
    for (const hook of this.assetHooks) {
      try {
        hook(file, this);
      } catch {
        // Keep viewer resilient to user loader hooks
      }
    }
  }

  _resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.floor(window.innerWidth * dpr));
    const h = Math.max(1, Math.floor(window.innerHeight * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
      this._ensureDepthTexture();
    }
  }

  _updateHudStatic() {
    const badge = document.getElementById("backend-badge");
    const statBackend = document.getElementById("stat-backend");
    const statPrims = document.getElementById("stat-prims");
    if (badge) badge.textContent = this.backendName;
    if (statBackend) statBackend.textContent = this.backendName;
    if (statPrims) statPrims.textContent = `${this.mesh.triangleCount.toLocaleString()} tris`;
  }

  _computeMvp() {
    const { yaw, pitch, distance, target } = this.orbit;
    const cp = Math.cos(pitch);
    const eye = [
      target[0] + distance * cp * Math.sin(yaw),
      target[1] + distance * Math.sin(pitch),
      target[2] + distance * cp * Math.cos(yaw),
    ];
    const aspect = this.canvas.width / Math.max(1, this.canvas.height);
    const proj = mat4Perspective((45 * Math.PI) / 180, aspect, 0.1, 100.0);
    const view = mat4LookAt(eye, target, [0, 1, 0]);
    return mat4Multiply(proj, view);
  }

  _renderFrame(dt) {
    if (this.turntable) {
      this.orbit.yaw += dt * 0.45;
    }

    if (this.threeState) {
      const { renderer, scene, camera, controls } = this.threeState;
      if (controls && typeof controls.update === "function") controls.update();
      renderer.render(scene, camera);
      return;
    }

    const mvp = this._computeMvp();
    if (this.gpuState) {
      const { device, context, pipeline, posBuf, nrmBuf, idxBuf, uniBuf, bindGroup, depthTex } = this.gpuState;
      const uniData = new Float32Array(20);
      uniData.set(mvp, 0);
      uniData.set([0.55, 0.78, 0.45, 0.0], 16);
      device.queue.writeBuffer(uniBuf, 0, uniData);

      const enc = device.createCommandEncoder();
      const pass = enc.beginRenderPass({
        colorAttachments: [{
          view: context.getCurrentTexture().createView(),
          clearValue: { r: 0.043, g: 0.055, b: 0.078, a: 1.0 },
          loadOp: "clear",
          storeOp: "store",
        }],
        depthStencilAttachment: {
          view: depthTex.createView(),
          depthClearValue: 1.0,
          depthLoadOp: "clear",
          depthStoreOp: "store",
        },
      });
      pass.setPipeline(pipeline);
      pass.setBindGroup(0, bindGroup);
      pass.setVertexBuffer(0, posBuf);
      pass.setVertexBuffer(1, nrmBuf);
      pass.setIndexBuffer(idxBuf, "uint16");
      pass.drawIndexed(this.mesh.indices.length);
      pass.end();
      device.queue.submit([enc.finish()]);
      return;
    }

    if (this.glState) {
      const { gl, prog, vao, uMvp } = this.glState;
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      gl.enable(gl.DEPTH_TEST);
      gl.clearColor(0.043, 0.055, 0.078, 1.0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.useProgram(prog);
      gl.uniformMatrix4fv(uMvp, false, mvp);
      gl.bindVertexArray(vao);
      gl.drawElements(this.wireframe ? gl.LINES : gl.TRIANGLES, this.mesh.indices.length, gl.UNSIGNED_SHORT, 0);
      gl.bindVertexArray(null);
      return;
    }

    if (this.ctx2d) {
      const ctx = this.ctx2d;
      const w = this.canvas.width;
      const h = this.canvas.height;
      ctx.fillStyle = "#0b0e14";
      ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      const cx = w * 0.5;
      const cy = h * 0.5;
      const r = Math.min(w, h) * 0.24;
      for (let i = 0; i <= 48; i++) {
        const a = (i / 48) * Math.PI * 2 + this.orbit.yaw;
        const x = cx + Math.cos(a) * r;
        const y = cy + Math.sin(a) * r * Math.cos(this.orbit.pitch);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
    }
  }

  _loop(now) {
    this._renderFrame(0.016);
    this.frameCount++;
    if (now - this.lastFpsTick >= 500) {
      const fps = Math.round((this.frameCount * 1000) / Math.max(1, now - this.lastFpsTick));
      const el = document.getElementById("stat-fps");
      if (el) el.textContent = String(fps);
      this.frameCount = 0;
      this.lastFpsTick = now;
    }
    requestAnimationFrame((t) => this._loop(t));
  }

  _bindControls() {
    let dragging = false;
    let panMode = false;
    let lastX = 0;
    let lastY = 0;

    this.canvas.addEventListener("pointerdown", (e) => {
      dragging = true;
      panMode = e.button === 2 || e.shiftKey;
      lastX = e.clientX;
      lastY = e.clientY;
      this.canvas.setPointerCapture(e.pointerId);
    });
    this.canvas.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX;
      lastY = e.clientY;
      if (panMode) {
        this.orbit.target[0] -= dx * 0.004;
        this.orbit.target[1] += dy * 0.004;
      } else {
        this.orbit.yaw -= dx * 0.007;
        this.orbit.pitch = Math.max(-1.45, Math.min(1.45, this.orbit.pitch + dy * 0.007));
      }
    });
    const endDrag = () => { dragging = false; };
    this.canvas.addEventListener("pointerup", endDrag);
    this.canvas.addEventListener("pointercancel", endDrag);
    this.canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    this.canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.orbit.distance = Math.max(1.2, Math.min(18.0, this.orbit.distance * (1 + Math.sign(e.deltaY) * 0.08)));
    }, { passive: false });

    const btnTurn = document.getElementById("btn-turntable");
    if (btnTurn) {
      btnTurn.addEventListener("click", () => {
        this.turntable = !this.turntable;
        btnTurn.classList.toggle("active", this.turntable);
      });
    }
    const btnWire = document.getElementById("btn-wireframe");
    if (btnWire) {
      btnWire.addEventListener("click", () => {
        this.wireframe = !this.wireframe;
        btnWire.classList.toggle("active", this.wireframe);
      });
    }
    const btnReset = document.getElementById("btn-reset");
    if (btnReset) {
      btnReset.addEventListener("click", () => this.orbit.reset());
    }
    const fileInput = document.getElementById("file-input");
    if (fileInput) {
      fileInput.addEventListener("change", (e) => {
        const file = e.target.files && e.target.files[0];
        if (file) this.handleAssetFile(file);
      });
    }

    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) this.handleAssetFile(file);
    });
  }
}

const canvas = document.getElementById("viewport");
if (canvas) {
  const viewer = new O3DShowroomViewer(canvas);
  window.O3DViewer = viewer;
  viewer.init();
}
