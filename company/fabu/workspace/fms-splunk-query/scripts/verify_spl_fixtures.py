#!/usr/bin/env python3
"""本地验证 fms-splunk-query 核心正则、JSON 路径、multivalue 展开与去重口径。

用法：
  python3 verify_spl_fixtures.py                  # 跑内置黄金样本单测
  python3 verify_spl_fixtures.py /path/live.json  # 额外对 Splunk 导出 NDJSON 做正则与字段提取实测
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

RE_INDICATOR = re.compile(r"FMS_INDICATOR_EVENT - (\{.*\})$")
RE_HTMS_IN = re.compile(r"Received htms message: (\{.*\})$")
RE_EF_CLEAR = re.compile(
    r"endfeed clear request >> (?P<ef_stage>\w+) >> (?:(?P<ef_desc>[^>]*) >> )?(?P<ef_kv>.*)$"
)
RE_EF_NAME = re.compile(r"endfeedName=(\S+)")
RE_IS_CLEAR = re.compile(r"isClear=(\w+)")
RE_IS_BLOCK = re.compile(r"isBlock=(\w+)")
RE_EF_REASON = re.compile(r"reason=(.+?) (?:vehicleName|taskId)=")

GOLDEN_CALL_IN_TWIN_EF = (
    "2026-12-22 20:10:01.123 fms-jobflow INFO  trace1 [jms-1] "
    "a.f.f.j.s.SolaceHtmsMessageListener - Received htms message: "
    '{"gtosplus_ops_header":{"source_m":"ahti_java","event_dt":"2026-12-22T20:10:01.100",'
    '"event_id":"YDMS-20261222201001100-001","trans_id":"AHT_SEND_CALL_IN_DTLS"},'
    '"gtosplus_ops_body":{"aht_id":1900363026,"aht_m":"IGV3026",'
    '"dest_loc_details":['
    '{"dest_locn_m":{"locn_type_c":"EF","locn_o":{"block_m":"N224"}},'
    '"ht_job_id":"HT1001","job_type_c":"MNT","dest_locn_type_c":"EF","op_type_c":"IY","buffer_required_i":false},'
    '{"dest_locn_m":{"locn_type_c":"EF","locn_o":{"block_m":"N224"}},'
    '"ht_job_id":"HT1002","job_type_c":"MNT","dest_locn_type_c":"EF","op_type_c":"IY"}'
    "]}}"
)

GOLDEN_CALL_IN_BUFFER_SKIP = (
    "2026-12-22 20:05:00.000 fms-jobflow INFO  trace0 [jms-1] "
    "a.f.f.j.s.SolaceHtmsMessageListener - Received htms message: "
    '{"gtosplus_ops_header":{"event_id":"YDMS-BUF-001","trans_id":"AHT_SEND_CALL_IN_DTLS"},'
    '"gtosplus_ops_body":{"aht_id":1900363026,"aht_m":"IGV3026",'
    '"dest_loc_details":[{"dest_locn_m":{"locn_type_c":"EF","locn_o":{"block_m":"N224","bay_m":"1"}},'
    '"ht_job_id":"HT1000","job_type_c":"OFFLD","dest_locn_type_c":"EF","buffer_required_i":true}]}}'
)

GOLDEN_JOB_CONTEXT_EF = (
    "2026-12-22 20:15:10.000 fms-jobflow INFO  trace2 [pool-1] FMS_INDICATOR_EVENT - "
    '{"event_type":"job_context","source":"fms-jobflow","vehicle_id":"IGV3026",'
    '"job_id":"HT1001","job_task_id":"TASK-1","job_task_type":"JOB_TASK_TYPE_MOUNTMOVDEST",'
    '"destination_type":"DESTINATION_TYPE_YARD_ENDFEED","destination_name":"EFN224#1","container_count":2}'
)

GOLDEN_EF_CLEAR_LINES = [
    "2026-12-22 20:48:13.019 fms-jobflow INFO  t1 [c1] ai.fabu.fms.core.service.impl.JobEventServiceImpl - endfeed clear request >> received >> 收到车端路口清场上报 >> vehicleName=IGV3026 endfeedName=EFN224 isClear=false isBlock=true messageTime=1797943692991",
    "2026-12-22 20:48:13.019 fms-jobflow INFO  t1 [c1] ai.fabu.fms.core.service.impl.JobEventServiceImpl - endfeed clear request >> skipped >> 路口有障碍物，不请求贝位 >> reason=blocked vehicleName=IGV3026",
    "2026-12-22 20:57:02.091 fms-jobflow INFO  t2 [c1] ai.fabu.fms.core.service.impl.JobEventServiceImpl - endfeed clear request >> received >> 收到车端路口清场上报 >> vehicleName=IGV3026 endfeedName=EFN224 isClear=false isBlock=false messageTime=1797944222059",
    "2026-12-22 20:57:02.091 fms-jobflow INFO  t2 [c1] ai.fabu.fms.core.service.impl.JobEventServiceImpl - endfeed clear request >> skipped >> 路口无障碍物，车端清场计时中（未满 15 秒），不请求贝位 >> reason=counting vehicleName=IGV3026",
    "2026-12-22 20:57:10.000 fms-jobflow INFO  t3 [c1] ai.fabu.fms.core.service.impl.JobEventServiceImpl - endfeed clear request >> finished >> 车端连续清场满 15 秒，向 GTOS 请求可用贝位 >> vehicleName=IGV3026 fmsJobId=HT1001 toPos=EFN224 taskId=TASK-1",
]


def parse_call_in(line: str) -> dict | None:
    m = RE_HTMS_IN.search(line)
    if not m:
        return None
    doc = json.loads(m.group(1))
    hdr = doc.get("gtosplus_ops_header") or {}
    if (hdr.get("trans_id") or "").lower() != "aht_send_call_in_dtls":
        return None
    body = doc.get("gtosplus_ops_body") or {}
    details = body.get("dest_loc_details") or []
    if not details:
        return None
    first = details[0]
    if first.get("dest_locn_type_c") != "EF":
        return None
    buf = first.get("buffer_required_i")
    if buf is not None and str(buf).lower() != "false":
        return None
    loc = ((first.get("dest_locn_m") or {}).get("locn_o") or {})
    return {
        "event_id": hdr.get("event_id"),
        "vehicle_id": body.get("aht_m") or str(body.get("aht_id")),
        "job_act": first.get("job_type_c") or "MNT",
        "block_m": loc.get("block_m"),
        "bay_m": loc.get("bay_m") or loc.get("endfeed_bay_m"),
        "box_count": len(details),
        "ht_job_ids": ",".join(d.get("ht_job_id", "") for d in details if d.get("ht_job_id")),
    }


def parse_ef_clear(line: str) -> dict | None:
    m = RE_EF_CLEAR.search(line)
    if not m:
        return None
    kv = m.group("ef_kv")
    return {
        "ef_stage": m.group("ef_stage"),
        "ef_name": (RE_EF_NAME.search(kv).group(1) if RE_EF_NAME.search(kv) else None),
        "is_clear": (RE_IS_CLEAR.search(kv).group(1) if RE_IS_CLEAR.search(kv) else None),
        "is_block": (RE_IS_BLOCK.search(kv).group(1) if RE_IS_BLOCK.search(kv) else None),
        "ef_reason": (RE_EF_REASON.search(kv).group(1) if RE_EF_REASON.search(kv) else None),
    }


def run_builtin_tests() -> None:
    # 1. 双箱打包进同一 call_in：只能计 1 条，box_count=2，两箱作业号合并
    parsed = parse_call_in(GOLDEN_CALL_IN_TWIN_EF)
    assert parsed is not None, "twin EF call_in should match"
    assert parsed["event_id"] == "YDMS-20261222201001100-001"
    assert parsed["box_count"] == 2
    assert parsed["ht_job_ids"] == "HT1001,HT1002"
    assert parsed["block_m"] == "N224"

    # 2. buffer_required_i=true 必须被排除
    assert parse_call_in(GOLDEN_CALL_IN_BUFFER_SKIP) is None, "buffer_required_i=true must be excluded"

    # 3. job_context 提取校验
    im = RE_INDICATOR.search(GOLDEN_JOB_CONTEXT_EF)
    assert im is not None
    ev = json.loads(im.group(1))
    assert ev["event_type"] == "job_context"
    assert ev["destination_type"] == "DESTINATION_TYPE_YARD_ENDFEED"
    assert "#" in ev["destination_name"]

    # 4. 1.13 EF 清场 5 类样板行解析校验
    stages = []
    for ln in GOLDEN_EF_CLEAR_LINES:
        r = parse_ef_clear(ln)
        assert r is not None, f"failed to parse EF line: {ln}"
        stages.append(r)
    assert stages[0]["ef_stage"] == "received" and stages[0]["is_block"] == "true"
    assert stages[1]["ef_stage"] == "skipped" and stages[1]["ef_reason"] == "blocked"
    assert stages[2]["ef_stage"] == "received" and stages[2]["is_block"] == "false"
    assert stages[3]["ef_stage"] == "skipped" and stages[3]["ef_reason"] == "counting"
    assert stages[4]["ef_stage"] == "finished" and stages[4]["ef_reason"] is None
    print("BUILTIN GOLDEN FIXTURES: ALL PASSED")


def verify_export_file(path: pathlib.Path) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    ind_ok, ef_ok, ef_failed = 0, 0, []
    for ln in lines:
        if not ln.strip():
            continue
        msg = json.loads(ln).get("result", {}).get("message", "")
        if "FMS_INDICATOR_EVENT" in msg:
            m = RE_INDICATOR.search(msg)
            assert m is not None, f"indicator regex failed: {msg[:120]}"
            json.loads(m.group(1))
            ind_ok += 1
        if "endfeed clear request >>" in msg:
            r = parse_ef_clear(msg)
            if r is None or (r["ef_stage"] == "received" and r["is_clear"] is None):
                ef_failed.append(msg[:120])
            else:
                ef_ok += 1
    assert not ef_failed, f"EF parse failures: {ef_failed[:5]}"
    print(f"EXPORT REPLAY ({path.name}): indicator={ind_ok}, ef_clear={ef_ok}, failures=0")


if __name__ == "__main__":
    run_builtin_tests()
    if len(sys.argv) > 1:
        verify_export_file(pathlib.Path(sys.argv[1]))
