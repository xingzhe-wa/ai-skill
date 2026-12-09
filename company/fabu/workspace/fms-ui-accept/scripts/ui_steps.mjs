#!/usr/bin/env node
// 可见 Chrome 跑一组步骤并截图（规则 5 的截图来源）。用系统 Chrome + 一个持久的 profile 目录：
// 第一次登录云控之后登录态一直留着，以后每次开窗都是已登录的；窗口可见，用户能实时看着跑。
//
//   node ui_steps.mjs --login [--url http://test.psa-fms.fabu.ai]
//       第一次用：打开云控，等你在弹出的窗口里登录完，回到终端按回车结束（登录态存进 profile）
//   node ui_steps.mjs --steps steps.json --out <ui-accept 目录>
//       按顺序跑步骤；截图存到 <out>/shots/，每张都核过存在且非空；任何一步失败就停下，留 error-<n>.png
//   步骤（JSON 数组，按顺序）：
//     {"open": "http://…"}                              打开页面（等网络空闲）
//     {"click": "选择器"}   {"fill": ["选择器", "文本"]}   {"press": "Enter"}
//     {"wait": "text=某段文字", "timeout": 15000}         text= 开头按可见文字等，否则按选择器等；数字就睡这么久
//     {"eval": "JS 表达式", "save": "name.txt"}          在页面里求值，结果打印（可存到 shots/name.txt）
//     {"shot": "01-弹窗.png", "note": "看什么"}           全页截图 → shots/01-弹窗.png
//   可选：--profile <dir>（默认 ~/.config/fms-ui-accept/chrome-profile）、--headless（自检用，不弹窗）、--width/--height
//   Playwright 用全局装的（npm root -g），浏览器用系统 Chrome，不用另下浏览器。
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import path from "node:path";
import fs from "node:fs";
import os from "node:os";

const require = createRequire(import.meta.url);
const CONSOLE_URL = process.env.FMS_UI_ACCEPT_CONSOLE_URL || "http://test.psa-fms.fabu.ai";

function arg(name, dflt) {
  const i = process.argv.indexOf("--" + name);
  return i > 0 && process.argv[i + 1] !== undefined ? process.argv[i + 1] : dflt;
}
const flag = (name) => process.argv.includes("--" + name);

function loadPlaywright() {
  try {
    return require("playwright");
  } catch (e) {
    const root = execSync("npm root -g", { encoding: "utf8" }).trim();
    return require(path.join(root, "playwright"));
  }
}

function readSteps() {
  const inline = arg("steps-json");
  if (inline) return JSON.parse(inline);
  const file = arg("steps");
  if (!file) {
    console.error("要 --steps <文件> 或 --steps-json '[…]'（或 --login）");
    process.exit(2);
  }
  const steps = JSON.parse(fs.readFileSync(file, "utf8"));
  if (!Array.isArray(steps)) {
    console.error("步骤必须是 JSON 数组");
    process.exit(2);
  }
  return steps;
}

async function launch() {
  const { chromium } = loadPlaywright();
  const profile = arg("profile", path.join(os.homedir(), ".config", "fms-ui-accept", "chrome-profile"));
  fs.mkdirSync(profile, { recursive: true });
  // --direct：绕过 macOS 系统代理直连（curl 直连通但 Chrome 走系统代理会被代理客户端拦成 ERR_BLOCKED_BY_CLIENT）
  const args = flag("direct") ? ["--proxy-server=direct://", "--proxy-bypass-list=*"] : [];
  return chromium.launchPersistentContext(profile, {
    channel: "chrome",
    headless: flag("headless"),
    viewport: { width: Number(arg("width", 1600)), height: Number(arg("height", 900)) },
    acceptDownloads: true,
    args,
  });
}

async function waitEnter(minutes) {
  process.stdin.setEncoding("utf8");
  return new Promise((resolve) => {
    const t = setTimeout(resolve, minutes * 60 * 1000);
    process.stdin.once("data", () => { clearTimeout(t); resolve(); });
  });
}

async function runStep(page, step, out) {
  const timeout = step.timeout || 15000;
  if (step.open) {
    await page.goto(step.open, { waitUntil: "networkidle", timeout: Math.max(timeout, 30000) });
    console.log("OPEN " + page.url());
  } else if (step.click) {
    await page.click(step.click, { timeout });
  } else if (step.fill) {
    await page.fill(step.fill[0], String(step.fill[1]), { timeout });
  } else if (step.press) {
    await page.keyboard.press(step.press);
  } else if (step.wait !== undefined) {
    if (typeof step.wait === "number") await page.waitForTimeout(step.wait);
    else await page.waitForSelector(step.wait, { state: "visible", timeout });
  } else if (step.eval) {
    const v = await page.evaluate(step.eval);
    const text = typeof v === "string" ? v : JSON.stringify(v, null, 1);
    if (step.save) {
      const f = path.join(out, "shots", step.save);
      fs.mkdirSync(path.dirname(f), { recursive: true });
      fs.writeFileSync(f, text + "\n");
      console.log("SAVE " + f);
    } else {
      console.log("EVAL " + (text.length > 2000 ? text.slice(0, 2000) + "…" : text));
    }
  } else if (step.shot) {
    const f = path.join(out, "shots", step.shot);
    fs.mkdirSync(path.dirname(f), { recursive: true });
    await page.screenshot({ path: f, fullPage: true });
    if (!fs.existsSync(f) || fs.statSync(f).size === 0) throw new Error("截图没落盘或是空的：" + f);
    console.log("SHOT " + f + (step.note ? "  # " + step.note : ""));
  } else {
    throw new Error("不认识的步骤：" + JSON.stringify(step));
  }
}

async function main() {
  if (flag("login")) {
    const ctx = await launch();
    const page = ctx.pages()[0] || (await ctx.newPage());
    await page.goto(arg("url", CONSOLE_URL), { waitUntil: "domcontentloaded", timeout: 30000 });
    console.log("已在弹出的 Chrome 窗口打开 " + page.url());
    console.log("请在窗口里登录云控（验证码 / MFA 自己过），登录完回到这里按回车…");
    await waitEnter(15);
    const out = arg("out", path.join(os.homedir(), ".config", "fms-ui-accept"));
    fs.mkdirSync(out, { recursive: true });
    const f = path.join(out, "login-check.png");
    await page.screenshot({ path: f });
    console.log("SHOT " + f + "  # 登录后首屏，看一眼是不是已登录");
    await ctx.close();
    return;
  }
  const steps = readSteps();
  const out = path.resolve(arg("out", process.cwd()));
  fs.mkdirSync(path.join(out, "shots"), { recursive: true });
  const ctx = await launch();
  const page = ctx.pages()[0] || (await ctx.newPage());
  let failed = null;
  try {
    for (let i = 0; i < steps.length; i++) {
      try {
        await runStep(page, steps[i], out);
      } catch (e) {
        failed = { i, step: steps[i], error: String(e.message || e).split("\n")[0] };
        const f = path.join(out, "shots", "error-" + (i + 1) + ".png");
        await page.screenshot({ path: f, fullPage: true }).catch(() => {});
        break;
      }
    }
  } finally {
    await ctx.close();
  }
  if (failed) {
    console.error("第 " + (failed.i + 1) + " 步失败：" + JSON.stringify(failed.step) + "\n  " + failed.error +
      "\n  现场截图 shots/error-" + (failed.i + 1) + ".png（登录过期 / 选择器变了 / 页面没出来，先看图再改）");
    process.exit(1);
  }
  console.log("STEPS OK " + steps.length);
}

main().catch((e) => {
  console.error(String(e.message || e));
  process.exit(1);
});
