// pick_vehicle.mjs —— 自动挑一台「安全可造」的测试车
//
// 两档需求：
//   needPosition=false（只做 UI 断言）：优先纯 simulator 车，不占别人固件
//   needPosition=true（要造打点/TestSite 等位置相关任务）：必须位姿有效（非 0,0）
//
// 挑选硬条件（都不满足就失败，不抢别人的车）：
//   在线（心跳 10s 内）· 无活跃 TestSite/LiveOperation · alertState=OK · status=INITIALIZED
//   近 N 小时无 UserActivity 操作
import * as api from './api.mjs';

const DEFAULT_OPTS = {
  needPosition: false,
  needEmptyContainer: false,
  quietHours: 1,
  selfUser: process.env.FMS_SELF_USER || 'wuan',   // 自己（我们自己的验收操作不算占用）
  excludeVehicles: [],
  maxCandidatesToCheck: 20,
};

const isSimulator = (v) => /simulator/i.test(String(v.version || ''));

/** 取车辆实时状态（含位姿），走 debug 查询接口 */
export async function vehicleDebug(token, name) {
  const r = await api.call(token, 'GET', '/system/debug/query/vehicle/' + name);
  const d = r.json?.data;
  if (!d) return null;
  let vs = null, hw = null;
  try { vs = JSON.parse(d.vehicleStatus || '{}'); } catch { /* */ }
  try { hw = JSON.parse(d.hardwareStatus || '{}'); } catch { /* */ }
  return {
    status: vs,
    position: vs?.position || null,
    heading: vs?.physical_heading ?? null,
    simVersion: hw?.ns_system?.ns_version || null,
    hasPosition: !!(vs?.position && (vs.position.x !== 0 || vs.position.y !== 0)),
    jobInfo: d.jobInfo ? (() => { try { return JSON.parse(d.jobInfo); } catch { return null; } })() : null,
    activeAlarms: (() => {
      try { return JSON.parse(d.alarms || '[]').filter(a => a.isActive); } catch { return []; }
    })(),
    containerCount: (() => {
      try { return (JSON.parse(d.containerInfo || '{}').containers || []).length; } catch { return 0; }
    })(),
  };
}

/**
 * 硬护栏：无位姿(0,0)的空壳仿真车**绝不能**派发位置相关任务。
 * 原因（2026-12-09 实测教训）：这类车在 OP 模式下被派 MOVE_BUFFER 后锁不到 buffer，
 * 会触发 FMS_BUFFER_SELECT_FAILED(CRITICAL)；该告警是 FMS 自身生成，
 * 不走「车端上报超时」清理（VehicleAlarmServiceImpl:506 显式 skip alarmType=FMS），
 * 只能靠业务条件恢复（成功锁到 buffer），空壳车走不到 → **永久残留**，污染环境。
 */
export const NO_POSITION_HARD_GUARD = true;

export async function pickVehicle(token, opts = {}) {
  const o = { ...DEFAULT_OPTS, ...opts };
  const online = await api.onlineVehicles(token);
  const all = await api.listAll(token);
  const byName = new Map(all.map(v => [v.vehicleName, v]));
  const active = await api.activeExecutions(token);
  const busy = new Set(active.map(e => e.testVehicle).filter(Boolean));
  const now = Date.now();

  const rows = [];
  const candidates = [];

  for (const name of online) {
    const v = byName.get(name);
    if (!v) { rows.push({ name, skip: 'listAll 查不到' }); continue; }
    if (o.excludeVehicles.includes(name)) { rows.push({ name, skip: '调用方排除' }); continue; }
    if (busy.has(name)) { rows.push({ name, skip: '有活跃测试执行' }); continue; }
    if (v.alertState && v.alertState !== 'OK') { rows.push({ name, skip: '告警=' + v.alertState }); continue; }
    if (v.status && v.status !== 'INITIALIZED') { rows.push({ name, skip: 'status=' + v.status }); continue; }
    candidates.push({ name, vehicle: v, simulator: isSimulator(v) });
  }

  // 逐车补：实时位姿 + 近期操作（只查候选，控制请求数）
  for (const c of candidates.slice(0, o.maxCandidatesToCheck)) {
    try {
      c.dbg = await vehicleDebug(token, c.name);
    } catch { c.dbg = null; }
    try {
      const acts = await api.userActivity(token, { vehicle: c.name, size: 30 });
      const recent = acts.filter(a => {
        const t = Date.parse((a.operateTime || '').replace(' ', 'T'));
        if (!Number.isFinite(t) || now - t >= o.quietHours * 3600 * 1000) return false;
        // 只有「明确的其他真人用户」才算占用：
        //  - operateUser 为空（None）= 系统/自动化写的时间线，不算人
        //  - operateUser === 自己 = 我们之前的验收操作，不是别人在用
        const u = a.operateUser;
        return !!u && u !== o.selfUser;
      });
      c.recentOps = recent.length;
      c.recentUsers = [...new Set(recent.map(a => a.operateUser))];
      c.lastOp = acts[0] || null;
    } catch { c.recentOps = null; }
  }

  // 硬过滤
  const eligible = candidates.filter(c => {
    if (c.recentOps && c.recentOps > 0) {
      rows.push({ name: c.name, skip: '近 ' + o.quietHours + 'h 有他人操作(' + (c.recentUsers || []).join(',') + ')' });
      return false;
    }
    if (o.needPosition && !c.dbg?.hasPosition) {
      rows.push({ name: c.name, skip: '无有效位姿(0,0)，造不了位置任务' });
      return false;
    }
    // 需要位姿的任务**绝不能**在无位姿车上跑：会触发 FMS_BUFFER_SELECT_FAILED 等告警且无法自动恢复
    if (o.needPosition && c.dbg && !c.dbg.hasPosition) {
      rows.push({ name: c.name, skip: '无位姿 + 需造任务 → 会产生不可自愈告警' });
      return false;
    }
    // 需要充电验收时，车上有箱会被 110103 拒 → 直接排除
    if (o.needEmptyContainer && c.containerCount > 0) {
      rows.push({ name: c.name, skip: '车上有 ' + c.containerCount + ' 个箱（充电被 110103 拒）' });
      return false;
    }
    return true;
  });

  // 打分：分数越低越优先
  for (const c of eligible) {
    let score = 0;
    if (c.simulator) score -= 30;                             // 优先纯仿真车（不占别人固件）
    if (c.vehicle.jobType) score += 20;                        // 车上有任务 → 要先清
    if (c.dbg?.hasPosition) score -= 10;                       // 有位姿更可用
    const activeAlarms = (c.dbg?.activeAlarms || []).length;
    if (activeAlarms > 0) score += 40 * activeAlarms;          // 带活跃告警的车排后（可能影响断言）
    c.activeAlarms = activeAlarms;
    c.containerCount = c.dbg?.containerCount || 0;
    if (c.containerCount > 0) score += 60;                     // 有箱的车排后（充电验收用不了）
    score -= Math.min(10, Number(c.vehicle.power || 0) / 10);
    c.score = Math.round(score);
  }
  eligible.sort((a, b) => a.score - b.score);

  if (!eligible.length) {
    const reasons = rows.map(r => '  ' + r.name + ': ' + r.skip).join('\n');
    throw new Error('没有合规可用车（保守降级：不抢别人的车）\n  在线 ' + online.length
      + ' 台，全部被排除：\n' + reasons
      + '\n  → 需要 ' + (o.needPosition ? '有位姿的' : '任意') + '车；请等一会儿或手工指定 --vehicle');
  }

  return { picked: eligible[0], candidates: eligible, rows, busy, onlineCount: online.length };
}

// CLI
if (import.meta.url === 'file://' + process.argv[1]) {
  const needPos = process.argv.includes('--need-position');
  const token = await api.login();
  const r = await pickVehicle(token, { needPosition: needPos });
  console.log('在线 ' + r.onlineCount + ' 台 → 合规候选 ' + r.candidates.length + ' 台'
    + (needPos ? '（要求位姿有效）' : ''));
  console.log('\n选中: ' + r.picked.name + ' score=' + r.picked.score);
  console.log('  版本: ' + r.picked.vehicle.version);
  console.log('  模式: ' + r.picked.vehicle.opMode + '  任务: ' + (r.picked.vehicle.jobType || '无')
    + '  电量: ' + r.picked.vehicle.power);
  console.log('  位姿: ' + (r.picked.dbg?.hasPosition
    ? '(' + r.picked.dbg.position.x.toFixed(1) + ',' + r.picked.dbg.position.y.toFixed(1) + ') heading=' + r.picked.dbg.heading.toFixed(2)
    : '无(0,0)'));
  console.log('\n候选:');
  for (const c of r.candidates.slice(0, 10)) {
    console.log('  ' + c.name.padEnd(10) + ' score=' + String(c.score).padStart(4)
      + ' sim=' + (c.simulator ? 'Y' : 'N')
      + ' 位姿=' + (c.dbg?.hasPosition ? 'Y' : 'N')
      + ' job=' + (c.vehicle.jobType || '-')); 
  }
  const sk = r.rows.filter(x => x.skip);
  if (sk.length) { console.log('\n被排除:'); for (const s of sk) console.log('  ' + s.name.padEnd(10) + s.skip); }
}
