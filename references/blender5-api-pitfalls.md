# Blender 5.x API Pitfalls & 4.2–5.3+ Compatibility Guide

Empirically verified against **Blender 5.3.0** (`Python 3.13`). Every Omni3D Studio bridge script MUST route version-sensitive calls through `bridges/blender/_compat.py` instead of hardcoding Blender 3.x/4.x idioms.

---

## 1. EEVEE Render Engine Identifier (`BLENDER_EEVEE` vs `BLENDER_EEVEE_NEXT`)

| Blender Version | Valid `scene.render.engine` Enum | Failure Mode if Wrong |
|---|---|---|
| Blender 4.2 – 4.5 | `'BLENDER_EEVEE_NEXT'` | Setting `'BLENDER_EEVEE'` raises `TypeError: enum not found` |
| Blender 5.0 – 5.3+ | `'BLENDER_EEVEE'` | Setting `'BLENDER_EEVEE_NEXT'` raises `TypeError: enum not found` |

**Fix**: Always call `_compat.set_eevee_engine(scene)` which checks `bpy.app.version >= (5, 0, 0)` and validates against `scene.render.bl_rna.properties['engine'].enum_items`.

---

## 2. Compositor Overhaul (`compositing_node_group` / `compositor_effects` + `NodeGroupOutput`)

Blender 5.x removed `CompositorNodeComposite` and replaced scene-owned `scene.node_tree` compositing with reusable `CompositorNodeTree` node groups:

- **Pitfall 1**: `nt.nodes.new('CompositorNodeComposite')` raises `RuntimeError: Error: Node type CompositorNodeComposite undefined` in Blender 5.3!
- **Pitfall 2**: Writing to `scene.use_nodes = True` and `scene.node_tree` fails or detaches from the active 5.x compositor stack (`scene.compositing_node_group` / `scene.compositor_effects`).

**Correct Blender 5.x Pattern** (implemented in `_compat.setup_compositor(scene, name="O3D_Comp")`):

```python
nt = bpy.data.node_groups.new("O3D_Comp", "CompositorNodeTree")
nt.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
rl = nt.nodes.new("CompositorNodeRLayers")
out = nt.nodes.new("NodeGroupOutput")
nt.links.new(rl.outputs["Image"], out.inputs["Image"])
scene.compositing_node_group = nt  # Automatically registers in scene.compositor_effects
```

---

## 3. Multi-Layer OpenEXR Requires `media_type = 'MULTI_LAYER_IMAGE'` First

In Blender 5.0+, `scene.render.image_settings` introduces `media_type` (`'IMAGE'`, `'MULTI_LAYER_IMAGE'`, `'VIDEO'`). Setting `file_format = 'OPEN_EXR_MULTILAYER'` without first switching `media_type = 'MULTI_LAYER_IMAGE'` can fail validation or silently reset format state on save/render.

**Correct Pattern** (implemented in `_compat.set_multilayer_exr(image_settings)`):

```python
if hasattr(image_settings, "media_type"):
    image_settings.media_type = "MULTI_LAYER_IMAGE"
image_settings.file_format = "OPEN_EXR_MULTILAYER"
image_settings.exr_codec = "ZIP"
image_settings.color_depth = "16"
```

---

## 4. OpenPBR Principled BSDF v2 Sockets (`ShaderNodeBsdfPrincipled`)

Blender 5.3 ships the OpenPBR-aligned **Principled BSDF** with renamed and newly added sockets. Legacy Blender 3.x names raise `KeyError` on `bsdf.inputs[name]`:

| Legacy Name (Broken) | Blender 5.3 Principled BSDF Socket | Type |
|---|---|---|
| `Specular` | `Specular IOR Level` | `VALUE` |
| `Subsurface` | `Subsurface Weight` | `VALUE` |
| `Transmission` | `Transmission Weight` | `VALUE` |
| `Clearcoat` / `Clearcoat Roughness` | `Coat Weight` / `Coat Roughness` | `VALUE` |
| `Sheen` | `Sheen Weight` | `VALUE` |
| `Emission` | `Emission Color` | `RGBA` |
| *(New in 5.x)* | `Thin Wall` | `BOOLEAN` |
| *(New in 5.x)* | `Transmission Dispersion Scale` | `VALUE` |
| *(New in 5.x)* | `Transmission Dispersion Abbe Number` | `VALUE` |
| *(New in 4.3+/5.x)* | `Thin Film Thickness`, `Thin Film IOR`, `Diffuse Roughness` | `VALUE` |

**Fix**: Always use `_compat.set_principled_socket(bsdf, name, value)` so scripts remain portable across 4.2 and 5.3+.

---

## 5. `Material.use_nodes` Deprecation

In Blender 5.x, newly created materials (`bpy.data.materials.new(name)`) automatically own a valid `mat.node_tree` from creation; accessing or setting `mat.use_nodes` triggers deprecation warnings and is scheduled for removal.

**Fix**: Use `_compat.ensure_material_node_tree(mat)` which returns `mat.node_tree` directly when non-None and only falls back to `mat.use_nodes = True` on legacy 4.x builds.

---

## 6. Geometry Nodes & Mesh Export Operator Changes

- **STL Export**: Use the C++ operator `bpy.ops.wm.stl_export(filepath=..., ascii_format=False)` instead of the deprecated Python add-on `bpy.ops.export_mesh.stl`.
- **Curve Primitives**: Use `GeometryNodeCurvePrimitiveLine` and `GeometryNodeCurvePrimitiveCircle`; avoid nonexistent names like `GeometryNodeCurvePrimitiveQuadraticBezier` (the valid ID is `GeometryNodeCurveQuadraticBezier`).
- **Node Group Interface API**: Never use deprecated `nt.inputs.new(...)` / `nt.outputs.new(...)`. Always use `nt.interface.new_socket(name=..., in_out='INPUT'|'OUTPUT', socket_type=...)`.

---

## 7. `--factory-startup` & Explicit Add-on Loading (`rigify`)

Omni3D Studio runs all headless Blender jobs with `--factory-startup` for deterministic isolation. Built-in extensions/add-ons such as `rigify` are **disabled by default** under `--factory-startup`!

**Fix**: Explicitly enable required add-ons before invoking their operators:

```python
import addon_utils
addon_utils.enable("rigify", default_set=True, persistent=False)
# Or via _compat.enable_addon_safe("rigify") -> falls back to bpy.ops.preferences.addon_enable(module="rigify")
```

---

## 8. Backup Hygiene & Headless Save Discipline

Headless `bpy.ops.wm.save_as_mainfile` creates `.blend1` backup files if `save_version > 0`. Always set `bpy.context.preferences.filepaths.save_version = 0` and `compress=True` before saving production `.blend` files, and never leave `.blend1`/`.blend2` files inside `assets/` or repo directories.

---

## 9. Empirically Verified Blender 5.3 Production Gotchas

1. **Read-Only `working_space` (`ACEScg`)**: `bpy.data.colorspace.working_space` is read-only in Blender 5.3. Always switch linear working space via:
   ```python
   bpy.ops.wm.set_working_color_space(working_space="ACEScg")
   ```
2. **`use_persistent_data` Location & VDB VRAM Guard**: Moved to `scene.render.use_persistent_data` (not `scene.cycles`). Keep `True` for static-geometry sequences, but **MUST set `False`** when rendering multi-hundred-frame sequences with animated external OpenVDB (`VOLUME`) caches on 8–12 GB GPUs to prevent cumulative VRAM spillover (`_compat.configure_quiet_gpu_cycles` now auto-disables it whenever `VOLUME` objects exist).
3. **Compositor Node Properties Migrated to `inputs` Sockets**: In Blender 5.3, nodes such as `CompositorNodeVecBlur` (`Samples`, `Shutter`, `Max Speed`, `Min Speed`), `CompositorNodeGlare` (`Type`, `Streaks`, `Threshold`, `Strength`, `Size`), `CompositorNodeBlur`, `CompositorNodeBoxMask`, `CompositorNodeColorBalance`, and `CompositorNodeLensdist` expose parameters via `node.inputs["..."].default_value` rather than legacy node attributes. Guard assignments with `if name in node.inputs:`.
4. **Heat Haze `CompositorNodeDisplace` Needs Time-Varying Noise**: Wiring raw blurred `Emit` directly into `Displace` creates negligible static refraction. Multiply `Emit` mask by an animated high-frequency noise texture with explicit X/Y pixel displacement scale.
5. **Avoid `use_border` for 2.39:1 Letterboxing**: `use_border` combined with `Z-Depth` mist, `Glare`, or `Lensdist` bleeds grey/colored artifacts into letterbox margins. Render at native active aspect (`1920x804`) and pad pure-black letterbox bars in `FFmpeg` (`pad=1920:1080:0:138:black`).
6. **Hardware Quiet Profile (Windows Hybrid GPU + E-Cores — 10× Speedup Trap)**: When keeping CPU thermals/fans quiet on hybrid CPUs (e.g. 6P+8E), pin affinity to 4 E-cores (`--silent-ecores 4`), cap `scene.render.threads = 4`, AND **MANDATORILY** enable `scene.cycles.denoising_use_gpu = True` via `_compat.configure_quiet_gpu_cycles(scene, ecores=4, use_gpu_denoising=True)`. Omitting `denoising_use_gpu = True` runs CPU OIDN on E-cores (`~35–44 s/frame` with idle GPU) instead of `~3.5–4.7 s/frame` on GPU!
7. **Blender 5.3 `CompositorNodeRLayers` Socket Names & Explicit Scene Binding**: Always assign `rl.scene = scene` and `rl.layer = scene.view_layers[0].name` before linking outputs. Blender 5.3 renames legacy pass outputs (`GlossDir`/`GlossInd`/`GlossCol`/`TransDir`/`TransInd`/`TransCol`) to full human-readable names: **`"Glossy Direct"`**, **`"Glossy Indirect"`**, **`"Glossy Color"`**, **`"Transmission Direct"`**, **`"Transmission Indirect"`**, **`"Transmission Color"`** (use a fallback lookup checking both old and new names).
8. **Blender 5.3 `CompositorNodeOutputFile` & Multi-Part OpenEXR 2.0**: Blender 5.3 replaces `base_path`/`layer_slots` with `directory`, `file_name` (update per frame e.g. `f"frame_{fr:04d}_multilayer"` or include `####` so consecutive frames do not overwrite each other!), and `file_output_items.new("RGBA"|"FLOAT", name)`. Multi-layer EXRs are saved as **OpenEXR 2.0 multi-part subimages** — inspect all layers via `OpenImageIO` `inp.seek_subimage(s, 0)` loop (or `o3d audit --exr <path> --expect-layers Beauty,Specular,Transmission,Z-Depth`), never `inp.spec()` alone (which only reads subimage 0!).
9. **Avoid Single-Wavelength Spectral Dispersion Flicker on Animated Glass**: Setting `Transmission Dispersion Scale > 0` on animated faceted glass activates Cycles single-wavelength hero sampling, creating rainbow RGB fireflies that flicker frame-to-frame under single-frame OptiX denoising. For animated sequences, keep `Transmission Dispersion Scale = 0.0`, lock `use_animated_seed = False`, clamp `sample_clamp_direct = 14.0` / `sample_clamp_indirect = 6.0`, set `blur_glossy = 0.65`, switch to GPU `OPENIMAGEDENOISE` (`RGB_ALBEDO_NORMAL` + `ACCURATE`), and apply deterministic subtle optical edge dispersion in Compositor (`CompositorNodeLensdist` masked strictly to bright `Specular + Transmission` highlights).
10. **Z-Up OBJ Import Axis (`trimesh` / `Build123d`) & Unbaked Y-Up Rotation (`Houdini`)**: `bpy.ops.wm.obj_import` defaults to `forward_axis='NEGATIVE_Z', up_axis='Y'`, which rotates Z-up CAD exports 90° onto their side — always pass **`forward_axis='Y', up_axis='Z'`** for Z-up CAD OBJs. For Houdini Y-up OBJs that will be animated via `rotation_quaternion` keyframes, `wm.obj_import` places the `+90° X` conversion on the **Object transform**, NOT mesh vertices: always call `_compat.import_obj_baked(...)` (`transform_apply(rotation=True, scale=True)`) before keyframing!
11. **Blender 5.3 Cycles Volume Passes & GPU Denoising Property Names**:
    - Volume AOV toggles moved off `ViewLayer` onto **`vl.cycles`**: use `vl.cycles.use_pass_volume_direct = True` and `vl.cycles.use_pass_volume_indirect = True` (calling `vl.use_pass_volume_direct` raises `AttributeError`!). Use `_compat.enable_cycles_volume_passes(vl)`.
    - GPU OpenImageDenoise toggle is **`scene.cycles.denoising_use_gpu = True`** (NOT `use_denoising_gpu`!). Use `_compat.set_cycles_gpu_denoising(scene, True)`.
    - `CompositorNodeRLayers` exposes `"Volume Direct"`, `"Volume Indirect"`, `"Vector"`, `"Mist"`, and `"CryptoObject00"`/`"CryptoObject01"`.
12. **Cycles `MotionVector` (`Vector`) Requires `use_motion_blur = False`**: In Cycles, enabling `scene.render.use_motion_blur = True` disables/zeros the `Vector` render pass. Keep `use_motion_blur = False` when outputting `MotionVector` Multi-Layer EXRs (or render a clean vector pass) and use `vl.pass_cryptomatte_depth = 4` so pre-action frames do not emit empty `CryptoObject02` subimages.
13. **Single-Pass Gated EXR + PNG Rendering**: Wire `CompositorNodeOutputFile` (`media_type='MULTI_LAYER_IMAGE'`, `file_format='OPEN_EXR_MULTILAYER'`, `color_depth='32'`) inside the main animation loop, toggling `exr_node.mute = (frame not in target_exr_frames)` and setting `exr_node.file_name = f"<slug>_f{frame:04d}"` per target frame. Never leave `file_name` static across multiple frames (Blender 5.3 will silently overwrite the same `.exr` file!).
14. **Native `o3d.run_queue --silent-ecores`**: On Windows hybrid CPUs (e.g., 6P+8E Intel Core), invoke `python -m o3d.run_queue blender --silent-ecores 4 -- ...` (or `o3d.run_queue.run(..., silent_ecores=4, below_normal=True)`) alongside `--threads 4` and OptiX GPU denoising for whisper-quiet, zero-fan-spike local rendering.
15. **Mute `CompositorNodeOutputFile` Before Saving `.blend` & Inside Headless Audits (`EP-06`)**: Leaving an unmuted `CompositorNodeOutputFile` inside a saved production `.blend` causes subsequent `o3d audit <scene.blend>` EEVEE diagnostic renders (`640x360` / `1280x720`) to silently overwrite final production Multi-Layer EXRs with low-res `Camera: <none>` audit frames! Always set `exr_node.mute = True` before `bpy.ops.wm.save_as_mainfile(...)` (unmuting strictly during the production render loop), rely on `audit_scene.py`'s automatic compositor `OUTPUT_FILE` muting, and verify every final EXR **after** `.blend` audits using `o3d audit --exr <aov.exr> --expect-layers ... --match-image <beauty.png> --require-camera`.
16. **Physical Cycles AOV Multiplication (`Diffuse` & `Specular`)**: In Blender Cycles, `Diffuse Direct`/`Indirect` and `Glossy Direct`/`Indirect` are raw un-albedoed irradiance passes that spike `> 60.0` on dark surfaces. Multiply `(Diffuse Direct + Diffuse Indirect) * Diffuse Color` and `(Glossy Direct + Glossy Indirect) * Glossy Color` in the compositor before wiring to `CompositorNodeOutputFile` so Multi-Layer EXRs stay physically additive and zero-warning.
17. **Blender 5.3 Unified Compositor Math & Mix Nodes**: `CompositorNodeMath` and `CompositorNodeMixRGB` are removed in Blender 5.3; use `_compat.new_comp_math(nt, op)` (`ShaderNodeMath`) and `_compat.new_comp_mix(nt, blend_type)` (`ShaderNodeMix` with `data_type='RGBA'`).
18. **Blender 5.3 `CompositorNodeGlare` Title-Case Input Sockets**: `glare.glare_type = "FOG_GLOW"` raises `AttributeError` in Blender 5.3; `Type`, `Quality`, `Threshold`, and `Strength` moved to node inputs with Title-Case enums (`"Fog Glow"`, `"Sun Beams"`, `"High"`). Always create glare nodes via `_compat.setup_glare_node(nt, glare_type="Fog Glow", threshold=1.85, strength=0.16)`.
19. **Blender 5.3 `CompositorNodeRLayers` Full Pass Socket Names**: Short names (`"DiffDir"`, `"GlossDir"`, `"Z"`) are replaced by full names (`"Diffuse Direct"`, `"Diffuse Indirect"`, `"Diffuse Color"`, `"Glossy Direct"`, `"Glossy Indirect"`, `"Glossy Color"`, `"Depth"`). Always resolve via `_compat.get_rl_output(rl, "DiffDir")`.
20. **Blender 5.3 `CompositorNodeOutputFile` EXR `Camera` Stamp Fix**: `CompositorNodeOutputFile` in Blender 5.3 defaults EXR `Camera` metadata to `<none>` even when `scene.camera` is active. Run `o3d.audit.checks.stamp_multilayer_exr_metadata(exr_path, camera_name=cam.name, render_time=..., frame=...)` (uses OpenImageIO multipart `out.open(path, specs)` + `"AppendSubimage"`) so every delivered Multi-Layer EXR passes `o3d audit --exr --match-image <beauty.png> --require-camera` cleanly.
21. **Houdini 22 HeightField & Particle Solver Pitfalls**: `heightfield_maskbyslope` is replaced by `heightfield_maskbyfeature` or VEX `@mask` inside `volumewrangle`; probe `heightfield_erode::3.0` / `2.0` / unversioned cleanly; for deterministic 100%-point-preserved particle wind physics without `popsource` `impulseactivation` parm drift, prefer Houdini's native DOP-backed `solver` SOP (`d/s` `attribwrangle` integrating forces/drag/quaternions from `Prev_Frame`).
22. **Cycles Motion Blur on Frame-Swapped Varying-Topology OBJs & Collection-Level QA Visibility**: Cycles does NOT automatically consume custom `"velocity"` attributes on per-frame `hide_render`-swapped static OBJ meshes; ALWAYS bake the OBJ `+90° X` import rotation into mesh vertices (`transform_apply(rotation=True, scale=True)` so Object space == World space!), bind `"velocity"` via `_compat.bind_velocity_attribute`, and attach `_compat.add_velocity_deform_motion_blur(obj, frame_index, fps=24.0, velocity_scale=timescale)` (driven by `GeometryNodeInputSceneTime` — never `mod[socket_id]`, which raises `TypeError: id properties not supported for this type` in Blender 5.3!). When hiding animated/keyframed objects during QA passes (e.g. SDF or collision plates), toggle `collection.hide_render = True` at the **Collection** level because per-object `hide_render` fcurves override manual `obj.hide_render = True` on frame changes.
23. **`ShaderNodeMix` Multi-Type Named-Socket Silent Trap (Flat Grey Material Bug)**: In Blender 5.3, `ShaderNodeMix` exposes THREE inputs named `"A"` (`[2]` Float, `[4]` Vector, `[6]` RGBA), THREE inputs named `"B"` (`[3]` Float, `[5]` Vector, `[7]` RGBA), and THREE outputs named `"Result"` (`[0]` Float, `[1]` Vector, `[2]` RGBA). Writing `mix.inputs["A"]` on `data_type = "RGBA"` silently links to Float slot `2` instead of RGBA slot `6`, causing materials to ignore texture colors and silently render default `0.5` flat grey! Always create shader Mix nodes via `_compat.shader_mix_rgba(nt, blend_type, fac, a, b)` and `_compat.shader_mix_float(nt, fac, a, b)`.
24. **Blender 5.3 Layered Actions (`action.fcurves` Migration)**: Blender 5.x replaces legacy `action.fcurves` with Slotted/Layered Actions (`action.layers -> strips -> channelbags -> fcurves`). Never iterate `obj.animation_data.action.fcurves` directly on Rigify rigs, shape keys, or shader keyframes — always call `_compat.iter_action_fcurves(action)` or `_compat.set_fcurve_interpolation(owner, "CONSTANT"|"LINEAR"|"BEZIER", data_path=...)`.

25. **Headless `blender -b` Silent CPU Fallback**: Headless Blender sessions do not reliably preserve GUI GPU device preferences across separate script invocations, silently falling back to slow CPU rendering even when `scene.cycles.device = "GPU"`. Always invoke `_compat.configure_quiet_gpu_cycles(scene, ...)` (which calls vendor-neutral `_compat.enable_cycles_gpu_device(scene)` across `OPTIX/CUDA/HIP/METAL/ONEAPI`) inside every headless render script.
26. **Cycles Sub-Frame Motion Blur on Frame-Swapped Varying-Topology OBJs**: An unkeyframed Geometry Nodes `Scene Time` modifier does not consistently trigger Cycles deformation motion blur sub-steps on per-frame swapped OBJ meshes. Use `_compat.add_velocity_deform_motion_blur(obj, frame, fps=..., velocity_scale=..., mode="shapekey")`, which creates `Basis` + `VelShift` Shape Keys with `LINEAR` keyframes across `[frame-1: -1.0, frame: 0.0, frame+1: +1.0]` so Cycles raytraces true 3D sub-frame velocity streaks across the shutter window.
27. **O(N²) `bmesh.ops` Particle/Droplet Cloud Bottleneck**: Calling `bmesh.ops.create_icosphere` / `create_cone` hundreds or thousands of times inside a Python loop causes O(N²) mesh validation overhead (tens of seconds per frame on CPU before GPU rendering starts). Always construct particle/droplet clouds in milliseconds via `_compat.build_spheres_mesh_numpy(...)` and project surface-clinging micro-details via `_compat.snap_points_to_mesh_surface(...)`.
28. **Hide Volumetric Proxy Meshes by Material Node Inspection Before `material_override`**: When rendering Clay Animatics, Wireframe Topology, or UV Checker passes, hiding proxy objects solely by name substrings (`"mist"`, `"fog"`) misses custom-named volumetric domains or headlight/taillight mist ellipsoids, turning them into opaque grey solids or occluding distant skylines under `view_layer.material_override`. Always filter via `_compat.is_volume_or_fx_proxy_object(obj)` (checks `VOLUME` type, FX proxy tokens, AND material trees for `VOLUME_PRINCIPLED` / `VOLUME_SCATTER` / `VOLUME_ABSORPTION` nodes).
