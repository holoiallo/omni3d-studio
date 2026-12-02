"""Real OpenTimelineIO (.otio) timeline writer and reader for Omni3D Studio."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import os
from pathlib import Path
from typing import Any


def _require_otio() -> Any:
    try:
        import opentimelineio as otio  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional dependency 'opentimelineio' is not installed. "
            "Install it with: pip install opentimelineio  (or `o3d setup --profile standard`)."
        ) from exc
    return otio


def _to_plain_python(obj: Any) -> Any:
    """Recursively convert OTIO AnyDictionary/AnyVector wrappers into JSON-serializable Python types."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Mapping):
        return {str(k): _to_plain_python(v) for k, v in obj.items()}
    if isinstance(obj, Sequence) and not isinstance(obj, (bytes, bytearray)):
        return [_to_plain_python(v) for v in obj]
    return str(obj)


def _marker_colors(otio: Any) -> dict[str, str]:
    return {
        "RED": otio.schema.MarkerColor.RED,
        "PINK": otio.schema.MarkerColor.PINK,
        "ORANGE": otio.schema.MarkerColor.ORANGE,
        "YELLOW": otio.schema.MarkerColor.YELLOW,
        "GREEN": otio.schema.MarkerColor.GREEN,
        "CYAN": otio.schema.MarkerColor.CYAN,
        "BLUE": otio.schema.MarkerColor.BLUE,
        "PURPLE": otio.schema.MarkerColor.PURPLE,
        "MAGENTA": otio.schema.MarkerColor.MAGENTA,
        "BLACK": otio.schema.MarkerColor.BLACK,
        "WHITE": otio.schema.MarkerColor.WHITE,
    }


def build_otio_timeline(spec: dict[str, Any]) -> Any:
    """Construct an OpenTimelineIO Timeline from a compiled Omni3D scene spec."""
    otio = _require_otio()
    marker_colors = _marker_colors(otio)
    project = spec.get("project") or {}
    render_profile = spec.get("render_profile") or {}
    fps = float(render_profile.get("fps", 24))
    frame_start = int(render_profile.get("frame_start", 1))
    frame_end = int(render_profile.get("frame_end", max(frame_start, int(round(fps * 12)))))
    total_frames = max(1, frame_end - frame_start + 1)

    title = str(project.get("title") or project.get("id") or "Omni3D_Timeline")
    timeline = otio.schema.Timeline(
        name=title,
        global_start_time=otio.opentime.RationalTime(frame_start, fps),
        metadata={
            "omni3d": {
                "schema_version": spec.get("schema_version", "1.0.0"),
                "project_id": project.get("id", ""),
                "domain": project.get("domain", "D1"),
                "delivery_mode": project.get("delivery_mode", "film"),
                "tier": project.get("tier", "pro"),
                "fps": fps,
                "resolution": render_profile.get("resolution", [1920, 1080]),
                "color_management": spec.get("color_management", {}),
            }
        },
    )

    video_track = otio.schema.Track(name="V1_Main", kind=otio.schema.TrackKind.Video)
    shots = spec.get("shots") or []
    if not shots:
        shots = [
            {
                "shot_id": "SH010",
                "name": "MainShot",
                "frame_start": frame_start,
                "frame_end": frame_end,
                "duration_frames": total_frames,
                "camera_name": "MainCamera",
            }
        ]

    for idx, shot in enumerate(shots, start=1):
        shot_id = str(shot.get("shot_id") or f"SH{idx * 10:03d}")
        shot_name = str(shot.get("name") or shot_id)
        s_start = int(shot.get("frame_start", frame_start))
        s_end = int(shot.get("frame_end", s_start + int(shot.get("duration_frames", 1)) - 1))
        dur = max(1, int(shot.get("duration_frames", s_end - s_start + 1)))

        available_range = otio.opentime.TimeRange(
            start_time=otio.opentime.RationalTime(s_start, fps),
            duration=otio.opentime.RationalTime(dur, fps),
        )
        media_ref = otio.schema.ExternalReference(
            target_url=f"renders/{shot_id}.mp4",
            available_range=available_range,
            metadata={
                "shot_id": shot_id,
                "camera_name": shot.get("camera_name", "MainCamera"),
                "lens_mm": shot.get("lens_mm", 50.0),
                "fstop": shot.get("fstop", 4.0),
            },
        )
        clip = otio.schema.Clip(
            name=f"{shot_id}_{shot_name}",
            media_reference=media_ref,
            source_range=available_range,
            metadata={
                "omni3d_shot": {
                    "shot_id": shot_id,
                    "movement": shot.get("movement", ""),
                    "focus_target": shot.get("focus_target", ""),
                    "description": shot.get("description", ""),
                }
            },
        )

        for marker in shot.get("markers") or []:
            m_frame = int(marker.get("frame", s_start))
            m_color = marker_colors.get(
                str(marker.get("color", "CYAN")).upper(),
                otio.schema.MarkerColor.CYAN,
            )
            clip.markers.append(
                otio.schema.Marker(
                    name=str(marker.get("name", "BEAT")),
                    marked_range=otio.opentime.TimeRange(
                        start_time=otio.opentime.RationalTime(m_frame, fps),
                        duration=otio.opentime.RationalTime(1, fps),
                    ),
                    color=m_color,
                    metadata={"frame": m_frame},
                )
            )
        video_track.append(clip)

    timeline.tracks.append(video_track)

    audio_track = otio.schema.Track(name="A1_Master", kind=otio.schema.TrackKind.Audio)
    audio_range = otio.opentime.TimeRange(
        start_time=otio.opentime.RationalTime(frame_start, fps),
        duration=otio.opentime.RationalTime(total_frames, fps),
    )
    audio_plan = spec.get("audio_plan") or {}
    audio_clip = otio.schema.Clip(
        name="Master_Mix_LUFS",
        media_reference=otio.schema.ExternalReference(
            target_url="audio/master.wav",
            available_range=audio_range,
            metadata={
                "target_lufs": audio_plan.get("target_lufs", -14.0),
                "sample_rate": audio_plan.get("sample_rate", 48000),
            },
        ),
        source_range=audio_range,
        metadata={"cues": audio_plan.get("cues", [])},
    )
    audio_track.append(audio_clip)
    timeline.tracks.append(audio_track)

    return timeline


def write_otio_timeline(spec: dict[str, Any], out_path: str | Path) -> Path:
    """Serialize a compiled Omni3D scene spec to an `.otio` file atomically."""
    otio = _require_otio()
    target = Path(out_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    timeline = build_otio_timeline(spec)
    # Write via otio adapter to a temp .otio file in the same dir then replace atomically.
    tmp_path = target.with_name(f".{target.stem}.{os.getpid()}.tmp.otio")
    otio.adapters.write_to_file(timeline, str(tmp_path), adapter_name="otio_json")
    os.replace(tmp_path, target)
    return target


def read_otio_timeline(otio_path: str | Path) -> dict[str, Any]:
    """Read an `.otio` file and return a structured summary dictionary."""
    otio = _require_otio()
    src = Path(otio_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"OTIO timeline not found: {src}")

    timeline = otio.adapters.read_from_file(str(src))
    if not isinstance(timeline, otio.schema.Timeline):
        raise ValueError(f"Expected OTIO Timeline in {src}, got {type(timeline).__name__}")

    fps = float(timeline.global_start_time.rate) if timeline.global_start_time else 24.0
    start_frame = int(round(timeline.global_start_time.value)) if timeline.global_start_time else 1
    dur = timeline.duration()
    duration_frames = int(round(dur.value))
    duration_s = round(dur.to_seconds(), 4)

    tracks_summary: list[dict[str, Any]] = []
    clips_summary: list[dict[str, Any]] = []
    markers_summary: list[dict[str, Any]] = []

    for track in timeline.tracks:
        track_clips: list[str] = []
        for item in track:
            if isinstance(item, otio.schema.Clip):
                sr = item.source_range
                c_start = int(round(sr.start_time.value)) if sr else start_frame
                c_dur = int(round(sr.duration.value)) if sr else 0
                target_url = getattr(item.media_reference, "target_url", "")
                track_clips.append(item.name)
                clips_summary.append(
                    {
                        "track": track.name,
                        "kind": str(track.kind),
                        "name": item.name,
                        "start_frame": c_start,
                        "duration_frames": c_dur,
                        "target_url": target_url,
                        "metadata": _to_plain_python(item.metadata),
                    }
                )
                for m in item.markers:
                    mr = m.marked_range
                    markers_summary.append(
                        {
                            "clip": item.name,
                            "name": m.name,
                            "frame": int(round(mr.start_time.value)) if mr else c_start,
                            "color": str(m.color),
                        }
                    )
        tracks_summary.append(
            {
                "name": track.name,
                "kind": str(track.kind),
                "clip_count": len(track_clips),
                "clips": track_clips,
            }
        )

    return {
        "path": str(src),
        "name": timeline.name,
        "fps": fps,
        "start_frame": start_frame,
        "duration_frames": duration_frames,
        "duration_s": duration_s,
        "track_count": len(tracks_summary),
        "tracks": tracks_summary,
        "clips": clips_summary,
        "markers": markers_summary,
        "metadata": _to_plain_python(timeline.metadata),
    }
