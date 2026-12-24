#!/usr/bin/env python3
"""Antigravity Stop Hook: 检查方案拍板阶段是否遗漏调用 ask_question。"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

ASK_TOOL_NAMES = {"ask_question", "AskUserQuestion", "AskQuestion"}
FAILED_STATUSES = {"ERROR", "FAILED", "CANCELLED"}
STOP_BLOCK_MARKER = "Stop hook blocked termination:"
HYDRATABLE_TYPES = {"PLANNER_RESPONSE", "SYSTEM_MESSAGE"}

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_BLOCKQUOTE_LINE_RE = re.compile(r"(?m)^\s*>.*$")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_QUOTED_REF_RE = re.compile(
    r"(?:修复|解决|修改|优化|移除|去掉|替换|针对|审计|排查|写了|原|旧)[^\n]{0,20}[「\"『](?:[^」\"』\n]{1,40})[」\"』]"
)

_DANGLING_COLON_CUE_RE = re.compile(
    r"(?:请你|请您|请先|请直接|请在|请帮|请确认|请选择|请拍板|请决定|拍板|点选|选项卡片|问题卡片|"
    r"下方(?:选项|卡片|问题|选择)|决定如何|倾向于|接下来的?行动|下一步(?:行动|如何|怎么))"
)

# 轻量门禁：只拦「口头承诺给选项却没调 ask_question」和「纯文本多选题」，放行正常的简单二元确认
PROMPTING_CHOICE_RE = re.compile(
    r"(?:请(?:你|您|先|再)?(?:在下方|点击)?(?:对[^\n]{0,20})?(?:拍板|选择)(?:以下|下面|这\s*\d+\s*[个项件]|如下|接下来[^\n]{0,12}|下一步[^\n]{0,12}|[^\n]{0,20}(?:拍板|决定|行动|方案|[：:]))|"
    r"请(?:你|您|先|再)?确认(?:以下|下面|这\s*\d+\s*[个项件]|如下|下一步[^\n]{0,16}|接下来[^\n]{0,16}|(?:如何|怎么)(?:处理|推进|配置|操作)[^\n]{0,16}|哪[个种项][^\n]{0,16})[：:]|"
    r"(?:以下|下面)\s*\d+\s*[个项]\s*(?:关键)?(?:决策|问题|方案|分支).{0,16}(?:拍板|确认|选择)|"
    r"在下方(?:选项卡片|问题卡片|选择)|"
    r"下方\s*\d+\s*个(?:问题|选项|细节)|"
    r"待拍板的?\s*\d+\s*(?:个|项)(?:问题|细节|分叉|决策)|"
    r"你可以(?:直接)?(?:这样)?回复(?:拍板|选择)|"
    r"(?:下面|接下来)(?:按决策树|先|开始)[^\n]{0,28}(?:grill-me|grilling|逐一对齐|对齐细节)|"
    r"❓\s*\*{0,2}Q\d+\b|"
    r"(?:你|您)?(?:更)?倾向于[：:]|"
    r"(?:下一步|接下来)[^\n]{0,12}(?:可|请)?(?:直接)?决定(?:如何|怎么)(?:推进|处理|走)[：:]|"
    r"(?:(?:选|走)\s*[A-Za-z1-9]\s*(?:还是|或)\s*(?:选|走)?\s*[A-Za-z1-9]|你看走哪个方案|走哪个方案|(?:看|确认|需要)要?我[^\n]{1,40}还是[^\n]{1,40})[？?]|"
    r"Which option do you prefer[^\n]{0,60}\?)"
)


def _strip_non_prompt_refs(text: str) -> str:
    """剥离围栏代码块、Markdown 引用块、行内代码与历史/审计元述引用，降低误报。"""
    cleaned = _CODE_FENCE_RE.sub(" ", text)
    cleaned = _BLOCKQUOTE_LINE_RE.sub(" ", cleaned)
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    cleaned = _QUOTED_REF_RE.sub(" ", cleaned)
    return cleaned


def _has_dangling_prompt_colon(raw_text: str) -> bool:
    """结构化检测：检查原始回复末行是否以交互性悬空冒号结尾。"""
    last_line = ""
    for line in reversed(raw_text.splitlines()):
        stripped = line.strip()
        if stripped:
            last_line = stripped
            break

    if not last_line:
        return False
    if last_line.startswith(("```", ">", "|", "#")):
        return False

    normalized = last_line.strip("*_ \t")
    if not normalized.endswith(("：", ":")):
        return False

    cleaned_line = _INLINE_CODE_RE.sub(" ", normalized)
    cleaned_line = _QUOTED_REF_RE.sub(" ", cleaned_line)
    return bool(_DANGLING_COLON_CUE_RE.search(cleaned_line))


def _load_turn_records(transcript_path: str) -> list[dict[str, Any]]:
    path = Path(transcript_path)
    if not path.is_file():
        return []

    indexed_records: list[tuple[int, dict[str, Any]]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, raw_line in enumerate(fh):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    indexed_records.append((line_no, json.loads(line)))
                except ValueError:
                    continue
    except OSError:
        return []

    # 只看最后一个 USER_INPUT 之后的本轮记录
    last_user_pos = -1
    for pos, (_, rec) in enumerate(indexed_records):
        if rec.get("type") == "USER_INPUT":
            last_user_pos = pos
    turn_pairs = indexed_records[last_user_pos + 1 :] if last_user_pos >= 0 else indexed_records

    # 若响应 content 被截断，优先按 0-based 行号从 transcript_full.jsonl 精确补全，
    # 行号未命中时再按 (step_index, type) 出现顺序兜底，防止重复 (step_index, type) 互相覆盖。
    full_path = path.with_name("transcript_full.jsonl")
    if full_path.is_file():
        needed_line_nos: dict[int, tuple[Any, Any]] = {}
        needed_keys: set[tuple[Any, Any]] = set()
        for line_no, rec in turn_pairs:
            rtype = rec.get("type")
            if rtype in HYDRATABLE_TYPES and "content" in (rec.get("truncated_fields") or []):
                key = (rec.get("step_index"), rtype)
                needed_line_nos[line_no] = key
                needed_keys.add(key)

        if needed_line_nos:
            full_by_line: dict[int, dict[str, Any]] = {}
            full_by_key_queue: dict[tuple[Any, Any], deque[dict[str, Any]]] = defaultdict(deque)
            try:
                with full_path.open("r", encoding="utf-8", errors="replace") as ff:
                    for line_no, raw_line in enumerate(ff):
                        line = raw_line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        obj_key = (obj.get("step_index"), obj.get("type"))
                        if line_no in needed_line_nos and obj_key == needed_line_nos[line_no]:
                            full_by_line[line_no] = obj
                        elif obj_key in needed_keys:
                            full_by_key_queue[obj_key].append(obj)
            except OSError:
                pass

            hydrated: list[dict[str, Any]] = []
            for line_no, rec in turn_pairs:
                if line_no in full_by_line:
                    hydrated.append(full_by_line[line_no])
                elif line_no in needed_line_nos:
                    key = needed_line_nos[line_no]
                    queue = full_by_key_queue.get(key)
                    hydrated.append(queue.popleft() if queue else rec)
                else:
                    hydrated.append(rec)
            return hydrated

    return [rec for _, rec in turn_pairs]


def evaluate_stop_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """返回 {} 表示允许停止；返回 {'decision': 'continue', 'reason': ...} 表示拦截并督促补调。"""
    reason = str(payload.get("terminationReason") or "")
    if reason and reason != "NO_TOOL_CALL":
        return {}

    transcript_path = str(payload.get("transcriptPath") or "").strip()
    if not transcript_path:
        return {}

    turn = _load_turn_records(transcript_path)
    if not turn:
        return {}

    called_ask = False
    last_content = ""
    saw_stop_block = False
    stop_block_pending = False

    for rec in turn:
        rtype = rec.get("type")
        if rtype == "SYSTEM_MESSAGE":
            if STOP_BLOCK_MARKER in str(rec.get("content") or ""):
                saw_stop_block = True
                stop_block_pending = True
            continue
        if rtype == "GENERIC" and called_ask:
            # 用户已答完前一次 ask_question 并进入后续执行阶段，重新开始检测本轮结尾
            called_ask = False
            last_content = ""
            stop_block_pending = False
            continue
        if rtype != "PLANNER_RESPONSE":
            continue
        rec_status = str(rec.get("status") or "").upper()
        if rec_status not in FAILED_STATUSES:
            for tc in rec.get("tool_calls") or []:
                if isinstance(tc, dict) and tc.get("name") in ASK_TOOL_NAMES:
                    called_ask = True
        last_content = str(rec.get("content") or "")

    # 同一子回合已被 Stop Hook 拦截过仍未调 ask_question，或无记录可证的外部 continuationActive：放行防死循环
    if payload.get("continuationActive") and (stop_block_pending or not saw_stop_block):
        return {}

    if called_ask or not last_content.strip():
        return {}

    window = _strip_non_prompt_refs(last_content[-3000:])
    if _has_dangling_prompt_colon(last_content) or PROMPTING_CHOICE_RE.search(window):
        return {
            "decision": "continue",
            "reason": (
                "【防漏检门禁】检测到你在本轮回复中引导用户做拍板/选择（如“请拍板/请选择以下问题”），"
                "但本轮未调用 ask_question 工具。请立即调用 ask_question 给出具体可点击选项，不要只发纯文本。"
            ),
        }
    return {}


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        print("{}")
        return 0

    result = evaluate_stop_payload(payload if isinstance(payload, dict) else {})
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
