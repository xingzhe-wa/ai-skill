"""Search local and royalty-free online assets (Pexels, Pixabay, Freesound) and materialize approved selections."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    classify_media_extension,
    ensure_dir,
    expand_path,
    load_config,
    read_json,
    write_json,
)


def _tokenize(text: str) -> set[str]:
    return {tok for tok in re.split(r"[^a-zA-Z0-9\u4e00-\u9fff]+", text.lower()) if tok}


def _desired_local_kind(media_type: str) -> str:
    if media_type in ("sfx", "bgm", "audio"):
        return "audio"
    return media_type


def search_local_directories(
    query: str,
    media_type: str,
    dirs: list[Path],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Rank matching files in local asset directories by keyword token overlap."""
    q_tokens = _tokenize(query)
    wanted_kind = _desired_local_kind(media_type)
    scored: list[tuple[int, dict[str, Any]]] = []
    seen_paths: set[str] = set()

    for root in dirs:
        if not root.is_dir():
            continue
        for item in root.rglob("*"):
            if not item.is_file() or item.name.startswith("."):
                continue
            resolved = str(item.resolve())
            if resolved in seen_paths:
                continue
            kind = classify_media_extension(item)
            if kind != wanted_kind:
                continue
            seen_paths.add(resolved)

            searchable = f"{item.stem} {' '.join(item.parts[-3:])}"
            tokens = _tokenize(searchable)
            overlap = len(q_tokens & tokens)
            if q_tokens and overlap == 0:
                continue
            scored.append((
                overlap,
                {
                    "source": "local",
                    "asset_id": item.stem,
                    "title": item.name,
                    "media_type": media_type,
                    "download_url": "",
                    "preview_url": "",
                    "local_path": resolved,
                    "license": "User/Local Library",
                    "author": "local",
                    "score": overlap,
                },
            ))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["title"]))
    return [item for _, item in scored[:limit]]


def _search_pexels(
    client: httpx.Client,
    api_key: str,
    query: str,
    media_type: str,
    limit: int,
) -> list[dict[str, Any]]:
    if media_type not in ("video", "image"):
        return []
    headers = {"Authorization": api_key}
    if media_type == "video":
        resp = client.get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": limit},
            headers=headers,
        )
        resp.raise_for_status()
        items = []
        for vid in resp.json().get("videos", []):
            files = sorted(
                (f for f in vid.get("video_files", []) if f.get("file_type") == "video/mp4"),
                key=lambda f: abs((f.get("height") or 0) - 1080),
            )
            if not files:
                continue
            items.append({
                "source": "pexels",
                "asset_id": str(vid["id"]),
                "title": f"Pexels Video {vid['id']}",
                "media_type": "video",
                "duration_sec": float(vid.get("duration") or 0.0),
                "download_url": files[0]["link"],
                "preview_url": vid.get("image") or vid.get("url", ""),
                "local_path": "",
                "license": "Pexels License",
                "author": (vid.get("user") or {}).get("name", "Pexels Creator"),
            })
        return items[:limit]

    resp = client.get(
        "https://api.pexels.com/v1/search",
        params={"query": query, "per_page": limit},
        headers=headers,
    )
    resp.raise_for_status()
    return [
        {
            "source": "pexels",
            "asset_id": str(photo["id"]),
            "title": photo.get("alt") or f"Pexels Photo {photo['id']}",
            "media_type": "image",
            "download_url": (photo.get("src") or {}).get("large2x") or (photo.get("src") or {}).get("original", ""),
            "preview_url": (photo.get("src") or {}).get("medium") or photo.get("url", ""),
            "local_path": "",
            "license": "Pexels License",
            "author": photo.get("photographer", "Pexels Creator"),
        }
        for photo in resp.json().get("photos", [])[:limit]
    ]


def _search_pixabay(
    client: httpx.Client,
    api_key: str,
    query: str,
    media_type: str,
    limit: int,
) -> list[dict[str, Any]]:
    if media_type not in ("video", "image"):
        return []
    per_page = max(3, min(limit, 20))
    if media_type == "video":
        resp = client.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": query, "per_page": per_page},
        )
        resp.raise_for_status()
        results = []
        for hit in resp.json().get("hits", [])[:limit]:
            videos = hit.get("videos") or {}
            chosen = videos.get("medium") or videos.get("large") or videos.get("small") or {}
            if not chosen.get("url"):
                continue
            results.append({
                "source": "pixabay",
                "asset_id": str(hit["id"]),
                "title": hit.get("tags") or f"Pixabay Video {hit['id']}",
                "media_type": "video",
                "duration_sec": float(hit.get("duration") or 0.0),
                "download_url": chosen["url"],
                "preview_url": hit.get("pageURL", ""),
                "local_path": "",
                "license": "Pixabay Content License",
                "author": hit.get("user", "Pixabay Creator"),
            })
        return results

    resp = client.get(
        "https://pixabay.com/api/",
        params={"key": api_key, "q": query, "per_page": per_page},
    )
    resp.raise_for_status()
    return [
        {
            "source": "pixabay",
            "asset_id": str(hit["id"]),
            "title": hit.get("tags") or f"Pixabay Image {hit['id']}",
            "media_type": "image",
            "download_url": hit.get("largeImageURL") or hit.get("webformatURL", ""),
            "preview_url": hit.get("previewURL") or hit.get("pageURL", ""),
            "local_path": "",
            "license": "Pixabay Content License",
            "author": hit.get("user", "Pixabay Creator"),
        }
        for hit in resp.json().get("hits", [])[:limit]
    ]


def _search_freesound(
    client: httpx.Client,
    api_key: str,
    query: str,
    media_type: str,
    limit: int,
) -> list[dict[str, Any]]:
    if media_type not in ("sfx", "bgm", "audio"):
        return []
    resp = client.get(
        "https://freesound.org/apiv2/search/text/",
        params={
            "query": query,
            "page_size": limit,
            "fields": "id,name,duration,license,username,previews,url",
        },
        headers={"Authorization": f"Token {api_key}"},
    )
    resp.raise_for_status()
    results = []
    for item in resp.json().get("results", [])[:limit]:
        previews = item.get("previews") or {}
        dl_url = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3") or ""
        if not dl_url:
            continue
        results.append({
            "source": "freesound",
            "asset_id": str(item["id"]),
            "title": item.get("name", f"Freesound {item['id']}"),
            "media_type": media_type,
            "duration_sec": float(item.get("duration") or 0.0),
            "download_url": dl_url,
            "preview_url": item.get("url", dl_url),
            "local_path": "",
            "license": item.get("license", "Creative Commons"),
            "author": item.get("username", "Freesound User"),
        })
    return results


def search_assets_command(args: argparse.Namespace) -> dict[str, Any]:
    """Run multi-provider search across local library and configured online APIs."""
    cfg = load_config(args.config)
    api_keys = cfg["api_keys"]
    cache_dir = expand_path(cfg["paths"]["cache_dir"])

    local_dirs: list[Path] = []
    if args.assets_dir:
        local_dirs.append(Path(args.assets_dir).resolve())
    for raw_dir in cfg["paths"].get("local_library_dirs", []):
        local_dirs.append(expand_path(raw_dir))
    local_dirs.append(cache_dir / "downloads")

    queries_payload = read_json(args.queries_file)
    queries = queries_payload if isinstance(queries_payload, list) else queries_payload.get("queries", [])

    providers_status = {
        "local": "enabled",
        "pexels": "enabled" if api_keys.get("pexels") else "skipped_no_key",
        "pixabay": "enabled" if api_keys.get("pixabay") else "skipped_no_key",
        "freesound": "enabled" if api_keys.get("freesound") else "skipped_no_key",
    }

    slot_results: dict[str, Any] = {}
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for req in queries:
            slot_id = req["slot_id"]
            query = str(req["query"]).strip()
            media_type = str(req.get("media_type", "video"))
            limit = int(req.get("limit", 5))
            candidates = search_local_directories(query, media_type, local_dirs, limit=limit)

            errors: list[str] = []
            provider_calls = [
                ("pexels", api_keys.get("pexels", ""), _search_pexels),
                ("pixabay", api_keys.get("pixabay", ""), _search_pixabay),
                ("freesound", api_keys.get("freesound", ""), _search_freesound),
            ]
            for name, key, fn in provider_calls:
                if not key:
                    continue
                try:
                    candidates.extend(fn(client, key, query, media_type, limit))
                except httpx.HTTPError as exc:
                    errors.append(f"{name}: {exc}")

            slot_results[slot_id] = {
                "query": query,
                "media_type": media_type,
                "candidates": candidates,
                "errors": errors,
            }

    output = {"providers_status": providers_status, "results": slot_results}
    write_json(args.out, output)
    return output


def _infer_extension(url: str, media_type: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in {".mp4", ".mov", ".jpg", ".jpeg", ".png", ".webp", ".mp3", ".wav", ".ogg"}:
        return suffix
    if media_type in ("sfx", "bgm", "audio"):
        return ".mp3"
    if media_type == "image":
        return ".jpg"
    return ".mp4"


def _download_asset(client: httpx.Client, asset: dict[str, Any], downloads_root: Path) -> Path:
    source = str(asset.get("source", "remote"))
    asset_id = re.sub(r"[^a-zA-Z0-9_-]", "_", str(asset.get("asset_id") or "item"))
    url = str(asset["download_url"])
    ext = _infer_extension(url, str(asset.get("media_type", "video")))
    target = ensure_dir(downloads_root / source) / f"{asset_id}{ext}"
    if target.is_file() and target.stat().st_size > 0:
        return target

    tmp_path = target.with_suffix(target.suffix + ".part")
    with client.stream("GET", url) as resp:
        resp.raise_for_status()
        with tmp_path.open("wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=65536):
                fh.write(chunk)
    os.replace(tmp_path, target)
    return target


def materialize_command(args: argparse.Namespace) -> dict[str, Any]:
    """Download approved remote selections into local cache and write ATTRIBUTIONS.md."""
    cfg = load_config(args.config)
    cache_dir = expand_path(cfg["paths"]["cache_dir"])
    downloads_root = ensure_dir(cache_dir / "downloads")
    plan = read_json(args.plan)

    attributions: list[dict[str, str]] = []
    slots: list[tuple[str, dict[str, Any] | None]] = []
    for b in plan.get("broll_slots", []):
        slots.append((b.get("media_type", "video"), b.get("selected")))
    for s in plan.get("sfx_slots", []):
        slots.append(("sfx", s.get("selected")))
    if isinstance(plan.get("bgm"), dict):
        slots.append(("bgm", plan["bgm"].get("selected")))

    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for fallback_kind, selected in slots:
            if not isinstance(selected, dict):
                continue
            local_raw = str(selected.get("local_path", "")).strip()
            if local_raw and expand_path(local_raw).is_file():
                selected["local_path"] = str(expand_path(local_raw).resolve())
            elif selected.get("download_url"):
                selected.setdefault("media_type", fallback_kind)
                cached = _download_asset(client, selected, downloads_root)
                selected["local_path"] = str(cached.resolve())

            attributions.append({
                "title": str(selected.get("title", "Untitled")),
                "source": str(selected.get("source", "unknown")),
                "author": str(selected.get("author", "unknown")),
                "license": str(selected.get("license", "Check source terms")),
                "url": str(selected.get("preview_url") or selected.get("download_url") or selected.get("local_path", "")),
            })

    write_json(args.out_plan, plan)
    if args.attributions:
        lines = ["# Asset Attributions", ""]
        if not attributions:
            lines.append("No external assets used.")
        else:
            for item in attributions:
                lines.append(
                    f"- **{item['title']}** — {item['author']} ({item['source']}, {item['license']}) {item['url']}"
                )
        attr_path = Path(args.attributions)
        ensure_dir(attr_path.parent)
        attr_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Search and materialize open-source/royalty-free editing assets.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search local library and configured online APIs")
    p_search.add_argument("--queries-file", required=True, help="JSON file of asset queries")
    p_search.add_argument("--assets-dir", default="", help="Optional user local asset directory")
    p_search.add_argument("--out", required=True, help="Output search results JSON")
    p_search.add_argument("--config", default=None, help="Optional config JSON path")

    p_mat = sub.add_parser("materialize", help="Download selected remote assets in edit_plan.json")
    p_mat.add_argument("--plan", required=True, help="Approved edit_plan.json")
    p_mat.add_argument("--out-plan", required=True, help="Resolved edit_plan.json with local paths")
    p_mat.add_argument("--attributions", default="", help="Optional ATTRIBUTIONS.md output path")
    p_mat.add_argument("--config", default=None, help="Optional config JSON path")

    args = parser.parse_args()
    if args.command == "search":
        res = search_assets_command(args)
        print(f"Search complete for {len(res['results'])} slots. Providers: {res['providers_status']}")
    else:
        materialize_command(args)
        print(f"Materialized approved assets -> {args.out_plan}")


if __name__ == "__main__":
    main()
