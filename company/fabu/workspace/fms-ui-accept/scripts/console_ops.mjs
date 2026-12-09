// fms-ui-accept · 云控页面操作库（在 ZCode node_repl 里用，2026-12-02 从 277814 实战提炼）
//
// 用法（每个 js 调用都要重新 bootstrap，bindings 不跨调用）：
//   const ops = await import(pathToFileURL("<skill>/scripts/console_ops.mjs").href);
//   const ctx = await ops.bootstrap();            // { browser, tab }
//   await ops.ensureConsole(ctx);                 // 打开/复用云控标签，登录态在 iab profile
//   await ops.clickAdjust(ctx, "egress");         // 点弹窗里的 Adjust（DOM 定位，不靠坐标）
//   await ops.pickBF(ctx, "egress", 2045);        // 投影世界坐标→屏幕，微扫命中 BF 格
//   await ops.confirmModal(ctx);                  // 点 Confirm，返回 toast 文本
//   await ops.shot(ctx, "/path/out.png");
//
// 知识出处（改动前先核对）：
// - 选点必须命中 lane；BF 格（BF2001–2127）自身是 lane：世界 x 3879.6–3894.7、每格沿 y 4m、间隔 2m
//   （mapUnit.sceneElements，BF2001 边界中心 ≈ (3887.1, 27058.5)，格距 6m）
// - 投影：scene = utm − portCenter(3810, 26570)（fms-display/src/renderer/Constants/configs.ts），
//   用 Modal 渲染器的 orthographicCamera 矩阵投到 CSS 像素
// - 校验分工：范围在前端（Exceeded toast）；间距 48m / QC 21.5/26.5m 在后端（Confirm 后 axios 拦截器 toast）
// - 泊位走廊之外的点击静默无效（不构成选点）
// - 登录：LDAP 用全局备忘 ~/.gemini/config/GEMINI.md 的公司内网账号（用户 2026-11-26 授权）
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const CONSOLE_URL = process.env.FMS_UI_ACCEPT_CONSOLE_URL || "http://test.psa-fms.fabu.ai";
const MEMO = path.join(os.homedir(), ".gemini/config/GEMINI.md");
const PORT_CENTER = { x: 3810, y: 26570 };
const BF_X_CENTER = 3887.15;           // BF 格带的 x 中心（全部格相同）
const BF_Y_TOP = 27058.5;              // BF2001 的 y 中心
const BF_STEP = 6;                     // 相邻格的 y 间距
const esc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export async function bootstrap() {
  const root = process.env.ZCODE_PLUGIN_ROOT ?? process.env.CLAUDE_PLUGIN_ROOT;
  if (!root) throw new Error("browser plugin root unavailable");
  const { join } = await import("node:path");
  const { pathToFileURL } = await import("node:url");
  const { setupBrowserRuntime } = await import(pathToFileURL(join(root, "scripts", "browser-client.mjs")).href);
  await setupBrowserRuntime({ globals: globalThis });
  const browser = await agent.browsers.get("iab");
  return { browser };
}

export async function ensureTab(ctx, url = CONSOLE_URL) {
  const tabs = await ctx.browser.tabs.list();
  const hit = tabs.find((t) => (t.url || "").startsWith(url));
  if (hit) return ctx.browser.tabs.get(hit.id);
  const users = await ctx.browser.user.openTabs();
  const uhit = users.find((t) => (t.url || "").startsWith(url));
  if (uhit) return ctx.browser.user.claimTab(uhit);
  const tab = await ctx.browser.tabs.new();
  await tab.goto(url);
  await tab.playwright.waitForLoadState({ state: "domcontentloaded" });
  return tab;
}

export async function ensureConsole(ctx) {
  ctx.tab = await ensureTab(ctx);
  if ((await ctx.tab.url()).includes("/login")) await login(ctx);
  for (let i = 0; i < 10; i++) {
    if (!(await ctx.tab.url()).includes("/login")) break;
    await ctx.tab.playwright.waitForTimeout(2000);
  }
  if ((await ctx.tab.url()).includes("/login")) throw new Error("仍在登录页：需要人工登录（验证码/MFA 交还用户）");
  await ctx.tab.playwright.waitForTimeout(3000);
  return ctx.tab;
}

async function login(ctx) {
  const memo = fs.readFileSync(MEMO, "utf8");
  const m = memo.match(/公司内网通用账号：`([^`]+)`\s*\/\s*`([^`]+)`/);
  if (!m) throw new Error("备忘里没有内网账号");
  const acc = ctx.tab.playwright.getByRole("textbox", { name: "Please enter the account" });
  const pwd = ctx.tab.playwright.getByRole("textbox", { name: "Please enter the password" });
  if ((await acc.count()) !== 1 || (await pwd.count()) !== 1) throw new Error("登录框定位不唯一");
  await acc.fill(m[1]);
  await pwd.fill(m[2]);
  await ctx.tab.playwright.getByRole("button", { name: "Sign In" }).click();
}

export async function shot(ctx, file) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const png = await ctx.tab.screenshot();
  fs.writeFileSync(file, png);
  return file;
}

/** 轮询等 DOM 快照出现匹配文本（默认 8s）；返回整个快照。 */
export async function waitText(ctx, re, timeoutMs = 8000) {
  const rx = typeof re === "string" ? new RegExp(esc(re)) : re;
  const end = Date.now() + timeoutMs;
  for (;;) {
    const snap = await ctx.tab.playwright.domSnapshot();
    if (rx.test(snap)) return snap;
    if (Date.now() > end) throw new Error("等待超时：" + rx);
    await ctx.tab.playwright.waitForTimeout(400);
  }
}

/** 点击船身（泊位上的船屏幕坐标基本不动；新的泊位组合先用 shot 看一眼）。 */
export async function clickVessel(ctx, x, y) {
  await ctx.tab.cua.click({ x, y });
  await waitText(ctx, /Vessel Voyage Code/);
}

/** 点弹窗里某行的 Adjust（DOM 定位：标签文本 → 所在行 → Adjust 按钮）。 */
export async function clickAdjust(ctx, side) {
  const label = side === "egress" ? "egress travel buffer:" : "ingress travel buffer:";
  const ok = await ctx.tab.playwright.evaluate((lbl) => {
    const el = [...document.querySelectorAll("div,span,p")].find(
      (e) => e.children.length === 0 && e.textContent.trim() === lbl);
    if (!el) return "no-label";
    let row = el.parentElement;
    while (row && ![...row.querySelectorAll("button")].some((b) => b.textContent.trim() === "Adjust")) {
      row = row.parentElement;
      if (row.classList.contains("ant-modal-content") || row === document.body) return "no-row";
    }
    const btn = row && [...row.querySelectorAll("button")].find((b) => b.textContent.trim() === "Adjust");
    if (!btn) return "no-button";
    btn.click();
    return "clicked";
  }, label);
  if (ok !== "clicked") throw new Error("点不到 Adjust：" + ok + "（船身弹窗没开？）");
  await waitText(ctx, new RegExp("Select " + (side === "egress" ? "Egress" : "Ingress") + " Travel Buffer"));
}

/** Modal 渲染器实例（React fiber 找 orthographicCamera），缓存在 window.__mr。 */
async function renderer(ctx) {
  return ctx.tab.playwright.evaluate(() => {
    if (window.__mr && window.__mr.orthographicCamera) return "cached";
    // 选点对话框的画布在 .ant-modal 里（1990×1008）；底图更大（2440×1360），别拿错
    const cv = document.querySelector(".ant-modal canvas") ||
      [...document.querySelectorAll("canvas")].sort((a, b) => b.width * b.height - a.width * a.height)[0];
    if (!cv) return "no-canvas";
    let el = cv, fk = null;
    for (let i = 0; i < 12 && el; i++) {
      fk = Object.keys(el).find((k) => k.startsWith("__reactFiber"));
      if (fk) break;
      el = el.parentElement;
    }
    if (!fk) return "no-fiber";
    let fiber = el[fk];
    for (let i = 0; i < 100 && fiber; i++) {
      let hs = fiber.memoizedState;
      for (let j = 0; j < 40 && hs; j++) {
        for (const cur of [hs.memoizedState && hs.memoizedState.current, hs.ref && hs.ref.current]) {
          if (cur && cur.orthographicCamera) { window.__mr = cur; return "cached"; }
        }
        hs = hs.next;
      }
      fiber = fiber.return;
    }
    return "no-renderer";
  }).then((s) => {
    if (s !== "cached") throw new Error("渲染器实例找不到：" + s);
    return ctx.tab.playwright.evaluate(() => {
      const cam = window.__mr.orthographicCamera.camera;
      const el = window.__mr.renderer.domElement;
      return { rect: el.getBoundingClientRect(), mvi: cam.matrixWorldInverse.elements, pm: cam.projectionMatrix.elements, zoom: cam.zoom };
    });
  });
}

/** 世界坐标(utm) → 屏幕 CSS 坐标。 */
export async function project(ctx, utmX, utmY) {
  const { rect, mvi, pm } = await renderer(ctx);
  const apply = (v, m) => [m[0]*v[0]+m[4]*v[1]+m[8]*v[2]+m[12], m[1]*v[0]+m[5]*v[1]+m[9]*v[2]+m[13], m[2]*v[0]+m[6]*v[1]+m[10]*v[2]+m[14]];
  const c = apply([utmX - PORT_CENTER.x, utmY - PORT_CENTER.y, 0], mvi);
  const n = apply(c, pm);
  return { x: Math.round(rect.left + (n[0] + 1) / 2 * rect.width), y: Math.round(rect.top + (1 - n[1]) / 2 * rect.height) };
}

export function bfCellUtm(n) {
  return { x: BF_X_CENTER, y: BF_Y_TOP - (n - 2001) * BF_STEP };
}

/** 在选点对话框里选中某个 BF 格：投影 → 微扫（±2px）→ 等选中文本出现。 */
export async function pickBF(ctx, side, bf) {
  const base = await project(ctx, ...(Object.values(bfCellUtm(bf))));
  const signal = new RegExp((side === "egress" ? "Egress" : "Ingress") + " travel buffer: BF" + bf + "\\b");
  const offsets = [[0, 0], [1, 0], [-1, 0], [0, -1], [1, -1], [2, 0], [0, 1], [2, 1], [-2, 0]];
  for (const [dx, dy] of offsets) {
    await ctx.tab.cua.click({ x: base.x + dx, y: base.y + dy });
    await ctx.tab.playwright.waitForTimeout(350);
    if ((await ctx.tab.playwright.getByText(signal).count()) > 0) return { bf, at: [base.x + dx, base.y + dy] };
  }
  throw new Error("BF" + bf + " 微扫未命中（投影或格号不对，先 project() 核坐标）");
}

/** 点 Confirm，等后端结果；返回 { ok, toast }。 */
export async function confirmModal(ctx) {
  await ctx.tab.playwright.getByRole("button", { name: "Confirm" }).click();
  const end = Date.now() + 8000;
  for (;;) {
    const snap = await ctx.tab.playwright.domSnapshot();
    const line = snap.split("\n").find((l) => /adjusted successfully|insufficient|distance to|Exceeded/i.test(l));
    if (line) return { ok: /successfully/.test(line), toast: line.trim().replace(/^- generic: /, "") };
    if (Date.now() > end) throw new Error("Confirm 后 8s 无 toast");
    await ctx.tab.playwright.waitForTimeout(400);
  }
}

/** 读船身弹窗里两行 buffer 的当前值。 */
export async function popupBuffers(ctx) {
  return ctx.tab.playwright.evaluate(() => {
    const text = document.body.textContent || "";
    const pick = (k) => (text.match(new RegExp(k + "\\\\s*BF2\\\\d{3} \\\\([^)]*\\\\)")) || [])[0] || null;
    return { egress: pick("egress travel buffer:"), ingress: pick("ingress travel buffer:") };
  });
}

/** 步骤脚本回放：steps = [{op:"clickVessel"|"clickAdjust"|"pickBF"|"confirmModal"|"waitText"|"shot"|"clickScreen", ...}] */
export async function runSteps(ctx, steps, outDir) {
  const log = [];
  for (const [i, s] of steps.entries()) {
    try {
      let r = null;
      if (s.op === "clickScreen") r = await ctx.tab.cua.click({ x: s.x, y: s.y });
      else if (s.op === "clickVessel") { await clickVessel(ctx, s.x, s.y); r = "popup"; }
      else if (s.op === "clickAdjust") { await clickAdjust(ctx, s.side); r = "modal"; }
      else if (s.op === "pickBF") r = await pickBF(ctx, s.side, s.bf);
      else if (s.op === "confirmModal") r = await confirmModal(ctx);
      else if (s.op === "waitText") r = await waitText(ctx, s.re, s.timeoutMs);
      else if (s.op === "shot") r = await shot(ctx, path.join(outDir, s.name));
      else if (s.op === "assert") r = (await ctx.tab.playwright.getByText(s.re).count()) > 0 ? "match" : (() => { throw new Error("断言失败：" + s.re); })();
      log.push({ n: i + 1, op: s.op, ok: true, r });
      if (s.pauseMs) await ctx.tab.playwright.waitForTimeout(s.pauseMs);
    } catch (e) {
      log.push({ n: i + 1, op: s.op, ok: false, err: String(e.message || e).split("\n")[0] });
      await shot(ctx, path.join(outDir, "steps-error-" + (i + 1) + ".png"));
      return { ok: false, at: i + 1, log };
    }
  }
  return { ok: true, log };
}
