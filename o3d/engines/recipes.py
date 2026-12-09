"""Expert Parameterized Multi-Engine Script Recipes (`o3d.engines.recipes`).

Provides battle-tested, domain-expert Houdini (`hython`), UE 5.8 (`unreal`),
and Mitsuba 3 script templates runnable via `o3d engines recipe run <name>`.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
from typing import Any

from o3d.engines.runners import exec_engine_script, run_after_effects_job, run_unreal_job


@dataclass(frozen=True, slots=True)
class ExpertRecipe:
    id: str
    engine: str
    title: str
    domain: str
    description: str
    default_params: dict[str, Any]
    script_body: str

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "engine": self.engine,
            "title": self.title,
            "domain": self.domain,
            "description": self.description,
            "default_params": dict(self.default_params),
        }


_HOUDINI_VORONOI_RBD_SCRIPT = """from pathlib import Path

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_rbd_fracture")

box = geo.createNode("box", "base_block")
box.parm("sizex").set(float(O3D_PARAMS.get("size_x", 1.2)))
box.parm("sizey").set(float(O3D_PARAMS.get("size_y", 1.2)))
box.parm("sizez").set(float(O3D_PARAMS.get("size_z", 1.2)))
box.parm("ty").set(float(O3D_PARAMS.get("start_y", 1.5)))

scatter = geo.createNode("scatter", "voronoi_pts")
scatter.setInput(0, box)
scatter.parm("npts").set(int(O3D_PARAMS.get("pieces", 28)))

frac = geo.createNode("voronoifracture", "fracture")
frac.setInput(0, box)
frac.setInput(1, scatter)

assemble = geo.createNode("assemble", "pack_pieces")
assemble.setInput(0, frac)
if assemble.parm("create_packed"):
    assemble.parm("create_packed").set(1)

ground = geo.createNode("groundplane", "ground")
solver = geo.createNode("rbdbulletsolver", "bullet_sim")
solver.setInput(0, assemble)
solver.setInput(3, ground)

target_frame = int(O3D_PARAMS.get("frame", 20))
for f in range(1, target_frame + 1):
    hou.setFrame(f)
    solver.cook(force=True)

unpack = geo.createNode("unpack", "unpack_geo")
unpack.setInput(0, solver)

out_mesh = Path(O3D_PARAMS.get("out_mesh", "rbd_fracture.obj")).resolve()
out_mesh.parent.mkdir(parents=True, exist_ok=True)
rop = geo.createNode("rop_geometry", "export_obj")
rop.setInput(0, unpack)
rop.parm("trange").set(0)
rop.parm("sopoutput").set(str(out_mesh))
rop.render()

O3D_RESULT["out_mesh"] = str(out_mesh)
O3D_RESULT["frame"] = target_frame
O3D_RESULT["prims"] = len(unpack.geometry().prims())
O3D_RESULT["points"] = len(unpack.geometry().points())
"""

_HOUDINI_TERRAIN_SCRIPT = """from pathlib import Path

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_terrain")

hf = geo.createNode("heightfield", "base_hf")
hf.parm("sizex").set(float(O3D_PARAMS.get("size_m", 20.0)))
hf.parm("sizey").set(float(O3D_PARAMS.get("size_m", 20.0)))
hf.parm("gridspacing").set(float(O3D_PARAMS.get("grid_spacing", 0.25)))

noise = geo.createNode("heightfield_noise", "mountain_noise")
noise.setInput(0, hf)
if noise.parm("amp"):
    noise.parm("amp").set(float(O3D_PARAMS.get("amp", 4.0)))
if noise.parm("elementsize"):
    noise.parm("elementsize").set(float(O3D_PARAMS.get("element_size", 8.0)))

conv = geo.createNode("convertheightfield", "to_mesh")
conv.setInput(0, noise)
conv.cook(force=True)

out_mesh = Path(O3D_PARAMS.get("out_mesh", "terrain.obj")).resolve()
out_mesh.parent.mkdir(parents=True, exist_ok=True)
rop = geo.createNode("rop_geometry", "export_terrain")
rop.setInput(0, conv)
rop.parm("sopoutput").set(str(out_mesh))
rop.render()

O3D_RESULT["out_mesh"] = str(out_mesh)
O3D_RESULT["prims"] = len(conv.geometry().prims())
O3D_RESULT["points"] = len(conv.geometry().points())
"""

_HOUDINI_VELLUM_CLOTH_SCRIPT = """from pathlib import Path

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_vellum_cloth")

grid = geo.createNode("grid", "cloth_sheet")
grid.parm("sizex").set(float(O3D_PARAMS.get("cloth_size", 2.4)))
grid.parm("sizey").set(float(O3D_PARAMS.get("cloth_size", 2.4)))
grid.parm("rows").set(int(O3D_PARAMS.get("res", 28)))
grid.parm("cols").set(int(O3D_PARAMS.get("res", 28)))
grid.parm("ty").set(1.4)

collider = geo.createNode("sphere", "drape_sphere")
collider.parm("type").set("poly")
collider.parm("radx").set(0.55)
collider.parm("rady").set(0.55)
collider.parm("radz").set(0.55)
collider.parm("ty").set(0.55)

cfg = geo.createNode("vellumcloth", "cloth_config")
cfg.setInput(0, grid)
cfg.setInput(2, collider)

solver = geo.createNode("vellumsolver", "vellum_sim")
solver.setInput(0, cfg)
solver.setInput(1, cfg, 1)
solver.setInput(2, cfg, 2)

target_frame = int(O3D_PARAMS.get("frame", 24))
for f in range(1, target_frame + 1):
    hou.setFrame(f)
    solver.cook(force=True)

out_mesh = Path(O3D_PARAMS.get("out_mesh", "vellum_cloth.obj")).resolve()
out_mesh.parent.mkdir(parents=True, exist_ok=True)
rop = geo.createNode("rop_geometry", "export_cloth")
rop.setInput(0, solver)
rop.parm("trange").set(0)
rop.parm("sopoutput").set(str(out_mesh))
rop.render()

O3D_RESULT["out_mesh"] = str(out_mesh)
O3D_RESULT["frame"] = target_frame
O3D_RESULT["prims"] = len(solver.geometry().prims())
"""

_MITSUBA_CAUSTICS_SCRIPT = """import json, os
from pathlib import Path
import mitsuba as mi
import numpy as np
from PIL import Image

params = json.loads(os.environ.get("O3D_PARAMS_JSON", "{}"))
out_img = Path(params.get("out_image", "mitsuba_caustics.png")).resolve()
out_img.parent.mkdir(parents=True, exist_ok=True)

avail = list(mi.variants())
mi.set_variant("cuda_ad_rgb" if "cuda_ad_rgb" in avail else "scalar_rgb")

scene_dict = {
    "type": "scene",
    "integrator": {"type": "path", "max_depth": 10},
    "sensor": {
        "type": "perspective",
        "fov": 36.0,
        "to_world": mi.ScalarTransform4f().look_at(origin=[2.4, 1.4, 2.4], target=[0.0, 0.55, 0.0], up=[0.0, 1.0, 0.0]),
        "sampler": {"type": "independent", "sample_count": int(params.get("spp", 64))},
        "film": {"type": "hdrfilm", "width": int(params.get("width", 1024)), "height": int(params.get("height", 768)), "pixel_format": "rgb"},
    },
    "env": {"type": "constant", "radiance": {"type": "rgb", "value": [0.12, 0.14, 0.18]}},
    "key": {
        "type": "rectangle",
        "to_world": mi.ScalarTransform4f().translate([2.2, 3.6, 1.4]).look_at(origin=[2.2, 3.6, 1.4], target=[0.0, 0.5, 0.0], up=[0.0, 1.0, 0.0]).scale([0.9, 0.9, 1.0]),
        "emitter": {"type": "area", "radiance": {"type": "rgb", "value": [24.0, 20.5, 16.0]}},
    },
    "ground": {
        "type": "rectangle",
        "to_world": mi.ScalarTransform4f().rotate([1.0, 0.0, 0.0], -90.0).scale([8.0, 8.0, 1.0]),
        "bsdf": {"type": "roughplastic", "diffuse_reflectance": {"type": "rgb", "value": [0.14, 0.15, 0.17]}, "alpha": 0.25},
    },
    "glass_hero": {
        "type": "sphere",
        "center": [0.0, 0.65, 0.0],
        "radius": 0.65,
        "bsdf": {"type": "roughdielectric", "int_ior": 1.52, "alpha": 0.02},
    },
}

img = mi.render(mi.load_dict(scene_dict))
arr = np.asarray(img, dtype=np.float32)
mapped = np.clip((arr * (2.51 * arr + 0.03)) / (arr * (2.43 * arr + 0.59) + 0.14), 0.0, 1.0)
Image.fromarray((np.power(mapped, 1.0 / 2.2) * 255.0).astype(np.uint8)).save(str(out_img))

rec = os.environ.get("O3D_RECEIPT_JSON")
if rec:
    Path(rec).write_text(json.dumps({"ok": True, "out_image": str(out_img), "size_bytes": out_img.stat().st_size}), encoding="utf-8")
"""


PBR_PHYSICAL_SAFE_RANGES: dict[str, dict[str, Any]] = {
    "wet_human_skin": {
        "ior": 1.40,
        "roughness_range": (0.32, 0.52),
        "coat_weight_range": (0.18, 0.42),
        "coat_roughness_range": (0.08, 0.18),
        "sss_scale_m": (0.006, 0.014),
        "sss_radius_rgb": (1.0, 0.35, 0.22),
        "notes": "Bind real UV pore/scar maps; never cut scalp/skin with Object-Z height planes.",
    },
    "weathered_rock_outer": {
        "albedo_luma_range": (0.06, 0.24),
        "metallic": 0.0,
        "roughness_dry_range": (0.65, 0.88),
        "roughness_wet_range": (0.10, 0.28),
        "emission_strength": 0.0,
        "notes": "Keep outer rock dark matte stone; restrict glowing emission strictly to inner fracture seams/runes.",
    },
    "fracture_inner_molten": {
        "base_color_rgb": (0.95, 0.52, 0.10),
        "metallic_range": (0.85, 0.96),
        "roughness_range": (0.06, 0.18),
        "emission_strength_range": (2.0, 8.0),
        "notes": "Apply only to inside fracture prim group or fluid mesh; avoid blowing out exterior shards into 'gold bricks'.",
    },
    "foliage_pine_needles": {
        "albedo_luma_range": (0.03, 0.14),
        "roughness_range": (0.50, 0.72),
        "coat_weight": 0.0,
        "translucent_mix_range": (0.20, 0.40),
        "notes": "Matte needles with subtle backlight translucency; zero plastic clearcoat specular.",
    },
    "wet_embroidered_fabric": {
        "roughness_dry_range": (0.68, 0.86),
        "roughness_wet_range": (0.22, 0.42),
        "sheen_weight_range": (0.08, 0.30),
        "metallic_embroidery_range": (0.75, 0.92),
        "notes": "Drive embroidery, seam stitching, and wet darkening via real UV textures (not a single color ramp stripe).",
    },
    "storm_night_world_hdri": {
        "world_strength_range": (0.08, 0.35),
        "key_to_fill_ratio": "6:1 to 12:1",
        "notes": "Keep ambient HDRI low on dark/rainy cinematics so rim lights, warm practicals, and volumetric shafts carve form.",
    },
}


_HOUDINI_HERO_SHATTER_SCRIPT = """from pathlib import Path
import json, math

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_hero_shatter")

in_mesh = str(O3D_PARAMS.get("input_mesh", "") or "").strip()
if in_mesh and Path(in_mesh).is_file():
    src = geo.createNode("file", "hero_in")
    src.parm("file").set(in_mesh)
else:
    src = geo.createNode("tube", "fallback_altar")
    src.parm("type").set("poly")
    src.parm("cols").set(12)
    src.parm("rad1").set(0.76)
    src.parm("rad2").set(0.78)
    src.parm("height").set(0.88)
    src.parm("ty").set(0.44)
    src.parm("cap").set(1)

# 3-Tier Voronoi seed distribution (Hero large / Medium / Micro splinters near impact_pos)
imp = O3D_PARAMS.get("impact_pos", [0.0, 0.86, 0.0])
hero_cnt = int(O3D_PARAMS.get("hero_pieces", 16))
med_cnt = int(O3D_PARAMS.get("medium_pieces", 34))
micro_cnt = int(O3D_PARAMS.get("micro_pieces", 48))

seeds = geo.createNode("python", "tiered_seeds")
seeds.parm("python").set(f'''
import math, random
geo = hou.pwd().geometry()
rng = random.Random(int({int(O3D_PARAMS.get("seed", 2026))}))
ix, iy, iz = {float(imp[0])}, {float(imp[1])}, {float(imp[2])}
for _ in range({hero_cnt}):
    a = rng.uniform(0, 2*math.pi); r = rng.uniform(0.32, 0.72)
    geo.createPoint().setPosition((ix + r*math.cos(a), rng.uniform(0.15, max(0.3, iy-0.12)), iz + r*math.sin(a)))
for _ in range({med_cnt}):
    a = rng.uniform(0, 2*math.pi); r = rng.uniform(0.14, 0.56)
    geo.createPoint().setPosition((ix + r*math.cos(a), rng.uniform(max(0.25, iy-0.35), iy), iz + r*math.sin(a)))
for _ in range({micro_cnt}):
    a = rng.uniform(0, 2*math.pi); r = rng.uniform(0.01, 0.22)
    geo.createPoint().setPosition((ix + r*math.cos(a), rng.uniform(max(0.45, iy-0.16), iy), iz + r*math.sin(a)))
''')

vfrac = geo.createNode("voronoifracture::2.0", "tiered_fracture")
vfrac.setInput(0, src)
vfrac.setInput(1, seeds)
# Ensure separate 'outside' and 'inside' groups so outer rock stays matte dark while inner seams glow!
if vfrac.parm("createinsidegroup"):
    vfrac.parm("createinsidegroup").set(1)
if vfrac.parm("createoutsidegroup"):
    vfrac.parm("createoutsidegroup").set(1)

assemble = geo.createNode("assemble", "pack_shards")
assemble.setInput(0, vfrac)
assemble.parm("newname").set(1)
assemble.parm("pack_geo").set(1)
assemble.parm("pivot").set("centroid")

vel_init = geo.createNode("attribwrangle", "impact_impulse")
vel_init.setInput(0, assemble)
vel_init.parm("snippet").set(f'''
vector imp = set({float(imp[0])}, {float(imp[1])}, {float(imp[2])});
vector diff = @P - imp;
float dist = max(0.05, length(diff));
vector dir = normalize(set(diff.x, max(0.25, diff.y + 0.45), diff.z));
float speed_scale = {float(O3D_PARAMS.get("blast_speed", 2.4))};
if (@P.y < {float(O3D_PARAMS.get("anchor_below_y", 0.24))}) {{
    v@v = set(0,0,0); v@w = set(0,0,0); i@active = 0;
}} else {{
    float prox = clamp(1.1 - dist, 0.22, 1.0);
    v@v = dir * speed_scale * prox * fit01(rand(@ptnum*17+3), 0.75, 1.35);
    v@w = cross(set(0,1,0), dir) * 4.5 * prox;
    i@active = 1;
}}
''')

coll_path = str(O3D_PARAMS.get("collider_mesh", "") or "").strip()
if coll_path and Path(coll_path).is_file():
    coll = geo.createNode("file", "collider_in")
    coll.parm("file").set(coll_path)
else:
    coll = geo.createNode("groundplane", "ground_coll")

solver = geo.createNode("rbdbulletsolver", "bullet_sim")
solver.setInput(0, vel_init)
solver.setInput(3, coll)
solver.parm("startframe").set(1)
solver.parm("substeps").set(int(O3D_PARAMS.get("substeps", 6)))

out_dir = Path(O3D_PARAMS.get("out_dir", ".")).resolve()
out_dir.mkdir(parents=True, exist_ok=True)
sim_frames = int(O3D_PARAMS.get("sim_frames", 48))

# Export rest shards using grouptype='points' (Houdini 22 assemble writes @name on points!)
blast = geo.createNode("blast", "isolate_piece")
blast.setInput(0, assemble)
blast.parm("grouptype").set("points")
blast.parm("negate").set(1)
unpack = geo.createNode("unpack", "unpack_piece")
unpack.setInput(0, blast)
rop = geo.createNode("rop_geometry", "rop_piece")
rop.setInput(0, unpack)
rop.parm("trange").set(0)

assemble.cook(force=True)
prims = list(assemble.geometry().prims())
shard_names = []
for pr in prims:
    sname = pr.points()[0].attribValue("name")
    shard_names.append(sname)
    blast.parm("group").set(f"@name={sname}")
    rop.parm("sopoutput").set(str(out_dir / f"{sname}.obj"))
    rop.render()

tracks = {nm: {} for nm in shard_names}
for f in range(1, sim_frames + 1):
    hou.setFrame(f)
    solver.cook(force=True)
    for pr in solver.geometry().prims():
        pt = pr.points()[0]
        nm = pt.attribValue("name")
        p = list(pt.position())
        q = hou.Quaternion(hou.Matrix3(pr.intrinsicValue("transform")))
        tracks[nm][str(f)] = {"pos_hou": [round(v, 6) for v in p], "quat_hou": [round(float(q[i]), 6) for i in range(4)]}

(out_dir / "hero_shatter_tracks.json").write_text(json.dumps({"bullet_used": True, "shards": shard_names, "tracks": tracks}, indent=2), encoding="utf-8")
O3D_RESULT.update({"ok": True, "bullet_used": True, "shard_count": len(shard_names), "sim_frames": sim_frames, "out_dir": str(out_dir)})
"""


_HOUDINI_PYRO_SUBSTEP_VDB_SCRIPT = """from pathlib import Path
import json

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_pyro_substep")

pos = O3D_PARAMS.get("emitter_pos", [0.0, 0.92, 0.0])
emit = geo.createNode("torus", "emitter")
emit.parm("radx").set(float(O3D_PARAMS.get("radius", 0.45)))
emit.parm("rady").set(float(O3D_PARAMS.get("tube_radius", 0.14)))
emit.parm("tx").set(float(pos[0]))
emit.parm("ty").set(float(pos[1]))
emit.parm("tz").set(float(pos[2]))
emit.parm("rx").set(90.0)

psrc = geo.createNode("pyrosource", "pyro_src")
psrc.setInput(0, emit)
psrc.parm("particlesep").set(float(O3D_PARAMS.get("voxel_size", 0.035)))

wr = geo.createNode("attribwrangle", "init_attrs")
wr.setInput(0, psrc)
wr.parm("snippet").set('''
vector dir = normalize(set(@P.x, 0.0, @P.z) + set(0.001, 0, 0));
v@v = dir * 2.2 + set(0, 2.4, 0);
f@density = 2.2;
f@temperature = 1.6;
f@burn = 0.85;
''')

rast = geo.createNode("volumerasterizeattributes", "raster")
rast.setInput(0, wr)
rast.parm("attributes").set("density temperature burn v")
rast.parm("voxelsize").set(float(O3D_PARAMS.get("voxel_size", 0.035)))

solver = geo.createNode("pyrosolver", "pyro_solver")
solver.setInput(0, rast)
coll_path = str(O3D_PARAMS.get("collider_mesh", "") or "").strip()
if coll_path and Path(coll_path).is_file():
    coll = geo.createNode("file", "collider_in")
    coll.parm("file").set(coll_path)
    vdb_c = geo.createNode("vdbfrompolygons", "coll_vdb")
    vdb_c.setInput(0, coll)
    vdb_c.parm("voxelsize").set(float(O3D_PARAMS.get("voxel_size", 0.035)))
    solver.setInput(1, vdb_c)

for pname, val in [("divsize", float(O3D_PARAMS.get("voxel_size", 0.035))), ("startframe", 1), ("substeps", int(O3D_PARAMS.get("substeps", 2)))]:
    if solver.parm(pname) is not None:
        solver.parm(pname).set(val)

# Slow-mo timescale continuity: adjust solver timescale directly per frame instead of copying duplicate VDBs!
conv = geo.createNode("convertvdb", "to_vdb")
conv.setInput(0, solver)
conv.parm("conversion").set("vdb")

rop = geo.createNode("rop_geometry", "rop_vdb")
rop.setInput(0, conv)
rop.parm("trange").set(0)

out_dir = Path(O3D_PARAMS.get("out_dir", ".")).resolve()
out_dir.mkdir(parents=True, exist_ok=True)
n_frames = int(O3D_PARAMS.get("frames", 24))
timescale = float(O3D_PARAMS.get("timescale", 1.0))
if solver.parm("timescale") is not None:
    solver.parm("timescale").set(timescale)

exported = []
for f in range(1, n_frames + 1):
    hou.setFrame(f)
    conv.cook(force=True)
    dst = out_dir / f"pyro_{f:04d}.vdb"
    rop.parm("sopoutput").set(str(dst))
    rop.render()
    exported.append(str(dst))

grids = [p.attribValue("name") for p in conv.geometry().prims() if p.type() == hou.primType.VDB]
O3D_RESULT.update({"ok": True, "exported_count": len(exported), "vdb_grids": grids, "out_dir": str(out_dir)})
"""


_HOUDINI_VISCOUS_FLIP_SCRIPT = """from pathlib import Path

hou.hipFile.clear(suppress_save_prompt=True)
obj = hou.node("/obj")
geo = obj.createNode("geo", "o3d_viscous_flip")

src = geo.createNode("sphere", "fluid_source")
src.parm("type").set("poly")
src.parm("radx").set(float(O3D_PARAMS.get("source_radius", 0.26)))
src.parm("rady").set(float(O3D_PARAMS.get("source_radius", 0.26)) * 0.5)
src.parm("radz").set(float(O3D_PARAMS.get("source_radius", 0.26)))
src.parm("ty").set(float(O3D_PARAMS.get("source_y", 0.92)))

psep = float(O3D_PARAMS.get("particle_sep", 0.018))
pfluid = geo.createNode("pointsfromvolume", "fluid_pts")
pfluid.setInput(0, src)
pfluid.parm("particlesep").set(psep)

vinit = geo.createNode("attribwrangle", "fluid_vel")
vinit.setInput(0, pfluid)
vinit.parm("snippet").set(f'''
vector dir = normalize(set(@P.x, 0.0, @P.z) + set(0.001, 0, 0));
v@v = dir * {float(O3D_PARAMS.get("radial_speed", 2.2))} + set(0, {float(O3D_PARAMS.get("up_speed", 2.6))}, 0);
f@viscosity = {float(O3D_PARAMS.get("viscosity", 65.0))};
f@pscale = {psep * 1.15};
''')

# Real Houdini DOP FLIP Solver with viscosity & collider coupling (never fake math parabolas!)
dop = geo.createNode("dopnet", "flip_dop")
dop.parm("startframe").set(1)
fobj = dop.createNode("flipobject", "flip_fluid")
fobj.parm("particlesep").set(psep)
fobj.parm("input_type").set("sop")
fobj.parm("soppath").set(vinit.path())
if fobj.parm("viscosity"):
    fobj.parm("viscosity").set(float(O3D_PARAMS.get("viscosity", 65.0)))

fsol = dop.createNode("flipsolver", "flip_solver")
fsol.setInput(0, fobj)
for pname, val in [("doviscosity", 1), ("dosurfacetension", 1), ("surfacetension", 0.4), ("timescale", float(O3D_PARAMS.get("timescale", 1.0)))]:
    if fsol.parm(pname) is not None:
        fsol.parm(pname).set(val)

grav = dop.createNode("gravity", "gravity")
grav.setInput(0, fsol)

coll_path = str(O3D_PARAMS.get("collider_mesh", "") or "").strip()
if coll_path and Path(coll_path).is_file():
    coll_geo = geo.createNode("file", "collider_in")
    coll_geo.parm("file").set(coll_path)
    st_obj = dop.createNode("staticobject", "collider_dop")
    st_obj.parm("soppath").set(coll_geo.path())
    st_sol = dop.createNode("staticsolver", "static_solver")
    st_sol.setInput(0, st_obj)
    merge_d = dop.createNode("merge", "merge_coll")
    merge_d.setInput(0, st_sol)
    merge_d.setInput(1, grav)
    dop_out_node = merge_d
else:
    gplane = dop.createNode("groundplane", "ground_dop")
    merge_d = dop.createNode("merge", "merge_ground")
    merge_d.setInput(0, gplane)
    merge_d.setInput(1, grav)
    dop_out_node = merge_d

out_dop = dop.createNode("output", "output")
out_dop.setInput(0, dop_out_node)
out_dop.setDisplayFlag(True)

dop_imp = geo.createNode("dopimport", "import_flip")
dop_imp.parm("doppath").set(dop.path())
dop_imp.parm("objpattern").set("flip_fluid")
dop_imp.parm("importstyle").set("fetch")

# True VDB SDF surface reconstruction with isovalue=0.0 (NEVER positive isovalue which balloons blobs!)
vdb = geo.createNode("vdbfromparticles", "fluid_vdb")
vdb.setInput(0, dop_imp)
vdb.parm("voxelsize").set(psep * 0.75)
if vdb.parm("useworldspaceunits") is not None:
    vdb.parm("useworldspaceunits").set(1)
if vdb.parm("radiusscale") is not None:
    vdb.parm("radiusscale").set(0.85)

sm = geo.createNode("vdbsmooth", "smooth_sdf")
sm.setInput(0, vdb)
if sm.parm("iterations") is not None:
    sm.parm("iterations").set(2)

conv = geo.createNode("convertvdb", "to_poly")
conv.setInput(0, sm)
conv.parm("conversion").set("poly")
conv.parm("isovalue").set(0.0)

nrm = geo.createNode("normal", "nrm")
nrm.setInput(0, conv)
out_mesh = Path(O3D_PARAMS.get("out_mesh", "viscous_fluid.obj")).resolve()
out_mesh.parent.mkdir(parents=True, exist_ok=True)
rop = geo.createNode("rop_geometry", "rop_fluid")
rop.setInput(0, nrm)
rop.parm("trange").set(0)
rop.parm("sopoutput").set(str(out_mesh))

target_frame = int(O3D_PARAMS.get("frame", 18))
for f in range(1, target_frame + 1):
    hou.setFrame(f)
    nrm.cook(force=True)
rop.render()

O3D_RESULT.update({"ok": True, "flip_solver_used": True, "frame": target_frame, "out_mesh": str(out_mesh), "prims": len(nrm.geometry().prims()), "isovalue": 0.0})
"""


EXPERT_RECIPES: dict[str, ExpertRecipe] = {
    r.id: r
    for r in (
        ExpertRecipe(
            id="houdini_hero_shatter",
            engine="houdini",
            title="Houdini 22 3-Tier Hero Shatter + Dual Outside/Inside Material Groups",
            domain="D4",
            description="Shatters an input mesh with 3-tier Voronoi debris (hero/medium/micro), separates outside dark rock vs inside glowing fracture groups, runs Bullet RBD, and exports shards using grouptype=points.",
            default_params={
                "input_mesh": "",
                "collider_mesh": "",
                "impact_pos": [0.0, 0.86, 0.0],
                "hero_pieces": 16,
                "medium_pieces": 34,
                "micro_pieces": 48,
                "sim_frames": 48,
                "substeps": 6,
                "out_dir": "rbd_hero_shatter",
            },
            script_body=_HOUDINI_HERO_SHATTER_SCRIPT,
        ),
        ExpertRecipe(
            id="houdini_pyro_substep_vdb",
            engine="houdini",
            title="Houdini 22 Sub-Stepped Pyro OpenVDB (Slow-Mo Safe, Collider Coupled)",
            domain="D4",
            description="Runs Houdini Pyro solver with real collider VDB, substeps>=2, and continuous timescale advection (eliminating 4-frame duplicate copy stepping during slow-mo).",
            default_params={
                "emitter_pos": [0.0, 0.92, 0.0],
                "collider_mesh": "",
                "voxel_size": 0.035,
                "substeps": 2,
                "timescale": 0.25,
                "frames": 24,
                "out_dir": "pyro_substep_vdb",
            },
            script_body=_HOUDINI_PYRO_SUBSTEP_VDB_SCRIPT,
        ),
        ExpertRecipe(
            id="houdini_viscous_flip_fluid",
            engine="houdini",
            title="Houdini 22 High-Viscosity Fluid + Clean Zero-Isovalue VDB Mesher",
            domain="D4",
            description="Generates high-viscosity fluid particle volume with calibrated SDF meshing (isovalue=0.0, preventing balloon-blob inflation).",
            default_params={
                "particle_sep": 0.018,
                "viscosity": 65.0,
                "radial_speed": 2.2,
                "up_speed": 2.6,
                "out_mesh": "viscous_fluid.obj",
            },
            script_body=_HOUDINI_VISCOUS_FLIP_SCRIPT,
        ),
        ExpertRecipe(
            id="houdini_voronoi_rbd",
            engine="houdini",
            title="Houdini 22 Voronoi Fracture + Bullet RBD Sim",
            domain="D4",
            description="Shatters a mesh via Voronoi Fracture, packs RBD pieces, runs Bullet rigid-body collision against ground, and exports unpacked OBJ shards.",
            default_params={"pieces": 28, "frame": 20, "out_mesh": "rbd_fracture.obj"},
            script_body=_HOUDINI_VORONOI_RBD_SCRIPT,
        ),
        ExpertRecipe(
            id="houdini_terrain_heightfield",
            engine="houdini",
            title="Houdini 22 Procedural HeightField Mountain Terrain",
            domain="D2",
            description="Generates a procedural HeightField terrain with noise displacement and converts it to a clean metric OBJ mesh.",
            default_params={"size_m": 20.0, "grid_spacing": 0.25, "amp": 4.0, "out_mesh": "terrain.obj"},
            script_body=_HOUDINI_TERRAIN_SCRIPT,
        ),
        ExpertRecipe(
            id="houdini_vellum_cloth",
            engine="houdini",
            title="Houdini 22 Vellum Cloth Drape Simulation",
            domain="D4",
            description="Configures a Vellum cloth solver draping a subdivided grid over a collider sphere and exports the simulated OBJ cloth.",
            default_params={"cloth_size": 2.4, "res": 28, "frame": 24, "out_mesh": "vellum_cloth.obj"},
            script_body=_HOUDINI_VELLUM_CLOTH_SCRIPT,
        ),
        ExpertRecipe(
            id="mitsuba_glass_caustics",
            engine="mitsuba",
            title="Mitsuba 3 Dielectric Spectral Look-Dev",
            domain="D1",
            description="Renders a physically accurate glass dielectric subject with area emitters and ACES filmic tone mapping without Blender.",
            default_params={"width": 1024, "height": 768, "spp": 64, "out_image": "mitsuba_caustics.png"},
            script_body=_MITSUBA_CAUSTICS_SCRIPT,
        ),
        ExpertRecipe(
            id="ue5_lumen_pbr_showcase",
            engine="unreal",
            title="UE 5.8 Lumen + Nanite PBR Stage Assembly",
            domain="D1",
            description="Imports a GLB hero mesh and PBR maps into O3DStudioTemplate, builds a Lumen studio level, and saves the stage map.",
            default_params={"input_path": "", "hero_scale": 1.0},
            script_body="",
        ),
        ExpertRecipe(
            id="ae_cinema_hud_finishing",
            engine="after_effects",
            title="After Effects 32-Bit Optical Glow, Title & Cyberpunk HUD Finishing",
            domain="D5",
            description="Assembles a 32-bit float .aep composition from rendered plates/EXRs + audio, adds optical glow/grain/title/HUD reticle layers, and optionally renders headlessly via aerender.",
            default_params={
                "input_path": "",
                "audio_path": "",
                "comp_name": "O3D_Main_Finishing",
                "width": 1920,
                "height": 1080,
                "fps": 24,
                "duration": 5.0,
                "title": "OMNI3D STUDIO",
                "subtitle": "32-BIT LINEAR FINISHING",
                "hud_text": "O3D // 24FPS // 32BPC",
                "glow_intensity": 0.65,
                "grain": 0.015,
                "out_aep": "ae_finishing.aep",
                "out_path": "frames/frame_[####].tif",
                "render": True,
            },
            script_body="",
        ),
        ExpertRecipe(
            id="ae_anime_satsuei_multipass",
            engine="after_effects",
            title="After Effects 2026 32-Bit Multi-Pass Anime Satsuei (MaskRGB + DepthMist + Lossless TIFF)",
            domain="D5",
            description="Assembles a 32-bit float Rec.709 linear .aep using MaskRGB (R=Hero, G=Highlight-Protected Props, B=Lights/Sky) + DepthMist, off-screen CC Light Rays, 3-tier Deep Glow, and Hero Light-Wrap, exporting lossless TIFF sequences (VP-21) for BT.709 H.264 mastering.",
            default_params={
                "input_path": "",
                "mask_rgb_path": "",
                "depth_mist_path": "",
                "audio_path": "",
                "comp_name": "O3D_Satsuei_Multipass",
                "width": 1920,
                "height": 1080,
                "fps": 24,
                "duration": 5.0,
                "ray_center": [2080, 1080],
                "glow_intensity": 0.22,
                "grain": 0.012,
                "out_aep": "ae_satsuei_multipass.aep",
                "out_path": "frames/satsuei_[####].tif",
                "render": False,
            },
            script_body="",
        ),
        ExpertRecipe(
            id="blender_popreq_vrm_npr",
            engine="blender",
            title="Blender 5.x Popreq/Hurray! VRM MToon 1.0 + Standard Halation Anime NPR",
            domain="D5",
            description="Loads open-source VRM-Addon (MToon 1.0 + Color-Trace outlines) and a CC0 VRM character inside Blender EEVEE under Standard view transform with cobalt-indigo shadows, golden rim, and Halation bloom.",
            default_params={
                "time_of_day": "afternoon",
                "top_tint": [0.24, 0.32, 0.46],
                "bottom_tint": [0.34, 0.31, 0.24],
                "out_image": "preview_frame_0001.png",
                "out_blend": "d5_popreq_anime.blend",
            },
            script_body="",
        ),
    )
}


def list_expert_recipes() -> list[dict[str, Any]]:
    return [r.summary() for r in EXPERT_RECIPES.values()]


def run_expert_recipe(
    recipe_id: str,
    *,
    out_dir: str | Path,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a built-in expert engine recipe inside its target engine subprocess."""
    rec = EXPERT_RECIPES.get(recipe_id.strip().lower())
    if rec is None:
        raise ValueError(f"Unknown recipe {recipe_id!r}. Available: {', '.join(sorted(EXPERT_RECIPES))}")

    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    merged = {**rec.default_params, **(params or {})}
    if "out_mesh" in merged and not Path(str(merged["out_mesh"])).is_absolute():
        merged["out_mesh"] = str(dst / str(merged["out_mesh"]))
    if "out_image" in merged and not Path(str(merged["out_image"])).is_absolute():
        merged["out_image"] = str(dst / str(merged["out_image"]))

    if rec.id == "ue5_lumen_pbr_showcase":
        return run_unreal_job("build_lumen_stage", merged)
    if rec.id == "ae_cinema_hud_finishing":
        for k in ("out_aep", "out_path"):
            if merged.get(k) and not Path(str(merged[k])).is_absolute():
                merged[k] = str(dst / str(merged[k]))
        op = "build_and_render" if merged.get("render", True) else "assemble_finishing"
        res = run_after_effects_job(op, merged)
        res["recipe_id"] = rec.id
        return res
    if rec.id == "ae_anime_satsuei_multipass":
        from o3d.engines.runners import run_after_effects_render

        for k in ("out_aep", "out_path"):
            if merged.get(k) and not Path(str(merged[k])).is_absolute():
                merged[k] = str(dst / str(merged[k]))
        res = run_after_effects_job("assemble_satsuei_multipass", merged)
        if merged.get("render", False) and merged.get("out_path"):
            ren = run_after_effects_render(
                res.get("aep_path") or merged["out_aep"],
                merged["out_path"],
                comp_name=res.get("comp_name") or merged.get("comp_name"),
                start_frame=merged.get("start_frame"),
                end_frame=merged.get("end_frame"),
                om_template=merged.get("om_template"),
            )
            res["render"] = ren
            res["out_path"] = ren["out_path"]
        res["recipe_id"] = rec.id
        return res
    if rec.id == "blender_popreq_vrm_npr":
        from o3d.core.blender_runner import run_blender_job

        bridge_py = Path(__file__).resolve().parents[2] / "bridges" / "blender" / "npr_popreq_anime.py"
        if merged.get("out_blend") and not Path(str(merged["out_blend"])).is_absolute():
            merged["scene_out"] = str(dst / str(merged["out_blend"]))
        res = run_blender_job(
            bridge_py,
            op="npr_popreq_anime",
            params=merged,
            output_dir=dst,
            label="recipe:blender_popreq_vrm_npr",
        )
        res["recipe_id"] = rec.id
        res["engine"] = "blender"
        return res

    with tempfile.TemporaryDirectory(prefix=f"o3d_recipe_{rec.id}_") as td:
        ext = ".py"
        sp = Path(td) / f"{rec.id}{ext}"
        sp.write_text(rec.script_body, encoding="utf-8")
        res = exec_engine_script(rec.engine, sp, params=merged)
        res["recipe_id"] = rec.id
        res["engine"] = rec.engine
        return res
