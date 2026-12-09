// api.mjs —— 云控后端接口（造场景 / 取证，比点 UI 快一个数量级）
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const CONSOLE = process.env.FMS_CONSOLE || 'http://test.psa-fms.fabu.ai';
export const BASE = CONSOLE + '/fabu-api';

function creds() {
  const memo = path.join(os.homedir(), '.gemini/config/GEMINI.md');
  const m = fs.readFileSync(memo, 'utf8').match(/公司内网通用账号：`([^`]+)`\s*\/\s*`([^`]+)`/);
  if (!m) throw new Error('备忘里没有内网账号：' + memo);
  return { user: m[1], pass: m[2] };
}

let cached = null;
/** 登录取 token（进程内缓存） */
export async function login() {
  if (cached) return cached;
  const { user, pass } = creds();
  const r = await fetch(BASE + '/system/user/login', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: user, password: pass }),
  });
  const j = await r.json();
  if (!j.data?.token) throw new Error('登录失败: ' + JSON.stringify(j).slice(0, 200));
  cached = j.data.token;
  return cached;
}

export async function call(token, method, url, body) {
  const r = await fetch(BASE + url, {
    method,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await r.text();
  let json = null;
  try { json = JSON.parse(text); } catch { /* 非 JSON 响应 */ }
  return { status: r.status, json, text };
}

// ---------- 读 ----------

export async function listAll(token) {
  const r = await call(token, 'GET', '/system/vehicle/listAll');
  return r.json?.data || [];
}

export async function getVehicle(token, name) {
  const v = (await listAll(token)).find(x => x.vehicleName === name);
  if (!v) return null;
  const d = await call(token, 'GET', '/system/vehicle/' + v.id);
  return d.json?.data || null;
}

/** 车端心跳 10s 内才算在线（后端 refreshOnlineVehicleNames 口径） */
export async function onlineVehicles(token) {
  const r = await call(token, 'GET', '/system/vehicle/listOnlineVehicleNames');
  return r.json?.data?.vehicleNames || [];
}

/** 活跃执行任务（TestSite + LiveOperation，状态 NOT_STARTED/RUNNING/PAUSED） */
export async function activeExecutions(token) {
  const r = await call(token, 'GET', '/system/liveOperation/execution/list?current=1&size=500');
  const d = r.json?.data;
  return (d?.list || d?.records || []);
}

export async function userActivity(token, { vehicle, size = 200 } = {}) {
  const q = '/system/operateLog/userActivity?current=1&size=' + size
    + (vehicle ? '&vehicleName=' + encodeURIComponent(vehicle) : '');
  const r = await call(token, 'GET', q);
  const d = r.json?.data;
  return (d?.records || []);
}

export async function jobOrders(token, name, size = 10) {
  const r = await call(token, 'GET', '/system/jobOrder/page?current=1&size=' + size + '&vehicleName=' + name);
  return r.json?.data?.records || [];
}

export async function solaceMessages(token, { vehicle, size = 20, messageType } = {}) {
  const q = '/system/solace-message-log/page?current=1&size=' + size
    + (vehicle ? '&vehicleName=' + encodeURIComponent(vehicle) : '')
    + (messageType ? '&messageType=' + encodeURIComponent(messageType) : '');
  const r = await call(token, 'GET', q);
  return r.json?.data?.records || [];
}

// ---------- 写（造场景） ----------

export async function setMode(token, name, mode) {
  return call(token, 'POST', '/system/vehicle/changeMode', { vehicleName: name, opMode: mode });
}
export async function setOverride(token, name, on) {
  return call(token, 'POST', '/system/vehicle/override', { vehicleName: name, override: on });
}
export async function suspend(token, name) {
  return call(token, 'POST', '/system/vehicle/suspend/' + name);
}
export async function resume(token, name) {
  return call(token, 'POST', '/system/vehicle/resume/' + name);
}
export async function moveToPoint(token, name, utmX, utmY) {
  return call(token, 'POST', '/system/jobOrder/moveToPoint', { vehicleName: name, location: { utmX, utmY } });
}
export async function moveToChargingSt(token, name, cp) {
  return call(token, 'POST', '/system/jobOrder/moveToChargingSt', { vehicleName: name, chargingName: cp });
}
export async function moveToCharging(token, name, cp) {
  return call(token, 'POST', '/system/jobOrder/moveToCharging', { vehicleName: name, chargingName: cp });
}

/** 轮询直到条件满足；返回最后一次采样 */
export async function waitFor(fn, { timeoutMs = 20000, intervalMs = 500, desc = 'condition' } = {}) {
  const end = Date.now() + timeoutMs;
  let last;
  for (;;) {
    last = await fn();
    if (last) return last;
    if (Date.now() > end) throw new Error('等待超时(' + timeoutMs + 'ms): ' + desc);
    await new Promise(r => setTimeout(r, intervalMs));
  }
}
