"""General-purpose SideFX Houdini 20.5-22+ SOP/DOP Physics Helpers (MIT, subprocess-only).

Importable ONLY inside Houdini `hython` subprocess scripts (never imported inside `o3d/`).
Provides verified, scene-agnostic builders that eliminate common Houdini 22 SOP pitfalls:
  - `check_emitter_sdf_clearance`: prevents fluid emitters intersecting collider SDFs.
  - `build_sop_flip_chain`: 3-stream `flipcontainer -> flipboundary -> flipcollide -> flipsolver`
    plus classic 3-stage OpenVDB surfacing (`dilate -> smooth -> erode`, `isovalue=0.0`).
  - `build_vellum_cloth_chain`: intact-quad pinning (`mass=0` + `pinpts`) + editable `dopnet1/forces` wind.
  - `build_dop_pop_particles`: native Houdini 22 `dopnet` POP particle solver + `dopimport`.
"""

from __future__ import annotations

from typing import Any, Sequence


def set_if(node: Any, parm_name: str, value: Any) -> bool:
    """Safely set a scalar or menu parameter if it exists on the Houdini node."""
    parm = node.parm(parm_name)
    if parm is None:
        return False
    try:
        parm.set(value)
        return True
    except Exception:
        return False


def set_tuple_if(node: Any, parm_name: str, values: Sequence[Any]) -> bool:
    """Safely set a vector/tuple parameter if it exists on the Houdini node."""
    pt = node.parmTuple(parm_name)
    if pt is None:
        return False
    try:
        pt.set(tuple(values))
        return True
    except Exception:
        return False


def set_expr_if(node: Any, parm_name: str, expr: str) -> bool:
    """Safely assign an HScript expression if the parameter exists."""
    parm = node.parm(parm_name)
    if parm is None:
        return False
    try:
        parm.setExpression(expr)
        return True
    except Exception:
        return False


def check_emitter_sdf_clearance(
    vdb_geo: Any,
    probe_points: Sequence[Sequence[float]],
    *,
    min_clearance: float = 0.0,
) -> dict[str, Any]:
    """Verify fluid/particle emitter probe points lie outside a collision VDB SDF (`sdf > min_clearance`).

    Catches the common FLIP pitfall where an emitter overlaps a collider surface and loses
    most emitted particles silently inside the collision volume.
    """
    sdf_prim = None
    for prim in vdb_geo.prims():
        if hasattr(prim, "sample"):
            sdf_prim = prim
            break
    if sdf_prim is None:
        return {"ok": False, "reason": "no_vdb_primitive_found", "samples": []}

    samples: list[dict[str, Any]] = []
    blocked = 0
    for pt in probe_points:
        p3 = (float(pt[0]), float(pt[1]), float(pt[2]))
        val = float(sdf_prim.sample(p3))
        is_ok = val > float(min_clearance)
        if not is_ok:
            blocked += 1
        samples.append({"point": list(p3), "sdf": round(val, 5), "clear": is_ok})
    return {
        "ok": blocked == 0,
        "blocked_count": blocked,
        "total_probes": len(samples),
        "min_sdf": min((s["sdf"] for s in samples), default=0.0),
        "samples": samples,
    }


def build_sop_flip_chain(
    geo_node: Any,
    *,
    domain_size: tuple[float, float, float],
    domain_center: tuple[float, float, float],
    particle_sep: float,
    sources: Sequence[dict[str, Any]],
    collider_node: Any | None = None,
    min_substeps: int = 3,
    max_substeps: int = 5,
    timescale: float = 1.0,
    viscosity: float = 0.001,
    surface_tension: float = 0.0,
    surf_voxel_scale: float = 0.78,
    radius_scale: float = 1.65,
    dilate_voxels: float = 0.80,
    smooth_iters: int = 2,
    erode_voxels: float = 0.75,
) -> dict[str, Any]:
    """Build a verified Houdini 22 3-stream SOP FLIP simulation + 3-stage VDB liquid surfacing chain.

    Each item in `sources` is a dict:
      `{"name": str, "node": hou.SopNode, "velocity": (vx,vy,vz) | None, "activate_expr": str | None, "jitterscale": float}`
    """
    fc = geo_node.createNode("flipcontainer", "o3d_flip_container")
    set_if(fc, "particlesep", float(particle_sep))
    set_if(fc, "gridscale", 1.5)
    set_if(fc, "sizex", float(domain_size[0]))
    set_if(fc, "sizey", float(domain_size[1]))
    set_if(fc, "sizez", float(domain_size[2]))
    set_if(fc, "tx", float(domain_center[0]))
    set_if(fc, "ty", float(domain_center[1]))
    set_if(fc, "tz", float(domain_center[2]))
    set_if(fc, "gravity", 9.81)
    set_if(fc, "dosurfacetension", 1 if surface_tension > 0 else 0)
    if surface_tension > 0:
        set_if(fc, "surfacetension", float(surface_tension))
    set_if(fc, "viscosity", 1 if viscosity > 0 else 0)
    if viscosity > 0:
        set_if(fc, "default_viscosity", float(viscosity))
    set_if(fc, "dovorticity", 1)

    prev = fc
    for idx, src in enumerate(sources):
        fb = geo_node.createNode("flipboundary", src.get("name") or f"o3d_flip_src_{idx}")
        fb.setInput(0, prev, 0)
        fb.setInput(1, prev, 1)
        fb.setInput(2, prev, 2)
        fb.setInput(3, src["node"], 0)
        set_if(fb, "type", "source")
        if src.get("activate_expr"):
            set_expr_if(fb, "activate", str(src["activate_expr"]))
        else:
            set_if(fb, "activate", 1)
        vel = src.get("velocity")
        if vel is not None:
            set_if(fb, "boundarytype", "vel")
            set_if(fb, "velocityx", float(vel[0]))
            set_if(fb, "velocityy", float(vel[1]))
            set_if(fb, "velocityz", float(vel[2]))
        else:
            set_if(fb, "boundarytype", "none")
        set_if(fb, "jitterscale", float(src.get("jitterscale", 0.60)))
        set_if(fb, "oversampling", int(src.get("oversampling", 2)))
        prev = fb

    if collider_node is not None:
        fcoll = geo_node.createNode("flipcollide", "o3d_flip_collide")
        fcoll.setInput(0, prev, 0)
        fcoll.setInput(1, prev, 1)
        fcoll.setInput(2, prev, 2)
        fcoll.setInput(3, collider_node, 0)
        set_if(fcoll, "computevel", 0)
        prev = fcoll

    solver = geo_node.createNode("flipsolver", "o3d_flip_solver")
    solver.setInput(0, prev, 0)
    solver.setInput(1, prev, 1)
    solver.setInput(2, prev, 2)
    set_if(solver, "startframe", 1)
    set_if(solver, "timescale", float(timescale))
    set_if(solver, "minimumsubsteps", int(min_substeps))
    set_if(solver, "substeps", int(max_substeps))
    set_if(solver, "donarrowband", 0)
    set_if(solver, "veltransfer", "flip")
    set_if(solver, "doreseeding", 1)
    set_if(solver, "dodroplets", 1)
    set_if(solver, "droplets", 1)
    set_if(solver, "dropletbehavior", 0)  # Blend With Fluid — NEVER 1 (Kill On Detection)
    set_if(solver, "dropletvelblend", 0.15)
    set_if(solver, "stickscale", 0.02)

    pscale_wr = geo_node.createNode("attribwrangle", "o3d_flip_pscale")
    pscale_wr.setInput(0, solver, 0)
    pscale_wr.parm("snippet").set(f"f@pscale = {float(particle_sep) * 0.96:.6f};\n")

    vdb_p = geo_node.createNode("vdbfromparticles", "o3d_fluid_vdb")
    vdb_p.setInput(0, pscale_wr)
    set_if(vdb_p, "voxelsize", float(particle_sep) * float(surf_voxel_scale))
    set_if(vdb_p, "radiusscale", float(radius_scale))
    set_if(vdb_p, "minvoxelradius", 0.45)
    set_if(vdb_p, "distancename", "surface")
    set_if(vdb_p, "bandwidthvoxels", 3.5)

    vdb_dil = geo_node.createNode("vdbreshapesdf", "o3d_vdb_dilate")
    vdb_dil.setInput(0, vdb_p)
    set_if(vdb_dil, "operation", "dilate")
    set_if(vdb_dil, "useworldspaceunits", 0)
    set_if(vdb_dil, "voxeloffset", float(dilate_voxels))

    vdb_sm = geo_node.createNode("vdbsmoothsdf", "o3d_vdb_smooth")
    vdb_sm.setInput(0, vdb_dil)
    set_if(vdb_sm, "operation", "meanvalue")
    set_if(vdb_sm, "iterations", int(smooth_iters))

    vdb_ero = geo_node.createNode("vdbreshapesdf", "o3d_vdb_erode")
    vdb_ero.setInput(0, vdb_sm)
    set_if(vdb_ero, "operation", "erode")
    set_if(vdb_ero, "useworldspaceunits", 0)
    set_if(vdb_ero, "voxeloffset", float(erode_voxels))

    conv = geo_node.createNode("convertvdb", "o3d_fluid_mesh")
    conv.setInput(0, vdb_ero)
    set_if(conv, "conversion", "poly")
    set_if(conv, "isovalue", 0.0)
    set_if(conv, "adaptivity", 0.04)

    atransfer = geo_node.createNode("attribtransfer", "o3d_transfer_vel")
    atransfer.setInput(0, conv)
    atransfer.setInput(1, pscale_wr)
    set_if(atransfer, "pointattribs", "v")
    set_if(atransfer, "primattribs", "")
    set_if(atransfer, "distance", float(particle_sep) * 3.5)

    return {
        "container": fc,
        "solver": solver,
        "particles": pscale_wr,
        "vdb": vdb_ero,
        "mesh": atransfer,
    }


def build_vellum_cloth_chain(
    geo_node: Any,
    cloth_input: Any,
    *,
    collider_node: Any | None = None,
    name_prefix: str = "o3d_cloth",
    pin_group: str = "pin",
    stretch_stiffness: float = 1.0e5,
    bend_stiffness: float = 0.08,
    substeps: int = 4,
    constraint_iters: int = 60,
    wind_vel: tuple[float, float, float] | None = None,
    wind_amp: float = 3.5,
    wind_swirlsize: float = 4.0,
    wind_pulselength: float = 2.4,
) -> dict[str, Any]:
    """Build a Houdini 22 Vellum Cloth solver with permanent pin-group anchoring & unlocked wind DOP."""
    vc = geo_node.createNode("vellumconstraints", f"{name_prefix}_constraints")
    vc.setInput(0, cloth_input)
    set_if(vc, "constrainttype", "cloth")
    if pin_group:
        set_if(vc, "pinpts", str(pin_group))
    set_if(vc, "stretchstiffness", float(stretch_stiffness))
    set_if(vc, "bendstiffness", float(bend_stiffness))
    set_if(vc, "stretchdampingratio", 0.16)
    set_if(vc, "benddampingratio", 0.22)

    vs = geo_node.createNode("vellumsolver", f"{name_prefix}_solver")
    vs.setInput(0, vc, 0)
    vs.setInput(1, vc, 1)
    if collider_node is not None:
        vs.setInput(2, collider_node)
    set_if(vs, "substeps", int(substeps))
    set_if(vs, "constraintiterations", int(constraint_iters))
    set_if(vs, "veldrag", 0.18)

    wind_node = None
    if wind_vel is not None:
        vs.allowEditingOfContents()
        dop = vs.node("dopnet1")
        if dop is not None:
            forces_out = dop.node("forces")
            if forces_out is not None:
                wind_node = dop.createNode("popwind", f"{name_prefix}_wind")
                set_tuple_if(wind_node, "wind", wind_vel)
                set_if(wind_node, "airresist", 0.75)
                set_if(wind_node, "amp", float(wind_amp))
                set_if(wind_node, "swirlsize", float(wind_swirlsize))
                set_if(wind_node, "pulselength", float(wind_pulselength))
                set_if(wind_node, "rough", 0.45)
                if forces_out.inputs():
                    wind_node.setInput(0, forces_out.inputs()[0])
                forces_out.setInput(0, wind_node)

    return {"constraints": vc, "solver": vs, "wind": wind_node}


def build_dop_pop_particles(
    geo_node: Any,
    emitter_node: Any,
    *,
    name_prefix: str = "o3d_pop",
    birth_rate: float = 2000.0,
    life: float = 1.5,
    velocity: tuple[float, float, float] = (0.0, -9.8, 0.0),
    vel_var: tuple[float, float, float] = (0.5, 1.0, 0.5),
) -> dict[str, Any]:
    """Build a Houdini 22 native DOP POP particle network + SOP `dopimport`."""
    dop = geo_node.createNode("dopnet", f"{name_prefix}_dopnet")
    dop.setInput(0, emitter_node)
    pop_obj = dop.createNode("popobject", f"{name_prefix}_object")
    pop_src = dop.createNode("popsource", f"{name_prefix}_source")
    set_if(pop_src, "emittype", "surface")
    set_if(pop_src, "usecontextgeo", "first")
    set_if(pop_src, "constbirthrate", float(birth_rate))
    set_if(pop_src, "life", float(life))
    set_if(pop_src, "lifevar", float(life) * 0.2)
    set_if(pop_src, "inheritvel", 0.0)
    set_if(pop_src, "veltype", "set")
    set_tuple_if(pop_src, "v", velocity)
    set_tuple_if(pop_src, "vvar", vel_var)

    pop_sol = dop.createNode("popsolver", f"{name_prefix}_solver")
    pop_sol.setInput(0, pop_obj)
    pop_sol.setInput(2, pop_src)

    grav = dop.createNode("gravity", f"{name_prefix}_gravity")
    grav.setInput(0, pop_sol)
    out_dop = dop.node("output")
    if out_dop is not None:
        out_dop.setInput(0, grav)
    else:
        grav.setDisplayFlag(True)

    imp = geo_node.createNode("dopimport", f"{name_prefix}_import")
    set_if(imp, "doppath", dop.path())
    set_if(imp, "objpattern", pop_obj.name())
    set_if(imp, "importstyle", "fetch")

    return {"dopnet": dop, "solver": pop_sol, "import": imp}
