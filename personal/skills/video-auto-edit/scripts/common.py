"""Shared configuration, path detection, media probing, and timeline helpers."""

from __future__ import annotations

import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "api_keys": {
        "pexels": "",
        "pixabay": "",
        "freesound": "",
    },
    "asr": {
        "backend": "auto",
        "model": "small",
        "language": "zh",
    },
    "paths": {
        "cache_dir": "~/.cache/video-auto-edit",
        "local_library_dirs": [
            "~/.cache/video-auto-edit/library",
        ],
        "jianying_drafts_dir": "",
    },
    "defaults": {
        "fps": 30,
        "min_silence_sec": 0.45,
        "silence_threshold_db": -35,
        "keep_padding_ms": 100,
        "bgm_volume": 0.14,
        "sfx_volume": 0.65,
        "broll_volume": 0.0,
    },
}

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_EXTS = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg"}


def expand_path(raw: str | Path) -> Path:
    """Expand environment variables and user tilde into a resolved Path."""
    return Path(os.path.expandvars(str(raw))).expanduser()


def ensure_dir(path: str | Path) -> Path:
    """Create directory if missing and return Path."""
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    return target


def read_json(path: str | Path) -> Any:
    """Read UTF-8 JSON file."""
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str | Path, payload: Any) -> Path:
    """Write UTF-8 JSON file with pretty formatting."""
    target = Path(path)
    ensure_dir(target.parent)
    with target.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return target


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load merged config from defaults, user JSON file, and environment variables."""
    cfg = dict(DEFAULT_CONFIG)
    candidate = expand_path(config_path or "~/.config/video-auto-edit/config.json")
    if candidate.is_file():
        cfg = _deep_merge(cfg, read_json(candidate))

    env_map = {
        "pexels": "PEXELS_API_KEY",
        "pixabay": "PIXABAY_API_KEY",
        "freesound": "FREESOUND_API_KEY",
    }
    for key_name, env_name in env_map.items():
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            cfg["api_keys"][key_name] = env_val
    return cfg


def classify_media_extension(path: Path) -> str:
    """Classify a file extension as video, image, audio, or other."""
    ext = path.suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in AUDIO_EXTS:
        return "audio"
    return "other"


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or "/" not in rate_str:
        try:
            return float(rate_str or 30.0)
        except ValueError:
            return 30.0
    num, den = rate_str.split("/", 1)
    try:
        den_val = float(den)
        return round(float(num) / den_val, 3) if den_val > 0 else 30.0
    except ValueError:
        return 30.0


def probe_media(path: str | Path) -> dict[str, Any]:
    """Probe media metadata using ffprobe."""
    target = Path(path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Media file not found: {target}")

    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    raw = json.loads(proc.stdout)

    streams = raw.get("streams", [])
    fmt = raw.get("format", {})
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or (video_stream or audio_stream or {}).get("duration") or 0.0)
    width = int(video_stream.get("width", 0)) if video_stream else 0
    height = int(video_stream.get("height", 0)) if video_stream else 0
    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")) if video_stream else 30.0
    kind = classify_media_extension(target)
    if kind == "other":
        if video_stream and duration > 0:
            kind = "video"
        elif video_stream:
            kind = "image"
        elif audio_stream:
            kind = "audio"

    return {
        "path": str(target),
        "name": target.name,
        "media_type": kind,
        "duration_sec": round(duration, 3),
        "width": width,
        "height": height,
        "fps": fps,
        "has_audio": audio_stream is not None,
    }


def detect_jianying_draft_dir(config: dict[str, Any] | None = None) -> Path | None:
    """Auto-detect local Jianying Pro / CapCut drafts directory across macOS and Windows."""
    if config:
        custom = str(config.get("paths", {}).get("jianying_drafts_dir", "")).strip()
        if custom:
            cand = expand_path(custom)
            if cand.exists():
                return cand

    home = Path.home()
    candidates: list[Path] = []
    system = platform.system()
    if system == "Darwin":
        candidates.extend([
            home / "Movies/JianyingPro/User Data/Projects/com.lveditor.draft",
            home / "Library/Containers/com.lemon.lvpro/Data/Movies/JianyingPro/User Data/Projects/com.lveditor.draft",
            home / "Movies/CapCut/User Data/Projects/com.lveditor.draft",
        ])
    elif system == "Windows":
        local_app_data = expand_path(os.environ.get("LOCALAPPDATA", home / "AppData/Local"))
        candidates.extend([
            local_app_data / "JianyingPro/User Data/Projects/com.lveditor.draft",
            local_app_data / "CapCut/User Data/Projects/com.lveditor.draft",
        ])

    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def compute_keep_segments(
    duration_sec: float,
    silences: list[tuple[float, float]],
    padding_ms: int = 100,
    min_keep_sec: float = 0.25,
) -> list[dict[str, Any]]:
    """Convert silence spans into kept speech segments with padding and gap merging."""
    if duration_sec <= 0:
        return []

    pad = max(0.0, padding_ms / 1000.0)
    sorted_silences = sorted((max(0.0, s), min(duration_sec, e)) for s, e in silences if e > s)

    raw_keeps: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in sorted_silences:
        keep_start = max(0.0, cursor - pad) if cursor > 0 else 0.0
        keep_end = min(duration_sec, s_start + pad)
        if keep_end - keep_start >= min_keep_sec:
            raw_keeps.append((keep_start, keep_end))
        cursor = max(cursor, s_end)

    if cursor < duration_sec:
        tail_start = max(0.0, cursor - pad) if cursor > 0 else 0.0
        if duration_sec - tail_start >= min_keep_sec:
            raw_keeps.append((tail_start, duration_sec))

    if not raw_keeps:
        return [{"id": "k1", "start_sec": 0.0, "end_sec": round(duration_sec, 3), "timeline_start_sec": 0.0}]

    # Merge overlapping or tiny-gap segments
    merged: list[list[float]] = []
    for start, end in raw_keeps:
        if merged and start <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    result: list[dict[str, Any]] = []
    tl_cursor = 0.0
    for idx, (start, end) in enumerate(merged, start=1):
        seg_start = round(start, 3)
        seg_end = round(end, 3)
        seg_dur = round(seg_end - seg_start, 3)
        if seg_dur < min_keep_sec:
            continue
        result.append({
            "id": f"k{idx}",
            "start_sec": seg_start,
            "end_sec": seg_end,
            "duration_sec": seg_dur,
            "timeline_start_sec": round(tl_cursor, 3),
        })
        tl_cursor += seg_dur
    return result


def remap_transcript_segments(
    transcript_segments: list[dict[str, Any]],
    keep_segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Project source-time transcript segments onto the post-cut timeline."""
    mapped: list[dict[str, Any]] = []
    for item in transcript_segments:
        t_start = float(item["start_sec"])
        t_end = float(item["end_sec"])
        text = str(item.get("text", "")).strip()
        if not text or t_end <= t_start:
            continue

        for keep in keep_segments:
            k_start = float(keep["start_sec"])
            k_end = float(keep["end_sec"])
            k_tl = float(keep["timeline_start_sec"])
            overlap_start = max(t_start, k_start)
            overlap_end = min(t_end, k_end)
            if overlap_end - overlap_start >= 0.08:
                mapped.append({
                    "start_sec": round(k_tl + (overlap_start - k_start), 3),
                    "end_sec": round(k_tl + (overlap_end - k_start), 3),
                    "text": text,
                    "source_start_sec": round(overlap_start, 3),
                    "source_end_sec": round(overlap_end, 3),
                })
                break
    return mapped


def format_srt_time(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def write_srt(subtitles: list[dict[str, Any]], out_path: str | Path) -> Path:
    """Write subtitle entries to an SRT file."""
    target = Path(out_path)
    ensure_dir(target.parent)
    lines: list[str] = []
    idx = 1
    for sub in subtitles:
        text = str(sub.get("text", "")).strip()
        start = float(sub.get("start_sec", 0.0))
        end = float(sub.get("end_sec", 0.0))
        if not text or end <= start:
            continue
        lines.append(f"{idx}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{text}\n")
        idx += 1
    target.write_text("\n".join(lines), encoding="utf-8")
    return target
