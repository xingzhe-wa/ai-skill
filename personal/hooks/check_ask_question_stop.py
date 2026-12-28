#!/usr/bin/env python3
"""Antigravity Stop Hook: 检查方案拍板阶段是否遗漏调用 ask_question。"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ASK_TOOL_NAMES = {"ask_question", "AskUserQuestion", "AskQuestion"}
FAILED_STATUSES = {"ERROR", "FAILED", "CANCELLED", "CANCELED"}
HYDRATABLE_TYPES = {"PLANNER_RESPONSE", "SYSTEM_MESSAGE"}

_STOP_BLOCK_MSG_RE = re.compile(r"(?:^|(?:^|\n)<SYSTEM_MESSAGE>\n)\s*Stop hook blocked termination:")

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_BLOCKQUOTE_LINE_RE = re.compile(r"(?m)^\s*>.*$")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_QUOTED_REF_RE = re.compile(
    r"(?:修复|解决|修改|优化|移除|去掉|替换|针对|审计|排查|写了|写着|提到|出现|包含|提示|示例|比如|例如|文案|字样|原|旧)"
    r"[^\n]{0,20}[「\"『](?:[^」\"』\n]{1,40})[」\"』]"
)

# 不变量 1（纯结构悬空冒号）：仅豁免已知纯被动短标签、缩进代码块、Markdown emoji、前缀标签及 URL/时间戳
_PASSIVE_COLON_LABEL_RE = re.compile(
    r"^(?:修改文件|变更文件|改动文件|涉及文件|影响文件|执行结果|运行结果|输出如下|结果如下|"
    r"(?:排查结论|结论|结果|清单|详情|列表|说明|日志|配置|改动|异常堆栈)如下|"
    r"参考链接|相关链接|详情如下|日志如下|命令如下|示例|说明|备注|注意|总结|结论)[：:]$"
)
_NON_DANGLING_COLON_RE = re.compile(r"(?:\S+://\S+|\d{1,2}:\d{2}(?::\d{2})?[:：]?|:[a-z0-9_+-]{2,40}:)$")
_LOG_PREFIX_COLON_RE = re.compile(r"^(?:Error|Warning|Exception|Traceback):", re.I)
_LIST_ITEM_PREFIX_RE = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)")

# 不变量 2（多编号问句 & 显式待拍板区段，含 FAQ 自问自答过滤与否定/现状元述过滤）
_NUMBERED_Q_LINE_RE = re.compile(r"^\s*[1-9][.)]\s+[^\n]{4,240}[？?](?:[^\n]{0,100})?$")
_FAQ_Q_PREFIX_RE = re.compile(r"^\s*[1-9][.)]\s*(?:\*{0,2})?(?:为什么|为何|怎么会|为啥)")
_FAQ_ANSWER_LINE_RE = re.compile(r"^\s*(?:因为|原因[：:]?|答[：:]|解答[：:]|结论[：:]|A[：:])")
_EXPLICIT_DECISION_BLOCK_RE = re.compile(
    r"(?m)(?:^\s*(?:#{1,6}\s+|\*{2})?等你拍板的事项|"
    r"(?:^|[。！？\n]\s*)(?:\*{0,2})?(?:目前有[^\n]{0,16}需要(?:你|您)?拍板|(?:所以)?有[两二三四五\d]+条路[^\n]{0,12}选|你?选哪个[？?]))"
)
_USER_DECISION_CUE_RE = re.compile(
    r"(?:请|需要|等|待)(?:你|您)(?:先|来|帮忙?)?(?:拍板|拍定|敲定|定夺|选择|决策|做什么决定)"
)
_USER_DECISION_META_PREFIX_RE = re.compile(
    r"(?:拦截|检测|识别|匹配|过滤|包含|含|例如|比如|无需|不用再?|不需要|不必|不再需要|此前|还有|仍有|尚有|存在)"
    r"[^\n]{0,20}(?:请|需要|等|待)?(?:你|您)"
)
_STRUCTURAL_LIST_LINE_RE = re.compile(r"(?m)^\s*(?:[1-9][.)]|[-*])\s+")

# 不变量 3（轻量门禁）：只拦「口头承诺给选项却没调 ask_question」和「纯文本多选题」，放行正常的简单二元确认
PROMPTING_CHOICE_RE = re.compile(
    r"(?:请(?:你|您|先|再)?(?:在下方|点击)?(?:对[^\n]{0,20})?(?:拍板|选择)(?:以下|下面|这\s*\d+\s*[个项件]|如下|接下来[^\n]{0,12}|下一步[^\n]{0,12}|[^\n]{0,20}(?:拍板|决定|行动|方案|[：:]))|"
    r"请(?:你|您|先)?拍板\s*\*{0,2}[A-Za-z]\d+|"
    r"请(?:你|您|先|再)?确认(?:(?:以下|下面|这\s*\d+\s*[个项件]|如下|下一步[^\n]{0,16}|接下来[^\n]{0,16}|(?:如何|怎么)(?:处理|推进|配置|操作)[^\n]{0,16}|哪[个种项][^\n]{0,16})|(?:你|您)?(?:希望|想|是否要)(?:我)?[^\n]{0,24})[：:]|"
    r"(?:以下|下面)\s*\d+\s*[个项]\s*(?:关键)?(?:决策|问题|方案|分支)[^已\n]{0,16}(?:拍板|(?<!已)确认|选择)|"
    r"在下方(?:选项卡片|问题卡片|选择)|"
    r"下方\s*\d+\s*个(?:问题|选项|细节)|"
    r"待拍板的?\s*\d+\s*(?:个|项)(?:问题|细节|分叉|决策)|"
    r"你可以(?:直接)?(?:这样)?回复(?:拍板|选择)|"
    r"(?:下面|接下来)(?:按决策树|先|开始)[^\n]{0,28}(?:grill-me|grilling|逐一对齐|对齐细节)|"
    r"❓\s*\*{0,2}Q\d+\b|"
    r"(?:你|您)?(?:更)?倾向于[：:]|"
    r"(?:下一步|接下来)[^\n]{0,12}(?:可|请)?(?:直接)?决定(?:如何|怎么)(?:推进|处理|走)[：:]|"
    r"(?:(?:选|走|用)\s*\*{0,2}#?[A-Za-z1-9]\b[^\n]{0,40}(?:还是|或)\s*(?:选|走|用)?\s*\*{0,2}#?[A-Za-z1-9]\b[^\n]{0,35}|"
    r"你看走哪个方案|走哪个方案|"
    r"(?:(?:你|您)(?:看是|打算|准备|是准备|想要?|更倾向)|(?:看|确认|需要)要?我)[^\n]{1,75}还是[^\n]{1,75})[？?]|"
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
    """不变量 1：纯结构检测原始回复末行是否以非被动悬空冒号结尾（不依赖动词白名单）。"""
    raw_last_line = ""
    for line in reversed(raw_text.splitlines()):
        if line.strip():
            raw_last_line = line
            break

    if not raw_last_line:
        return False
    # 豁免 4 空格或 Tab 缩进的代码块 / YAML
    if raw_last_line.startswith(("    ", "\t")):
        return False

    last_line = raw_last_line.strip()
    if last_line.startswith(("```", ">", "|", "#")) or _LIST_ITEM_PREFIX_RE.match(last_line):
        return False

    normalized = last_line.strip("*_ \t")
    if (
        not normalized.endswith(("：", ":"))
        or _NON_DANGLING_COLON_RE.search(normalized)
        or _LOG_PREFIX_COLON_RE.match(normalized)
    ):
        return False

    cleaned_line = _INLINE_CODE_RE.sub(" ", normalized)
    cleaned_line = _QUOTED_REF_RE.sub(" ", cleaned_line)
    last_clause = re.split(r"[。！？!?；;，,\n]", cleaned_line)[-1].strip()
    if len(last_clause) < 4 or _PASSIVE_COLON_LABEL_RE.match(last_clause):
        return False
    return True


def _count_decision_numbered_questions(tail: str) -> int:
    """统计编号多问句数量，过滤「为什么/为何…」与下方紧跟「因为/答：…」的 FAQ 自问自答。"""
    lines = tail.splitlines()
    count = 0
    for idx, line in enumerate(lines):
        if not _NUMBERED_Q_LINE_RE.match(line):
            continue
        if _FAQ_Q_PREFIX_RE.match(line):
            continue
        next_non_empty = ""
        for j in range(idx + 1, len(lines)):
            candidate = lines[j].strip()
            if candidate:
                next_non_empty = candidate
                break
        if next_non_empty and _FAQ_ANSWER_LINE_RE.match(next_non_empty):
            continue
        count += 1
    return count


def _has_multi_decision_structure(window: str) -> bool:
    """不变量 2：多编号问句或显式待拍板列表/抉择结构。"""
    tail = window[-1500:]
    if _count_decision_numbered_questions(tail) >= 2:
        return True
    if _EXPLICIT_DECISION_BLOCK_RE.search(tail):
        return True
    for m in _USER_DECISION_CUE_RE.finditer(tail):
        clause_start = max((tail.rfind(sep, 0, m.start()) for sep in ("。", "！", "？", "!", "?", "；", ";", "\n")), default=-1) + 1
        clause_prefix = tail[clause_start : m.end()]
        if _USER_DECISION_META_PREFIX_RE.search(clause_prefix):
            continue
        after = tail[m.start() :]
        if len(_STRUCTURAL_LIST_LINE_RE.findall(after)) >= 2:
            return True
        if after.splitlines()[-1].strip("*_ \t").endswith(("？", "?")) and len(after) <= 160:
            return True
    return False


def _load_turn_records(transcript_path: str) -> list[dict[str, Any]]:
    path = Path(transcript_path)
    if not path.is_file():
        return []

    indexed_records: list[tuple[int, int, dict[str, Any]]] = []
    compact_occ_counts: dict[tuple[Any, Any], int] = defaultdict(int)
    compact_total_lines = 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, raw_line in enumerate(fh):
                compact_total_lines += 1
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                key = (rec.get("step_index"), rec.get("type"))
                occ_idx = compact_occ_counts[key]
                compact_occ_counts[key] += 1
                indexed_records.append((line_no, occ_idx, rec))
    except OSError:
        return []

    # 只看最后一个 USER_INPUT 之后的本轮记录
    last_user_pos = -1
    for pos, (_, _, rec) in enumerate(indexed_records):
        if rec.get("type") == "USER_INPUT":
            last_user_pos = pos
    turn_items = indexed_records[last_user_pos + 1 :] if last_user_pos >= 0 else indexed_records

    # 若响应 content 被截断，优先在总行数对齐时按 0-based 行号补全；
    # 存在行偏移时按全局 (step_index, type, 出现序) 精准回填，避免重复 (step_index, type) 串行覆盖。
    full_path = path.with_name("transcript_full.jsonl")
    if full_path.is_file():
        needed_keys: set[tuple[Any, Any]] = set()
        needs_hydration = False
        for _, _, rec in turn_items:
            rtype = rec.get("type")
            if rtype in HYDRATABLE_TYPES and "content" in (rec.get("truncated_fields") or []):
                needs_hydration = True
                needed_keys.add((rec.get("step_index"), rtype))

        if needs_hydration:
            full_by_line: dict[int, tuple[tuple[Any, Any], dict[str, Any]]] = {}
            full_by_occ: dict[tuple[tuple[Any, Any], int], dict[str, Any]] = {}
            full_by_key_list: dict[tuple[Any, Any], list[dict[str, Any]]] = defaultdict(list)
            full_occ_counts: dict[tuple[Any, Any], int] = defaultdict(int)
            full_total_lines = 0
            try:
                with full_path.open("r", encoding="utf-8", errors="replace") as ff:
                    for line_no, raw_line in enumerate(ff):
                        full_total_lines += 1
                        line = raw_line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        obj_key = (obj.get("step_index"), obj.get("type"))
                        occ_idx = full_occ_counts[obj_key]
                        full_occ_counts[obj_key] += 1
                        if obj_key in needed_keys:
                            full_by_line[line_no] = (obj_key, obj)
                            full_by_occ[(obj_key, occ_idx)] = obj
                            full_by_key_list[obj_key].append(obj)
            except OSError:
                pass

            lines_aligned = compact_total_lines == full_total_lines
            hydrated: list[dict[str, Any]] = []
            for line_no, occ_idx, rec in turn_items:
                rtype = rec.get("type")
                if rtype in HYDRATABLE_TYPES and "content" in (rec.get("truncated_fields") or []):
                    key = (rec.get("step_index"), rtype)
                    if lines_aligned and line_no in full_by_line and full_by_line[line_no][0] == key:
                        hydrated.append(full_by_line[line_no][1])
                    elif (key, occ_idx) in full_by_occ:
                        hydrated.append(full_by_occ[(key, occ_idx)])
                    else:
                        candidates = full_by_key_list.get(key) or []
                        rec_content = str(rec.get("content") or "")
                        prefix = rec_content[:30]
                        best = max(
                            (c for c in candidates if not prefix or str(c.get("content") or "").startswith(prefix)),
                            key=lambda c: len(str(c.get("content") or "")),
                            default=None,
                        )
                        hydrated.append(best if best is not None else rec)
                else:
                    hydrated.append(rec)
            return hydrated

    return [rec for _, _, rec in turn_items]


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
            if _STOP_BLOCK_MSG_RE.search(str(rec.get("content") or "")):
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
    if (
        _has_dangling_prompt_colon(last_content)
        or _has_multi_decision_structure(window)
        or PROMPTING_CHOICE_RE.search(window)
    ):
        return {
            "decision": "continue",
            "reason": (
                "【防漏检门禁】检测到本轮回复存在待拍板/多分支选择或悬空交互冒号结尾，但未调用 ask_question 工具。"
                "请不要再重复或补充任何正文说明，直接以 0 字正文立即调用 ask_question 给出具体可点击选项（推荐项放首位并标 (Recommended)）。"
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
