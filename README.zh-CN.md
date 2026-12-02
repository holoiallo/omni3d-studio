# Omni3D Studio（`/omni3d` | `$omni3d` | `o3d`）

[English README](README.md) | [Windows 详尽安装与扩展指南](docs/INSTALL_WINDOWS.md)

**跨主流 AI Agent Harness 通用、零本机硬件绑定、MIT 免 GPL 传染开源的工业电影级全能 3D Skill 套件。**

![暴雨神殿：苏醒的巨型青铜星仪 — 2.39:1 变形宽银幕实拍成片](docs/images/showcase_storm_temple_wide.jpg)

*Omni3D Studio 全自动跨软件实拍成片：**《暴雨神殿：苏醒的巨型青铜星仪》**（2.39:1 电影宽银幕，Build123d 精密青铜星仪 CAD + Houdini FLIP 瀑布水池 + Vellum 巨幔布料 + 动态切割丁达尔体积光 + Cycles ACEScg/AgX + `-14.0 LUFS` 6 轨 CC0 空间声景）。*

用户输入一句话，即可通过全自动驾驶闭环（Zero-Touch Autopilot）产出：
- **电影级 2K/4K 3D 成片**：Multi-Layer OpenEXR 2.0 -> ACEScg/AgX 光学调色与分层拆解（`o3d comp grade`）+ `-14.0 LUFS` 真实 CC0 三维空间拟音混流（`o3d audio mix`）；
- **工业规范 3D 资产包**：四边面重拓扑 + `xatlas` 0% 重叠展 UV + Cycles 膨胀笼烘焙 OpenPBR `.blend` / `OpenUSD` / `gltfpack` `.glb` / `.fbx` / ISO-10303 `.step` / 100% 水密 0 非流形 `.stl` / `CoACD` 具身仿真 `URDF`；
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

交付前全自动产出 32-bit Multi-Layer OpenEXR 分层检视图、全场景线框尺度图与流体速度场验证图，并由物理只读的独立总监 `o3d-supervisor` 逐项验片把关：

![Multi-Layer OpenEXR 2.0 6 通道 AOV 与体积光拆解图](docs/images/qa_storm_temple_aov.jpg)

| 全场景白模线框与巨物尺度检视图 | Houdini FLIP 网格线框 vs Float32 速度场（`\|v\|`）对照图 |
| :---: | :---: |
| ![全场景线框尺度排查图](docs/images/qa_storm_temple_wireframe.jpg) | ![FLIP 流体线框与顶点速度场排查图](docs/images/qa_fluid_wireframe_velocity.jpg) |

---

## 核心工程特性

- **18 套 3D 引擎能力矩阵与智能路由（`o3d route` / `o3d engines`）**：打破“一律走 Blender”的单一管线，统一探测与调度 **Blender、SideFX Houdini、Unreal Engine 5、FreeCAD、Build123d、Godot 4、Material Maker、Instant Meshes、Natron、NVIDIA Warp、MuJoCo 4、Mitsuba 3、PyMeshLab、Open3D、pycolmap、Brush (3DGS)、Photo-to-PBR、Hunyuan3D-2mini**，按任务优势与本机硬件自动择优并输出可审计的 `route.json`。
- **纯净 MIT 核心 + 进程隔离式外部引擎桥接**：`o3d/` 核心包零 `import bpy` / `unreal` / `hou`，所有外部 DCC 操作均经由 `bridges/*/` 子进程通过原子 JSON IPC 与跨进程内存保护队列 `o3d.run_queue` 执行。
- **单一事实源适配 8 大 AI Harness**：`python install.py --target all --detected-only` 一键注册 **Antigravity、Claude Code、Codex、Cursor、Windsurf、Cline/Roo、OpenCode、WorkBuddy**，带 SHA-256 清单追踪与无损卸载，并自动优先绑定已创建的 `O3D_HOME/venv` Python 环境。
- **零 Token 数学光学硬检（`o3d audit`）**：终渲前硬性拦截非流形严重缺陷、悬空、非预期穿模、`#FF00FF` 丢贴图紫块、时序闪烁、EXR 分层与分辨率错配、静音/低频轰鸣音频，并强制由独立物理只读的 `o3d-supervisor` 复核成片与工程排查图。
- **轻量仓库 + 联邦 CC0 资产中心（`o3d hub`）**：代码仓库始终保持约 `3 MB` 轻量，按需一键拉取精选 CC0 HDRI / PBR 材质 / 拟音音效 / OpenVDB 体积云到 `O3D_HOME`，并支持无拷贝索引挂载本地已有资产库。

---

## 快速上手（Windows 10 / 11）

> 代理镜像、中文用户名编码、指定非 C 盘路径（如 `D:\Omni3DHome`）或疑难排查，请参阅 [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md)。

### 方式一：PowerShell 一键交互式安装向导（推荐）

打开 **Windows Terminal** 或 **PowerShell**，直接执行：

```powershell
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

向导会自动完成：
1. 检查本机 Python >= 3.12（若缺失可自动通过 `winget` 安装）并将仓库克隆到 `%USERPROFILE%\omni3d-studio`。
2. 在独立目录 `%USERPROFILE%\.omni3d\venv` 中配置运行环境（若装了 `uv` 则自动加速；**未装 `uv` 时无缝回退原生 `python -m venv` + `pip`**，零报错）。
3. 弹出分组菜单，让你**按需勾选 3D 软件组合**与 **CC0 基础资产包**（可全部跳过，日后随时补装）。
4. 安全将 `%USERPROFILE%\.omni3d\venv\Scripts` 与 `%USERPROFILE%\.omni3d\bin` 写入 Windows 用户 `PATH`（采用 `.NET` API，绝不会触发 `setx` 1024 字符截断坑）。
5. 自动识别并注册本机已安装的 AI Agent Harness，并运行 `o3d doctor` 完成体检。

### 方式二：克隆仓库后一键静默安装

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

# 1. 创建隔离的 O3D_HOME 虚拟环境与依赖（自动使用 uv 或回退 pip）
python -X utf8 -m o3d setup --profile standard --add-to-path

# 2. 注册到本机已安装的 AI Agent Harness
python -X utf8 install.py --target all --detected-only

# 3. 重开一个终端窗口后验证环境、显卡、Blender 与引擎状态
o3d doctor --json
```

> **不想占 C 盘空间？** 执行安装时追加 `--home D:\Omni3DHome`（或提前设置环境变量 `O3D_HOME=D:\Omni3DHome`），所有虚拟环境、模型缓存、资产缓存与渲染队列都会集中落盘到目标目录。

---

## 配套 3D 软件与引擎（按需安装）

你**完全不需要**一开始就把 18 套引擎全装齐。日常 3D 成片与资产制作只需 **Blender (>= 4.2)** + **FFmpeg**；其余软件和 Python 引擎随时按需追加：

```bash
# 查看所有按需软件分组与单体名称
o3d setup --list-software

# 先预览安装动作（不改动磁盘）
o3d setup --software core,cad,lookdev --software-only --dry-run

# 按需安装（Windows 下自动调用 winget / 下载 GitHub 便携包 / venv 内 pip 安装）
o3d setup --software core --software-only
o3d setup --software cad,mesh --software-only
```

### 场景预设分组（`--software <分组名>`）

| 分组名 | 包含软件 / 引擎包 | 适用场景 |
| --- | --- | --- |
| `core` | Blender (>= 4.2)、FFmpeg、`gltfpack` | **基础必装**（D1–D7 全场景底座） |
| `cad` | FreeCAD + `build123d`、`manifold3d`、`coacd` | D6 工业参数化 CAD / STEP / 水密 STL / URDF |
| `mesh` | Instant Meshes + `pymeshlab`、`open3d`、`trimesh`、`xatlas` | D1/D3 自动四边面重拓扑、网格修复、展 UV |
| `lookdev` | Material Maker + Natron | 程序化 PBR 材质制作与 32-bit EXR 节点合成 |
| `vfx` | `mujoco`、`warp-lang` (NVIDIA Warp)、Natron + Houdini 指引 | D4 流体 / 布料 / 刚体 / GPU 物理仿真 |
| `realtime` | Godot 4、Brush (WGPU 3DGS)、`gltfpack` | D7 实时引擎与 WebGPU / 3D 高斯泼溅展厅 |
| `character` | Rhubarb Lip Sync、Instant Meshes、`py-mesh` | D3 角色口型同步、重拓扑与资产清理 |
| `photogrammetry` | `pycolmap`、Brush (WGPU 3DGS) | D7 摄影测量与实景三维重建 |

### 需官方账号下载的专业软件（装完自动探测）

| 软件 | 授权说明 | 安装方式 |
| --- | --- | --- |
| **SideFX Houdini**（`hython` / `husk`） | Apprentice（免费非商用）/ Indie / FX | 前往 [SideFX Houdini Apprentice 官网](https://www.sidefx.com/products/houdini-apprentice/) 安装后运行 `o3d doctor` 自动接入 |
| **Unreal Engine 5**（`UnrealEditor-Cmd`） | UE EULA | 通过 [Epic Games Launcher](https://www.unrealengine.com/download) 安装后运行 `o3d doctor` 自动接入 |

---

## 配套资产库（CC0 按需拉取 + 本地资产库挂载）

本仓库出厂即内置零配置轻量套件（无需联网）：
- **20 套电影/建筑光学 `.ies` 灯光文件**（`assets/ies/`）
- **3 套可复用 `.blend` 工程套件**（`assets/kits/`：OpenPBR 材质、相机灯光架、几何节点组件）
- **离线 WebGPU / 3DGS 展厅模板**（`assets/webgpu_viewer/`）

### 1. 一键按需拉取精选 CC0 资产包（缓存到 `O3D_HOME/hub-cache`）

```bash
# 查看可用精选包与预计体积
o3d hub bootstrap --list

# 按需拉取（默认 1k 极速上手；需要更高精度可传 --res 2k）
o3d hub bootstrap studio-hdri pbr-essentials --res 1k
o3d hub bootstrap sfx-starter vdb-starter

# 或一次性拉取全部 4 个基础包
o3d hub bootstrap all --res 1k
```

| 资产包名 | 包含内容 | 协议 | 预计体积 |
| --- | --- | --- | --- |
| `studio-hdri` | 3 张精选 HDRI（影棚柔光箱、自然阴天、夜晚氛围，来源 Poly Haven） | CC0 | 15–40 MB (1k) |
| `pbr-essentials` | 4 套常用 PBR 贴图（混凝土、金属、木纹、石材，来源 Poly Haven / ambientCG） | CC0 | 25–60 MB (1k) |
| `sfx-starter` | 4 条拟音/环境音效（撞击、风声掠过、雨声、脚步，来源 Kenney / Openverse） | CC0 | 2–15 MB |
| `vdb-starter` | OpenVDB 体积烟雾/云团标准测试体 | CC0 | 10–35 MB |

### 2. 做片过程中随时按需检索与自动入库

```bash
o3d hub search hdri "sunset"
o3d hub get polyhaven studio_small_09 --res 2k
o3d hub search texture "brushed steel"
o3d audio search "thunder rain" --role ambience
```

### 3. 无拷贝挂载你本机已有的素材硬盘

如果你本地已经存了 Megascans、Poliigon、HDRI 或音效库，直接挂载索引即可（不复制原文件）：

```bash
o3d hub mount "D:\3D_Assets\Textures" --name my_pbr
o3d hub mount "D:\Audio\SFX" --name my_sfx
o3d hub list-mounts
o3d hub search --source local "copper"
```

---

## 支持的 8 大 AI Agent Harness

| Harness | 安装参数 | 自动注册内容 |
| --- | --- | --- |
| **Antigravity** | `--target antigravity` | 完整插件目录（`skills/`、`rules/`、`agents/`、`references/`、`hooks.json`、`mcp_config.json`） |
| **Claude Code** | `--target claude` | `~/.claude/skills/`、`commands/omni3d.md`、`agents/`、`PreToolUse` 护栏、`.claude.json` MCP |
| **Codex** | `--target codex` | `~/.codex/skills/`、`rules/omni3d-rules.md`、`config.toml` MCP |
| **Cursor** | `--target cursor` | `~/.cursor/skills/`、`rules/omni3d-rules.mdc`、`commands/`、`mcp.json` |
| **Windsurf** | `--target windsurf` | `~/.codeium/windsurf/skills/`、`rules/`、`workflows/`、`mcp_config.json` |
| **Cline / Roo** | `--target cline` | `~/.cline/skills/`、`rules/`、`workflows/`、`mcp_settings.json` |
| **OpenCode** | `--target opencode` | `~/.config/opencode/skills/`、`commands/`、`rules/`、`opencode.json` |
| **WorkBuddy** | `--target workbuddy` | `~/.workbuddy/skills/`、`rules/`、`agents/`、`mcp_config.json` |

随时可按 SHA-256 清单无损卸载：

```bash
python install.py --target all --uninstall
```

---

## 典型全自动工作流示例

```bash
# 1. 提示词工程化扩写 + 多引擎智能路由
o3d route "暗调影棚精密机械腕表爆炸拆解微距广告片" --enrich --tier pro --out ./work/route.json --json

# 2. 编译分镜脚本与 OTIO 时间线，自动搭建 Blender 场景
o3d director compile "暗调影棚精密机械腕表爆炸拆解微距广告片" --domain D1 --out ./work/d1
o3d build ./work/d1/spec.json --scene-out ./work/d1/scene.blend

# 3. 零 Token 几何/光学硬检并输出白模/线框/UV 排查图
o3d audit ./work/d1/scene.blend --spec ./work/d1/spec.json --out ./work/d1/audit

# 4. 空间拟音混流（-14.0 LUFS）+ 最终渲染封装
o3d audio render --preset d1_watch --duration 3.0 --out ./work/d1/master.wav
o3d render ./work/d1/scene.blend --engine cycles --audio ./work/d1/master.wav --out ./work/d1/final
```

---

## 运行自动化测试

```bash
pytest -q
```

## 开源协议

MIT License，详见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
