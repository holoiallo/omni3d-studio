# Omni3D Studio（`/omni3d` | `$omni3d` | `o3d`）

[English README](README.en.md) | [Windows 详尽安装与扩展指南](docs/INSTALL_WINDOWS.md)

**跨主流 AI Agent Harness 通用、零本机硬件绑定、MIT 免 GPL 传染开源的工业电影级全能 3D Agent Skill 套件。**

![暴雨神殿：苏醒的巨型青铜星仪 — 2.39:1 变形宽银幕实拍成片](docs/images/showcase_storm_temple_wide.jpg)

*Omni3D Studio 全自动跨软件实拍成片：**《暴雨神殿：苏醒的巨型青铜星仪》**（2.39:1 电影宽银幕，Build123d 精密青铜星仪 CAD + Houdini FLIP 瀑布水池 + Vellum 巨幔布料 + 动态切割丁达尔体积光 + Cycles ACEScg/AgX + `-14.0 LUFS` 6 轨 CC0 空间声景）。*

只需输入一句话，即可通过全自动（或可随时介入的「亲审模式」）10 阶段 3D 生产管线产出：
- **电影级 2K / 4K 3D 成片**：Multi-Layer OpenEXR 2.0 → ACEScg / AgX 光学调色与分层拆解（`o3d comp grade`）+ **ThinkSound (`Apache-2.0`) 帧同步 V2A 拟音**（`o3d audio v2a`）或 `-14.0 LUFS` 真实外部 CC0 三维空间声景混流（`o3d audio mix`）；
- **真实物理与工业规范 3D 资产包**：Project Chrono 多体车辆/悬架动力学 + Genesis GPU 统一多物理场（刚/软/布/流体耦合）+ 四边面重拓扑 + `xatlas` 0% 重叠展 UV + Cycles 膨胀笼烘焙 OpenPBR `.blend` / `OpenUSD` / `gltfpack` `.glb` / `.fbx` / ISO-10303 `.step` / 100% 水密 0 非流形 `.stl` / `CoACD` 具身仿真 `URDF`；
- **WebGPU / 3DGS 实时交互展厅**：离线可用，无头 Chromium 实测首屏 `< 3s`。

---

## 全领域实拍成片展示（100% 由 Omni3D Studio 渲染产出）

| 精密机械 CAD 与硬表面微距（D1 / D6） | 写实自然生态与植被光影（D2） |
| :---: | :---: |
| ![青铜星仪齿轮与琥珀水晶折射微距](docs/images/showcase_storm_temple_macro.jpg) | ![晨曦草甸山谷与逆光植被生态](docs/images/showcase_morning_meadow.jpg) |
| *Build123d 倒角齿轮、潮湿青铜氧化高光与琥珀核心折射* | *程序化溪谷地形、Geometry Nodes 植被散布与大气纵深* |

| 有机生物毛发、多层次眼球与织物（D3） | Houdini FLIP 流体 + 速度运动模糊（D4） |
| :---: | :---: |
| ![林间狐贤者毛发与织物微距特写](docs/images/showcase_fox_sage_macro.jpg) | ![琥珀茶汤 FLIP 倾倒与水冠飞溅](docs/images/showcase_amber_tea_flip.jpg) |
| *高密毛发 Groom、4 层角膜/虹膜眼球与粗麻织物微位移* | *1.2 mm Houdini FLIP 解算、三段式 VDB 光滑构面与动态 Wetmap* |

### 工业级硬核工程排查与 Multi-Layer OpenEXR 2.0 拆解（`o3d audit` & `o3d comp grade`）

交付前全自动产出 32-bit Multi-Layer OpenEXR 分层检视图、全场景线框尺度图、流体速度场与车辆动力学工程曲线，并由物理只读的独立总监 **`o3d-supervisor`** 逐项验片签收：

![Multi-Layer OpenEXR 2.0 6 通道 AOV 与体积光拆解图](docs/images/qa_storm_temple_aov.jpg)

| 全场景白模线框与巨物尺度检视图 | Houdini FLIP 网格线框 vs Float32 速度场（`\|v\|`）对照图 |
| :---: | :---: |
| ![全场景线框尺度排查图](docs/images/qa_storm_temple_wireframe.jpg) | ![FLIP 流体线框与顶点速度场排查图](docs/images/qa_fluid_wireframe_velocity.jpg) |

---

## 核心工程特性

- **25 套精干零冗余 3D / 物理 / 动捕 / 音频引擎矩阵与智能路由（`o3d route` / `o3d engines`）**
  打破「一切硬塞 Blender」的单一管线，全自动探测本机硬件与 24h TTL 实时无头烟测结果，按各引擎最强生态位协同调度：
  - **核心 DCC、实时与后期引擎**：`Blender 5.x`（Cycles OptiX / EEVEE / Grease Pencil / `Hurray!` 与 `Popreq` 日系三渲二 / GPU EXR 节点合成）、`SideFX Houdini 22`（Pyro / FLIP / RBD / Vellum / HeightField / OpenVDB）、`Unreal Engine 5`（Lumen / Nanite / MRQ）、`Godot 4`（轻量秒级 GLB 校验与实时交互）、`After Effects 2026`（可选 32-bit `MaskRGB`+`DepthMist` 多通道动漫摄影精修与 HUD 包装）
  - **真实多体、统合物理与毛发碰撞求解**：`Project Chrono 10 (pychrono)`（双叉臂悬架与 Pacejka/TMeasy 轮胎动力学）、`Genesis 1.5`（GPU 统一刚体/柔体/布料/SPH/MPM 耦合）、`MuJoCo 4`（机器人与精密接触动力学）、`libuipc CUDA`（192Hz GPU 零穿模毛发/手/耳 IPC 碰撞）
  - **AI-3D、2026 动捕、几何、CAD 与 3DGS**：`FlowHMR (0.46B GRPO + SAM 3D Body + YOLO26m) + WiLoR`（2026 SOTA 视频动捕）、`HY-Motion-1.0`（文生高动态动作）、`Hunyuan3D-2mini / 2mv`（本地 CUDA 高模生成）、`ShadowThresholdMap`（16-bit 动漫面部 SDF 阴影图）、`Build123d`（精准 BREP `.step` / 水密 `.stl`）、`PyMeshLab`、`Open3D`、`Photo-to-PBR`、`gltfpack`、`pycolmap` + `Brush`（WGPU 3DGS）、`Mitsuba 3`
  - **按需拟音、原创配乐与口型**：`ThinkSound`（`Apache-2.0` 帧同步 V2A 拟音）、`ACE-Step-1.5`（本地开源 BGM 生成）、`Rhubarb Lip Sync`（离线音素口型提取）；默认静音直出（`-an`），仅在明确要求音频时激活 `-14.0 LUFS` 混音。
- **纯净 MIT 核心 + 进程隔离式外部引擎桥接**：`o3d/` 核心包零 `import bpy` / `hou` / `unreal`，所有外部 DCC 操作均经由 `bridges/*/` 子进程通过原子 JSON IPC 与跨进程内存保护队列 `o3d.run_queue`（支持静默 E 核限流）执行。
- **可选「亲审模式」（Direct Review · 3 门禁 HITL 状态机 + Hook 硬拦截）**：通过 `o3d review init` 与 `hooks/omni3d_guard.py` 在全序列渲染前设置三道防浪费关卡：**亲审 1 风格锚点图 → 亲审 2 分色白膜动画（重仿真前锁死走位与物理！）→ 亲审 3 全特效关键帧与耗时预估**，随时可热切回全自动模式。
- **零 Token 数学/光学/物理/声学硬检门禁（`o3d audit`）**：
  - 几何、视线与光学：拦截非流形、悬空、非预期穿模、全时间轴实体 BVH 视线遮挡（`--los`）、序列曝光过曝/死黑（`--exposure-dir`）、`#FF00FF` 丢贴图紫块、时序闪烁、EXR 分层与分辨率错配；
  - 真实动力学与惯性相机（`o3d audit --dynamics`）：强制校验路面摩擦包络（`FRICTION_ENVELOPE`）、二阶悬架/ODE 真实载荷耦合（`BODY_ODE_COUPLING`，杜绝踏板直驱假倾斜）、追拍相机惯性滞后（`CAMERA_INERTIAL_LAG`，杜绝速度刚性锁定）与路面声学一致性（`SURFACE_AUDIO_MATCH`）；
  - 广播级音频（`o3d audit --audio`）：强制 `-14.0 LUFS`、防纯正弦/低频轰鸣与真实来源溯源清单。
- **精简紧凑 16 域分发标准 stdio MCP 工具（`omni3d-mcp`）+ 8 大 AI Harness 单一全能 Skill 一键安装**：单一事实源注册到 **Antigravity、Claude Code、Codex、Cursor、Windsurf、Cline/Roo、OpenCode、WorkBuddy**，带 SHA-256 清单追踪、旧文件自动清理与原子卸载。
- **轻量代码库 + 联邦 CC0 资产中心（`o3d hub`）**：仓库体积轻量，按需一键拉取 Poly Haven / ambientCG / Openverse CC0 资产到 `O3D_HOME`，并支持无拷贝挂载本地资产库。

---

## 快速上手（Windows 10 / 11）

> 代理镜像、中文用户名编码、指定非 C 盘目录（如 `D:\Omni3DHome`）或疑难排查，请参阅 [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md)。

### 方式一：PowerShell 一键交互式安装向导（推荐）

打开 **Windows Terminal** 或 **PowerShell**，执行：

```powershell
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

向导会自动完成：
1. 检查本机 Python >= 3.12（缺失时可自动通过 `winget` 安装）并克隆仓库到 `%USERPROFILE%\omni3d-studio`。
2. 在独立目录 `%USERPROFILE%\.omni3d\venv` 中配置运行环境（若装了 `uv` 则自动加速；未装时无缝回退原生 `python -m venv` + `pip`）。
3. 弹出分组菜单，按需勾选 3D 软件组合与 CC0 基础资产包（可全部跳过，日后随时补装）。
4. 将 `%USERPROFILE%\.omni3d\venv\Scripts` 与 `%USERPROFILE%\.omni3d\bin` 安全写入 Windows 用户 `PATH`。
5. 自动识别并注册本机已安装的 AI Agent Harness，并运行 `o3d doctor` 完成体检。

### 方式二：克隆仓库后静默安装

```powershell
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio

# 标准运行环境 + 基础软件（Blender + FFmpeg + gltfpack）+ 精选 CC0 HDRI 与 PBR 资产包
.\scripts\install-windows.ps1 -NonInteractive -Profile standard -Software "core" -Assets "studio-hdri,pbr-essentials"
```

### 方式三：手动命令行安装（Windows / macOS / Linux 通用）

```bash
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio

# 1. 创建隔离的 O3D_HOME 虚拟环境与依赖（可用 --home D:\Omni3DHome 指定非系统盘）
python -X utf8 -m o3d setup --profile standard --add-to-path

# 2. 注册到本机已安装的 AI Agent Harness
python -X utf8 install.py --target all --detected-only

# 3. 验证环境、显卡、Blender 与全部引擎实时烟测状态
o3d doctor --smoke --json
```

---

## 配套 3D 软件与引擎（按需安装）

日常 3D 成片与资产制作只需 **Blender (>= 4.2)** + **FFmpeg**；其余专业引擎随时按需追加：

```bash
# 查看所有按需软件分组与单体名称
o3d setup --list-software

# 仅预览不落盘
o3d setup --software core,cad,vfx --software-only --dry-run

# 按需安装
o3d setup --software core --software-only
o3d setup --software cad,mesh --software-only
```

### 场景预设分组（`--software <分组名>`）

| 分组名 | 包含软件 / 引擎包 | 适用场景 |
| --- | --- | --- |
| `core` | Blender (>= 4.2)、FFmpeg、`gltfpack` | D1–D7 必备基础运行环境 |
| `cad` | `build123d`、`manifold3d`、`coacd` | D6 工业参数化 CAD / STEP / 水密 STL / SimReady URDF |
| `mesh` | `pymeshlab`、`open3d`、`trimesh`、`xatlas`、`gltfpack` | D1–D3 网格修复、重拓扑、UV 与 GLB 压缩 |
| `lookdev` | `huggingface-hub`、`opencv-python-headless`、`mitsuba` | Photo-to-PBR 贴图提取与物理光谱/可微渲染 |
| `vfx` | `mujoco` + Houdini 引导 | D4 刚体接触动力学与 Pyro/FLIP/Vellum 特效 |
| `realtime` | Godot 4、Brush (WGPU 3DGS)、`gltfpack` | D7 实时交互、WebGPU 展厅与 3D 高斯泼溅 |
| `character` | Rhubarb Lip Sync、`py-mesh` | D3 角色绑骨、重拓扑与离线口型音素 |
| `photogrammetry` | `pycolmap`、Brush (WGPU 3DGS) | D7 多视角摄影测量与 3DGS 重建 |

### 可选进阶隔离环境（独立于主 venv，零依赖冲突）

| 引擎 | 许可协议 | 推荐隔离目录与用途 |
| --- | --- | --- |
| **Project Chrono 10 (`pychrono`)** | BSD-3-Clause | `<O3D_HOME>/env-chrono`（`micromamba` + `projectchrono` 通道，真实双叉臂悬架与 Pacejka/TMeasy 轮胎动力学） |
| **Genesis 1.5 (`genesis-world`)** | Apache-2.0 | `<O3D_HOME>/venv-physics`（PyTorch CUDA，GPU 统一刚体/柔体/布料/SPH/MPM 耦合仿真） |
| **ThinkSound (V2A Foley)** | Apache-2.0 | `<O3D_HOME>/venv-v2a` + `<O3D_HOME>/tools/ThinkSound`（看片直出帧同步 48 kHz 立体声拟音） |
| **Hunyuan3D-2mini** | Open Weights | `<O3D_HOME>/venv-ai3d`（本地 8–12 GB 显卡图生 3D 高模） |
| **SideFX Houdini / Unreal Engine 5** | Apprentice / UE EULA | 官方安装后自动探测（`o3d doctor --smoke`） |

---

## 配套 CC0 资产库与本地资产挂载

仓库自带轻量零配置起步包：
- **20 套实测 `.ies` 光学配光曲线**（`assets/ies/`）
- **3 套可复用 `.blend` 资产包**（`assets/kits/`：OpenPBR 材质、电影摄影机与灯光棚、Geometry Nodes 工具集）
- **离线 WebGPU / 3DGS 展厅模板**（`assets/webgpu_viewer/`）

```bash
# 1. 拉取精选 CC0 起步包到 O3D_HOME
o3d hub bootstrap --list
o3d hub bootstrap studio-hdri pbr-essentials --res 1k

# 2. 按需在线搜索获取 CC0 HDRI / 贴图 / 音效
o3d hub search hdri "sunset"
o3d hub get polyhaven studio_small_09 --res 2k
o3d audio search "thunder rain" --role ambience

# 3. 零拷贝挂载你已有的本地贴图/音效库
o3d hub mount "D:\3D_Assets\Textures" --name my_pbr
o3d hub search --source local "copper"
```

---

## 支持的 8 大 AI Agent Harness

| Harness | 安装参数 | 注册产物 |
| --- | --- | --- |
| **Antigravity** | `--target antigravity` | 插件包（`skills/`、`rules/`、`agents/`、`references/`、`hooks.json`、`mcp_config.json`） |
| **Claude Code** | `--target claude` | `~/.claude/skills/`、`commands/omni3d.md`、`agents/`、`PreToolUse` 守卫、`.claude.json` MCP |
| **Codex** | `--target codex` | `~/.codex/skills/`、`rules/omni3d-rules.md`、`config.toml` MCP |
| **Cursor** | `--target cursor` | `~/.cursor/skills/`、`rules/omni3d-rules.mdc`、`commands/`、`mcp.json` |
| **Windsurf** | `--target windsurf` | `~/.codeium/windsurf/skills/`、`rules/`、`workflows/`、`mcp_config.json` |
| **Cline / Roo** | `--target cline` | `~/.cline/skills/`、`rules/`、`workflows/`、`mcp_settings.json` |
| **OpenCode** | `--target opencode` | `~/.config/opencode/skills/`、`commands/`、`rules/`、`opencode.json` |
| **WorkBuddy** | `--target workbuddy` | `~/.workbuddy/skills/`、`rules/`、`agents/`、`mcp_config.json` |

随时无损原子卸载：

```bash
python install.py --target all --uninstall
```

---

## 典型 CLI 工作流示例

```bash
# 1. 提示词增强 + 25 引擎智能路由与分工表
o3d route "暴雨夜山路发卡弯 GT3 宽体赛车真实物理漂移追拍" --enrich --tier pro --out ./work/route.json --json

# 2. （可选）初始化亲审模式 3 门禁状态机
o3d review init --work-dir ./work --mode direct_review --tier pro --kind video

# 3. 编译场景规范、构建 Blender 场景并执行零 Token 几何/光学/物理硬检
o3d director compile "暗调奢侈机械表微距爆炸图商业大片" --domain D1 --out ./work/d1
o3d build ./work/d1/spec.json --scene-out ./work/d1/scene.blend
o3d audit ./work/d1/scene.blend --spec ./work/d1/spec.json --out ./work/d1/audit
o3d audit --dynamics ./work/dynamics.json --surface wet_asphalt --json

# 4. 生成帧同步 V2A 湿滑声景（或 CC0 空间混音）并验收 -14.0 LUFS 成片
o3d audio v2a --video ./work/silent.mp4 --out ./work/master.wav --surface wet_asphalt --json
o3d audit --audio ./deliverables/final.mp4 --audio-manifest ./work/audio_manifest.json --json
```

---

## 运行全量测试

```bash
pytest -q
```

## 开源协议

MIT License — 详见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
