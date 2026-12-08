#!/usr/bin/env python3
"""月度 OKR 幂等校验（Step 0，先于四源采集执行）。

一次 API 调用拉取 ONES Wiki「吴安 > OKR」目录树（含各页 CreatedTime / updated_time），
将目标月页面的**创建时间**与当前日期按年月日比较，偏移量（天数）≤ 阈值即判定
「就近已生成」，整个 monthly-okr 流程直接结束，不再采集、生成或写入。

退出码：0 = SKIP（幂等命中，跳过生成）；1 = PROCEED（需走完整生成流程）；2 = 出错。
"""
import argparse
import datetime
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ones_wiki_okr as m  # noqa: E402

EXIT_SKIP = 0
EXIT_PROCEED = 1
EXIT_ERROR = 2


def _page_date(ts) -> datetime.date | None:
    """秒级时间戳 → 东八区日期；字段缺失或非法返回 None。"""
    if not isinstance(ts, (int, float)) or ts <= 0:
        return None
    return datetime.datetime.fromtimestamp(ts, m.TZ).date()


def main() -> int:
    ap = argparse.ArgumentParser(description="月度 OKR 幂等校验：目标月页面创建日期距今 ≤ 阈值天则跳过生成")
    ap.add_argument("--month", default=datetime.datetime.now(m.TZ).strftime("%Y-%m"),
                    help="目标月 YYYY-MM（默认当前月）")
    ap.add_argument("--threshold", type=int, default=2, help="创建日期偏移天数阈值（默认 2）")
    args = ap.parse_args()

    year, month = (int(x) for x in args.month.split("-"))
    title = f"{year}-{month:02d}月OKR"

    try:
        tok = m._load_ro_token()
        data = m._http_json(
            "GET", f"/wiki/api/wiki/team/{m.TEAM_UUID}/space/{m.SPACE_UUID}/pages", m._headers(tok))
    except Exception as e:  # noqa: BLE001 - 校验失败不应中断流程判断，交由调用方决定
        print(f"ERROR: ONES 读取失败：{e}", file=sys.stderr)
        return EXIT_ERROR

    kids = [p for p in (data.get("pages") or []) if p.get("parent_uuid") == m.OKR_PARENT_UUID]
    page = next((p for p in kids if str(p.get("title", "")).strip() == title), None)

    today = datetime.datetime.now(m.TZ).date()
    if page is None:
        print(f"PROCEED: {title} 页面不存在（现有 {len(kids)} 个月度页），需新建并走完整生成流程")
        return EXIT_PROCEED

    created = _page_date(page.get("CreatedTime") or page.get("created_time"))
    updated = _page_date(page.get("updated_time"))
    if created is None:
        print(f"ERROR: {title} 页面缺少创建时间字段", file=sys.stderr)
        return EXIT_ERROR

    offset = (today - created).days
    verdict = "SKIP" if 0 <= offset <= args.threshold else "PROCEED"
    reason = (
        f"创建于 {created.isoformat()}，距今 {offset} 天 ≤ 阈值 {args.threshold} 天，判定就近已生成，跳过采集与写入"
        if verdict == "SKIP"
        else f"创建于 {created.isoformat()}，距今 {offset} 天 > 阈值 {args.threshold} 天，需走完整生成流程"
    )
    print(f"{verdict}: {title}（uuid={page['uuid']}，v{page.get('version', '?')}，更新日 {updated.isoformat() if updated else '?'}）→ {reason}")
    print(json.dumps({
        "month": args.month, "page": title, "uuid": page["uuid"],
        "created": created.isoformat(), "updated": updated.isoformat() if updated else None,
        "offset_days": offset, "threshold": args.threshold, "verdict": verdict,
    }, ensure_ascii=False))
    return EXIT_SKIP if verdict == "SKIP" else EXIT_PROCEED


if __name__ == "__main__":
    sys.exit(main())
