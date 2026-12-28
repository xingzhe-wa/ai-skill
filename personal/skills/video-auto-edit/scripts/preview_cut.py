"""Generate a fast low-resolution FFmpeg rough-cut preview MP4 from edit_plan.json."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import ensure_dir, probe_media, read_json  # noqa: E402


def render_rough_preview(
    plan_path: Path,
    out_path: Path,
    max_width: int = 854,
) -> Path:
    """Render a fast concatenated rough-cut MP4 from keep_segments in edit_plan.json."""
    plan = read_json(plan_path)
    source = Path(plan["source_video"]).resolve()
    keeps = plan.get("keep_segments", [])
    if not keeps:
        raise ValueError("edit_plan.json contains no keep_segments to preview.")

    info = probe_media(source)
    has_audio = bool(info["has_audio"])
    ensure_dir(out_path.parent)

    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx, seg in enumerate(keeps):
        start = float(seg["start_sec"])
        end = float(seg["end_sec"])
        if end <= start:
            continue
        v_tag = f"v{idx}"
        filter_parts.append(
            f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS,"
            f"scale='min({max_width},iw)':-2[{v_tag}]"
        )
        concat_inputs.append(f"[{v_tag}]")
        if has_audio:
            a_tag = f"a{idx}"
            filter_parts.append(
                f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[{a_tag}]"
            )
            concat_inputs.append(f"[{a_tag}]")

    seg_count = len(concat_inputs) // (2 if has_audio else 1)
    if seg_count == 0:
        raise ValueError("No valid keep_segments with end_sec > start_sec.")

    a_flag = 1 if has_audio else 0
    out_maps = "[vout][aout]" if has_audio else "[vout]"
    filter_parts.append(f"{''.join(concat_inputs)}concat=n={seg_count}:v=1:a={a_flag}{out_maps}")

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[vout]",
    ]
    if has_audio:
        cmd.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"])
    cmd.extend([
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "28",
        "-movflags",
        "+faststart",
        str(out_path),
    ])
    subprocess.run(cmd, check=True)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render fast rough-cut preview MP4 from edit_plan.json.")
    parser.add_argument("--plan", required=True, help="Path to edit_plan.json")
    parser.add_argument("--out", required=True, help="Output preview MP4 path")
    parser.add_argument("--max-width", type=int, default=854, help="Max preview video width (default 854)")
    args = parser.parse_args()

    out = render_rough_preview(Path(args.plan), Path(args.out), max_width=args.max_width)
    print(f"Rough-cut preview rendered: {out}")


if __name__ == "__main__":
    main()
