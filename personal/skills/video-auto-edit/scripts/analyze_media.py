"""Analyze raw video: ffprobe metadata, ffmpeg silence detection, local ASR, and user assets."""

from __future__ import annotations

import argparse
import importlib.util
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    classify_media_extension,
    compute_keep_segments,
    ensure_dir,
    load_config,
    probe_media,
    remap_transcript_segments,
    write_json,
)

SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


def detect_silences(
    media_path: Path,
    duration_sec: float,
    threshold_db: float,
    min_silence_sec: float,
) -> list[tuple[float, float]]:
    """Run ffmpeg silencedetect filter and return (start, end) intervals in seconds."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(media_path),
        "-af",
        f"silencedetect=noise={threshold_db}dB:d={min_silence_sec}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    stderr = proc.stderr or ""
    silences: list[tuple[float, float]] = []
    open_start: float | None = None
    for line in stderr.splitlines():
        m_start = SILENCE_START_RE.search(line)
        if m_start:
            open_start = float(m_start.group(1))
            continue
        m_end = SILENCE_END_RE.search(line)
        if m_end and open_start is not None:
            silences.append((open_start, float(m_end.group(1))))
            open_start = None
    if open_start is not None and duration_sec > open_start:
        silences.append((open_start, duration_sec))
    return silences


def extract_wav_16k(media_path: Path, wav_path: Path) -> Path:
    """Extract 16kHz mono PCM WAV for local Whisper ASR."""
    ensure_dir(wav_path.parent)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    subprocess.run(cmd, check=True)
    return wav_path


def _choose_asr_backend(preferred: str) -> str | None:
    has_mlx = importlib.util.find_spec("mlx_whisper") is not None
    has_faster = importlib.util.find_spec("faster_whisper") is not None
    if preferred == "mlx":
        return "mlx" if has_mlx else None
    if preferred == "faster":
        return "faster" if has_faster else None
    if platform.system() == "Darwin" and platform.machine() == "arm64" and has_mlx:
        return "mlx"
    if has_faster:
        return "faster"
    if has_mlx:
        return "mlx"
    return None


def transcribe_audio(
    wav_path: Path,
    backend_pref: str = "auto",
    model_name: str = "small",
    language: str = "zh",
) -> dict[str, Any]:
    """Transcribe WAV audio with mlx-whisper or faster-whisper; degrade cleanly if absent."""
    backend = _choose_asr_backend(backend_pref)
    if backend is None:
        return {
            "status": "unavailable",
            "backend": None,
            "hint": "Install asr-mlx (Apple Silicon) or asr-faster extra via uv sync to enable offline transcription.",
            "segments": [],
        }

    segments_out: list[dict[str, Any]] = []
    if backend == "mlx":
        import mlx_whisper  # type: ignore

        repo = model_name if "/" in model_name else f"mlx-community/whisper-{model_name}-mlx"
        result = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=repo,
            language=language or None,
            word_timestamps=True,
        )
        for seg in result.get("segments", []):
            segments_out.append({
                "start_sec": round(float(seg["start"]), 3),
                "end_sec": round(float(seg["end"]), 3),
                "text": str(seg["text"]).strip(),
            })
    else:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel(model_name, device="auto", compute_type="int8")
        seg_iter, _ = model.transcribe(str(wav_path), language=language or None, word_timestamps=True)
        for seg in seg_iter:
            segments_out.append({
                "start_sec": round(float(seg.start), 3),
                "end_sec": round(float(seg.end), 3),
                "text": str(seg.text).strip(),
            })

    return {
        "status": "ok",
        "backend": backend,
        "hint": "",
        "segments": segments_out,
    }


def scan_user_assets(assets_dir: Path | None) -> list[dict[str, Any]]:
    """Scan optional user-supplied local asset folder and probe media metadata."""
    if not assets_dir or not assets_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for item in sorted(assets_dir.rglob("*")):
        if not item.is_file() or item.name.startswith("."):
            continue
        if classify_media_extension(item) == "other":
            continue
        try:
            info = probe_media(item)
            info["relative_path"] = str(item.relative_to(assets_dir))
            found.append(info)
        except subprocess.CalledProcessError:
            continue
    return found


def run_analysis(args: argparse.Namespace) -> dict[str, Any]:
    """Execute full Stage 1 media analysis and return analysis payload."""
    cfg = load_config(args.config)
    defaults = cfg["defaults"]
    asr_cfg = cfg["asr"]

    source_path = Path(args.input).resolve()
    out_dir = ensure_dir(args.out_dir)
    media_info = probe_media(source_path)

    silences: list[tuple[float, float]] = []
    asr_result: dict[str, Any] = {"status": "skipped", "backend": None, "hint": "No audio stream.", "segments": []}

    if media_info["has_audio"]:
        silences = detect_silences(
            source_path,
            media_info["duration_sec"],
            args.silence_db if args.silence_db is not None else float(defaults["silence_threshold_db"]),
            args.min_silence if args.min_silence is not None else float(defaults["min_silence_sec"]),
        )
        if not args.skip_asr:
            wav_path = extract_wav_16k(source_path, out_dir / "audio_16k.wav")
            asr_result = transcribe_audio(
                wav_path,
                backend_pref=args.asr_backend or asr_cfg["backend"],
                model_name=args.asr_model or asr_cfg["model"],
                language=args.language or asr_cfg["language"],
            )

    padding_ms = args.padding_ms if args.padding_ms is not None else int(defaults["keep_padding_ms"])
    keep_segments = compute_keep_segments(media_info["duration_sec"], silences, padding_ms=padding_ms)
    timeline_transcript = remap_transcript_segments(asr_result["segments"], keep_segments)
    user_assets = scan_user_assets(Path(args.assets_dir).resolve() if args.assets_dir else None)

    kept_duration = round(sum(seg["duration_sec"] for seg in keep_segments), 3)
    payload = {
        "source": media_info,
        "silence_intervals": [{"start_sec": round(s, 3), "end_sec": round(e, 3)} for s, e in silences],
        "keep_segments": keep_segments,
        "summary": {
            "raw_duration_sec": media_info["duration_sec"],
            "kept_duration_sec": kept_duration,
            "removed_duration_sec": round(max(0.0, media_info["duration_sec"] - kept_duration), 3),
            "segment_count": len(keep_segments),
        },
        "asr": {
            "status": asr_result["status"],
            "backend": asr_result["backend"],
            "hint": asr_result["hint"],
            "source_segments": asr_result["segments"],
            "timeline_segments": timeline_transcript,
        },
        "user_assets": user_assets,
    }
    write_json(out_dir / "analysis.json", payload)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze raw video for silence cuts, ASR transcript, and user assets.")
    parser.add_argument("--input", required=True, help="Path to source video file")
    parser.add_argument("--out-dir", required=True, help="Working directory for analysis outputs")
    parser.add_argument("--assets-dir", default="", help="Optional user-provided assets directory")
    parser.add_argument("--config", default=None, help="Optional config JSON path")
    parser.add_argument("--silence-db", type=float, default=None, help="Silence threshold in dB (default -35)")
    parser.add_argument("--min-silence", type=float, default=None, help="Minimum silence duration in sec (default 0.45)")
    parser.add_argument("--padding-ms", type=int, default=None, help="Speech boundary padding in ms (default 100)")
    parser.add_argument("--asr-backend", default=None, choices=["auto", "mlx", "faster"], help="ASR backend")
    parser.add_argument("--asr-model", default=None, help="Whisper model size/repo")
    parser.add_argument("--language", default=None, help="Spoken language code (e.g. zh, en)")
    parser.add_argument("--skip-asr", action="store_true", help="Skip ASR transcription and run silence analysis only")
    args = parser.parse_args()

    payload = run_analysis(args)
    summary = payload["summary"]
    print(
        f"Analysis complete: {summary['raw_duration_sec']}s -> {summary['kept_duration_sec']}s "
        f"({summary['segment_count']} segments), ASR={payload['asr']['status']}"
    )


if __name__ == "__main__":
    main()
