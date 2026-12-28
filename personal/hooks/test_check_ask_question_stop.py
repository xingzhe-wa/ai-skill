import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_ask_question_stop as hook


class AskQuestionStopHookTest(unittest.TestCase):
    def _write_transcript(self, lines: list[dict]) -> str:
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            for item in lines:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        return path

    def test_blocks_when_prompting_decision_without_ask_question(self):
        tp = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "帮我看下方案"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "content": "方案已整理好，请先拍板下面两个问题后我再开工：\n1. 选 A 还是 B？",
                },
            ]
        )
        res = hook.evaluate_stop_payload(
            {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "transcriptPath": tp,
            }
        )
        self.assertEqual(res.get("decision"), "continue")
        self.assertIn("ask_question", res.get("reason", ""))

    def test_allows_when_ask_question_was_called(self):
        tp = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "帮我看下方案"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "tool_calls": [{"name": "ask_question"}],
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "content": "请先拍板下面两个问题：",
                },
            ]
        )
        res = hook.evaluate_stop_payload(
            {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "transcriptPath": tp,
            }
        )
        self.assertEqual(res, {})

    def test_blocks_when_prompting_decision_with_object_before_verb(self):
        tp = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "content": "请先对以下 3 个关键决策拍板后，我再动手实施：",
                },
            ]
        )
        res = hook.evaluate_stop_payload(
            {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "transcriptPath": tp,
            }
        )
        self.assertEqual(res.get("decision"), "continue")

    def test_allows_normal_final_summary_and_continuation_active(self):
        tp = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "写完汇报"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "content": "已完成实现，全部 6 项测试通过。",
                },
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload(
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                    "transcriptPath": tp,
                }
            ),
            {},
        )
        self.assertEqual(
            hook.evaluate_stop_payload(
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": True,
                    "transcriptPath": tp,
                }
            ),
            {},
        )

    def test_blocks_real_bypass_patterns_from_transcripts(self):
        bypass_samples = [
            "你可以直接这样回复拍板（举例）：\n- 1 选 A",
            "下面按决策树逐一 `grill-me` 对齐细节，我们先解决第一道硬件门槛。",
            "下面先请你拍板下一步怎么配：",
            "看完成本后，请你拍板下一步怎么走：",
            "请选择接下来的行动：",
            "请确认下一步行动：",
            "请确认下一步如何推进：",
            "请确认如何处理这批本地改动：",
            "目前有两种改法：A 直接删掉，B 保留兼容。选 A 还是选 B？",
            "有两个路线：1. 改服务端 2. 改前端。你看走哪个方案？",
            "接下来怎么推进？请选择：\n1) 方案一\n2) 方案二",
            "Option 1: keep it. Option 2: remove it. Which option do you prefer?",
            "❓ **Q1** - **选哪个方案**: A 还是 B？",
            "请你在下方拍板以下 2 个改造方案：\n- 方案 A\n- 方案 B\n\n" + ("影响文件：`path/to/some/long/module/file.py`\n" * 45),
        ]
        for text in bypass_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                res = hook.evaluate_stop_payload(
                    {
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": False,
                        "transcriptPath": tp,
                    }
                )
                self.assertEqual(res.get("decision"), "continue", f"missed: {text}")

    def test_blocks_second_decision_after_earlier_ask_question_was_answered(self):
        tp = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "/sharpen 接入"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "tool_calls": [{"name": "ask_question"}],
                },
                {"type": "GENERIC", "step_index": 3, "content": "A1: 选方案 A"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 4,
                    "content": "我先改好测通留在本地了，你看确认要我出 `.patch` 发你还是建分支推上去再跑一轮完整单测？",
                },
            ]
        )
        res = hook.evaluate_stop_payload(
            {
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "transcriptPath": tp,
            }
        )
        self.assertEqual(res.get("decision"), "continue")

    def test_allows_login_wait_and_passive_closing(self):
        allowed_samples = [
            "请你在浏览器面板完成登录 http://127.0.0.1:8080/sign-in 后回复我，我会接着查看。",
            "如有任何颜色或间距想微调，截个图给我马上改。",
            "已完成重构，修复了原提示文案「请确认是否继续」的歧义问题，单测全部通过。",
            "已解决之前卡在 `❓ Q1` 的同步问题，目前 audit 全部通过。",
            "需要我直接提交 + 推送 `origin/test` 并部署吗？",
            "预检已完成，发现 1 个警告。是否继续执行？",
            "请确认是否提交推送？",
            "All tests pass. Should I commit and push these changes now?",
        ]
        for text in allowed_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "帮我看下"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                self.assertEqual(
                    hook.evaluate_stop_payload(
                        {
                            "terminationReason": "NO_TOOL_CALL",
                            "continuationActive": False,
                            "transcriptPath": tp,
                        }
                    ),
                    {},
                )

    def test_blocks_when_ask_question_failed_and_does_not_overwrite_duplicate_step_index(self):
        # 1. ask_question 失败时不得豁免后续纯文本选项
        tp_err = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "status": "ERROR",
                    "tool_calls": [{"name": "ask_question"}],
                    "content": "",
                },
                {"type": "PLANNER_RESPONSE", "step_index": 3, "status": "DONE", "content": "请选择：\n1. A\n2. B"},
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp_err}).get("decision"),
            "continue",
        )

        # 2. 末条 PLANNER_RESPONSE 为空时不保留早先文本
        tp_stale = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                {"type": "PLANNER_RESPONSE", "step_index": 2, "content": "请拍板以下 2 个问题", "tool_calls": [{"name": "read_file"}]},
                {"type": "GENERIC", "step_index": 3, "content": "ok"},
                {"type": "PLANNER_RESPONSE", "step_index": 4, "content": ""},
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp_stale}),
            {},
        )

        # 3. 重复 step_index 补全时 GENERIC 不得覆盖 PLANNER_RESPONSE
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td) / "transcript.jsonl"
            fp = Path(td) / "transcript_full.jsonl"
            tp.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                        {"type": "PLANNER_RESPONSE", "step_index": 6, "content": "truncated", "truncated_fields": ["content"]},
                        {"type": "GENERIC", "step_index": 6, "content": "tool out"},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            fp.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                        {"type": "PLANNER_RESPONSE", "step_index": 6, "content": "请你在下方拍板以下 2 个方案：\n1. A\n2. B"},
                        {"type": "GENERIC", "step_index": 6, "content": "tool out"},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            res = hook.evaluate_stop_payload(
                {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": str(tp)}
            )
            self.assertEqual(res.get("decision"), "continue")

    def test_continuation_active_rearms_after_resolved_ask_question_and_prevents_loop(self):
        # 1. 上一次被 Stop Hook 拦截 -> 补调 ask_question -> GENERIC 回答 -> 后续新子回合再次吞掉 ask_question
        # 此时即使宿主传 continuationActive=True，也必须重新拦截
        tp_rearmed = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 243, "content": "继续推进 阶段 3 和 阶段 4"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 395,
                    "content": "阶段 3 已实现并验证通过。\n\n请选择接下来的行动：",
                },
                {
                    "type": "SYSTEM_MESSAGE",
                    "step_index": 396,
                    "content": "<SYSTEM_MESSAGE>\nStop hook blocked termination: 【防漏检门禁】...\n</SYSTEM_MESSAGE>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 397,
                    "status": "DONE",
                    "tool_calls": [{"name": "ask_question"}],
                },
                {"type": "GENERIC", "step_index": 398, "content": "A1: 继续推进 阶段 4"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 534,
                    "content": "阶段 4 已实现并验证通过。\n\n请选择接下来的行动：",
                },
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload(
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": True,
                    "transcriptPath": tp_rearmed,
                }
            ).get("decision"),
            "continue",
        )

        # 2. 若拦截后模型再次直接输出文本未调 ask_question（stop_block_pending=True），放行防死循环
        tp_loop_guard = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 243, "content": "继续推进"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 395,
                    "content": "请选择接下来的行动：",
                },
                {
                    "type": "SYSTEM_MESSAGE",
                    "step_index": 396,
                    "content": "<SYSTEM_MESSAGE>\nStop hook blocked termination: 【防漏检门禁】...\n</SYSTEM_MESSAGE>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 397,
                    "content": "请选择接下来的行动：",
                },
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload(
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": True,
                    "transcriptPath": tp_loop_guard,
                }
            ),
            {},
        )

    def test_blocks_48h_dangling_colons_and_multi_choice_misses(self):
        samples = [
            "请确认是否保留提交并推送这 1 处测试超时修正：",
            "请确认是否立即提交、推送并部署上线验证效果：",
            "请帮我拍板下面几项（选完前我保持严格只读，不动代码）：",
            "请您确认本轮改动是否提交并发布上线：",
            "抱歉漏调了选择卡片，已为您补发，请直接点选：",
            "请直接通过下方选项卡片拍板 3 个关键细节（选完我就按你的拍板收尾）：",
            "下一步你可以直接决定如何推进：",
            "你希望走 A 还是 B？",
            "你倾向于：\n- 方案 A\n- 还是方案 B？",
            "需要我先帮你导出一个干净的 .patch 文件，还是直接切分支推送？",
            "**请确认下一步行动：**",
        ]
        for text in samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                res = hook.evaluate_stop_payload(
                    {
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": False,
                        "transcriptPath": tp,
                    }
                )
                self.assertEqual(res.get("decision"), "continue", f"missed: {text}")

    def test_allows_blockquotes_code_headers_and_meta_reports(self):
        allowed_samples = [
            "你可以把下面这段直接发给同事：\n> 我先改好测通留在本地了，你看确认要我出 .patch 发你还是建分支推上去再跑一轮完整单测？",
            "请确认以下命令可执行：\n```bash\npytest\n```",
            "审计发现 `session-demo` 结尾写了「请确认下一步行动：」，但当时未调工具。",
            "已完成本周回归，改动列表如下\n修改文件：",
            "全部测试通过。执行结果：",
            "请确认是否提交推送？",
            "需要我直接提交 + 推送吗？",
            "是否继续执行？",
        ]
        for text in allowed_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "检查一下"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                self.assertEqual(
                    hook.evaluate_stop_payload(
                        {
                            "terminationReason": "NO_TOOL_CALL",
                            "continuationActive": False,
                            "transcriptPath": tp,
                        }
                    ),
                    {},
                )

    def test_hydrates_duplicate_step_index_by_line_number_without_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td) / "transcript.jsonl"
            fp = Path(td) / "transcript_full.jsonl"
            # 同一 step_index=718 出现两条 PLANNER_RESPONSE：第 1 条是正常文本，第 2 条是被截断的悬空冒号
            tp.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第一段正常完成。", "truncated_fields": ["content"]},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第二段被截断", "truncated_fields": ["content"]},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            fp.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第一段正常完成，所有单测已通过。"},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第二段完整内容。\n\n请选择接下来的行动："},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            res = hook.evaluate_stop_payload(
                {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": str(tp)}
            )
            self.assertEqual(res.get("decision"), "continue")

        with tempfile.TemporaryDirectory() as td:
            tp2 = Path(td) / "transcript.jsonl"
            fp2 = Path(td) / "transcript_full.jsonl"
            # 反向顺序：第 1 条有悬空冒号，第 2 条为正常总结；按行号补全不得被第 1 条覆盖
            tp2.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第一段被截断", "truncated_fields": ["content"]},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "第二段被截断", "truncated_fields": ["content"]},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            fp2.write_text(
                "\n".join(
                    json.dumps(r, ensure_ascii=False)
                    for r in [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "请确认下一步行动："},
                        {"type": "PLANNER_RESPONSE", "step_index": 718, "content": "已全部处理完成并验证通过。"},
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            res2 = hook.evaluate_stop_payload(
                {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": str(tp2)}
            )
            self.assertEqual(res2, {})

    def test_structural_invariants_without_verb_whitelist(self):
        # 1. 不依赖动词白名单的裸悬空冒号（如「拍定」「敲定」）以及 0 字补调提示词
        dangling_samples = [
            "已核实三处配置差异。\n\n先用首轮 4 个核心分支把架构骨架拍定，再往下细化字段、UI 改动与验收方案：",
            "接下来我们一起敲定下面这批架构边界：",
            "请点击选择下方 3 个问题（第 2 题我已给出推荐）：",
        ]
        for text in dangling_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "/grill-me"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                res = hook.evaluate_stop_payload(
                    {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp}
                )
                self.assertEqual(res.get("decision"), "continue", f"missed: {text}")
                self.assertIn("0 字正文", res.get("reason", ""))

        # 2. ketchup 待拍板列表 + 多编号问句 + 显式多选
        multi_samples = [
            "目前有 **3 件事**需要你拍板。\n\n### 等你拍板的事项\n1. 下一步验收路径。\n2. 跨分支合入策略。\n3. 是否排查 429。",
            "进展同步完成。\n1. 是否认同先落本地预览再走联调环境？\n2. 是否允许顺手补最小定位属性？",
            "所以有三条路，请你选\n| 方案 | 做法 |\n| A | 手动上传 |\n你选哪个？",
        ]
        for text in multi_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "/ketchup"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                res = hook.evaluate_stop_payload(
                    {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp}
                )
                self.assertEqual(res.get("decision"), "continue", f"missed: {text}")

    def test_structural_invariants_allow_passive_status_and_urls(self):
        allowed_samples = [
            "状态汇总表显示阶段一已完成、阶段二待拍板，均保留在工作区未提交；需要我提交时告知即可。",
            "本次排查全部结束，可参考文档详情 https://example.com:",
            "定时巡检任务已完成，完成时间 12:30:",
            "已完成本周回归，改动列表如下\n修改文件：",
            "全部测试通过。执行结果：",
            "本轮调整说明如下，注意：",
            "1. 已补齐接口参数校验。\n2. 已补齐单测并全部通过。\n\n是否现在提交并推送？",
            (
                "已完成修复，改动留在工作区。\n"
                "- **不变量 2**：拦截 ≥2 条编号问句、等你拍板的事项/你选哪个？、以及含「需要/等你拍板」的列表；\n"
                "- **不变量 3**：保留跨子回合状态机。\n\n"
                "需要我现在把本次已修改文件提交推送并同步到开发机吗？"
            ),
        ]
        for text in allowed_samples:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "查一下状态"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "content": text},
                    ]
                )
                self.assertEqual(
                    hook.evaluate_stop_payload(
                        {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp}
                    ),
                    {},
                )

    def test_runtime_fixes_r1_r2_r3(self):
        # R1: 单 L CANCELED 必须视为失败，不得豁免后续漏调
        tp_r1 = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "CANCELED", "tool_calls": [{"name": "ask_question"}], "content": ""},
                {"type": "PLANNER_RESPONSE", "step_index": 3, "status": "DONE", "content": "请选择接下来的行动："},
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp_r1}).get("decision"),
            "continue",
        )

        # R2: exit_plan_mode / 普通 SYSTEM_MESSAGE 中出现字面量 Stop hook blocked termination: 不得污染状态机
        tp_r2 = self._write_transcript(
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "content": "请选择接下来的行动："},
                {"type": "SYSTEM_MESSAGE", "step_index": 3, "content": "Stop hook blocked termination: 【防漏检门禁】..."},
                {"type": "PLANNER_RESPONSE", "step_index": 4, "status": "DONE", "tool_calls": [{"name": "ask_question"}], "content": ""},
                {"type": "GENERIC", "step_index": 5, "status": "DONE", "content": "A1: 继续"},
                {"type": "SYSTEM_MESSAGE", "step_index": 6, "content": "<SYSTEM_MESSAGE>\nPlan note: inspect `Stop hook blocked termination:` in hook.\n</SYSTEM_MESSAGE>"},
                {"type": "PLANNER_RESPONSE", "step_index": 7, "status": "DONE", "content": "请选择接下来的行动："},
            ]
        )
        self.assertEqual(
            hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": True, "transcriptPath": tp_r2}).get("decision"),
            "continue",
        )

        # R3: transcript_full.jsonl 存在 1 行偏移且同 (step_index, type) 重复时必须按出现序准确补全
        with tempfile.TemporaryDirectory() as td:
            tp = Path(td) / "transcript.jsonl"
            fp = Path(td) / "transcript_full.jsonl"
            compact = [
                {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                {"type": "PLANNER_RESPONSE", "step_index": 718, "status": "DONE", "content": "第一段正常完成。"},
                {"type": "PLANNER_RESPONSE", "step_index": 718, "status": "DONE", "content": "truncated...", "truncated_fields": ["content"]},
            ]
            full = [
                {"type": "CHECKPOINT", "step_index": 0, "content": "extra line causing 1-line shift"},
                {"type": "USER_INPUT", "step_index": 1, "content": "hi"},
                {"type": "PLANNER_RESPONSE", "step_index": 718, "status": "DONE", "content": "第一段正常完成。"},
                {"type": "PLANNER_RESPONSE", "step_index": 718, "status": "DONE", "content": "第二段完整内容。\n\n请选择接下来的行动："},
            ]
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in compact) + "\n", encoding="utf-8")
            fp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in full) + "\n", encoding="utf-8")
            self.assertEqual(
                hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": str(tp)}).get("decision"),
                "continue",
            )

    def test_false_positive_fixes_fp1_to_fp4(self):
        allowed_cases = [
            "本次改动纯属内部重构，无需等你拍板，核心修改如下：\n- 优化了缓存淘汰策略\n- 补齐了 8 条单元测试\n\n全部测试已通过。",
            "现状缺口汇总：\n1. 模块 A 已部署上线。\n2. 80 号稿还有 D1–D14 待你拍板，将在后续专门处理。\n- 已同步更新文档。\n- 已校验工作区状态。",
            "本次排查回答了你提出的两个疑问：\n1. 为什么重启后连接池没有释放？\n因为 `close()` 漏掉了超时分支，已在 L42 修复。\n2. 为什么重试次数配置不生效？\n因为环境变量名写错。\n\n以上问题均已修复并验证通过。",
            "全部 14 项单元测试已通过 :white_check_mark:",
            "本次排查已完成，异常堆栈与配置如下：\n\n    server:\n      port: 8080\n      tls:",
            "本次回归测试全部通过，排查结论如下：",
            "你之前反馈的以下 2 个问题均已确认并修复完成：\n- 登录态刷新竞态\n- 列表分页重复",
            "文档里写着「请确认下一步行动：」，说明旧版提示词仍有残留，建议后续清理。",
        ]
        for text in allowed_cases:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "检查一下"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "content": text},
                    ]
                )
                self.assertEqual(
                    hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp}),
                    {},
                )

    def test_false_negative_fixes_fn1_to_fn3(self):
        blocked_cases = [
            "## 下一步请你拍板\n- **选方案 B（推荐）**：直接重构\n- **选方案 A**：保持兼容",
            "**唯一需要你先拍板（影响后续 3 步）的选择题**：\n- 方案 A\n- 方案 B",
            "### 6. 需要你做什么决定或提供什么\n1. 请拍板 **D1–D7** 是否按推荐冻结。\n2. 是否同意启动沙箱测试。",
            "1. **Wave 0**：是否确认沿当前分支推进？\n2. **模块拍板**：D1–D6 是否全部按推荐定案，还是有哪几条想调整？拍板后即可并行或按序切入。",
            "您看是：**A）先在本地验证**，还是 **B）直接上线灰度**？",
            "**请确认：守卫用 A（-s read-only）还是 B（完全放开）？**",
            "请确认你希望我用哪种方式推送改动：\n1. **推荐**：先在测试分支验证。\n2. 或者直接合并主干。",
            "请确认是否要：\n1. 保留现有缓存策略\n2. 切换到异步刷新",
        ]
        for text in blocked_cases:
            with self.subTest(text=text):
                tp = self._write_transcript(
                    [
                        {"type": "USER_INPUT", "step_index": 1, "content": "继续"},
                        {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "content": text},
                    ]
                )
                self.assertEqual(
                    hook.evaluate_stop_payload({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "transcriptPath": tp}).get("decision"),
                    "continue",
                    f"missed: {text}",
                )


if __name__ == "__main__":
    unittest.main()
