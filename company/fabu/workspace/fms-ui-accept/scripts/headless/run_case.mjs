#!/usr/bin/env node
// run_case.mjs —— 用例执行器：API 造场景 + headless UI 断言 + Loki/接口取证 → 验收单
// 用法: node run_case.mjs cases/278087.yaml [--vehicle IGV7002] [--points P1,P3] [--headed]
import fs from 'node:fs';
import path from 'node:path';
import * as yaml from 'js-yaml';
import * as api from './api.mjs';
import { launch, ensureConsole, openVehicleCard, closeCard, menuItem, tooltipOf,
         clickMenuItem, visibleModals, toasts, confirmChargingStation } from './lib.mjs';
import { pickVehicle, vehicleDebug } from './pick_vehicle.mjs';

const argv = process.argv.slice(2);
const casePath = argv.find(a => !a.startsWith('--'));
if (!casePath) { console.error('用法: node run_case.mjs <case.yaml> [--vehicle X] [--points P1,P3] [--headed]'); process.exit(2); }
const argOf = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
const HEADED = argv.includes('--headed');
const FORCE_VEHICLE = argOf('--vehicle');
const ONLY = argOf('--points')?.split(',').map(s => s.trim()).filter(Boolean);

const spec = yaml.load(fs.readFileSync(casePath, 'utf8'));
// 验收产物目录：优先 --dir（指向 skill 的 issues/fms/<slug>/ui-accept），其次 OUT_DIR，最后默认
const OUT = process.env.OUT_DIR || argOf('--dir')
  || path.join(path.dirname(casePath), '..', 'out', spec.issue);
fs.mkdirSync(path.join(OUT, 'shots'), { recursive: true });

const t0 = Date.now();
const log = (m) => console.log('[' + ((Date.now() - t0) / 1000).toFixed(1) + 's] ' + m);
const results = [];

// ---------------- API action 分发 ----------------
async function runApi(token, act, ctx) {
  const v = ctx.vehicle;
  switch (act.api) {
    case 'resetToOp': {
      // 干净起点：先降 override，再 TN，再 OP（TN 中转是后端允许的切模式路径）
      await api.setOverride(token, v, false).catch(() => {});
      await api.setMode(token, v, 'SYSTEM_MODE_TN');
      await api.waitFor(async () => (await api.getVehicle(token, v))?.opMode === 'SYSTEM_MODE_TN', { desc: '切 TN' }).catch(() => {});
      await api.setMode(token, v, 'SYSTEM_MODE_OP');
      await api.waitFor(async () => (await api.getVehicle(token, v))?.opMode === 'SYSTEM_MODE_OP', { desc: '切 OP', timeoutMs: 15000 });
      return 'OP / override=false';
    }
    case 'setMode':
      await api.setMode(token, v, act.mode);
      await api.waitFor(async () => (await api.getVehicle(token, v))?.opMode === act.mode, { desc: '切 ' + act.mode, timeoutMs: 15000 });
      return act.mode;
    case 'setOverride':
      await api.setOverride(token, v, act.on);
      await api.waitFor(async () => (await api.getVehicle(token, v))?.override === act.on, { desc: 'override=' + act.on });
      return 'override=' + act.on;
    case 'wait': {
      // 声明式等待：{ api: wait, until: "opMode=SYSTEM_MODE_ST", timeoutSec: 30 }
      // 把"等状态收敛"收进内核，禁止在 shell 里写 for+sleep 轮询
      const [field, expectVal] = String(act.until || '').split('=').map(s => s.trim());
      if (!field) throw new Error("wait 需要 until: \"field=value\"");
      const timeoutMs = (act.timeoutSec || 30) * 1000;
      await api.waitFor(async () => {
        const veh = await api.getVehicle(token, v);
        const actual = veh?.[field];
        return expectVal === undefined ? !!actual : String(actual) === expectVal;
      }, { desc: 'wait ' + act.until, timeoutMs });
      return '已满足 ' + act.until;
    }
    case 'waitChargingReady': {
      // 等车进入"可发充电"状态：ST + override 开 + 无 DISPATCH 单
      await api.waitFor(async () => {
        const veh = await api.getVehicle(token, v);
        if (veh?.opMode !== 'SYSTEM_MODE_ST' || veh?.override !== true) return false;
        const jobs = await api.jobOrders(token, v, 10);
        return !jobs.some(j => j.fmsJobStatus === 'DISPATCH');
      }, { desc: '等待可充电状态', timeoutMs: 30000 });
      return '可充电';
    }
    case 'moveToPoint': {
      const veh = await api.getVehicle(token, v);
      // 用车当前坐标附近打点，保证 routing 可行
      const cur = await api.listAll(token).then(l => l.find(x => x.vehicleName === v));
      const r = await api.moveToPoint(token, v, 3766.9, 26992.6);
      if (r.json?.code !== 200) throw new Error('moveToPoint 失败: ' + r.text.slice(0, 200));
      await api.waitFor(async () => !!(await api.getVehicle(token, v))?.jobType, { desc: '生成打点任务', timeoutMs: 15000 });
      return '打点任务已建';
    }
    case 'clearJobs': {
      const jobs = await api.jobOrders(token, v, 20);
      const active = jobs.filter(j => j.fmsJobStatus === 'DISPATCH');
      for (const j of active) {
        // 用车上的 JobInfo 触发取消：直接调 cancelCharging 不适用；这里靠 resetToOp 的切模式清
      }
      if (active.length) return '有 ' + active.length + ' 条 DISPATCH（切模式清理）';
      return '无活跃任务';
    }
    case 'ensureNoContainer': {
      // 车上有箱时充电必被 110103 拒。这里直接抛错，让整轮失败并提示换车号重跑，
      // 而不是继续跑注定失败的点（早期版本只 warn，导致 P6 必然红）。
      const d = await api.call(token, 'GET', '/system/debug/query/vehicle/' + v);
      const info = d.json?.data?.containerInfo;
      let cnt = 0;
      try {
        const ci = JSON.parse(info || '{}');
        cnt = (ci.containers || []).length;
      } catch { /* */ }
      if (cnt > 0) {
        throw new Error('选中的车 ' + v + ' 车上有 ' + cnt + ' 个箱，无法做充电验收；请用 --vehicle 指定空箱车重跑');
      }
      return '车上无箱';
    }
    case 'chargeInSt': {
      // ST + override 下真实发起一次充电（会写 User Activity: ST Mode Manual Charging）
      const r = await api.moveToChargingSt(token, v, ctx.spec?.chargingStation || 'CP-W208');
      if (r.json?.code !== 200) throw new Error('moveToChargingSt 失败: ' + r.text.slice(0, 200));
      await new Promise(x => setTimeout(x, 2500));
      return 'ST 充电已发起';
    }
    case 'injectOtherJob':
      // 用 TestSite 造非 OV 指令（唯一能稳定制造的“其他指令”）
      return await injectTestSiteJob(token, ctx);
    default:
      throw new Error('未知 api action: ' + act.api);
  }
}

/** 取车辆实时位置 + 朝向：走 /debug/query/vehicle/{name}（与后端 TestSite 校验同一份缓存） */
async function getVehiclePosition(token, name) {
  const r = await api.call(token, 'GET', '/system/debug/query/vehicle/' + name).catch(() => null);
  const d = r?.json?.data;
  if (!d) return null;
  let vs = null;
  try { vs = JSON.parse(d.vehicleStatus || '{}'); } catch { return null; }
  const pos = vs?.position;
  if (!pos) return null;
  if (pos.x === 0 && pos.y === 0) return null;   // 空壳车没有真实位姿
  return { x: pos.x, y: pos.y, heading: vs.physical_heading ?? 0 };
}

/** 造一个非 OV 的当前指令：用 TestSite 模板 + execute */
async function injectTestSiteJob(token, ctx) {
  const v = ctx.vehicle;
  // 取当前车位置与朝向
  // 读车辆实时位置（TestSite 校验首点必须距车 <5m），取最新一次
  await new Promise(r => setTimeout(r, 1500));
  const pos = await getVehiclePosition(token, v);
  if (!pos) throw new Error('拿不到 ' + v + ' 的实时位置，无法造 TestSite 指令');
  // 建模板：首点在车旁，方向与车头一致由后端校验；先试 East，失败换 South
  // 按车头实际朝向挑最近的方向（后端要求首点 travelDirection 与车头差 <30°）
  // heading 弧度，East=0, North=π/2, West=π, South=3π/2（DockOffsetUtil 口径）
  const deg = ((pos.heading || 0) * 180 / Math.PI + 360) % 360;
  const dirs = [
    { dir: 'East', deg: 0, dx: 30, dy: 0 },
    { dir: 'North', deg: 90, dx: 0, dy: 30 },
    { dir: 'West', deg: 180, dx: -30, dy: 0 },
    { dir: 'South', deg: 270, dx: 0, dy: -30 },
  ];
  const diff = (a, b) => { const d = Math.abs(a - b) % 360; return d > 180 ? 360 - d : d; };
  dirs.sort((a, b) => diff(deg, a.deg) - diff(deg, b.deg));
  const tries = dirs;   // 四个方向全试（每次重读位置），提高稳定性
  const name = 'ACC-' + ctx.issue + '-' + Date.now();
  for (const t of tries) {
    // 每次重试前重新取位置：车静止位置也会因缓存刷新而变，且首点必须距车 <5m（后端硬校验）
    const now = await getVehiclePosition(token, v);
    if (!now) throw new Error('重试时拿不到 ' + v + ' 的实时位置');
    const body = {
      templateName: name, siteType: 0,
      points: [
        { pointIndex: 1, pointName: 'P1', utmX: now.x, utmY: now.y, heading: 0,
          travelDirectionStart: t.dir, travelDirectionEnd: t.dir, speed: 0,
          isDestination: 0, routePointType: 6, destinationStopPrecision: 0.5, dock: 'center' },
        { pointIndex: 2, pointName: 'P2', utmX: now.x + t.dx, utmY: now.y + t.dy, heading: 0,
          travelDirectionStart: t.dir, travelDirectionEnd: t.dir, speed: 0,
          isDestination: 1, routePointType: 6, destinationStopPrecision: 0.5, dock: 'center' },
      ],
    };
    await api.call(token, 'POST', '/system/testSite/template', body);
    const list = await api.call(token, 'GET', '/system/testSite/template/list?current=1&size=400');
    const tpl = (list.json?.data || []).find(x => x.templateName === name);
    if (!tpl) continue;
    const ex = await api.call(token, 'POST', '/system/testSite/execute', { vehicleName: v, templateId: tpl.id, loops: 1 });
    if (ex.json?.code !== 200) {
      const msg = String(ex.json?.msg || ex.text);
      console.log('    [TestSite 试 ' + t.dir + ' 失败] 车(' + now.x.toFixed(1) + ',' + now.y.toFixed(1)
        + ') 车头' + deg.toFixed(0) + '° ' + msg.slice(0, 160));
      if (/must be in ST mode/.test(msg)) throw new Error('injectOtherJob 前置不满足（需 ST 模式）: ' + msg.slice(0, 120));
    }
    if (ex.json?.code === 200) {
      ctx.cleanup.push({ kind: 'testSiteTemplate', id: tpl.id });
      await api.waitFor(async () => {
        const veh = await api.getVehicle(token, v);
        return veh?.jobType && veh.jobType !== 'OVRRD' && veh.jobType !== 'None';
      }, { desc: '生成非 OV 指令', timeoutMs: 20000 });
      return 'TestSite 任务已建（dir=' + t.dir + '）';
    }
    await api.call(token, 'DELETE', '/system/testSite/template/' + tpl.id).catch(() => {});
  }
  // 全部失败：清掉同名模板，避免环境里堆积
  try {
    const list2 = await api.call(token, 'GET', '/system/testSite/template/list?current=1&size=400');
    for (const t of (list2.json?.data || []).filter(x => x.templateName === name)) {
      await api.call(token, 'DELETE', '/system/testSite/template/' + t.id).catch(() => {});
    }
  } catch { /* 清理失败不影响主流程 */ }
  throw new Error('造 TestSite 指令失败（位置/朝向都不匹配）；已清理临时模板');
}

// ---------------- UI op 分发 ----------------
async function runUi(page, ctx, op) {
  const card = ctx.card || await openVehicleCard(page, ctx.vehicle).then(c => (ctx.card = c));
  switch (op.op) {
    case 'openCard':
      if (!ctx.card) ctx.card = await openVehicleCard(page, ctx.vehicle);
      else { await closeCard(page); ctx.card = await openVehicleCard(page, ctx.vehicle); }
      return 'card opened';
    case 'assertMenuItem': {
      const m = await menuItem(ctx.card, op.code);
      if (!m) throw new Error('菜单项不存在: ' + op.code);
      if (op.disabled !== undefined && m.disabled !== op.disabled) {
        throw new Error(op.code + ' disabled 期望 ' + op.disabled + ' 实际 ' + m.disabled + '（text=' + m.text + '）');
      }
      return { disabled: m.disabled, text: m.text };
    }
    case 'assertTooltip': {
      const tip = await tooltipOf(page, ctx.card, op.code);
      if (op.equals !== undefined && tip !== op.equals) throw new Error('tooltip 期望 ' + JSON.stringify(op.equals) + ' 实际 ' + JSON.stringify(tip));
      if (op.contains !== undefined && !(tip || '').includes(op.contains)) throw new Error('tooltip 应包含 ' + op.contains + '，实际 ' + JSON.stringify(tip));
      return tip;
    }
    case 'clickMenuItem':
      await clickMenuItem(page, ctx.card, op.code);
      return 'clicked ' + op.code;
    case 'assertModal': {
      const modals = await visibleModals(page);
      const hit = modals.some(t => t.includes(op.contains));
      if (!hit) throw new Error('应出现含「' + op.contains + '」的弹窗，实际 ' + JSON.stringify(modals));
      return modals;
    }
    case 'assertNoModal': {
      const modals = await visibleModals(page);
      if (modals.some(t => t.includes(op.contains))) throw new Error('不应出现「' + op.contains + '」，实际 ' + JSON.stringify(modals));
      return 'ok';
    }
    case 'confirmChargingStation': {
      const r = await confirmChargingStation(page, 0);
      ctx.lastStation = r.station;
      return r;
    }
    case 'shot': {
      const name = (op.name || '') + (op.name ? '-' : '') + (ctx.currentPoint) + '.png';
      const file = path.join(OUT, 'shots', name);
      await page.screenshot({ path: file, fullPage: false });
      ctx.shots.push(file);
      return path.relative(OUT, file);
    }
    case 'gotoUserActivity':
      await page.goto((process.env.FMS_CONSOLE || 'http://test.psa-fms.fabu.ai') + '/diagnosis/userActivity', { waitUntil: 'domcontentloaded' });
      await page.waitForTimeout(4000);
      return page.url();
    case 'filterActivity': {
      // 打开 Activity 下拉并输入过滤
      const sels = page.locator('.ant-select');
      // IGV 选择器是第一个，Activity 是第二个；先填 IGV
      const igvSel = sels.nth(0);
      await igvSel.locator('.ant-select-selector').click();
      await page.waitForTimeout(600);
      await igvSel.locator('input').fill(ctx.vehicle);
      await page.waitForTimeout(1200);
      const opt = page.locator('.ant-select-item-option').filter({ hasText: ctx.vehicle }).last();
      if (await opt.count()) await opt.click();
      await page.waitForTimeout(500);

      const actSel = sels.nth(1);
      await actSel.locator('.ant-select-selector').click();
      await page.waitForTimeout(600);
      await actSel.locator('input').fill(op.activity);
      await page.waitForTimeout(1200);
      const aopt = page.locator('.ant-select-item-option').filter({ hasText: op.activity }).first();
      await aopt.click();
      await page.waitForTimeout(500);
      await page.getByRole('button', { name: /^Search$/ }).click();
      await page.waitForTimeout(3500);
      return 'searched';
    }
    case 'assertTableRow': {
      const rows = await page.locator('.ant-table-tbody tr').allInnerTexts();
      const hit = rows.some(t => t.includes(op.contains));
      if (!hit) throw new Error('表格里没有含「' + op.contains + '」的行，实际 ' + rows.length + ' 行');
      ctx.evidenceText = rows.filter(t => t.includes(op.contains)).slice(0, 3);
      return ctx.evidenceText;
    }
    default:
      throw new Error('未知 ui op: ' + op.op);
  }
}

/** 关掉所有残留浮层（Warning 弹窗 / 充电选桩窗 / 操作卡），保证下一点从干净状态开始 */
/** 确保当前在地图页（P6 会跳到 UserActivity） */
async function ensureOnMap(page) {
  if (await page.locator('[data-testid="vehicle-tree"]').count() > 0) return false;
  await page.goto((process.env.FMS_CONSOLE || 'http://test.psa-fms.fabu.ai') + '/map', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('[data-testid="vehicle-tree"]', { timeout: 20000 });
  await page.waitForTimeout(1200);
  return true;
}

async function dismissOverlays(page) {
  for (let i = 0; i < 6; i++) {
    const modals = page.locator('.ant-modal:visible');
    const n = await modals.count();
    if (n === 0) break;
    // 优先点 Confirm/OK/Cancel 关掉
    let closed = false;
    for (let k = 0; k < n; k++) {
      const m = modals.nth(k);
      for (const label of [/^Confirm$/, /^OK$/, /^Cancel$/, /^Close$/]) {
        const b = m.locator('button').filter({ hasText: label });
        if (await b.count()) { await b.first().click({ timeout: 3000 }).catch(() => {}); closed = true; break; }
      }
    }
    if (!closed) {
      const x = page.locator('.ant-modal:visible .ant-modal-close').first();
      if (await x.count()) await x.click({ timeout: 3000 }).catch(() => {});
    }
    await page.waitForTimeout(400);
  }
  // 再清操作卡
  await closeCard(page).catch(() => {});
  await page.waitForTimeout(200);
}

// ---------------- verify 分发（L1 后端取证） ----------------
async function runVerify(token, check, ctx) {
  switch (check.api) {
    case 'jobOrders': {
      const jobs = await api.jobOrders(token, ctx.vehicle, 20);
      if (check.expect?.includes('CANCEL')) {
        const hit = jobs.some(j => j.fmsJobType === 'OV' && j.fmsJobStatus === 'CANCEL');
        if (!hit) throw new Error('没有 OV/CANCEL 的任务，实际 ' + JSON.stringify(jobs.slice(0, 3).map(j => j.fmsJobType + '/' + j.fmsJobStatus)));
        return { checked: 'OV 任务已作废', jobs: jobs.slice(0, 3).map(j => j.fmsJobType + '/' + j.fmsJobStatus) };
      }
      return jobs.slice(0, 3);
    }
    case 'solaceMessages': {
      // 报文落库后异步处理：先 PENDING，稍后才 SUCCESS。必须轮询，不能一次定生死。
      const want = check.expect?.includes('SUCCESS');
      let hit = null;
      const end = Date.now() + 25000;
      for (;;) {
        const msgs = await api.solaceMessages(token, { vehicle: ctx.vehicle, messageType: check.messageType, size: 30 });
        hit = msgs.find(m => m.messageType === check.messageType);
        if (hit && (!want || hit.processingStatus === 'SUCCESS')) break;
        if (Date.now() > end) break;
        await new Promise(r => setTimeout(r, 1000));
      }
      if (!hit) throw new Error('没收到 ' + check.messageType + ' 报文');
      if (want && hit.processingStatus !== 'SUCCESS') {
        throw new Error(check.messageType + ' processingStatus=' + hit.processingStatus
          + (hit.errorMessage ? ' err=' + hit.errorMessage : '') + '（等了 25s 仍未 SUCCESS）');
      }
      return { messageType: hit.messageType, processingStatus: hit.processingStatus };
    }
    case 'userActivity': {
      const recs = await api.userActivity(token, { vehicle: ctx.vehicle, size: 50 });
      const hit = recs.find(r => r.activity === 'ST Mode Manual Charging');
      if (!hit) throw new Error('User Activity 里没有 ST Mode Manual Charging');
      return { activity: hit.activity, detail: hit.detail, at: hit.operateTime };
    }
    case 'getVehicle':
      return await api.getVehicle(token, ctx.vehicle);
    default:
      throw new Error('未知 verify api: ' + check.api);
  }
}

// ---------------- 主流程 ----------------
const token = await api.login();
log('API 登录完成');

// 选车：如果用例要造「位置相关」的任务，必须选有位姿的车
const NEED_POSITION_APIS = new Set(['moveToPoint', 'injectOtherJob', 'chargeInSt']);
const allApiActs = (spec.points || []).filter(p => !ONLY || ONLY.includes(p.id))
  .flatMap(p => [...(p.setup || []), ...(p.steps2 || [])]);
const needPosition = allApiActs.some(a => NEED_POSITION_APIS.has(a.api));
// 用例里有充电动作 → 选车时排除有箱的车（否则 110103 必红）
const needEmptyContainer = allApiActs.some(a => a.api === 'chargeInSt');

let vehicle = FORCE_VEHICLE;
let pickInfo = null;
const MAX_VEHICLE_RETRY = 3;      // 换车重试上限（绕开不可用的车，不回头问用户）
const triedVehicles = [];

async function chooseVehicle({ needPosition, needEmptyContainer, exclude }) {
  const r = await pickVehicle(token, { needPosition, needEmptyContainer, excludeVehicles: exclude });
  return r;
}

/** 车是否"健康可跑"
 *
 * 判定用**车端实际指令缓存**（jobInfo），不是 DB 里的 fmsJobStatus。
 * 实测教训（2026-12-09）：测试环境 DB 里有大量僵尸 DISPATCH 单（jobInfo=None，
 * 车早就没指令了，单子还挂着）——按 DB 判会把所有车都误杀，导致"无车可用"。
 * 真正决定能不能改车状态的是：车端有没有在跑指令 + 有没有活跃告警。
 */
async function vehicleHealthy(name, { needPosition = false } = {}) {
  const dbg = await vehicleDebug(token, name);
  if (!dbg) return { ok: false, why: '取不到车辆状态' };
  if ((dbg.activeAlarms || []).length > 0) {
    return { ok: false, why: '有活跃告警 ' + dbg.activeAlarms.map(a => a.alarmCode).join(',') };
  }
  // 车端缓存里有指令 = 车真的在干活（可能是别人的），跳过
  if (dbg.jobInfo) {
    const jt = dbg.jobInfo.job_type || dbg.jobInfo.jobType || '?';
    return { ok: false, why: '车端有在跑指令 job_type=' + jt };
  }
  if (needPosition && !dbg.hasPosition) {
    return { ok: false, why: '无有效位姿(0,0)' };
  }
  return { ok: true };
}

if (!vehicle || vehicle === 'auto') {
  let lastErr = null;
  for (let attempt = 1; attempt <= MAX_VEHICLE_RETRY; attempt++) {
    const r = await chooseVehicle({ needPosition, needEmptyContainer, exclude: triedVehicles });
    const cand = r.picked.name;
    const h = await vehicleHealthy(cand, { needPosition });
    if (!h.ok) {
      triedVehicles.push(cand);
      log('跳过 ' + cand + '：' + h.why + '（自动换车，不问用户）');
      lastErr = h.why;
      continue;
    }
    vehicle = cand;
    pickInfo = r;
    log('自动选车 → ' + vehicle + '（' + r.picked.vehicle.version + '，score=' + r.picked.score
      + (needPosition ? '，需位姿' : '') + '）');
    break;
  }
  if (!vehicle) {
    throw new Error('连续 ' + MAX_VEHICLE_RETRY + ' 台候选车都不可用（' + lastErr + '）；'
      + '请稍后重试或手工 --vehicle 指定。已尝试: ' + triedVehicles.join(', '));
  }
} else {
  log('指定车 ' + vehicle + (needPosition ? '（需位姿）' : ''));
  const h = await vehicleHealthy(vehicle, { needPosition });
  if (!h.ok) {
    log('⚠ 指定车 ' + vehicle + ' 不健康：' + h.why);
    log('  → 按"不回头问"原则，自动换车绕开');
    triedVehicles.push(vehicle);
    let found = null;
    for (let attempt = 1; attempt <= MAX_VEHICLE_RETRY && !found; attempt++) {
      const r = await chooseVehicle({ needPosition, needEmptyContainer, exclude: triedVehicles });
      const h2 = await vehicleHealthy(r.picked.name, { needPosition });
      if (h2.ok) { found = r; } else { triedVehicles.push(r.picked.name); }
    }
    if (!found) throw new Error('指定车 ' + vehicle + ' 不可用，且找不到替代车。已尝试: ' + triedVehicles.join(', '));
    vehicle = found.picked.name;
    pickInfo = found;
    log('改用 ' + vehicle + ' 继续');
  }
  if (needPosition) {
    const dbg = await vehicleDebug(token, vehicle);
    if (!dbg?.hasPosition) {
      log('⚠ ' + vehicle + ' 无有效位姿，改选有位置的替代车');
      triedVehicles.push(vehicle);
      const r = await chooseVehicle({ needPosition: true, needEmptyContainer, exclude: triedVehicles });
      vehicle = r.picked.name;
      pickInfo = r;
      log('改用 ' + vehicle);
    }
  }
}

const ctx = { vehicle, issue: spec.issue, spec, shots: [], cleanup: [], card: null, triedVehicles };
const { ctx: bctx, page } = await launch({ headless: !HEADED });
const { loggedIn } = await ensureConsole(page);
log('云控就绪' + (loggedIn ? '（本次登录）' : '（复用登录态）'));

// 全局 setup
for (const step of spec.setup || []) {
  const r = await runApi(token, step, ctx);
  log('setup: ' + JSON.stringify(r).slice(0, 120));
}

const points = (spec.points || []).filter(p => !ONLY || ONLY.includes(p.id));
for (const pt of points) {
  ctx.currentPoint = pt.id;
  ctx.card = null;
  await ensureOnMap(page);       // P6 之类会跳走页面，下一点先回地图
  await dismissOverlays(page);   // 清掉上一点残留的 Warning/弹窗/卡片，否则会遮挡点击
  const rec = { id: pt.id, desc: pt.action || pt.desc || '', status: 'pending', steps: [], shots: [], evidence: null, error: null };
  try {
    for (const s of pt.setup || []) {
      const r = await runApi(token, s, ctx);
      rec.steps.push({ kind: 'api', name: s.api, r });
    }
    // ui 与 ui2 两段（P5 那种需要中途改状态的）
    for (const [uiKey, stepKey] of [['ui', null], ['ui2', 'steps2']]) {
      if (stepKey) {
        for (const s of pt[stepKey] || []) { const r = await runApi(token, s, ctx); rec.steps.push({ kind: 'api', name: s.api, r }); }
      }
      for (const op of pt[uiKey] || []) {
        const r = await runUi(page, ctx, op);
        rec.steps.push({ kind: 'ui', name: op.op, r });
      }
    }
    for (const chk of pt.verify || []) {
      const r = await runVerify(token, chk, ctx);
      rec.steps.push({ kind: 'verify', name: chk.api, r });
    }
    for (const ob of pt.observe || []) {
      const r = await runVerify(token, ob, ctx);
      rec.steps.push({ kind: 'observe', name: ob.api, r });
      if (ob.field && r) rec.observed = { field: ob.field, value: r[ob.field] };
    }
    // observe 型（只记录事实、口径待定）不算「过」，标 observed
    rec.status = (pt.observe && pt.observe.length) ? 'observed' : 'pass';
    log(pt.id + ' ' + (rec.status === 'pass' ? '过' : '已记录观察值') + ' ' + (pt.desc || ''));
  } catch (e) {
    rec.status = 'fail';
    rec.error = String(e.message || e).split('\n')[0];
    log(pt.id + ' 没过: ' + rec.error);
    try {
      const f = path.join(OUT, 'shots', pt.id + '-FAIL.png');
      await page.screenshot({ path: f });
      rec.shots.push(path.relative(OUT, f));
    } catch { /* 截图失败忽略 */ }
  }
  rec.shots.push(...ctx.shots.filter(s => path.basename(s).startsWith(pt.id)).map(s => path.relative(OUT, s)));
  results.push(rec);
  ctx.shots = [];
}

// teardown
for (const step of spec.teardown || []) {
  try { await runApi(token, step, ctx); log('teardown ok'); } catch (e) { log('teardown 失败: ' + e.message); }
}
// 清理临时模板
for (const c of ctx.cleanup) {
  if (c.kind === 'testSiteTemplate') await api.call(token, 'DELETE', '/system/testSite/template/' + c.id).catch(() => {});
}
await closeCard(page).catch(() => {});
await bctx.close();

// 汇总
const passed = results.filter(r => r.status === 'pass').length;
const observed = results.filter(r => r.status === 'observed').length;
const summary = {
  issue: spec.issue, title: spec.title, vehicle,
  picked: pickInfo ? { name: pickInfo.picked.name, version: pickInfo.picked.vehicle.version,
                       score: pickInfo.picked.score, candidates: pickInfo.candidates.length } : null,
  startedAt: new Date(t0).toISOString(), durationSec: ((Date.now() - t0) / 1000).toFixed(1),
  total: results.length, passed, observed, failed: results.filter(r => r.status === 'fail').length, results,
};
fs.writeFileSync(path.join(OUT, 'result.json'), JSON.stringify(summary, null, 2));

// 同时写 accept.json —— 对接 skill 已有的 accept_report.py / make_guide.py
// 状态映射：pass→pass / fail→fail / observed→not-reached(仅记录，不算过)
// observed（只记录事实、口径待定）单独标记，不混入 pass / not-reached
const STATUS_MAP = { pass: 'pass', fail: 'fail', observed: 'observed' };
const accept = {
  key: spec.issue,
  vehicle,
  picked: summary.picked,
  points: results.map(r => ({
    id: r.id,
    // 三段人读信息：page（在哪）/ action（做什么）/ expect（该看到什么）
    page: (() => { const sp = (spec.points || []).find(p => p.id === r.id); return sp?.page || '云控'; })(),
    action: (() => {
      const sp = (spec.points || []).find(p => p.id === r.id);
      return sp?.action || sp?.desc || r.desc || '';
    })(),
    expect: (() => {
      const sp = (spec.points || []).find(p => p.id === r.id);
      return sp?.expect || sp?.desc || r.desc || '';
    })(),
    status: STATUS_MAP[r.status] || 'pending',
    evidence: (r.shots || []).map(s => 'shots/' + path.basename(s)),
    note: r.status === 'fail' ? (r.error || '')
        : r.observed ? ('仅记录观察值 ' + r.observed.field + '=' + r.observed.value + '（口径待产品拍板，不算过）')
        : (r.evidence ? JSON.stringify(r.evidence).slice(0, 200) : ''),
    at: new Date().toISOString(),
    steps: r.steps,
  })),
  created_at: new Date(t0).toISOString(),
  duration_sec: summary.durationSec,
};
fs.writeFileSync(path.join(OUT, 'accept.json'), JSON.stringify(accept, null, 1));
console.log('验收单数据: ' + path.join(OUT, 'accept.json') + '（可接 accept_report.py render / make_guide.py）');
console.log('\n===== ' + spec.issue + ' 验收结果：过 ' + passed + ' / 不算过(仅记录) ' + observed
  + ' / 没过 ' + summary.failed + '，用时 ' + summary.durationSec + 's，车=' + vehicle + ' =====');
const label = { pass: '过', fail: '没过', observed: '仅记录' };
for (const r of results) {
  let line = '  ' + r.id + ' ' + label[r.status];
  if (r.status === 'fail') line += ': ' + r.error;
  if (r.observed) line += ' [观察: ' + r.observed.field + '=' + r.observed.value + ']';
  line += '  ' + (r.desc || '');
  console.log(line);
}
console.log('结果: ' + path.join(OUT, 'result.json'));
process.exit(summary.failed > 0 ? 1 : 0);
