# Unreal Engine 5.8 Playbook (`UnrealEditor-Cmd` / Lumen / Nanite / MRQ / Python API)

Use Unreal Engine 5 (`o3d engines run unreal` / `o3d engines exec unreal` / MCP `o3d_unreal_job`, `o3d_exec_engine_script`) for **AAA real-time Lumen/Nanite cinematics, ArchViz walkthroughs, large environments, Sequencer/Movie Render Queue (MRQ) rendering, and OpenUSD/OpenVDB real-time assembly**.

---

## 1. Zero-Setup Auto-Template Project (`O3DStudioTemplate.uproject`)

You do **not** need the user to manually create a UE5 project. If `--uproject` is omitted, `o3d` automatically creates and reuses `<O3D_HOME>/templates/ue5_studio/O3DStudioTemplate.uproject` with these verified UE 5.8 plugins pre-enabled:
- `PythonScriptPlugin` (with `bRemoteExecution=True`)
- `EditorScriptingUtilities`
- `MovieRenderPipeline`
- `USDImporter` + `InterchangeOpenUSD`
- `InterchangeOpenVDB` (imports Houdini `.vdb` volumes directly!)
- `GLTFExporter`
- Lumen GI + Lumen Reflections + Nanite + Virtual Shadow Maps enabled in `DefaultEngine.ini`.

---

## 2. CRITICAL Headless Flag Rule (`-NullRHI` vs `-RenderOffScreen`)

- **Asset Import / Scene Building / Metadata Ops** (`probe`, `import_asset`, `build_lumen_stage`):
  Run WITHOUT `--render-offscreen` (uses `-NullRHI`, fast CPU-only headless startup, zero GPU swapchain).
- **GPU Rendering / Screenshots / MRQ** (`stage_and_render`, `render_mrq`, custom visual renders):
  **MUST pass `--render-offscreen`** (omits `-NullRHI` and passes `-RenderOffScreen` so D3D12/Vulkan GPU RHI boots and renders Lumen/Nanite!). Never combine `-NullRHI` with rendering.

---

## 3. Built-In Commands

```bash
# 1. Probe UE 5.8 version & project template
o3d engines run unreal --op probe --json

# 2. Import GLB/OBJ/USD/VDB into /Game/Omni3D/Imports and build a Lumen studio level
o3d engines run unreal --op build_lumen_stage --input ./hero.glb --json

# 3. Build Lumen stage + request offscreen screenshot
o3d engines run unreal --op stage_and_render --input ./hero.glb --out ./ue5_preview.png --width 1280 --height 720 --render-offscreen --json
```

---

## 4. Authoring Custom UE 5.8 Python Scripts (`o3d engines exec unreal`)

Write a `.py` file using injected `unreal`, `O3D_PARAMS`, and `O3D_RESULT`:

```python
level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

level_path = "/Game/Omni3D/Maps/CustomShot"
level_sub.new_level(level_path)

# REMEMBER: UE5 uses CENTIMETERS (1m = 100cm), +Z up, Left-Handed!
cam = actor_sub.spawn_actor_from_class(
    unreal.CineCameraActor,
    unreal.Vector(-350.0, 0.0, 150.0),  # 3.5m back, 1.5m high
    unreal.Rotator(0.0, -15.0, 0.0),
)
cam.set_actor_label("HeroCam")
level_sub.save_current_level()

O3D_RESULT["level_path"] = level_path
O3D_RESULT["actors"] = [a.get_actor_label() for a in actor_sub.get_all_level_actors()]
```

## 5. Common UE 5.8 Pitfalls
- **Centimeters, not meters**: `unreal.Vector(0, 0, 1.5)` is `1.5 cm` (underground/microscopic!). Always multiply meters by `100.0` (e.g. `1.5 m -> 150.0`).
- **Content Browser Paths**: `EditorAssetLibrary` / `LevelEditorSubsystem` require `/Game/...` virtual paths, NEVER raw disk paths like `C:/...`.
- **Use Subsystems, not deprecated EditorLevelLibrary**: Prefer `unreal.get_editor_subsystem(unreal.EditorActorSubsystem)` and `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)`.
- **Asynchronous MRQ Rendering**: For full Movie Render Queue execution, use `unreal.MoviePipelinePIEExecutor()` so the engine stays open until frames finish writing.
