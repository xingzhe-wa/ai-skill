#!/usr/bin/env node
/**
 * Render + interaction self-check for a built star-map HTML.
 *
 *   node verify_starmap.mjs out.html [--shots DIR] [--keep]
 *
 * Checks: no console/page errors, every node lands in the viewport, sequence
 * numbers are continuous, view presets keep their nodes, timeline filtering
 * works, search counts, and exports produce files. Exits non-zero on failure.
 */
// playwright may be installed globally rather than next to this script
async function loadPlaywright() {
  const tries = ["playwright", "playwright-core"];
  const { execSync } = await import("node:child_process");
  try { const r = execSync("npm root -g", { encoding: "utf8" }).trim(); tries.push(r + "/playwright/index.mjs"); } catch {}
  for (const spec of tries) {
    try { return await import(spec); } catch {}
  }
  console.error("verify_starmap.mjs needs playwright:  npm i -g playwright");
  process.exit(3);
}
const { chromium } = await loadPlaywright();
import { pathToFileURL } from "node:url";
import { mkdirSync, existsSync } from "node:fs";
import { resolve, dirname } from "node:path";

const args = process.argv.slice(2);
const file = args.find((a) => !a.startsWith("--"));
const shotsIdx = args.indexOf("--shots");
const shots = shotsIdx >= 0 ? resolve(args[shotsIdx + 1]) : null;
if (!file) {
  console.error("usage: node verify_starmap.mjs out.html [--shots DIR]");
  process.exit(2);
}
if (!existsSync(file)) {
  console.error("not found: " + file);
  process.exit(2);
}
if (shots) mkdirSync(shots, { recursive: true });

const failures = [];
const check = (ok, label, extra) => {
  console.log((ok ? "  ok   " : "  FAIL ") + label + (extra ? "  " + JSON.stringify(extra) : ""));
  if (!ok) failures.push(label);
};

// prefer bundled browsers; fall back to an installed Chrome/Edge/Chromium
let browser = null;
const launchErrors = [];
for (const opts of [{}, { channel: "chrome" }, { channel: "msedge" }, { channel: "chromium" }]) {
  try { browser = await chromium.launch(opts); break; } catch (e) { launchErrors.push(e.message.split("\n")[0]); }
}
if (!browser) {
  console.error("cannot launch a browser:\n  " + launchErrors.join("\n  "));
  console.error("install one with:  npx playwright install chromium");
  process.exit(3);
}
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: shots ? 2 : 1 });
const issues = [];
page.on("pageerror", (e) => issues.push("pageerror: " + e.message));
page.on("console", (m) => { if (m.type() === "error") issues.push("console: " + m.text()); });

await page.goto(pathToFileURL(resolve(file)).href, { waitUntil: "load" });
await page.waitForTimeout(7000);

const snapshot = () =>
  page.evaluate(() => {
    const st = document.querySelector(".sm-stage").getBoundingClientRect();
    const ns = window.STARMAP.nodes.filter((n) => !n.hidden);
    const pts = ns.map((n) => ({
      x: n.x * window.STARMAP.view.k + window.STARMAP.view.tx,
      y: n.y * window.STARMAP.view.k + window.STARMAP.view.ty,
    }));
    return {
      visible: ns.length,
      inView: pts.filter((p) => p.x > -2 && p.x < st.width + 2 && p.y > -2 && p.y < st.height + 2).length,
      mode: window.STARMAP.view.mode,
      k: +window.STARMAP.view.k.toFixed(3),
      nan: ns.filter((n) => !isFinite(n.x) || !isFinite(n.y)).length,
    };
  });

console.log("boot");
check(await page.evaluate(() => !!window.STARMAP), "engine exposed");
const boot = await snapshot();
check(boot.nan === 0, "no NaN coordinates", boot);
check(boot.inView === boot.visible, "all nodes fit the viewport", boot);

// sequence numbers must be 1..N with no gaps
const seq = await page.evaluate(() => [...window.STARMAP.seq.map.values()].sort((a, b) => a - b));
check(seq.length > 0 && seq[0] === 1 && seq[seq.length - 1] === seq.length, "sequence is continuous", { count: seq.length });

// detail panel
const firstId = await page.evaluate(() => window.STARMAP.nodes[0].id);
await page.evaluate((id) => window.STARMAP.select(id, true), firstId);
await page.waitForTimeout(400);
check(await page.evaluate(() => !!document.querySelector(".sm-dname")), "detail panel renders");
check(await page.evaluate(() => document.querySelectorAll(".sm-seqrow").length > 0), "sequence index renders");

// every preset keeps at least one node and fits
const views = await page.evaluate(() => Object.keys(window.STARMAP.view.presets || {}));
const presetKeys = views.length ? views : ["overview", "mainline", "relations", "conflicts", "world", "quests"];
for (const key of presetKeys) {
  const has = await page.evaluate((k) => !!document.querySelector('.sm-chip[data-view="' + k + '"]'), key);
  if (!has) continue;
  await page.click('.sm-chip[data-view="' + key + '"]');
  await page.waitForTimeout(3200);
  const s = await snapshot();
  check(s.visible > 0 && s.inView === s.visible, "preset fits: " + key, s);
  if (shots) await page.screenshot({ path: shots + "/preset-" + key + ".png" });
}

// timeline crop
await page.evaluate(() => window.STARMAP.applyView("overview"));
await page.waitForTimeout(2600);
const before = (await snapshot()).visible;
const crop = await page.evaluate(() => {
  // derive a window that keeps a strict, non-empty subset — works for any dataset
  const times = window.STARMAP.nodes.map((n) => n.time).filter((t) => typeof t === "number").sort((a, b) => a - b);
  const uniq = [...new Set(times)];
  if (uniq.length < 2) return null;
  const keepFrom = uniq[Math.max(1, Math.floor(uniq.length * 0.6))];
  return { lo: keepFrom, hi: uniq[uniq.length - 1] };
});
if (crop) await page.evaluate((c) => window.STARMAP.setTimeRange(c.lo, c.hi), crop);
await page.waitForTimeout(2600);
const after = (await snapshot()).visible;
check(crop ? after > 0 && after < before : after === before, crop ? "time-range crop hides nodes" : "time-range crop (single time point, skipped)", { before, after, crop });
await page.evaluate(() => window.STARMAP.setTimeRange(-1e9, 1e9));
await page.waitForTimeout(2600);
check((await snapshot()).visible === before, "time-range reset restores nodes");

// layouts
for (const [label, mode] of [["time", "time"], ["chain", "chain"], ["force", "force"], ["bus", "bus"], ["outline", "outline"], ["threads", "threads"]]) {
  await page.evaluate((m) => window.STARMAP.setMode(m), mode);
  await page.waitForTimeout(3400);
  const s = await snapshot();
  check(s.mode === mode && s.inView === s.visible, "layout fits: " + label, s);
  if (shots) await page.screenshot({ path: shots + "/layout-" + label + ".png" });
}

// bus layout: mainline nodes must sit on the timeline spine, lanes must be labelled
await page.evaluate(() => window.STARMAP.setMode("bus"));
await page.waitForTimeout(3200);
const busStruct = await page.evaluate(() => {
  const main = window.STARMAP.nodes.filter((n) => !n.hidden && n.type === "mainline");
  const offSpine = main.filter((n) => Math.abs(n.y) > 1).length;
  const lanes = [...document.querySelectorAll(".sm-lane-label")].length;
  const slots = [...document.querySelectorAll(".sm-fx text")].length;
  const seqBadges = [...document.querySelectorAll(".n-badge")].filter((b) => b.style.display !== "none").length;
  return { main: main.length, offSpine, lanes, slots, seqBadges };
});
check(busStruct.main > 0 && busStruct.offSpine === 0, "bus: mainline pinned to spine", busStruct);
check(busStruct.lanes > 0, "bus: lane labels rendered", busStruct);
check(busStruct.seqBadges > 0, "bus: sequence badges visible", busStruct);

// outline layout: stage bands + one host per attached node + tree connectors
await page.evaluate(() => window.STARMAP.setMode("outline"));
await page.waitForTimeout(3200);
const outStruct = await page.evaluate(() => {
  const vis = window.STARMAP.nodes.filter((n) => !n.hidden);
  const main = vis.filter((n) => n.type === "mainline");
  const kids = vis.filter((n) => n.type !== "mainline");
  return {
    stages: [...document.querySelectorAll(".sm-outline-label")].length,
    connectors: document.querySelectorAll(".sm-base path").length,
    main: main.length,
    kids: kids.length,
    unhosted: kids.filter((n) => !n._host).length,
    bands: document.querySelectorAll(".sm-base rect").length,
  };
});
check(outStruct.stages > 0 && outStruct.bands > 0, "outline: stage + column bands rendered", outStruct);
check(outStruct.kids > 0 && outStruct.unhosted === 0, "outline: every node has a mainline host", outStruct);
check(outStruct.connectors === outStruct.kids, "outline: tree connectors match attached nodes", outStruct);

// threads layout: 按线分道 + 底部卡司带
await page.evaluate(() => window.STARMAP.setMode("threads"));
await page.waitForTimeout(3200);
const thStruct = await page.evaluate(() => {
  const S = window.STARMAP;
  const RES = new Set(S.data.residentTypes || ["character", "faction", "setting", "item", "theme"]);
  const vis = S.nodes.filter((n) => !n.hidden);
  const rails = [...document.querySelectorAll(".sm-thread-label")].map((t) => t.textContent);
  const bandLabels = [...document.querySelectorAll(".sm-band-label")].map((t) => t.textContent);
  const bandNodes = vis.filter((n) => RES.has(n.type));
  const plotNodes = vis.filter((n) => !RES.has(n.type));
  const bandYs = bandNodes.map((n) => n.y);
  const plotYs = plotNodes.map((n) => n.y);
  const configuredRails = ((S.data.snowflake && S.data.snowflake.threads) || []).map((t) => t.label);
  // 分带是否真的分离：情节区最深的一颗仍在卡司带最浅的一颗之上
  const bandTop = bandYs.length ? Math.min.apply(null, bandYs) : Infinity;
  const plotBot = plotYs.length ? Math.max.apply(null, plotYs) : -Infinity;
  // 跨带 belong 边保留在 DOM 供选中时点亮，但静止时必须几乎不可见
  const crossBelong = [...document.querySelectorAll(".sm-edge.is-cross")].filter((el) => {
    const e = S.edges.find((x) => x.idx === Number(el.dataset.idx));
    return e && (e.kind || "relation") === "belong" && !e.hidden;
  });
  const loudCross = crossBelong.filter((el) => parseFloat(getComputedStyle(el).opacity) > 0.08).length;
  // 每条泳道内的卫星都必须落在自己那条轨道下方
  const railsY = {};
  vis.forEach((n) => { if (n._thread && n.type === "mainline") railsY[n._thread] = n.y; });
  // 只要求「情节节点」有归属；常驻资源本来就不属于任何剧情线
  const orphanThread = vis.filter((n) => !RES.has(n.type) && !n._thread).length;
  return {
    rails: rails.length, railNames: rails, bandLabels: bandLabels.length,
    configuredRails, railOrderOk: !configuredRails.length || configuredRails.join("|") === rails.join("|"),
    bandNodes: bandNodes.length, plotNodes: plotNodes.length,
    separated: plotBot < bandTop, bandTop, plotBot,
    loudCross, crossBelong: crossBelong.length, orphanThread,
    northstar: !!document.querySelector(".sm-northstar"),
    gridLines: document.querySelectorAll(".sm-fx line").length,
  };
});
check(thStruct.rails >= 2 && thStruct.rails === thStruct.railNames.length, "threads: one rail per storyline", thStruct);
check(thStruct.railOrderOk, "threads: snowflake thread order is honored", { expected: thStruct.configuredRails, actual: thStruct.railNames });
check(thStruct.bandLabels > 0 && thStruct.bandNodes > 0, "threads: resident band rendered", thStruct);
check(thStruct.separated, "threads: plot area sits above resident band", { bandTop: thStruct.bandTop, plotBot: thStruct.plotBot });
check(thStruct.loudCross === 0, "threads: cross-band belong edges calmed by default", { loudCross: thStruct.loudCross, total: thStruct.crossBelong });
check(thStruct.orphanThread === 0, "threads: every plot node assigned to a storyline", { orphanThread: thStruct.orphanThread });
const hasLogline = await page.evaluate(() => !!(window.STARMAP.data.snowflake && window.STARMAP.data.snowflake.logline));
check(!hasLogline || thStruct.northstar, "threads: north-star anchor rendered when logline exists");

// search
await page.fill('input[aria-label="搜索节点"]', await page.evaluate(() => window.STARMAP.nodes[0].name.slice(0, 2)));
await page.waitForTimeout(400);
check(await page.evaluate(() => document.querySelector(".sm-search-count").textContent.length > 0), "search reports matches");

// sequence modes
for (const m of ["all", "off", "flow"]) {
  await page.evaluate((x) => window.STARMAP.seq.set(x), m);
  await page.waitForTimeout(250);
  const badges = await page.evaluate(() => [...document.querySelectorAll(".n-badge")].filter((b) => b.style.display !== "none").length);
  check(m === "off" ? badges === 0 : badges > 0, "sequence mode " + m, { badges });
}

check(issues.length === 0, "no console/page errors", issues.slice(0, 5));
if (shots) await page.screenshot({ path: shots + "/final.png" });
await browser.close();

console.log(failures.length ? "\nFAILED: " + failures.length + " check(s)" : "\nALL CHECKS PASSED");
process.exit(failures.length ? 1 : 0);
