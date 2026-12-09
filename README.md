# Omni3D Studio（`/omni3d` | `$omni3d` | `o3d`）

[English](README.en.md) | [Windows 详尽安装与扩展指南](docs/INSTALL_WINDOWS.md)

**跨 8 大 AI Agent 通用、MIT 开源的全能 3D 创作 Skill 套件。**
一句话驱动多引擎协同，产出 **电影级 / 日系剧场版 3D 短片**、**真实物理仿真与工业 CAD/USD/GLB 资产**、以及 **离线 WebGPU / 3DGS 展厅**。

![暴雨神殿：苏醒的巨型青铜星仪 — 2.39:1 宽银幕实拍成片](docs/images/showcase_storm_temple_wide.jpg)

*《暴雨神殿：苏醒的巨型青铜星仪》— Build123d 精密星仪 + Houdini FLIP/Vellum + Cycles ACEScg/AgX + `-14.0 LUFS` 空间声景*

---

## 实拍成片画廊

> 以下画面 100% 由 Omni3D Studio 多引擎管线实拍渲染。

| 日系剧场版三渲二场景与摄影后期（NPR / D5） | 动漫角色特写：面部 SDF + 零穿模毛发（NPR / D3） |
| :---: | :---: |
| ![蓝调黄昏贩卖机剧场版场景](docs/images/showcase_blue_hour_overlook.jpg) | ![蓝调黄昏动漫角色特写](docs/images/showcase_blue_hour_portrait.jpg) |
| *Blender `Hurray!` 卡通着色 + 32-bit `MaskRGB`/`DepthMist` 多通道后期* | *16-bit 面部 SDF 阴影 + `libuipc` 192Hz CUDA 毛发/手部 IPC 碰撞* |

| 雨夜山路 GT3 真实车辆漂移动力学（D4） | 精密机械表陀飞轮参数化 CAD 微距（D6 / D1） |
| :---: | :---: |
| ![雨夜山路 GT3 漂移追拍](docs/images/showcase_rainy_gt3_drift.jpg) | ![机械表陀飞轮机芯微距](docs/images/showcase_tourbillon_cad.jpg) |
| *Project Chrono 10 悬架与轮胎动力学 + 惯性追拍相机* | *Build123d 参数化齿轮机芯 + Cycles AgX 金属拉丝与焦外光斑* |

| 水晶杯与冰块复杂光学折射（D1） | Houdini FLIP 流体与速度运动模糊（D4） |
| :---: | :---: |
| ![切面水晶杯威士忌与冰块](docs/images/showcase_whiskey_crystal.jpg) | ![琥珀茶汤 FLIP 倾倒与水冠飞溅](docs/images/showcase_amber_tea_flip.jpg) |
| *Build123d 嵌套电介质折射 + 凝露水珠 + 径向拉丝铜垫焦散* | *1.2 mm Houdini FLIP 解算 + 三段式 VDB 光滑构面 + 动态 Wetmap* |

| 生物毛发、多层次眼球与织物（D3） | 写实自然生态与逆光植被（D2） |
| :---: | :---: |
| ![林间狐贤者毛发与织物微距特写](docs/images/showcase_fox_sage_macro.jpg) | ![晨曦草甸山谷与逆光植被生态](docs/images/showcase_morning_meadow.jpg) |
| *高密毛发 Groom + 4 层角膜/虹膜眼球 + 粗麻织物微位移* | *程序化溪谷地形 + Geometry Nodes 植被散布 + 大气纵深* |

### 自动工程质检与 AOV 分层拆解（`o3d audit`）

交付前自动产出 32-bit OpenEXR 分层检视图、线框尺度图与流体速度场，并由只读独立总监 `o3d-supervisor` 验片签收：

![Multi-Layer OpenEXR 2.0 6 通道 AOV 与体积光拆解图](docs/images/qa_storm_temple_aov.jpg)

| 全场景白模线框与尺度检视 | FLIP 网格线框 vs Float32 速度场（`\|v\|`） |
| :---: | :---: |
| ![全场景线框尺度排查图](docs/images/qa_storm_temple_wireframe.jpg) | ![FLIP 流体线框与顶点速度场排查图](docs/images/qa_fluid_wireframe_velocity.jpg) |

---

## 核心特性

| 维度 | 说明 |
| --- | --- |
| **25 引擎智能路由** | `o3d route` 自动体检硬件与引擎状态，按生态位协同调度：**Blender 5 / Houdini 22 / UE5 / AE 2026 / Godot 4**、**Project Chrono 10 / Genesis 1.5 / MuJoCo 4 / libuipc CUDA**、**FlowHMR / HY-Motion-1.0 / Hunyuan3D / Build123d / Brush 3DGS / Mitsuba 3** |
| **日系三渲二完整管线** | 内置 `Hurray!` / `Popreq` 风格着色、16-bit 面部 SDF 阴影、三档物理碰撞（含 `libuipc` 192Hz CUDA 防毛发穿模）及开源 / AE 32-bit 多通道摄影后期 |
| **零 Token 硬检与亲审模式** | `o3d audit` 自动拦截非流形、BVH 穿模、曝光异常、假物理、音频超标；可选 3 门禁「亲审模式」（风格锚点 → 白膜动作 → 关键帧与耗时），配合只读 `o3d-supervisor` 终审 |
| **按需音频与原创配乐** | 成片默认静音直出（`-an`）；需要声音时自动调用 **ThinkSound** V2A 帧同步拟音、**ACE-Step-1.5** 本地 BGM 与 CC0 空间声景，强制 `-14.0 LUFS` |
| **纯净 MIT + 低占用集成** | 核心零 `import bpy`，外部软件经独立子进程与限流队列运行；单一 `omni3d` Skill + 紧凑 **16 工具** stdio MCP（省 85% 上下文），附带零拷贝 CC0 资产中心（`o3d hub`） |

---

## 快速安装

> 代理镜像、非 C 盘部署（如 `D:\Omni3DHome`）、进阶软件（Chrono / Genesis / ThinkSound / Houdini 等）与排错，见 [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md)。

### Windows 一键安装向导（推荐）

```powershell
irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
```

### 手动安装（Windows / macOS / Linux 通用）

```bash
git clone https://github.com/holoiallo/omni3d-studio.git
cd omni3d-studio

python -X utf8 -m o3d setup --profile standard --add-to-path
python -X utf8 install.py --target all --detected-only
o3d doctor --smoke --json
```

**支持的 8 大 AI Harness**（自动检测、SHA-256 清单追踪、支持 `python install.py --target all --uninstall` 无损卸载）：
`Antigravity` · `Claude Code` · `Codex` · `Cursor` · `Windsurf` · `Cline / Roo` · `OpenCode` · `WorkBuddy`

---

## 常用命令速查

```bash
# 1. 智能规划与多引擎路由
o3d route "雨夜山路 GT3 漂移追拍" --enrich --tier pro --out ./work/route.json --json

# 2. 按需补装软件组（core / cad / mesh / lookdev / vfx / realtime / character）
o3d setup --software core,cad --software-only

# 3. 挂载本地贴图/模型库，或拉取 Poly Haven / ambientCG CC0 起步包
o3d hub mount "D:\3D_Assets" --name my_assets
o3d hub bootstrap studio-hdri pbr-essentials --res 1k

# 4. 场景构建、零 Token 硬检与按需音频混流
o3d build ./work/spec.json --scene-out ./work/scene.blend
o3d audit ./work/scene.blend --spec ./work/spec.json --out ./work/audit
o3d audio v2a --video ./work/silent.mp4 --out ./work/master.wav --surface wet_asphalt --json

# 5. 运行全量测试
pytest -q
```

---

## 开源协议

MIT License — 详见 [LICENSE](LICENSE) 与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
