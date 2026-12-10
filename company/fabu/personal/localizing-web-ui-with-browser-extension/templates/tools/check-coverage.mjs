#!/usr/bin/env node
// 加载插件访问测试环境，统计每页未翻译的可见英文文案，并截中文版截图。
// 用法：node tools/check-coverage.mjs --base https://<app-host> [--pages pages.json] [--state <storage-state.json>] [--login-wait-ms 600000]
// pages.json：[["route", waitMs], ...]；--state 为 Playwright storageState（cookies + localStorage），缺失或失效时弹窗让用户登录并保存到该路径。
// 登录态：优先读 --state 指定的 Playwright storageState（cookies + localStorage）；没有则弹窗让用户登录一次。
// 需要 playwright：npm i playwright --registry=https://registry.npmjs.org（本机已有 Chrome 时无需下载浏览器）
const { chromium } = await import(process.env.PLAYWRIGHT_PATH || 'playwright');
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const BASE = opt('--base', 'https://<app-host>');
const STATE = opt('--state', join(root, 'build', 'storage-state.json')); // 含登录令牌：build/ 不要提交
const EXT = join(root, 'extension');
const OUT = join(root, 'build', 'shots');
const PROFILE = join(root, 'build', 'chrome-profile');
mkdirSync(OUT, { recursive: true });

const LOGIN_RE = /\/login/; // 登录页路径特征，按应用调整
const PAGES = existsSync(opt('--pages', '')) ? JSON.parse(readFileSync(opt('--pages', ''), 'utf8')) : [['', 8000]]; // 默认只验收首页

// Chrome 137+ 正式版忽略 --load-extension，因此这里把 content.js 连同字典直接注入页面（page world），
// 逻辑与真实插件一致；真实插件请在 chrome://extensions 以“加载已解压的扩展程序”人工验证。
const ctx = await chromium.launchPersistentContext(PROFILE, { channel: 'chrome', headless: process.env.HEADLESS === '1', viewport: { width: 1600, height: 900 } });
const dictJson = readFileSync(join(EXT, 'dict', 'zh-CN.json'), 'utf8');
const contentJs = readFileSync(join(EXT, 'content.js'), 'utf8');
await ctx.addInitScript(`(() => {
  const DICT = ${JSON.stringify(dictJson)};
  window.chrome = window.chrome || {};
  window.chrome.runtime = { getURL: () => 'data:application/json;charset=utf-8,' + encodeURIComponent(DICT), onMessage: { addListener() {} } };
  window.chrome.storage = { local: { get: (_k, cb) => cb({}), set() {} }, onChanged: { addListener() {} } };
})();\n${contentJs.replace(/<\/script/g, '<\\/script')}`);
// 注入登录态
if (existsSync(STATE)) {
  const st = JSON.parse(readFileSync(STATE, 'utf8'));
  if (st.cookies?.length) await ctx.addCookies(st.cookies);
  const origin = st.origins?.find((o) => BASE.startsWith(o.origin));
  if (origin) await ctx.addInitScript((items) => { try { for (const { name, value } of items) if (!localStorage.getItem(name)) localStorage.setItem(name, value); } catch {} }, origin.localStorage);
}
const page = ctx.pages()[0] || await ctx.newPage();
await page.goto(`${BASE}/map`, { waitUntil: 'networkidle', timeout: 60000 }).catch(() => {});
await page.waitForTimeout(3000);
if (LOGIN_RE.test(page.url())) {
  console.log('请在弹出的窗口登录...');
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 600000 }).catch(() => {});
  if (LOGIN_RE.test(page.url())) { console.log('登录超时'); await ctx.close(); process.exit(1); }
  await ctx.storageState({ path: STATE });
}

const result = { base: BASE, at: new Date().toISOString(), pages: [] };
for (const [route, wait] of PAGES) {
  const file = route.replace(/[/?=]/g, '__') + '.png';
  try {
    await page.goto(`${BASE}/${route}`, { waitUntil: 'networkidle', timeout: 60000 });
    await page.waitForTimeout(wait);
    // 如需打开面板/弹窗再统计，在此按应用加交互
    const info = await page.evaluate(() => {
      const stats = window.__fmsI18n ? window.__fmsI18n.stats() : null;
      const miss = window.__fmsI18n ? window.__fmsI18n.miss() : [];
      // 可见英文文本节点
      const visibleEn = new Set();
      const it = document.createNodeIterator(document.body, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = it.nextNode())) {
        const t = n.nodeValue.replace(/\s+/g, ' ').trim();
        if (!/[A-Za-z]{3,}/.test(t) || /[一-鿿]/.test(t)) continue;
        const el = n.parentElement; if (!el) continue;
        if (['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(el.tagName)) continue;
        const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
        const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
        visibleEn.add(t.slice(0, 120));
      }
      return { enabled: document.documentElement.getAttribute('data-fms-i18n'), stats, miss, visibleEn: [...visibleEn] };
    });
    await page.screenshot({ path: join(OUT, 'zh-' + file) });
    result.pages.push({ route, ...info });
    console.log(`${route}: hits=${info.stats?.hits} miss=${info.miss.length} visibleEn=${info.visibleEn.length}`);
  } catch (e) { result.pages.push({ route, error: String(e).slice(0, 200) }); console.log('fail', route, String(e).slice(0, 120)); }
}
// 汇总未翻译文案（按出现页数排序）
const SKIP = (JSON.parse(dictJson).skip || []).map((r) => new RegExp(r));
const agg = new Map();
for (const p of result.pages) for (const t of (p.visibleEn || [])) { if (SKIP.some((r) => r.test(t))) continue; agg.set(t, (agg.get(t) || 0) + 1); }
result.untranslated = [...agg.entries()].sort((a, b) => b[1] - a[1]).map(([text, pages]) => ({ text, pages }));
writeFileSync(join(root, 'build', 'coverage.json'), JSON.stringify(result, null, 2));
console.log(`untranslated visible texts: ${result.untranslated.length} -> build/coverage.json`);
await ctx.close();
