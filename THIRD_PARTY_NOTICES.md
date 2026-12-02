# Third-Party Notices and License Boundaries

Omni3D Studio is licensed under the MIT License (`LICENSE`).

## 1. GPL & External Subprocess Isolation Boundary

The core Python package (`o3d/`) contains **zero** `bpy` imports and operates strictly outside Blender's process space. All Blender operations execute in isolated external `blender -b` subprocesses via `bridges/blender/*.py` scripts, communicating exclusively over JSON specifications, OpenUSD, GLB, and MultiLayer OpenEXR files.

- **Blender** (`GPL-3.0-or-later`) is not bundled in this repository and is invoked as an external user-installed executable.
- Optional third-party Blender add-ons/extensions (`BlenderGIS` GPL-3.0, `MPFB2` AGPL-3.0, `Blender-FLIP-Fluids` GPL-3.0, `Rokoko Studio Live` GPL-3.0, `IfcOpenShell`/`Bonsai` LGPL-3.0/GPL-3.0) are not bundled and, when used, remain isolated inside the external Blender runtime.
- **cadquery-ocp** (Apache-2.0 Python binding) wraps OpenCASCADE Technology (OCCT, `LGPL-2.1-only` with OCCT Exception); it is an optional dependency under `[project.optional-dependencies] cad` used via `build123d`.

## 2. PyPI & Tool Dependencies

### Core Dependencies
- `mcp` — MIT License
- `httpx` — BSD-3-Clause License
- `pydantic` — MIT License
- `numpy` — BSD-3-Clause License
- `pillow` — MIT-CMU License

### Optional Domain Dependencies
- `trimesh` — MIT License
- `manifold3d` — Apache-2.0 License
- `xatlas` — MIT License
- `coacd` — MIT License
- `pyfqmr` — MIT License
- `build123d` — Apache-2.0 License
- `usd-core` (OpenUSD) — Modified Apache-2.0 (TOST-1.0)
- `opencolorio` — BSD-3-Clause License
- `openimageio` — Apache-2.0 License
- `opentimelineio` — Apache-2.0 License
- `pyloudnorm` — MIT License
- `soundfile` — BSD-3-Clause License
- `scipy` — BSD-3-Clause License
- `playwright` — Apache-2.0 License
- `pytest`, `pytest-asyncio` — MIT / Apache-2.0 Licenses

### Portable External Tools (Provisioned on Demand)
- `gltfpack` (meshoptimizer) — MIT License
- `Rhubarb Lip Sync` — MIT License
- `Three.js` — MIT License

## 3. Federated Hub Assets

Online assets retrieved at runtime by `o3d hub` (e.g., Poly Haven CC0, ambientCG CC0, MatSynth CC0, JangaFX Free VDBs CC0, CMU Graphics Lab Motion Capture Database, Sketchfab CC-BY/CC0) are cached outside the repository and recorded per project in a generated `CREDITS.md` file.
