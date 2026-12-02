"""MCP tool registrations for Omni3D Studio Asset Hub (`o3d_hub_*`)."""

from __future__ import annotations

from typing import Any

from o3d.hub.providers import HubRuntime
from o3d.hub.registry import HubError


def register_mcp_tools(server: Any) -> None:
    """Register `o3d_hub_search`, `o3d_hub_get`, and `o3d_hub_mount` on `omni3d-mcp`."""

    @server.tool(
        name="o3d_hub_search",
        description=(
            "Search federated 3D & audio asset providers (Poly Haven, ambientCG, Quaternius CC0, Material Maker Library, "
            "Khronos glTF-Sample-Assets, MatSynth, Objaverse, OpenVDB, CMU BVH, IES, Openverse Freesound CC0 Audio, "
            "CC0 SFX Pack [Kenney/Foley/Impacts], Freesound/Wikimedia audio, BlenderKit, Sketchfab) "
            "and mounted local asset libraries."
        ),
    )
    def o3d_hub_search(
        query: str = "",
        domain: str = "all",
        provider: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        try:
            runtime = HubRuntime()
            return runtime.registry.search(
                query=query,
                domain=domain,
                provider=provider,
                limit=limit,
            )
        except HubError as exc:
            return exc.to_dict()
        except Exception as exc:
            return {"ok": False, "error": "HUB_INTERNAL_ERROR", "message": str(exc)}

    @server.tool(
        name="o3d_hub_get",
        description=(
            "Download or resolve an asset atomically into the Omni3D Hub cache with SHA-256 verification, "
            "cache-hit reuse, and automatic attribution recording."
        ),
    )
    def o3d_hub_get(
        asset_id: str,
        domain: str = "all",
        provider: str | None = None,
        res: str = "2k",
        out_dir: str | None = None,
    ) -> dict[str, Any]:
        try:
            runtime = HubRuntime()
            res_obj = runtime.fetch_asset(
                asset_id=asset_id,
                domain=domain,
                provider=provider,
                res=res,
                out_dir=out_dir,
            )
            return res_obj.to_dict()
        except HubError as exc:
            return exc.to_dict()
        except Exception as exc:
            return {"ok": False, "error": "HUB_INTERNAL_ERROR", "message": str(exc)}

    @server.tool(
        name="o3d_hub_mount",
        description=(
            "Idempotently mount and index a local 3D/texture/HDRI/IES/audio asset directory, filtering "
            "Blender backup files (.blend1/.blend2) and pairing Rocketbox .fbx meshes with Textures/*.tga."
        ),
    )
    def o3d_hub_mount(
        path: str,
        name: str | None = None,
    ) -> dict[str, Any]:
        try:
            runtime = HubRuntime()
            return runtime.mounts.mount(path, name=name)
        except HubError as exc:
            return exc.to_dict()
        except Exception as exc:
            return {"ok": False, "error": "HUB_INTERNAL_ERROR", "message": str(exc)}
