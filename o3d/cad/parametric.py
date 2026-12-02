"""Real `build123d` BREP parametric CAD generators with ISO-10303-21 STEP, STL, and GLB export."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any

PRESETS: tuple[str, ...] = ("planetary_gearbox", "watch_case", "flange", "custom")


@dataclass(slots=True)
class PartSpec:
    """Metadata and BREP solid for a single component within a CAD assembly."""

    name: str
    role: str
    solid: Any
    parent: str | None = None
    joint_type: str = "fixed"
    joint_origin_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    joint_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    joint_limits: tuple[float, float] | None = None
    joint_damping: float = 0.05
    joint_friction: float = 0.02
    color_rgba: tuple[float, float, float, float] = (0.68, 0.71, 0.75, 1.0)
    stl_path: str | None = None


@dataclass(slots=True)
class CADBuildResult:
    """Structured output of a parametric `build123d` generation run."""

    preset: str
    name: str
    params: dict[str, Any]
    assembly: Any
    parts: list[PartSpec] = field(default_factory=list)
    step_path: str | None = None
    stl_path: str | None = None
    glb_path: str | None = None
    part_stl_paths: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "preset": self.preset,
            "name": self.name,
            "params": dict(self.params),
            "step_path": self.step_path,
            "stl_path": self.stl_path,
            "glb_path": self.glb_path,
            "part_count": len(self.parts),
            "parts": [
                {
                    "name": p.name,
                    "role": p.role,
                    "parent": p.parent,
                    "joint_type": p.joint_type,
                    "joint_origin_mm": list(p.joint_origin_mm),
                    "joint_axis": list(p.joint_axis),
                    "joint_limits": list(p.joint_limits) if p.joint_limits is not None else None,
                    "joint_damping": p.joint_damping,
                    "joint_friction": p.joint_friction,
                    "stl_path": p.stl_path,
                }
                for p in self.parts
            ],
        }


def _involute_gear_points(
    *,
    module: float,
    teeth: int,
    pressure_angle_deg: float = 20.0,
    backlash_mm: float = 0.16,
    internal: bool = False,
    samples_per_flank: int = 5,
) -> list[tuple[float, float]]:
    """Compute a closed 2D involute spur gear perimeter polyline in XY (mm).

    For external gears, returns the outer perimeter of the gear teeth.
    For internal gears (`internal=True`), returns the cavity profile to subtract
    from an outer ring cylinder so internal teeth protrude inward.
    """
    alpha = math.radians(pressure_angle_deg)
    r_pitch = 0.5 * module * teeth
    r_base = r_pitch * math.cos(alpha)

    if internal:
        # Cavity subtracted from outer cylinder: deeper root pocket, relieved tip clearance
        r_root = r_pitch - 0.85 * module
        r_tip = r_pitch + 1.22 * module
        half_pitch_angle = (math.pi / (2.0 * teeth)) + (backlash_mm / (2.0 * r_pitch))
    else:
        r_root = r_pitch - 1.20 * module
        r_tip = r_pitch + 0.94 * module
        half_pitch_angle = (math.pi / (2.0 * teeth)) - (backlash_mm / (2.0 * r_pitch))

    inv_alpha = math.tan(alpha) - alpha
    half_base_angle = half_pitch_angle + inv_alpha

    t_start = 0.0 if r_root <= r_base else math.sqrt(max(0.0, (r_root / r_base) ** 2 - 1.0))
    t_end = math.sqrt(max(1e-9, (r_tip / r_base) ** 2 - 1.0))

    pitch_step = 2.0 * math.pi / teeth
    pts: list[tuple[float, float]] = []

    for i in range(teeth):
        center_ang = i * pitch_step
        # Root fillet approach on right side of tooth
        if r_root < r_base:
            ang_r0 = center_ang - half_base_angle
            pts.append((r_root * math.cos(ang_r0), r_root * math.sin(ang_r0)))

        # Right involute flank (root -> tip)
        for s in range(samples_per_flank + 1):
            t = t_start + (t_end - t_start) * (s / samples_per_flank)
            r = r_base * math.sqrt(1.0 + t * t)
            inv_t = t - math.atan(t)
            ang = center_ang - half_base_angle + inv_t
            pts.append((r * math.cos(ang), r * math.sin(ang)))

        # Midpoint on tip land
        pts.append((r_tip * math.cos(center_ang), r_tip * math.sin(center_ang)))

        # Left involute flank (tip -> root)
        for s in range(samples_per_flank, -1, -1):
            t = t_start + (t_end - t_start) * (s / samples_per_flank)
            r = r_base * math.sqrt(1.0 + t * t)
            inv_t = t - math.atan(t)
            ang = center_ang + half_base_angle - inv_t
            pts.append((r * math.cos(ang), r * math.sin(ang)))

        if r_root < r_base:
            ang_l0 = center_ang + half_base_angle
            pts.append((r_root * math.cos(ang_l0), r_root * math.sin(ang_l0)))

        # Midpoint in root valley to next tooth
        mid_valley = center_ang + 0.5 * pitch_step
        pts.append((r_root * math.cos(mid_valley), r_root * math.sin(mid_valley)))

    return pts


def _make_gear_solid(
    *,
    module: float,
    teeth: int,
    face_width: float,
    bore_radius: float,
    pressure_angle_deg: float = 20.0,
    backlash_mm: float = 0.16,
    keyway_width: float = 0.0,
    keyway_depth: float = 0.0,
    hub_radius: float = 0.0,
    hub_extra_height: float = 0.0,
) -> Any:
    import build123d as bd

    pts = _involute_gear_points(
        module=module,
        teeth=teeth,
        pressure_angle_deg=pressure_angle_deg,
        backlash_mm=backlash_mm,
        internal=False,
    )

    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.XY):
            bd.Polygon(*pts, align=None)
        bd.extrude(amount=face_width)

        if hub_radius > bore_radius + 0.5 and hub_extra_height > 0.0:
            with bd.BuildSketch(bd.Plane.XY.offset(face_width)):
                bd.Circle(hub_radius)
            bd.extrude(amount=hub_extra_height)
            # Chamfer top rim of hub if cleanly selectable
            top_edges = bp.edges().filter_by_position(
                bd.Axis.Z, face_width + hub_extra_height - 0.05, face_width + hub_extra_height + 0.05
            )
            if top_edges:
                try:
                    bd.chamfer(top_edges, length=min(0.45, 0.25 * hub_extra_height))
                except Exception:
                    pass

        total_h = face_width + max(0.0, hub_extra_height)
        if bore_radius > 0.2:
            with bd.BuildSketch(bd.Plane.XY.offset(-0.5)):
                bd.Circle(bore_radius)
                if keyway_width > 0.2 and keyway_depth > 0.1:
                    with bd.Locations((0.0, bore_radius)):
                        bd.Rectangle(keyway_width, keyway_depth * 2.0)
            bd.extrude(amount=total_h + 1.0, mode=bd.Mode.SUBTRACT)

    return bp.part


def _make_hex_bolt(
    *,
    shaft_radius: float = 1.9,
    shaft_length: float = 7.0,
    head_radius: float = 3.6,
    head_height: float = 2.6,
    socket_radius: float = 1.6,
) -> Any:
    import build123d as bd

    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.XY):
            bd.Circle(shaft_radius)
        bd.extrude(amount=shaft_length)

        with bd.BuildSketch(bd.Plane.XY.offset(shaft_length)):
            bd.RegularPolygon(radius=head_radius, side_count=6)
        bd.extrude(amount=head_height)

        with bd.BuildSketch(bd.Plane.XY.offset(shaft_length + head_height)):
            bd.RegularPolygon(radius=socket_radius, side_count=6)
        bd.extrude(amount=-min(1.4, head_height * 0.6), mode=bd.Mode.SUBTRACT)

    return bp.part


def build_planetary_gearbox(params: dict[str, Any] | None = None) -> CADBuildResult:
    """Build a multi-part involute planetary gearbox assembly with housing, carrier, and bolts."""
    import build123d as bd

    cfg = {
        "module": 1.5,
        "sun_teeth": 12,
        "planet_teeth": 12,
        "num_planets": 3,
        "face_width": 12.0,
        "pressure_angle_deg": 20.0,
        "backlash_mm": 0.22,
        "housing_wall_mm": 5.5,
        "flange_width_mm": 9.0,
        "bolt_count": 6,
    }
    if params:
        cfg.update(params)

    module = float(cfg["module"])
    z_sun = max(8, int(cfg["sun_teeth"]))
    z_planet = max(8, int(cfg["planet_teeth"]))
    z_ring = z_sun + 2 * z_planet
    num_planets = max(2, int(cfg["num_planets"]))
    while (z_sun + z_ring) % num_planets != 0 and num_planets > 2:
        num_planets -= 1
    cfg["ring_teeth"] = z_ring
    cfg["num_planets"] = num_planets

    face_width = float(cfg["face_width"])
    pressure_angle = float(cfg["pressure_angle_deg"])
    backlash = float(cfg["backlash_mm"])
    wall = float(cfg["housing_wall_mm"])
    flange_w = float(cfg["flange_width_mm"])
    bolt_count = max(4, int(cfg["bolt_count"]))

    r_p_sun = 0.5 * module * z_sun
    r_p_planet = 0.5 * module * z_planet
    r_p_ring = 0.5 * module * z_ring
    r_orbit = r_p_sun + r_p_planet

    sun_bore_r = max(2.2, r_p_sun * 0.38)
    planet_bore_r = max(2.0, r_p_planet * 0.36)
    pin_r = planet_bore_r - 0.22

    # 1. Sun gear (with upper input shaft collar and keyway)
    sun_solid = _make_gear_solid(
        module=module,
        teeth=z_sun,
        face_width=face_width,
        bore_radius=sun_bore_r,
        pressure_angle_deg=pressure_angle,
        backlash_mm=backlash,
        keyway_width=max(1.4, sun_bore_r * 0.45),
        keyway_depth=max(0.8, sun_bore_r * 0.24),
        hub_radius=max(sun_bore_r + 1.8, r_p_sun - 1.35 * module),
        hub_extra_height=5.5,
    )
    sun_solid.label = "sun_gear"

    # 2. Planet gears (meshed with sun & ring via exact phase offset)
    planet_parts: list[PartSpec] = []
    # Half tooth pitch aligns planet space against sun tooth along +X
    base_planet_phase_deg = (180.0 / z_planet) if (z_planet % 2 == 0) else 0.0
    planet_proto = _make_gear_solid(
        module=module,
        teeth=z_planet,
        face_width=face_width,
        bore_radius=planet_bore_r,
        pressure_angle_deg=pressure_angle,
        backlash_mm=backlash,
    )
    for idx in range(num_planets):
        ang_deg = idx * (360.0 / num_planets)
        ang_rad = math.radians(ang_deg)
        ox = r_orbit * math.cos(ang_rad)
        oy = r_orbit * math.sin(ang_rad)
        # Rotate planet by orbit angle + phase offset so mesh is symmetric at every planet
        p_solid = bd.Pos(ox, oy, 0.0) * bd.Rot(0.0, 0.0, ang_deg + base_planet_phase_deg) * planet_proto
        p_solid.label = f"planet_gear_{idx}"
        planet_parts.append(
            PartSpec(
                name=f"planet_gear_{idx}",
                role="planet_gear",
                solid=p_solid,
                parent="carrier_assembly",
                joint_type="continuous",
                joint_origin_mm=(ox, oy, 0.0),
                joint_axis=(0.0, 0.0, 1.0),
                joint_damping=0.03,
                joint_friction=0.015,
                color_rgba=(0.76, 0.56, 0.24, 1.0),
            )
        )

    # 3. Ring gear & flanged cylindrical housing
    r_outer_body = r_p_ring + 1.25 * module + wall
    r_flange = r_outer_body + flange_w
    r_bolt_circle = r_outer_body + 0.52 * flange_w
    housing_z0 = -6.0
    housing_h = face_width + 7.5
    flange_h = 4.6
    bolt_hole_r = 2.15

    ring_cavity_pts = _involute_gear_points(
        module=module,
        teeth=z_ring,
        pressure_angle_deg=pressure_angle,
        backlash_mm=backlash + 0.06,
        internal=True,
    )
    # Phase ring cavity by half a ring tooth so internal teeth sit opposite planet valleys
    ring_phase_deg = 180.0 / z_ring

    with bd.BuildPart() as bp_ring:
        # Main housing cylinder
        with bd.BuildSketch(bd.Plane.XY.offset(housing_z0)):
            bd.Circle(r_outer_body)
        bd.extrude(amount=housing_h)

        # Lower mounting flange
        with bd.BuildSketch(bd.Plane.XY.offset(housing_z0)):
            bd.Circle(r_flange)
        bd.extrude(amount=flange_h)

        # Smooth bore clearance below gears for carrier plate
        with bd.BuildSketch(bd.Plane.XY.offset(housing_z0 - 0.5)):
            bd.Circle(r_p_ring - 0.65 * module)
        bd.extrude(amount=abs(housing_z0) + 0.6, mode=bd.Mode.SUBTRACT)

        # Internal involute gear cavity spanning gear face width + upper clearance
        with bd.BuildSketch(bd.Plane.XY.offset(-0.4)):
            with bd.Locations(bd.Rot(0.0, 0.0, ring_phase_deg)):
                bd.Polygon(*ring_cavity_pts, align=None)
        bd.extrude(amount=face_width + 2.4, mode=bd.Mode.SUBTRACT)

        # Mounting bolt holes around flange
        with bd.BuildSketch(bd.Plane.XY.offset(housing_z0 - 0.5)):
            with bd.PolarLocations(radius=r_bolt_circle, count=bolt_count):
                bd.Circle(bolt_hole_r)
        bd.extrude(amount=flange_h + 1.5, mode=bd.Mode.SUBTRACT)

        # Top outer chamfer
        top_outer = bp_ring.edges().filter_by_position(
            bd.Axis.Z, housing_z0 + housing_h - 0.05, housing_z0 + housing_h + 0.05
        )
        if top_outer:
            try:
                bd.chamfer(top_outer, length=0.75)
            except Exception:
                pass

    ring_solid = bp_ring.part
    ring_solid.label = "ring_gear_housing"

    # 4. Planet carrier plate + axle pins + output hub
    carrier_z0 = -5.2
    carrier_thick = 4.2
    carrier_outer_r = r_orbit + pin_r + 3.2
    with bd.BuildPart() as bp_carrier:
        # Carrier spider disk
        with bd.BuildSketch(bd.Plane.XY.offset(carrier_z0)):
            bd.Circle(carrier_outer_r)
        bd.extrude(amount=carrier_thick)

        # Lightening cutouts between planet pin bosses
        with bd.BuildSketch(bd.Plane.XY.offset(carrier_z0 - 0.5)):
            with bd.PolarLocations(radius=r_orbit * 0.72, count=num_planets, start_angle=180.0 / num_planets):
                bd.Circle(max(2.4, r_orbit * 0.22))
        bd.extrude(amount=carrier_thick + 1.0, mode=bd.Mode.SUBTRACT)

        # Planet axle pins rising cleanly through planet bores
        with bd.BuildSketch(bd.Plane.XY.offset(carrier_z0 + carrier_thick)):
            with bd.PolarLocations(radius=r_orbit, count=num_planets):
                bd.Circle(pin_r)
        bd.extrude(amount=face_width + 1.0)

        # Lower output shaft collar
        with bd.BuildSketch(bd.Plane.XY.offset(carrier_z0)):
            bd.Circle(max(sun_bore_r + 3.2, 7.5))
        bd.extrude(amount=-5.8)

        # Central bore through carrier & output collar
        with bd.BuildSketch(bd.Plane.XY.offset(carrier_z0 - 6.3)):
            bd.Circle(max(2.4, sun_bore_r))
        bd.extrude(amount=carrier_thick + 7.5, mode=bd.Mode.SUBTRACT)

    carrier_solid = bp_carrier.part
    carrier_solid.label = "carrier_assembly"

    # 5. Flange mounting bolts seated on the mounting flange (with radial clearance)
    bolt_proto = _make_hex_bolt(
        shaft_radius=bolt_hole_r - 0.22,
        shaft_length=flange_h + 0.6,
        head_radius=3.5,
        head_height=2.4,
        socket_radius=1.55,
    )
    bolt_parts: list[PartSpec] = []
    for idx in range(bolt_count):
        ang_deg = idx * (360.0 / bolt_count)
        ang_rad = math.radians(ang_deg)
        bx = r_bolt_circle * math.cos(ang_rad)
        by = r_bolt_circle * math.sin(ang_rad)
        bz = housing_z0 - 0.3
        b_solid = bd.Pos(bx, by, bz) * bolt_proto
        b_solid.label = f"bolt_{idx}"
        bolt_parts.append(
            PartSpec(
                name=f"bolt_{idx}",
                role="fastener",
                solid=b_solid,
                parent="ring_gear_housing",
                joint_type="fixed",
                joint_origin_mm=(bx, by, bz),
                color_rgba=(0.30, 0.33, 0.38, 1.0),
            )
        )

    parts: list[PartSpec] = [
        PartSpec(
            name="ring_gear_housing",
            role="housing_ring_gear",
            solid=ring_solid,
            parent=None,
            joint_type="fixed",
            joint_origin_mm=(0.0, 0.0, 0.0),
            color_rgba=(0.45, 0.50, 0.56, 1.0),
        ),
        PartSpec(
            name="sun_gear",
            role="sun_gear",
            solid=sun_solid,
            parent="ring_gear_housing",
            joint_type="continuous",
            joint_origin_mm=(0.0, 0.0, 0.0),
            joint_axis=(0.0, 0.0, 1.0),
            joint_damping=0.04,
            joint_friction=0.02,
            color_rgba=(0.78, 0.80, 0.84, 1.0),
        ),
        PartSpec(
            name="carrier_assembly",
            role="carrier",
            solid=carrier_solid,
            parent="ring_gear_housing",
            joint_type="continuous",
            joint_origin_mm=(0.0, 0.0, 0.0),
            joint_axis=(0.0, 0.0, 1.0),
            joint_damping=0.06,
            joint_friction=0.025,
            color_rgba=(0.56, 0.62, 0.68, 1.0),
        ),
        *planet_parts,
        *bolt_parts,
    ]

    assembly = bd.Compound(label="planetary_gearbox", children=[p.solid for p in parts])
    cfg["gear_ratio_sun_to_carrier"] = round(1.0 + (z_ring / z_sun), 4)
    cfg["orbit_radius_mm"] = round(r_orbit, 4)
    cfg["outer_flange_diameter_mm"] = round(2.0 * r_flange, 4)

    return CADBuildResult(
        preset="planetary_gearbox",
        name="planetary_gearbox",
        params=cfg,
        assembly=assembly,
        parts=parts,
    )


def build_watch_case(params: dict[str, Any] | None = None) -> CADBuildResult:
    """Build a mechanical watch movement case, fluted crown, and internal gear train."""
    import build123d as bd

    cfg = {
        "case_diameter_mm": 40.0,
        "case_height_mm": 10.5,
        "wall_mm": 2.4,
        "lug_span_mm": 47.0,
        "lug_width_mm": 20.0,
    }
    if params:
        cfg.update(params)

    r_case = 0.5 * float(cfg["case_diameter_mm"])
    h_case = float(cfg["case_height_mm"])
    wall = float(cfg["wall_mm"])
    lug_span = float(cfg["lug_span_mm"])
    lug_width = float(cfg["lug_width_mm"])
    r_inner = max(8.0, r_case - wall)

    # 1. Machined watch case body with lugs and stepped bezel
    with bd.BuildPart() as bp_case:
        with bd.BuildSketch(bd.Plane.XY):
            bd.Circle(r_case)
            # Four lugs (pair top + pair bottom)
            lug_ear_w = 3.2
            lug_y = 0.5 * lug_span - 3.5
            for sx in (-1.0, 1.0):
                for sy in (-1.0, 1.0):
                    with bd.Locations((sx * (0.5 * lug_width + 0.5 * lug_ear_w), sy * lug_y)):
                        bd.Rectangle(lug_ear_w, 8.5)
        bd.extrude(amount=h_case * 0.72)

        # Raised chamfered bezel ring
        with bd.BuildSketch(bd.Plane.XY.offset(h_case * 0.72)):
            bd.Circle(r_case - 0.5)
        bd.extrude(amount=h_case * 0.28)

        # Hollow movement cavity
        with bd.BuildSketch(bd.Plane.XY.offset(1.6)):
            bd.Circle(r_inner)
        bd.extrude(amount=h_case, mode=bd.Mode.SUBTRACT)

        # Crown stem hole on +X side
        with bd.BuildSketch(bd.Plane.YZ.offset(r_inner - 1.0)):
            with bd.Locations((0.0, h_case * 0.44)):
                bd.Circle(1.35)
        bd.extrude(amount=wall + 3.0, mode=bd.Mode.SUBTRACT)

        top_bezel = bp_case.edges().filter_by_position(bd.Axis.Z, h_case - 0.05, h_case + 0.05)
        if top_bezel:
            try:
                bd.chamfer(top_bezel, length=0.6)
            except Exception:
                pass

    case_solid = bp_case.part
    case_solid.label = "watch_case_body"

    # 2. Fluted winding crown + stem on +X
    with bd.BuildPart() as bp_crown:
        with bd.BuildSketch(bd.Plane.YZ.offset(r_inner + 0.4)):
            with bd.Locations((0.0, h_case * 0.44)):
                bd.Circle(1.05)
        bd.extrude(amount=wall + 1.2)
        with bd.BuildSketch(bd.Plane.YZ.offset(r_case + 0.6)):
            with bd.Locations((0.0, h_case * 0.44)):
                bd.RegularPolygon(radius=3.1, side_count=12)
        bd.extrude(amount=2.8)

    crown_solid = bp_crown.part
    crown_solid.label = "winding_crown"

    # 3. Mainspring barrel wheel + center wheel inside movement cavity
    barrel_gear = bd.Pos(-4.8, 2.5, 2.2) * _make_gear_solid(
        module=0.65, teeth=22, face_width=2.4, bore_radius=1.6, backlash_mm=0.08
    )
    barrel_gear.label = "mainspring_barrel_wheel"

    center_gear = bd.Pos(4.5, -2.0, 2.2) * _make_gear_solid(
        module=0.65, teeth=16, face_width=2.2, bore_radius=1.2, backlash_mm=0.08
    )
    center_gear.label = "center_wheel"

    parts = [
        PartSpec(
            name="watch_case_body",
            role="case_housing",
            solid=case_solid,
            parent=None,
            joint_type="fixed",
            color_rgba=(0.78, 0.80, 0.84, 1.0),
        ),
        PartSpec(
            name="winding_crown",
            role="crown",
            solid=crown_solid,
            parent="watch_case_body",
            joint_type="continuous",
            joint_origin_mm=(r_case + 0.6, 0.0, h_case * 0.44),
            joint_axis=(1.0, 0.0, 0.0),
            joint_damping=0.01,
            color_rgba=(0.82, 0.66, 0.30, 1.0),
        ),
        PartSpec(
            name="mainspring_barrel_wheel",
            role="gear_train",
            solid=barrel_gear,
            parent="watch_case_body",
            joint_type="continuous",
            joint_origin_mm=(-4.8, 2.5, 2.2),
            joint_axis=(0.0, 0.0, 1.0),
            joint_damping=0.005,
            color_rgba=(0.85, 0.68, 0.28, 1.0),
        ),
        PartSpec(
            name="center_wheel",
            role="gear_train",
            solid=center_gear,
            parent="watch_case_body",
            joint_type="continuous",
            joint_origin_mm=(4.5, -2.0, 2.2),
            joint_axis=(0.0, 0.0, 1.0),
            joint_damping=0.005,
            color_rgba=(0.74, 0.76, 0.80, 1.0),
        ),
    ]
    assembly = bd.Compound(label="watch_case", children=[p.solid for p in parts])
    return CADBuildResult(
        preset="watch_case",
        name="watch_case",
        params=cfg,
        assembly=assembly,
        parts=parts,
    )


def build_precision_flange(params: dict[str, Any] | None = None) -> CADBuildResult:
    """Build a precision flanged bearing hub with fillets, chamfers, gusset ribs, and bolt holes."""
    import build123d as bd

    cfg = {
        "flange_diameter_mm": 90.0,
        "flange_thickness_mm": 10.0,
        "hub_diameter_mm": 44.0,
        "hub_height_mm": 28.0,
        "bore_diameter_mm": 22.0,
        "bolt_circle_mm": 68.0,
        "bolt_diameter_mm": 6.6,
        "bolt_count": 6,
        "rib_count": 4,
    }
    if params:
        cfg.update(params)

    r_flange = 0.5 * float(cfg["flange_diameter_mm"])
    t_flange = float(cfg["flange_thickness_mm"])
    r_hub = 0.5 * float(cfg["hub_diameter_mm"])
    h_hub = float(cfg["hub_height_mm"])
    r_bore = 0.5 * float(cfg["bore_diameter_mm"])
    r_bc = 0.5 * float(cfg["bolt_circle_mm"])
    r_bolt = 0.5 * float(cfg["bolt_diameter_mm"])
    bolt_count = max(3, int(cfg["bolt_count"]))
    rib_count = max(0, int(cfg["rib_count"]))

    with bd.BuildPart() as bp:
        # Base circular flange
        with bd.BuildSketch(bd.Plane.XY):
            bd.Circle(r_flange)
        bd.extrude(amount=t_flange)

        # Central bearing collar
        with bd.BuildSketch(bd.Plane.XY.offset(t_flange)):
            bd.Circle(r_hub)
        bd.extrude(amount=h_hub - t_flange)

        # Reinforcing radial gusset ribs
        if rib_count > 0:
            rib_len = max(4.0, (r_flange - r_hub) * 0.58)
            rib_thick = 4.0
            rib_h = max(4.0, (h_hub - t_flange) * 0.72)
            for idx in range(rib_count):
                ang = idx * (360.0 / rib_count) + (180.0 / bolt_count)
                with bd.BuildSketch(bd.Plane.XY.offset(t_flange)):
                    with bd.Locations(bd.Rot(0.0, 0.0, ang) * bd.Pos(r_hub + 0.45 * rib_len - 1.0, 0.0, 0.0)):
                        bd.Rectangle(rib_len + 2.0, rib_thick)
                bd.extrude(amount=rib_h)

        # Central through bore
        with bd.BuildSketch(bd.Plane.XY.offset(-0.5)):
            bd.Circle(r_bore)
        bd.extrude(amount=h_hub + 1.0, mode=bd.Mode.SUBTRACT)

        # Bolt holes + counterbores
        with bd.BuildSketch(bd.Plane.XY.offset(-0.5)):
            with bd.PolarLocations(radius=r_bc, count=bolt_count):
                bd.Circle(r_bolt)
        bd.extrude(amount=t_flange + 1.0, mode=bd.Mode.SUBTRACT)

        with bd.BuildSketch(bd.Plane.XY.offset(t_flange)):
            with bd.PolarLocations(radius=r_bc, count=bolt_count):
                bd.Circle(r_bolt * 1.55)
        bd.extrude(amount=-min(3.0, t_flange * 0.35), mode=bd.Mode.SUBTRACT)

        # Outer top hub chamfer
        top_edges = bp.edges().filter_by_position(bd.Axis.Z, h_hub - 0.05, h_hub + 0.05)
        if top_edges:
            try:
                bd.chamfer(top_edges, length=1.0)
            except Exception:
                pass

    solid = bp.part
    solid.label = "precision_flange"
    parts = [
        PartSpec(
            name="precision_flange",
            role="structural_flange",
            solid=solid,
            parent=None,
            joint_type="fixed",
            color_rgba=(0.60, 0.66, 0.72, 1.0),
        )
    ]
    assembly = bd.Compound(label="precision_flange", children=[solid])
    return CADBuildResult(
        preset="flange",
        name="precision_flange",
        params=cfg,
        assembly=assembly,
        parts=parts,
    )


def build_custom_part(params: dict[str, Any] | None = None) -> CADBuildResult:
    """Build a custom parametric precision enclosure or bracket driven by user dimensions."""
    import build123d as bd

    cfg = {
        "part_type": "enclosure",
        "width_mm": 72.0,
        "depth_mm": 52.0,
        "height_mm": 26.0,
        "wall_mm": 3.2,
        "fillet_mm": 5.0,
        "chamfer_mm": 1.0,
        "bolt_diameter_mm": 4.2,
    }
    if params:
        cfg.update(params)

    part_type = str(cfg.get("part_type", "enclosure")).lower()
    w = max(20.0, float(cfg["width_mm"]))
    d = max(20.0, float(cfg["depth_mm"]))
    h = max(8.0, float(cfg["height_mm"]))
    wall = max(1.6, min(float(cfg["wall_mm"]), min(w, d) * 0.25))
    fillet_r = max(0.5, min(float(cfg["fillet_mm"]), min(w, d) * 0.2))
    chamfer_l = max(0.0, min(float(cfg["chamfer_mm"]), wall * 0.45))
    bolt_r = 0.5 * max(2.0, float(cfg["bolt_diameter_mm"]))

    if part_type == "gear":
        solid = _make_gear_solid(
            module=float(cfg.get("module", 2.0)),
            teeth=int(cfg.get("teeth", 18)),
            face_width=float(cfg.get("face_width", 12.0)),
            bore_radius=float(cfg.get("bore_radius", 5.0)),
        )
        solid.label = "custom_gear"
    else:
        with bd.BuildPart() as bp:
            with bd.BuildSketch(bd.Plane.XY):
                bd.RectangleRounded(w, d, radius=fillet_r)
            bd.extrude(amount=h)

            # Inner recessed cavity
            with bd.BuildSketch(bd.Plane.XY.offset(wall)):
                bd.RectangleRounded(w - 2.0 * wall, d - 2.0 * wall, radius=max(1.0, fillet_r - wall * 0.5))
            bd.extrude(amount=h, mode=bd.Mode.SUBTRACT)

            # Corner mounting bosses
            boss_dx = 0.5 * w - wall - 3.5
            boss_dy = 0.5 * d - wall - 3.5
            if boss_dx > 3.0 and boss_dy > 3.0:
                with bd.BuildSketch(bd.Plane.XY.offset(wall)):
                    for sx in (-1.0, 1.0):
                        for sy in (-1.0, 1.0):
                            with bd.Locations((sx * boss_dx, sy * boss_dy)):
                                bd.Circle(bolt_r + 2.2)
                bd.extrude(amount=h - wall - 0.8)

                with bd.BuildSketch(bd.Plane.XY.offset(-0.5)):
                    for sx in (-1.0, 1.0):
                        for sy in (-1.0, 1.0):
                            with bd.Locations((sx * boss_dx, sy * boss_dy)):
                                bd.Circle(bolt_r)
                bd.extrude(amount=h + 1.0, mode=bd.Mode.SUBTRACT)

            if chamfer_l > 0.1:
                top_edges = bp.edges().filter_by_position(bd.Axis.Z, h - 0.05, h + 0.05)
                if top_edges:
                    try:
                        bd.chamfer(top_edges, length=chamfer_l)
                    except Exception:
                        pass

        solid = bp.part
        solid.label = f"custom_{part_type}"

    parts = [
        PartSpec(
            name=solid.label,
            role=f"custom_{part_type}",
            solid=solid,
            parent=None,
            joint_type="fixed",
            color_rgba=(0.48, 0.56, 0.64, 1.0),
        )
    ]
    assembly = bd.Compound(label=solid.label, children=[solid])
    return CADBuildResult(
        preset="custom",
        name=solid.label,
        params=cfg,
        assembly=assembly,
        parts=parts,
    )


def _export_glb_with_fallback(assembly: Any, stl_fallback_path: Path | None, glb_path: Path) -> str:
    import build123d as bd

    glb_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        ok = bd.export_gltf(
            assembly,
            str(glb_path),
            unit=bd.Unit.MM,
            binary=True,
            linear_deflection=0.05,
            angular_deflection=0.2,
        )
        if ok and glb_path.is_file() and glb_path.stat().st_size > 20:
            return str(glb_path)
    except Exception:
        pass

    if stl_fallback_path and stl_fallback_path.is_file():
        import trimesh

        mesh = trimesh.load(str(stl_fallback_path), force="mesh")
        mesh.export(str(glb_path), file_type="glb")
        return str(glb_path)
    raise RuntimeError(f"Failed to export GLB to {glb_path}")


def generate_cad_preset(
    preset: str,
    out_dir: Path | str,
    *,
    params: dict[str, Any] | None = None,
    export_step: bool = True,
    export_stl: bool = True,
    export_glb: bool = True,
    export_parts_stl: bool = True,
    stl_tolerance: float = 0.05,
    stl_angular_tolerance: float = 0.25,
) -> CADBuildResult:
    """Generate a parametric `build123d` BREP preset and export STEP/STL/GLB artifacts."""
    import build123d as bd

    preset_key = preset.strip().lower()
    builders = {
        "planetary_gearbox": build_planetary_gearbox,
        "watch_case": build_watch_case,
        "flange": build_precision_flange,
        "custom": build_custom_part,
    }
    if preset_key not in builders:
        raise ValueError(f"Unknown CAD preset {preset!r}. Expected one of: {', '.join(PRESETS)}")

    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    result = builders[preset_key](params)
    stem = result.name

    if export_step:
        step_file = out / f"{stem}.step"
        bd.export_step(result.assembly, str(step_file), unit=bd.Unit.MM)
        result.step_path = str(step_file)

    parts_dir = out / "parts"
    if export_parts_stl or export_stl:
        parts_dir.mkdir(parents=True, exist_ok=True)
        for part in result.parts:
            p_stl = parts_dir / f"{part.name}.stl"
            bd.export_stl(
                part.solid,
                str(p_stl),
                tolerance=stl_tolerance,
                angular_tolerance=stl_angular_tolerance,
                ascii_format=False,
            )
            part.stl_path = str(p_stl)
            result.part_stl_paths[part.name] = str(p_stl)

    raw_stl_file = out / f"{stem}_raw.stl"
    if export_stl:
        bd.export_stl(
            result.assembly,
            str(raw_stl_file),
            tolerance=stl_tolerance,
            angular_tolerance=stl_angular_tolerance,
            ascii_format=False,
        )
        result.stl_path = str(raw_stl_file)

    if export_glb:
        glb_file = out / f"{stem}.glb"
        result.glb_path = _export_glb_with_fallback(
            result.assembly,
            raw_stl_file if raw_stl_file.is_file() else None,
            glb_file,
        )

    return result
