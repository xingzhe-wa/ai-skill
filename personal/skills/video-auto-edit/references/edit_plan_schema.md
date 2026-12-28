# `edit_plan.json` Schema Reference

`edit_plan.json` is the single handoff contract between Stage 1 (Analysis & Planning, reviewed by the user) and Stage 2 (Asset Download & Jianying Draft Generation).

## Top-Level Structure

```json
{
  "version": 1,
  "project_name": "2026-12-28_demo_talk",
  "source_video": "/abs/path/to/raw.mp4",
  "resolution": { "width": 1920, "height": 1080, "fps": 30 },
  "keep_segments": [
    {
      "id": "k1",
      "start_sec": 1.2,
      "end_sec": 8.6,
      "text": "今天我们聊一下...",
      "reason": "开场白"
    }
  ],
  "subtitles": [
    {
      "start_sec": 0.0,
      "end_sec": 2.4,
      "text": "今天我们聊一下自动剪辑",
      "highlight": "自动剪辑"
    }
  ],
  "broll_slots": [
    {
      "id": "b1",
      "timeline_start_sec": 2.5,
      "duration_sec": 3.0,
      "query": "coding terminal screen typing",
      "media_type": "video",
      "transition": "叠化",
      "selected": {
        "source": "pexels",
        "asset_id": "123456",
        "title": "Developer coding on laptop",
        "download_url": "https://...",
        "preview_url": "https://...",
        "local_path": "",
        "license": "Pexels License",
        "author": "Jane Doe"
      },
      "candidates": []
    }
  ],
  "sfx_slots": [
    {
      "id": "s1",
      "timeline_start_sec": 2.4,
      "duration_sec": 0.6,
      "query": "whoosh transition",
      "volume": 0.6,
      "selected": {
        "source": "freesound",
        "asset_id": "998877",
        "title": "Soft Whoosh",
        "download_url": "https://...",
        "local_path": "",
        "license": "CC0",
        "author": "SoundArtist"
      },
      "candidates": []
    }
  ],
  "bgm": {
    "query": "lofi chill corporate minimal",
    "volume": 0.14,
    "fade_in_sec": 1.0,
    "fade_out_sec": 2.0,
    "selected": null,
    "candidates": []
  }
}
```

## Timeline Coordinate Rules

1. `keep_segments` uses **source video seconds** (`start_sec`, `end_sec`).
2. `subtitles`, `broll_slots`, `sfx_slots`, and `bgm` use **post-cut timeline seconds** (`timeline_start_sec`), where `keep_segments` are concatenated back-to-back starting at `0.0`.
3. `analyze_media.py` outputs `source_to_timeline` mapping and `transcript.json` so the agent can convert transcript timestamps into post-cut timeline positions accurately.
4. Before Stage 2 runs, `fetch_assets.py materialize` downloads every approved `selected` remote asset into local cache and fills `local_path` (plus writes `ATTRIBUTIONS.md`).
