"""Build an editable Jianying Pro draft folder from edit_plan.resolved.json via pyJianYingDraft."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any

import pyJianYingDraft as draft

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    detect_jianying_draft_dir,
    ensure_dir,
    load_config,
    probe_media,
    read_json,
    write_srt,
)


def _us(seconds: float) -> int:
    return max(0, int(round(seconds * draft.SEC)))


def _resolve_transition(name: str | None) -> draft.TransitionType | None:
    if not name:
        return None
    return getattr(draft.TransitionType, name, None)


def _add_main_track(
    script: draft.ScriptFile,
    source_path: Path,
    keeps: list[dict[str, Any]],
) -> int:
    """Populate main video track with keep_segments and return total timeline duration in us."""
    script.append_track(draft.TrackSpec(draft.TrackType.video, "main"))
    source_mat = draft.VideoMaterial(str(source_path))
    source_dur_us = int(source_mat.duration)

    cursor_us = 0
    for seg in keeps:
        src_start_us = _us(float(seg["start_sec"]))
        src_end_us = min(source_dur_us, _us(float(seg["end_sec"])))
        seg_dur_us = src_end_us - src_start_us
        if seg_dur_us <= 0:
            continue

        video_seg = draft.VideoSegment(
            source_mat,
            draft.Timerange(cursor_us, seg_dur_us),
            source_timerange=draft.Timerange(src_start_us, seg_dur_us),
        )
        script.add_segment(video_seg, "main")
        cursor_us += seg_dur_us
    return cursor_us


def _add_broll_track(
    script: draft.ScriptFile,
    slots: list[dict[str, Any]],
    default_volume: float,
) -> int:
    """Add approved B-roll video/image overlays onto a secondary video track."""
    valid_slots = [
        s for s in slots
        if isinstance(s.get("selected"), dict)
        and s["selected"].get("local_path")
        and Path(s["selected"]["local_path"]).is_file()
    ]
    if not valid_slots:
        return 0

    script.append_track(draft.TrackSpec(draft.TrackType.video, "broll"))
    added = 0
    for slot in valid_slots:
        asset_path = Path(slot["selected"]["local_path"]).resolve()
        info = probe_media(asset_path)
        mat = draft.VideoMaterial(str(asset_path))
        target_start_us = _us(float(slot.get("timeline_start_sec", 0.0)))
        req_dur_us = _us(float(slot.get("duration_sec", 2.5)))
        if info["media_type"] == "image":
            seg_dur_us = max(_us(0.5), req_dur_us)
            seg = draft.VideoSegment(mat, draft.Timerange(target_start_us, seg_dur_us), volume=0.0)
        else:
            avail_us = int(mat.duration)
            seg_dur_us = min(req_dur_us, avail_us)
            if seg_dur_us <= 0:
                continue
            seg = draft.VideoSegment(
                mat,
                draft.Timerange(target_start_us, seg_dur_us),
                source_timerange=draft.Timerange(0, seg_dur_us),
                volume=float(slot.get("volume", default_volume)),
            )
        trans = _resolve_transition(slot.get("transition"))
        if trans is not None:
            seg.add_transition(trans, duration=_us(0.4))
        script.add_segment(seg, "broll")
        added += 1
    return added


def _add_sfx_track(
    script: draft.ScriptFile,
    slots: list[dict[str, Any]],
    default_volume: float,
) -> int:
    """Add sound effects onto dedicated audio track."""
    valid_slots = [
        s for s in slots
        if isinstance(s.get("selected"), dict)
        and s["selected"].get("local_path")
        and Path(s["selected"]["local_path"]).is_file()
    ]
    if not valid_slots:
        return 0

    script.append_track(draft.TrackSpec(draft.TrackType.audio, "sfx"))
    added = 0
    for slot in valid_slots:
        asset_path = Path(slot["selected"]["local_path"]).resolve()
        mat = draft.AudioMaterial(str(asset_path))
        target_start_us = _us(float(slot.get("timeline_start_sec", 0.0)))
        req_dur_us = _us(float(slot.get("duration_sec", 1.0)))
        seg_dur_us = min(req_dur_us, int(mat.duration))
        if seg_dur_us <= 0:
            continue
        seg = draft.AudioSegment(
            mat,
            draft.Timerange(target_start_us, seg_dur_us),
            source_timerange=draft.Timerange(0, seg_dur_us),
            volume=float(slot.get("volume", default_volume)),
        )
        script.add_segment(seg, "sfx")
        added += 1
    return added


def _add_bgm_track(
    script: draft.ScriptFile,
    bgm_cfg: dict[str, Any] | None,
    total_us: int,
    default_volume: float,
) -> bool:
    """Add looping or clipped BGM audio track with fade-in/fade-out."""
    if not isinstance(bgm_cfg, dict) or total_us <= 0:
        return False
    selected = bgm_cfg.get("selected")
    if not isinstance(selected, dict):
        return False
    local_raw = str(selected.get("local_path", "")).strip()
    if not local_raw or not Path(local_raw).is_file():
        return False

    mat = draft.AudioMaterial(str(Path(local_raw).resolve()))
    mat_dur_us = int(mat.duration)
    if mat_dur_us <= 0:
        return False

    script.append_track(draft.TrackSpec(draft.TrackType.audio, "bgm"))
    vol = float(bgm_cfg.get("volume", default_volume))
    fade_in_us = _us(float(bgm_cfg.get("fade_in_sec", 1.0)))
    fade_out_us = _us(float(bgm_cfg.get("fade_out_sec", 2.0)))

    cursor_us = 0
    while cursor_us < total_us:
        chunk_us = min(mat_dur_us, total_us - cursor_us)
        seg = draft.AudioSegment(
            mat,
            draft.Timerange(cursor_us, chunk_us),
            source_timerange=draft.Timerange(0, chunk_us),
            volume=vol,
        )
        in_us = fade_in_us if cursor_us == 0 and chunk_us > fade_in_us else 0
        out_us = fade_out_us if cursor_us + chunk_us >= total_us and chunk_us > fade_out_us else 0
        if in_us or out_us:
            seg.add_fade(in_us, out_us)
        script.add_segment(seg, "bgm")
        cursor_us += chunk_us
    return True


def build_draft(
    plan_path: Path,
    draft_root: Path,
    draft_name: str,
    *,
    sync_jianying: bool = False,
    config_path: str | None = None,
) -> dict[str, Any]:
    """Generate a Jianying Pro draft folder from edit_plan.json and return summary stats."""
    cfg = load_config(config_path)
    defaults = cfg["defaults"]
    plan = read_json(plan_path)

    source_path = Path(plan["source_video"]).resolve()
    source_info = probe_media(source_path)
    res = plan.get("resolution") or {}
    width = int(res.get("width") or source_info["width"] or 1920)
    height = int(res.get("height") or source_info["height"] or 1080)
    fps = int(round(float(res.get("fps") or source_info["fps"] or defaults["fps"])))

    ensure_dir(draft_root)
    df = draft.DraftFolder(str(draft_root.resolve()))
    script = df.create_draft(draft_name, width, height, fps, allow_replace=True)

    total_us = _add_main_track(script, source_path, plan.get("keep_segments", []))
    broll_count = _add_broll_track(script, plan.get("broll_slots", []), float(defaults["broll_volume"]))
    sfx_count = _add_sfx_track(script, plan.get("sfx_slots", []), float(defaults["sfx_volume"]))
    has_bgm = _add_bgm_track(script, plan.get("bgm"), total_us, float(defaults["bgm_volume"]))

    subtitles = plan.get("subtitles", [])
    draft_dir = (draft_root / draft_name).resolve()
    srt_count = 0
    if subtitles:
        srt_path = write_srt(subtitles, draft_dir / "subtitles.srt")
        if srt_path.read_text(encoding="utf-8").strip():
            script.import_srt(
                str(srt_path),
                "subtitles",
                text_style=draft.TextStyle(size=7.0, align=1, auto_wrapping=True),
                clip_settings=draft.ClipSettings(transform_y=-0.78),
            )
            srt_count = len(subtitles)

    script.save()

    synced_path: str = ""
    if sync_jianying:
        jy_root = detect_jianying_draft_dir(cfg)
        if jy_root is not None:
            dest = jy_root / draft_name
            shutil.copytree(draft_dir, dest, dirs_exist_ok=True)
            synced_path = str(dest)

    return {
        "draft_dir": str(draft_dir),
        "synced_jianying_dir": synced_path,
        "duration_sec": round(total_us / draft.SEC, 3),
        "resolution": f"{width}x{height}@{fps}",
        "broll_count": broll_count,
        "sfx_count": sfx_count,
        "has_bgm": has_bgm,
        "subtitle_count": srt_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Jianying Pro draft from edit_plan.resolved.json.")
    parser.add_argument("--plan", required=True, help="Path to edit_plan.resolved.json")
    parser.add_argument("--draft-root", required=True, help="Parent output directory for draft folder")
    parser.add_argument("--draft-name", required=True, help="Draft folder name")
    parser.add_argument("--sync-jianying", action="store_true", help="Copy draft into local Jianying drafts folder if detected")
    parser.add_argument("--config", default=None, help="Optional config JSON path")
    args = parser.parse_args()

    stats = build_draft(
        Path(args.plan),
        Path(args.draft_root),
        args.draft_name,
        sync_jianying=args.sync_jianying,
        config_path=args.config,
    )
    print(f"Draft created: {stats['draft_dir']} ({stats['duration_sec']}s, {stats['resolution']})")
    if stats["synced_jianying_dir"]:
        print(f"Synced to Jianying drafts: {stats['synced_jianying_dir']}")


if __name__ == "__main__":
    main()
