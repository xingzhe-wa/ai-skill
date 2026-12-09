// lib.mjs —— headless 云控会话（持久 profile + 自动登录）
import { chromium } from 'playwright-core';
import os from 'node:os';
import path from 'node:path';
import fs from 'node:fs';

export const CONSOLE = process.env.FMS_CONSOLE || 'http://test.psa-fms.fabu.ai';
const PROFILE = process.env.FMS_PROFILE || path.join(os.homedir(), '.cache/fms-accept-v2/profile-chrome');

function creds() {
  const memo = path.join(os.homedir(), '.gemini/config/GEMINI.md');
  const m = fs.readFileSync(memo, 'utf8').match(/公司内网通用账号：`([^`]+)`\s*\/\s*`([^`]+)`/);
  if (!m) throw new Error('备忘里没有内网账号');
  return { user: m[1], pass: m[2] };
}

export async function launch({ headless = true, viewport = { width: 1640, height: 947 } } = {}) {
  fs.mkdirSync(PROFILE, { recursive: true });
  const ctx = await chromium.launchPersistentContext(PROFILE, {
    channel: 'chrome', headless, viewport, deviceScaleFactor: 1.5, locale: 'en-US',
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  return { ctx, page };
}

async function settle(page, timeoutMs = 15000) {
  const end = Date.now() + timeoutMs;
  for (;;) {
    if (page.url().includes('/login')) {
      if (await page.getByRole('textbox', { name: 'Please enter the account' }).count() > 0) return 'login';
    } else if (await page.locator('[data-testid="vehicle-tree"]').count() > 0) {
      return 'map';
    }
    if (Date.now() > end) {
      const body = (await page.locator('body').innerText().catch(() => '')).slice(0, 200);
      throw new Error('云控未就绪：url=' + page.url() + ' body=' + JSON.stringify(body));
    }
    await page.waitForTimeout(400);
  }
}

export async function ensureConsole(page) {
  await page.goto(CONSOLE + '/map', { waitUntil: 'domcontentloaded', timeout: 30000 });
  let state = await settle(page);
  if (state === 'map') return { loggedIn: false };
  const { user, pass } = creds();
  await page.getByRole('textbox', { name: 'Please enter the account' }).fill(user);
  await page.getByRole('textbox', { name: 'Please enter the password' }).fill(pass);
  await page.getByRole('button', { name: 'Sign In' }).click();
  state = await settle(page, 25000);
  if (state !== 'map') throw new Error('登录后仍未到地图：' + page.url());
  return { loggedIn: true };
}

// ---------- 地图 / 车辆树 ----------

export async function openVehicleCard(page, vehicleName) {
  await closeCard(page);   // 先确保没残留卡片，否则会命中上一次的旧 dropdown
  const treeSel = '[data-testid="vehicle-tree"]';
  const search = page.locator(treeSel + ' [data-testid="vehicle-tree-search"]');
  const find = async () => {
    await search.fill(vehicleName);
    await page.waitForTimeout(900);
    return page.locator(treeSel + ' .ant-tree-treenode').filter({ hasText: vehicleName }).first();
  };
  let node = await find();
  if (await node.count() === 0) {
    await page.locator(treeSel + ' .ant-radio-wrapper').filter({ hasText: /^All/ }).click();
    await page.waitForTimeout(1500);
    node = await find();
  }
  if (await node.count() === 0) throw new Error('车辆树里找不到 ' + vehicleName);
  await node.locator('[class*=detailIcon]').click();
  await page.waitForTimeout(1200);
  const card = page.locator('.ant-dropdown')
    .filter({ has: page.locator('[data-testid="operation-menu-item"]') }).last();
  if (!(await card.isVisible())) throw new Error('操作卡没打开');
  return card;
}

export async function closeCard(page) {
  // 卡片是 antd Dropdown：点空白处关闭；多点几个位置确保关掉
  for (const [x, y] of [[700, 800], [300, 700], [900, 300]]) {
    await page.mouse.click(x, y).catch(() => {});
    await page.waitForTimeout(300);
    const open = await page.locator('.ant-dropdown')
      .filter({ has: page.locator('[data-testid="operation-menu-item"]') }).count();
    if (open === 0) return true;
  }
  await page.keyboard.press('Escape').catch(() => {});
  await page.waitForTimeout(400);
  return (await page.locator('.ant-dropdown')
    .filter({ has: page.locator('[data-testid="operation-menu-item"]') }).count()) === 0;
}

/** 操作卡上某个菜单项：{disabled, text, label} */
export async function menuItem(card, code) {
  const el = card.locator('[data-code="' + code + '"]');
  if (await el.count() === 0) return null;
  return el.evaluate(node => ({
    disabled: node.getAttribute('data-disabled') === 'true',
    text: node.textContent.trim(),
    permission: node.getAttribute('data-permission'),
  }));
}

/** 悬停菜单项拿 tooltip */
export async function tooltipOf(page, card, code) {
  const el = card.locator('[data-code="' + code + '"]');
  const box = await el.boundingBox();
  if (!box) return null;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.waitForTimeout(1000);
  const tips = await page.locator('.ant-tooltip:visible').allInnerTexts();
  return tips.map(t => t.trim()).filter(Boolean)[0] || null;
}

/** 点菜单项 */
export async function clickMenuItem(page, card, code) {
  await card.locator('[data-code="' + code + '"]').click();
  await page.waitForTimeout(1500);
}

/** 当前可见的 modal 文本列表 */
export async function visibleModals(page) {
  return page.locator('.ant-modal:visible').evaluateAll(els =>
    els.map(e => e.innerText.replace(/\s+/g, ' ').trim()));
}

/** 当前 toast 文本 */
export async function toasts(page) {
  return page.locator('.ant-message-notice').allInnerTexts().catch(() => []);
}

/** 选桩弹窗：选第 n 个充电桩并确认 */
export async function confirmChargingStation(page, index = 0) {
  const modal = page.locator('.ant-modal:visible').filter({ hasText: 'Select Charging Point' }).first();
  await modal.waitFor({ state: 'visible', timeout: 8000 });
  const radios = modal.locator('input[type=radio]');
  await radios.nth(index).click();
  await page.waitForTimeout(600);
  const rows = await modal.locator('tbody tr').evaluateAll(els => els.map(e => e.innerText.replace(/\s+/g, ' ').trim()));
  await modal.locator('button').filter({ hasText: /^Confirm$/ }).click();
  await page.waitForTimeout(2500);
  return { rows, station: rows[index] };
}

/** 当前登录用户名（页面右上角） */
export async function currentUser(page) {
  const t = await page.locator('body').innerText().catch(() => '');
  const m = t.match(/\b(wuan|[a-z]{2,20})\b\s*$/m);
  return m ? m[1] : null;
}
