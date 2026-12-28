"""End-to-end and unit tests for video-auto-edit pipeline (offline, deterministic)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import httpx

from analyze_media import run_analysis  # noqa: E402
from build_jianying_draft import build_draft  # noqa: E402
from common import compute_keep_segments, probe_media, remap_transcript_segments, write_json  # noqa: E402
from fetch_assets import _search_freesound, _search_pexels, _search_pixabay, materialize_command, search_local_directories  # noqa: E402
from preview_cut import render_rough_preview  # noqa: E402


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def test_keep_segments_and_transcript_remap() -> None:
    keeps = compute_keep_segments(duration_sec=10.0, silences=[(2.0, 4.0), (7.5, 9.0)], padding_ms=100)
    assert len(keeps) == 3
    assert keeps[0]["start_sec"] == 0.0
    assert keeps[0]["end_sec"] == 2.1
    assert keeps[1]["start_sec"] == 3.9
    assert keeps[1]["timeline_start_sec"] == 2.1

    mapped = remap_transcript_segments(
        [
            {"start_sec": 0.2, "end_sec": 1.8, "text": "hello world"},
            {"start_sec": 2.5, "end_sec": 3.5, "text": "pure silence"},
            {"start_sec": 4.1, "end_sec": 6.0, "text": "second clip"},
        ],
        keeps,
    )
    assert len(mapped) == 2
    assert mapped[0]["text"] == "hello world"
    assert mapped[0]["start_sec"] == 0.2
    assert mapped[1]["text"] == "second clip"
    assert round(mapped[1]["start_sec"], 3) == round(2.1 + (4.1 - 3.9), 3)


def test_local_asset_search(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    (lib / "broll").mkdir(parents=True)
    (lib / "sfx").mkdir(parents=True)
    vid = lib / "broll" / "coding_terminal_screen.mp4"
    sfx = lib / "sfx" / "soft_whoosh.wav"
    vid.write_bytes(b"fake")
    sfx.write_bytes(b"fake")

    hits = search_local_directories("coding terminal", "video", [lib], limit=5)
    assert len(hits) == 1
    assert hits[0]["source"] == "local"
    assert hits[0]["local_path"] == str(vid.resolve())

    sfx_hits = search_local_directories("whoosh", "sfx", [lib], limit=5)
    assert len(sfx_hits) == 1
    assert sfx_hits[0]["local_path"] == str(sfx.resolve())


def test_end_to_end_synthetic_pipeline(tmp_path: Path) -> None:
    assets_dir = tmp_path / "user_assets"
    assets_dir.mkdir()
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    raw_video = tmp_path / "raw_talk.mp4"
    # 2s tone + 1.5s silence + 2s tone = 5.5s raw spoken-like video
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=5.5:size=1280x720:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2.0",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1.5",
        "-f", "lavfi", "-i", "sine=frequency=520:duration=2.0",
        "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-c:a", "aac",
        str(raw_video),
    )

    broll_vid = assets_dir / "coding_broll.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=1280x720:d=2.5:r=30", "-c:v", "libx264", str(broll_vid))

    broll_img = assets_dir / "diagram_slide.png"
    _ffmpeg("-f", "lavfi", "-i", "color=c=green:s=1280x720:d=1", "-frames:v", "1", str(broll_img))

    sfx_wav = assets_dir / "whoosh_transition.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:duration=0.6", str(sfx_wav))

    bgm_wav = assets_dir / "chill_bgm.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:duration=2.0", str(bgm_wav))

    # Stage 1: Analyze media
    analysis_args = argparse.Namespace(
        input=str(raw_video),
        out_dir=str(work_dir),
        assets_dir=str(assets_dir),
        config=None,
        silence_db=-35.0,
        min_silence=0.45,
        padding_ms=100,
        asr_backend=None,
        asr_model=None,
        language="zh",
        skip_asr=True,
    )
    analysis = run_analysis(analysis_args)
    assert len(analysis["keep_segments"]) == 2
    assert analysis["summary"]["kept_duration_sec"] < 5.0
    assert len(analysis["user_assets"]) == 4

    # Build approved edit_plan.json
    edit_plan = {
        "version": 1,
        "project_name": "synthetic_demo",
        "source_video": str(raw_video),
        "resolution": {"width": 1280, "height": 720, "fps": 30},
        "keep_segments": analysis["keep_segments"],
        "subtitles": [
            {"start_sec": 0.1, "end_sec": 1.8, "text": "第一句口播测试"},
            {"start_sec": 2.2, "end_sec": 3.8, "text": "第二句口播测试"},
        ],
        "broll_slots": [
            {
                "id": "b1",
                "timeline_start_sec": 0.5,
                "duration_sec": 1.5,
                "media_type": "video",
                "selected": {
                    "source": "local",
                    "asset_id": "coding_broll",
                    "title": "coding_broll.mp4",
                    "local_path": str(broll_vid),
                    "license": "Local",
                    "author": "user",
                },
            },
            {
                "id": "b2",
                "timeline_start_sec": 2.2,
                "duration_sec": 1.2,
                "media_type": "image",
                "selected": {
                    "source": "local",
                    "asset_id": "diagram_slide",
                    "title": "diagram_slide.png",
                    "local_path": str(broll_img),
                    "license": "Local",
                    "author": "user",
                },
            },
        ],
        "sfx_slots": [
            {
                "id": "s1",
                "timeline_start_sec": 0.5,
                "duration_sec": 0.6,
                "volume": 0.6,
                "selected": {
                    "source": "local",
                    "asset_id": "whoosh_transition",
                    "title": "whoosh_transition.wav",
                    "local_path": str(sfx_wav),
                    "license": "Local",
                    "author": "user",
                },
            }
        ],
        "bgm": {
            "volume": 0.15,
            "fade_in_sec": 0.4,
            "fade_out_sec": 0.5,
            "selected": {
                "source": "local",
                "asset_id": "chill_bgm",
                "title": "chill_bgm.wav",
                "local_path": str(bgm_wav),
                "license": "Local",
                "author": "user",
            },
        },
    }
    plan_path = write_json(work_dir / "edit_plan.json", edit_plan)

    # Rough preview MP4
    preview_mp4 = render_rough_preview(plan_path, work_dir / "preview_rough.mp4")
    preview_info = probe_media(preview_mp4)
    assert preview_info["duration_sec"] > 3.5
    assert preview_info["duration_sec"] < 4.8

    # Stage 2: Materialize & build Jianying draft
    resolved_plan_path = work_dir / "edit_plan.resolved.json"
    attr_path = work_dir / "ATTRIBUTIONS.md"
    materialize_command(
        argparse.Namespace(
            plan=str(plan_path),
            out_plan=str(resolved_plan_path),
            attributions=str(attr_path),
            config=None,
        )
    )
    assert attr_path.is_file()

    stats = build_draft(resolved_plan_path, work_dir, "synthetic_demo_draft")
    draft_dir = Path(stats["draft_dir"])
    assert (draft_dir / "draft_content.json").is_file()
    assert (draft_dir / "draft_meta_info.json").is_file()
    assert stats["broll_count"] == 2
    assert stats["sfx_count"] == 1
    assert stats["has_bgm"] is True
    assert stats["subtitle_count"] == 2

    content = json.loads((draft_dir / "draft_content.json").read_text(encoding="utf-8"))
    track_types = [t["type"] for t in content["tracks"]]
    assert "video" in track_types
    assert "audio" in track_types
    assert "text" in track_types


def test_online_provider_parsers_and_materialize_cache(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.pexels.com/videos/search" in url:
            return httpx.Response(200, json={
                "videos": [{
                    "id": 101,
                    "duration": 5,
                    "image": "https://img.pexels.com/101.jpg",
                    "user": {"name": "Alice"},
                    "video_files": [{"file_type": "video/mp4", "height": 1080, "link": "https://cdn.pexels.com/101.mp4"}],
                }]
            })
        if "pixabay.com/api/videos" in url:
            return httpx.Response(200, json={
                "hits": [{
                    "id": 202,
                    "tags": "laptop code",
                    "duration": 6,
                    "user": "Bob",
                    "pageURL": "https://pixabay.com/v/202",
                    "videos": {"medium": {"url": "https://cdn.pixabay.com/202.mp4"}},
                }]
            })
        if "freesound.org/apiv2/search/text" in url:
            return httpx.Response(200, json={
                "results": [{
                    "id": 303,
                    "name": "UI Pop",
                    "duration": 0.4,
                    "license": "CC0",
                    "username": "Carol",
                    "url": "https://freesound.org/s/303",
                    "previews": {"preview-hq-mp3": "https://cdn.freesound.org/303.mp3"},
                }]
            })
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        px = _search_pexels(client, "k1", "coding", "video", 3)
        pb = _search_pixabay(client, "k2", "coding", "video", 3)
        fs = _search_freesound(client, "k3", "pop", "sfx", 3)

    assert px[0]["asset_id"] == "101" and px[0]["author"] == "Alice"
    assert pb[0]["asset_id"] == "202" and pb[0]["download_url"].endswith("202.mp4")
    assert fs[0]["asset_id"] == "303" and fs[0]["license"] == "CC0"

