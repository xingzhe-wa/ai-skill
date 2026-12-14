/* ============================================================
   novel-starmap engine — 小说思维星图 (dependency-free, SVG)
   expects: window.STARMAP_DATA, container #starmap
   ============================================================ */
(function () {
  "use strict";
  const DATA = window.STARMAP_DATA || { meta: {}, nodes: [], edges: [] };
  const root = document.getElementById("starmap");
  const NS = "http://www.w3.org/2000/svg";

  /* ---------- tiny helpers ---------- */
  const $ = (sel, el) => (el || document).querySelector(sel);
  const el = (tag, cls, parent, txt) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt != null) n.textContent = txt;
    if (parent) parent.appendChild(n);
    return n;
  };
  const svg = (tag, attrs, parent) => {
    const n = document.createElementNS(NS, tag);
    if (attrs) for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };
  const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let _seed = 20240101;
  const rnd = () => ((_seed = (_seed * 1664525 + 1013904223) % 4294967296) / 4294967296);
  const TAU = Math.PI * 2;

  /* ---------- type / kind config ---------- */
  const TYPE_FALLBACK = {
    mainline: { label: "主线", color: "#f5b301", ring: 26, tier: 0 },
    subplot:  { label: "支线", color: "#38bdf8", ring: 17, tier: 1 },
    quest:    { label: "任务", color: "#a78bfa", ring: 14, tier: 2 },
    event:    { label: "事件", color: "#4ade80", ring: 12, tier: 3 },
    conflict: { label: "矛盾", color: "#fb7185", ring: 16, tier: 2 },
    character:{ label: "人物", color: "#e2e8f0", ring: 13, tier: 3 },
    setting:  { label: "背景", color: "#f97316", ring: 15, tier: 2 },
    faction:  { label: "势力", color: "#fbbf24", ring: 15, tier: 2 },
    item:     { label: "道具", color: "#2dd4bf", ring: 11, tier: 4 },
    theme:    { label: "主题", color: "#c084fc", ring: 14, tier: 1 },
  };
  const TYPES = {};
  Object.keys(TYPE_FALLBACK).forEach((k) => (TYPES[k] = Object.assign({}, TYPE_FALLBACK[k])));
  Object.entries(DATA.types || {}).forEach(([k, v]) => {
    TYPES[k] = Object.assign({}, TYPE_FALLBACK[k] || { label: k, ring: 12, tier: 3 }, v);
  });
  const typeOf = (n) => TYPES[n.type] || { label: n.type || "其他", color: "#8a92b8", ring: 11, tier: 3 };

  const KIND_FALLBACK = {
    main:    { label: "主线推进", color: "#f5b301", width: 2.6, dash: "", directed: true, order: 0 },
    sub:     { label: "支线展开", color: "#38bdf8", width: 1.9, dash: "", directed: true, order: 1 },
    cause:   { label: "因果", color: "#4ade80", width: 1.5, dash: "", directed: true, order: 2 },
    conflict:{ label: "冲突", color: "#fb7185", width: 1.8, dash: "6 4", directed: false, order: 3 },
    belong:  { label: "隶属/归属", color: "#f97316", width: 1.2, dash: "2 4", directed: true, order: 4 },
    relation:{ label: "人物关系", color: "#8ea0ff", width: 1.3, dash: "", directed: false, order: 5 },
    quest:   { label: "任务链", color: "#a78bfa", width: 1.7, dash: "", directed: true, order: 1 },
    trigger: { label: "触发", color: "#e2e8f0", width: 1.2, dash: "1 4", directed: true, order: 6 },
  };
  const KINDS = {};
  Object.keys(KIND_FALLBACK).forEach((k) => (KINDS[k] = Object.assign({}, KIND_FALLBACK[k])));
  Object.entries(DATA.kinds || {}).forEach(([k, v]) => { KINDS[k] = Object.assign({}, KIND_FALLBACK[k] || { label: k, color: "#8a92b8", width: 1.3, dash: "", directed: false, order: 5 }, v); });
  const kindOf = (e) => KINDS[e.kind] || KIND_FALLBACK.relation;

  /* ---------- nodes & edges ---------- */
  const nodes = (DATA.nodes || []).map((n, i) => {
    const t = typeOf(n);
    return Object.assign({ idx: i, x: 0, y: 0, vx: 0, vy: 0, fx: null, fy: null, deg: 0, hidden: false, r: t.ring || 12, tier: t.tier == null ? 3 : t.tier }, n);
  });
  const byId = new Map();
  nodes.forEach((n) => byId.set(n.id, n));
  const edges = (DATA.edges || [])
    .filter((e) => byId.has(e.source) && byId.has(e.target) && e.source !== e.target)
    .map((e, i) => Object.assign({ idx: i }, e, { s: byId.get(e.source), t: byId.get(e.target) }));
  edges.forEach((e) => { e.s.deg++; e.t.deg++; });
  nodes.forEach((n) => { if (n.weight) n.r = Math.max(n.r, 8 + Math.sqrt(n.weight) * 1.6); n.r = Math.max(7, Math.min(34, n.r + Math.min(6, n.deg * 0.55))); });

  const adj = new Map();
  nodes.forEach((n) => adj.set(n.id, new Set()));
  edges.forEach((e) => { adj.get(e.s.id).add(e.t.id); adj.get(e.t.id).add(e.s.id); });
  const linksOf = (id) => edges.filter((e) => e.s.id === id || e.t.id === id);

  /* parallel edges between the same pair: fan them out with different bends */
  (function fanOut() {
    const groups = new Map();
    edges.forEach((e) => {
      const k = [e.s.id, e.t.id].sort().join("\u0000");
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(e);
    });
    groups.forEach((list) => {
      if (list.length < 2) { list[0].autoBend = null; return; }
      list.forEach((e, i) => {
        const off = i - (list.length - 1) / 2;
        e.autoBend = 0.16 + Math.abs(off) * 0.18;
        if (off < 0) e.autoBend *= -1;
      });
    });
  })();

  /* time axis */
  const times = nodes.map((n) => n.time).filter((v) => typeof v === "number");
  const tMin = times.length ? Math.min.apply(null, times) : 0;
  const tMax = times.length ? Math.max.apply(null, times) : 1;
  const timeOf = (n) => (typeof n.time === "number" ? n.time : tMin);
  const tSpan = Math.max(1e-6, tMax - tMin);
  nodes.forEach((n) => { n.timeNorm = typeof n.time === "number" ? (n.time - tMin) / tSpan - 0.5 : null; });

  /* ---------- 叙事顺序（seq） ----------
     flowTypes: 参与「剧情流」编号的节点类型
     编号规则: 显式 order > 时间(time) > 类型层级 > 声明顺序
     仅对同一批次内的节点连续编号，避免出现跳号（1, 9, 17…） */
  const FLOW_TYPES = DATA.flowTypes || ["mainline", "subplot", "quest", "event", "conflict"];
  const isFlow = (n) => FLOW_TYPES.indexOf(n.type) >= 0;
  /* 常驻资源：人物/势力/地点/道具/主题不是「情节」，作家把它们当资源池，而非事件 */
  const RESIDENT_TYPES = DATA.residentTypes || ["character", "faction", "setting", "item", "theme"];
  const isResident = (n) => RESIDENT_TYPES.indexOf(n.type) >= 0;
  function seqKey(n) {
    return [
      typeof n.order === "number" ? n.order : Infinity,
      typeof n.time === "number" ? n.time : Infinity,
      n.tier == null ? 9 : n.tier,
      n.idx,
    ];
  }
  const seqOrder = (a, b) => {
    const ka = seqKey(a), kb = seqKey(b);
    for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] - kb[i];
    return 0;
  };
  function computeSeq(scope) {
    const pool = nodes.filter((n) => (scope === "all" ? true : isFlow(n)));
    pool.sort(seqOrder);
    const m = new Map();
    pool.forEach((n, i) => m.set(n.id, i + 1));
    return m;
  }
  let seqMode = "flow";      // off | flow | all
  let renderSeqIndex = () => {};
  let timeSlots = [], busSpan = null, outlineTop = 0, outlineBottom = 0;
  let threadSpan = [], bandRows = [], bandTop = 0, bandBottom = 0, threadBottom = 0;

  /* 同类型节点围绕扇形锚点抱团，供自由布局使用 */
  function computeClusters() {
    const groups = {};
    nodes.forEach((n) => { (groups[n.type] = groups[n.type] || []).push(n); });
    const keys = Object.keys(groups);
    keys.forEach((t, ti) => {
      const ang = (ti / Math.max(1, keys.length)) * TAU - Math.PI / 2;
      const R = 900;
      const cx = Math.cos(ang) * R, cy = Math.sin(ang) * R * 0.66;
      groups[t].forEach((n) => { n.clusterX = cx; n.clusterY = cy; });
    });
  }
  let seqMap = computeSeq("flow");
  function seqOf(n) { return seqMap.has(n.id) ? seqMap.get(n.id) : null; }

  /* ---------- 泳道配置（时序总线布局用） ---------- */
  const LANES = DATA.lanes || [
    { types: ["quest"],                       y: -430, label: "任务" },
    { types: ["subplot"],                     y: -250, label: "支线" },
    { types: ["mainline"],                    y: 0,    label: "主线" },
    { types: ["event"],                       y: 250,  label: "事件" },
    { types: ["conflict"],                    y: 430,  label: "矛盾" },
    { types: ["character", "faction", "theme"], y: 680, label: "人物 · 势力 · 主题" },
    { types: ["setting", "item"],             y: 870,  label: "背景 · 道具" },
  ];
  const laneOf = (n) => LANES.find((l) => l.types.indexOf(n.type) >= 0) || LANES[LANES.length - 1];

  /* arcs (章节/阶段) */
  const arcs = (DATA.arcs || []).map((a) => Object.assign({ from: tMin, to: tMax }, a));

  /* ---------- force simulation ---------- */
  const sim = { alpha: 1, alphaDecay: 0.0225, alphaMin: 0.0035, vel: 0.82, running: false, raf: 0, params: {} };
  function setParams(p) {
    sim.params = Object.assign({
      charge: -320, linkDist: 96, linkStrength: 0.32, radial: 0.055,
      centerX: 0, centerY: 0, collide: 1.5, anchorStrength: 0.16, yLayer: 0,
    }, p || {});
  }
  setParams({});

  function tick() {
    const P = sim.params, a = sim.alpha;
    const vis = [];
    for (const n of nodes) if (!n.hidden) vis.push(n);
    const N = vis.length;
    // --- link springs ---
    for (const e of edges) {
      if (e.s.hidden || e.t.hidden) continue;
      const rest = (e.dist || P.linkDist) * (1 + (e.weight || 1) * 0.04);
      let dx = e.t.x - e.s.x, dy = e.t.y - e.s.y;
      let d = Math.sqrt(dx * dx + dy * dy);
      if (d < 0.01) { dx = (rnd() - 0.5) * 0.1; dy = (rnd() - 0.5) * 0.1; d = 0.1; }
      const k = (e.strength || P.linkStrength) * a;
      const f = clamp((d - rest) / d, -2, 2) * k;
      const fx = dx * f, fy = dy * f;
      e.s.vx += fx; e.s.vy += fy; e.t.vx -= fx; e.t.vy -= fy;
    }
    // --- many-body repulsion + collision (O(n^2)) ---
    const charge = P.charge;
    for (let i = 0; i < N; i++) {
      const A = vis[i];
      for (let j = i + 1; j < N; j++) {
        const B = vis[j];
        let dx = B.x - A.x, dy = B.y - A.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 4) { dx += (rnd() - 0.5) * 2; dy += (rnd() - 0.5) * 2; d2 = dx * dx + dy * dy; }
        const d = Math.sqrt(d2);
        // repulsion ~ charge/d (d3-like), magnitude-capped so overlaps cannot launch nodes
        const q = clamp((charge * a) / d, -40, 40) / d;
        let fx = dx * q, fy = dy * q;
        // hard collision separation
        const min = (A.r + B.r) * P.collide + 12;
        if (d < min) {
          const push = ((min - d) / d) * 0.35;
          fx -= dx * push; fy -= dy * push;
        }
        A.vx += fx; A.vy += fy; B.vx -= fx; B.vy -= fy;
      }
    }
    // --- centering / anchors / layering + integrate ---
    for (const n of vis) {
      if (n.ax != null) {
        n.vx += (n.ax - n.x) * P.anchorStrength * a;
        n.vy += ((n.ay != null ? n.ay : n.y) - n.y) * P.anchorStrength * a;
      } else {
        const rk = P.radial * (0.6 + n.tier * 0.14) * a;
        n.vx += (P.centerX - n.x) * rk;
        n.vy += (P.centerY - n.y) * rk;
      }
      if (P.yLayer && n.ly != null) n.vy += (n.ly - n.y) * P.yLayer * a;
      if (P.timeBias && n.timeNorm != null) n.vx += (n.timeNorm * P.timeWidth - n.x) * P.timeBias * a;
      if (P.cluster && n.ax == null && n.clusterX != null) {
        n.vx += (n.clusterX - n.x) * P.cluster * a;
        n.vy += (n.clusterY - n.y) * P.cluster * a;
      }
      n.vx *= sim.vel; n.vy *= sim.vel;
      // cap speed, then cap per-tick displacement
      n.vx = clamp(n.vx, -24, 24); n.vy = clamp(n.vy, -24, 24);
      if (n.fx != null) { n.x = n.fx; n.vx = 0; } else { n.x += clamp(n.vx, -18, 18); }
      if (n.fy != null) { n.y = n.fy; n.vy = 0; } else { n.y += clamp(n.vy, -18, 18); }
      // final safety net: never allow runaway coordinates
      if (!isFinite(n.x) || !isFinite(n.y)) { n.x = 0; n.y = 0; n.vx = 0; n.vy = 0; }
      n.x = clamp(n.x, -12000, 12000); n.y = clamp(n.y, -12000, 12000);
    }
    sim.alpha += (0 - sim.alpha) * sim.alphaDecay;
  }

  let autoFit = true, fitDone = false, settleFitT = 0;
  const SETTLE_ALPHA = 0.075;   // 大致成形即可适配视口，不必等完全静止
  function reheat(v) { sim.alpha = Math.max(sim.alpha, v == null ? 0.85 : v); fitDone = false; start(); }
  function start() {
    if (sim.running) return;
    sim.running = true;
    const loop = () => {
      if (sim.alpha < sim.alphaMin) {
        sim.running = false; render();
        if (autoFit && !fitDone) { fitDone = true; fit(); }
        return;
      }
      tick(); render();
      if (view.mode === "bus" || view.mode === "outline") { /* scaffold static; nodes converge onto it */ }
      if (autoFit && !fitDone && sim.alpha < SETTLE_ALPHA) {
        fitDone = true; fit();
        // anchors keep dragging nodes apart after settling — correct once more
        clearTimeout(settleFitT);
        settleFitT = setTimeout(() => { if (autoFit) fit(); }, 1600);
      }
      sim.raf = requestAnimationFrame(loop);
    };
    sim.raf = requestAnimationFrame(loop);
  }
  function stop() { sim.running = false; cancelAnimationFrame(sim.raf); }

  /* seed positions: orbital by tier */
  (function seed() {
    const order = nodes.slice().sort((a, b) => a.tier - b.tier || b.deg - a.deg);
    const rings = {};
    order.forEach((n) => { rings[n.tier] = (rings[n.tier] || 0) + 1; });
    const count = {};
    order.forEach((n) => {
      const t = n.tier; count[t] = (count[t] || 0) + 1;
      const R = t === 0 ? 40 : 120 + t * 108;
      const ang = (count[t] / rings[t]) * TAU + t * 0.7;
      n.x = Math.cos(ang) * R + (rnd() - 0.5) * 30;
      n.y = Math.sin(ang) * R * 0.72 + (rnd() - 0.5) * 30;
    });
  })();

  /* ============================================================
     DOM / SVG scaffold
     ============================================================ */
  root.classList.add("sm-app");
  root.innerHTML = "";
  const top = el("div", "sm-top", root);
  const brand = el("div", "sm-brand", top);
  el("div", "sm-title", brand, DATA.meta.title || "小说思维星图");
  el("div", "sm-sub", brand, DATA.meta.subtitle || DATA.meta.description || "");
  el("div", "sm-spacer", top);

  const searchWrap = el("div", "sm-search", top);
  el("span", "sm-ico", searchWrap, "⌕");
  const searchInput = el("input", "", searchWrap);
  searchInput.type = "text"; searchInput.placeholder = "搜索节点 / 人物 / 事件…";
  searchInput.setAttribute("aria-label", "搜索节点");
  const searchClear = el("button", "sm-clear", searchWrap, "×");
  searchClear.type = "button"; searchClear.title = "清除";

  const btns = el("div", "sm-btns", top);
  const MODES = {
    threads: { label: "剧情线", hint: "按「线」分道（主线/各条支线）而非按节点类型；人物·势力·地点·道具收进底部卡司带" },
    bus:     { label: "时序总线", hint: "主线钉在总线上，其余线索分泳道 — 看情节如何随时间推进" },
    outline: { label: "大纲关联图", hint: "阶段 → 主线 → 挂载节点 — 看故事大纲的层级归属" },
    chain:   { label: "主线链", hint: "只看主线脊梁与就近挂靠的节点" },
    time:    { label: "时序散点", hint: "按时间点等距铺开，不做泳道约束" },
    force:   { label: "自由布局", hint: "力导向自由聚簇，看整体关系密度" },
  };
  const modeWrap = el("div", "sm-modes", btns);
  const modeBtn = el("button", "sm-btn is-on", modeWrap);
  modeBtn.type = "button";
  modeBtn.textContent = "剧情线 ▾";
  const modeMenu = el("div", "sm-menu", modeWrap);
  const btnSeq = el("button", "sm-btn is-on", btns, "序号 ①②③");
  const btnLabels = el("button", "sm-btn", btns, "标签");
  const btnFit = el("button", "sm-btn", btns, "适应");
  const btnReset = el("button", "sm-btn", btns, "重排");
  const btnLeft = el("button", "sm-btn", btns, "☰ 图层");
  const btnRight = el("button", "sm-btn", btns, "详情 ⓘ");
  const btnExport = el("button", "sm-btn", btns, "导出 ⤓");
  [btnSeq, btnLabels, btnFit, btnReset, btnLeft, btnRight, btnExport].forEach((b) => (b.type = "button"));

  const body = el("div", "sm-body", root);
  const stage = el("div", "sm-stage", body);

  const s = svg("svg", { class: "sm-svg" }, stage);
  const defs = svg("defs", null, s);
  // glow filter
  const f = svg("filter", { id: "sm-glow", x: "-140%", y: "-140%", width: "380%", height: "380%" }, defs);
  svg("feGaussianBlur", { stdDeviation: "5", result: "b" }, f);
  const fm = svg("feMerge", null, f);
  svg("feMergeNode", { in: "b" }, fm); svg("feMergeNode", { in: "SourceGraphic" }, fm);
  // soft halo gradient
  const hg = svg("radialGradient", { id: "sm-halo" }, defs);
  svg("stop", { offset: "0%", "stop-color": "#fff", "stop-opacity": ".30" }, hg);
  svg("stop", { offset: "55%", "stop-color": "#fff", "stop-opacity": ".07" }, hg);
  svg("stop", { offset: "100%", "stop-color": "#fff", "stop-opacity": "0" }, hg);
  // arrow markers per kind
  Object.entries(KINDS).forEach(([k, v]) => {
    if (!v.directed) return;
    const m = svg("marker", { id: "ar-" + k, viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "5.2", markerHeight: "5.2", orient: "auto-start-reverse" }, defs);
    svg("path", { d: "M0,0 L10,5 L0,10 z", fill: v.color, "fill-opacity": ".85" }, m);
  });

  const starLayer = svg("g", { class: "sm-stars" }, s);
  const canvas = svg("g", { class: "sm-canvas" }, s);
  const gBase = svg("g", { class: "sm-base" }, canvas);
  const gEdges = svg("g", { class: "sm-edges" }, canvas);
  const gEdgeLabels = svg("g", { class: "sm-edge-labels" }, canvas);
  const gNodes = svg("g", { class: "sm-nodes" }, canvas);
  const gFx = svg("g", { class: "sm-fx" }, canvas);

  // panels
  const panelL = el("aside", "sm-panel sm-panel-left", stage);
  el("div", "sm-phead", panelL).innerHTML = "<h3>图层 · 视图</h3>";
  const lbody = el("div", "sm-pbody", panelL);
  const panelR = el("aside", "sm-panel sm-panel-right", stage);
  const rhead = el("div", "sm-phead", panelR);
  rhead.innerHTML = "<h3>节点详情</h3>";
  const rx = el("button", "sm-x", rhead, "×"); rx.type = "button";
  const rbody = el("div", "sm-pbody", panelR);

  // timeline
  const tl = el("div", "sm-timeline", stage);
  const tlHead = el("div", "sm-tl-head", tl);
  el("span", "lab", tlHead, "时间轴");
  const tlRange = el("span", "range", tlHead, "");
  el("div", "sm-spacer", tlHead);
  const tlReset = el("button", "sm-btn", tlHead, "全时段");
  tlReset.type = "button";
  const tlTrack = el("div", "sm-tl-track", tl);
  el("div", "sm-tl-rail", tlTrack);
  const tlFill = el("div", "sm-tl-fill", tlTrack);
  const tlHandleA = el("div", "sm-tl-handle", tlTrack);
  const tlHandleB = el("div", "sm-tl-handle", tlTrack);
  const tlLabels = el("div", "sm-tl-labels", tl);

  const hint = el("div", "sm-hint", stage, "滚轮缩放 · 拖拽平移 · 拖动节点可钉住 · 单击查看 · 双击聚焦邻域");
  const hud = el("div", "sm-hud", stage);
  const zoomIn = el("button", "sm-btn", hud, "＋"); const zoomOut = el("button", "sm-btn", hud, "－");
  zoomIn.type = zoomOut.type = "button";
  const tip = el("div", "sm-tip", document.body);
  const toast = el("div", "sm-toast", document.body);
  let toastT = 0;
  function say(msg) {
    toast.textContent = msg; toast.classList.add("is-on");
    clearTimeout(toastT); toastT = setTimeout(() => toast.classList.remove("is-on"), 1800);
  }
  setTimeout(() => { hint.style.opacity = "0"; }, 9000);

  /* starfield background */
  (function stars() {
    const W = 3200, H = 2000;
    for (let i = 0; i < 260; i++) {
      const r = rnd() * 1.1 + 0.25;
      svg("circle", { cx: (rnd() * W - W / 2).toFixed(1), cy: (rnd() * H - H / 2).toFixed(1), r: r.toFixed(2), fill: "#cfe0ff", "fill-opacity": (0.08 + rnd() * 0.4).toFixed(2) }, starLayer);
    }
    for (let i = 0; i < 16; i++) {
      const x = (rnd() * W - W / 2).toFixed(0), y = (rnd() * H - H / 2).toFixed(0), rr = (18 + rnd() * 60).toFixed(0);
      svg("circle", { cx: x, cy: y, r: rr, fill: "url(#sm-halo)", opacity: (0.25 + rnd() * 0.35).toFixed(2) }, starLayer);
    }
  })();

  /* ============================================================
     view state
     ============================================================ */
  const view = {
    mode: "force",
    selected: null, focus: null, hover: null,
    types: {}, kinds: {},
    timeRange: [tMin, tMax], pruneOrphans: false,
    showLabels: true, showEdgeLabels: true,
    panelL: true, panelR: false, timeline: true,
    k: 1, tx: 0, ty: 0,
  };
  Object.keys(TYPES).forEach((t) => (view.types[t] = true));
  Object.keys(KINDS).forEach((k) => (view.kinds[k] = true));

  const VIEWS = Object.assign({
    overview: { label: "全局总览", apply: {} },
    mainline: { label: "主线脉络", apply: { types: ["mainline", "subplot", "conflict", "theme"], kinds: ["main", "sub", "cause"] } },
    relations:{ label: "关系网", apply: { types: ["character", "faction", "mainline", "subplot", "conflict"], kinds: ["relation", "belong", "conflict", "main"] } },
    conflicts:{ label: "矛盾冲突", apply: { types: ["conflict", "character", "faction", "mainline"], kinds: ["conflict", "cause", "main"] } },
    world:    { label: "世界观", apply: { types: ["setting", "faction", "item", "mainline"], kinds: ["belong", "relation", "trigger"] } },
    timeline: { label: "时序散点", apply: { mode: "time" } },
    bus:      { label: "时序总线", apply: { mode: "bus" } },
    outline:  { label: "大纲关联图", apply: { mode: "outline" } },
    quests:   { label: "任务线", apply: { types: ["quest", "mainline", "subplot", "event", "character"], kinds: ["quest", "cause", "main", "trigger"] } },
  }, DATA.views || {});

  function visible(n) {
    if (!view.types[n.type]) return false;
    const t = timeOf(n);
    return t >= view.timeRange[0] - 1e-9 && t <= view.timeRange[1] + 1e-9;
  }
  function edgeVisible(e) {
    if (e.s.hidden || e.t.hidden || !view.kinds[e.kind || "relation"]) return false;
    // 大纲模式改画「主线 → 挂载节点」的归属树，避免横向长边把结构搅乱
    if (view.mode === "outline") return e.s.type === "mainline" && e.t.type === "mainline";
    // 剧情线模式：图分成「情节区（上）」与「常驻资源区（下）」两带。
    // 跨带的 belong 边默认压到近乎不可见（结构已由泳道 + 卡司带表达），
    // 但保留在 DOM 里——选中节点时点亮，用于回答「这个情节牵涉谁/什么」。
    // 这就是渐进式披露：默认给结构，按需给细节。
    if (view.mode === "threads") return true;
    return true;
  }
  function applyVisibility() {
    nodes.forEach((n) => { n.hidden = !visible(n); });
    edges.forEach((e) => { e.hidden = !edgeVisible(e); });
    // 剧情线模式的分组本身就是结构：卡司带按类型成行，不因「没有可见边」而被剪掉
    if (view.pruneOrphans && view.mode !== "threads") {
      // drop nodes left without any visible relation in the current view
      const touched = new Set();
      edges.forEach((e) => { if (!e.hidden) { touched.add(e.s.id); touched.add(e.t.id); } });
      nodes.forEach((n) => { if (!n.hidden && !touched.has(n.id)) n.hidden = true; });
    }
  }
  applyVisibility();
  computeClusters();

  /* ============================================================
     layout modes
     ============================================================ */
  const isStructured = () => view.mode === "bus" || view.mode === "outline" || view.mode === "threads";

  /* 结构化布局（总线/大纲）不允许力导向漂移：坐标即锚点 */
  function settleStructured() {
    stop();
    sim.alpha = 0;
    nodes.forEach((n) => { n.vx = 0; n.vy = 0; });
    render();
    fit();
  }

  function layoutForce() {
    view.mode = "force";
    nodes.forEach((n) => { n.ax = null; n.ay = null; n.ly = 0; if (!n.pinned) { n.fx = null; n.fy = null; } });
    setParams(Object.assign({
      charge: -360, linkDist: 128, radial: 0.014, anchorStrength: 0.16, yLayer: 0,
      linkStrength: 0.2, collide: 1.4, timeBias: 0.05, timeWidth: 1500,
      // 同类型轻微抱团，减少「毛线球」观感
      cluster: 0.05,
    }, sim.tune || {}));
    reheat(0.95);
  }

  /* ---------- 时序总线：主线钉在总线上，其余按类型分泳道 ---------- */
  function layoutBus() {
    view.mode = "bus";
    const vis = nodes.filter((n) => !n.hidden);
    const uniq = [...new Set(vis.map(timeOf))].sort((a, b) => a - b);
    const slots = Math.max(1, uniq.length);
    const step = clamp(1750 / slots, 62, 172);
    const W = clamp(slots * step, 980, 5600);
    const slotX = new Map(uniq.map((t, i) => [t, slots === 1 ? 0 : (i / (slots - 1)) * W - W / 2]));
    timeSlots = uniq.map((t) => ({ t, x: slotX.get(t), label: fmtT(t) }));
    busSpan = { x0: -W / 2, x1: W / 2 };

    // 每个泳道内按时间分组，同列多节点上下摊开
    const lanes = new Map();
    vis.forEach((n) => {
      const lane = laneOf(n);
      if (!lanes.has(lane)) lanes.set(lane, new Map());
      const bySlot = lanes.get(lane);
      const x = slotX.get(timeOf(n)) || 0;
      if (!bySlot.has(x)) bySlot.set(x, []);
      bySlot.get(x).push(n);
    });
    lanes.forEach((bySlot, lane) => {
      bySlot.forEach((group, x) => {
        // 主线节点直接落在总线上（单列也只排 1 个），其他泳道允许纵向摊开
        const onBus = lane.types.indexOf("mainline") >= 0;
        group.sort((a, b) => (seqOf(a) || 1e9) - (seqOf(b) || 1e9) || a.idx - b.idx);
        const gap = onBus ? 0 : Math.min(74, 34 + 10 * group.length);
        group.forEach((n, i) => {
          const off = onBus ? 0 : (i - (group.length - 1) / 2) * gap;
          n.ax = x; n.ay = lane.y + off;
          n.ly = n.ay;
          // 结构化布局：硬锚定，避免力导向把节点拽出泳道
          if (!n.pinned) { n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay; }
        });
      });
    });
    settleStructured();
  }

  /* ---------- 大纲关联图：阶段 → 主线 → 挂载节点 ---------- */
  function layoutOutline() {
    view.mode = "outline";
    const vis = nodes.filter((n) => !n.hidden);
    const main = vis.filter((n) => n.type === "mainline")
      .sort((a, b) => (seqOf(a) || 1e9) - (seqOf(b) || 1e9) || timeOf(a) - timeOf(b) || a.idx - b.idx);
    if (!main.length) return layoutForce();

    const mainSet = new Set(main.map((n) => n.id));
    const kidsOf = new Map();
    main.forEach((m) => kidsOf.set(m.id, []));
    vis.forEach((n) => {
      if (mainSet.has(n.id)) return;
      // 挂到最近的主线：优先直接相连者
      let host = null;
      for (const m of main) if (adj.get(n.id).has(m.id)) { host = m; break; }
      if (!host) {
        let best = null, bd = 1e9;
        for (const m of main) {
          const d = Math.abs(timeOf(n) - timeOf(m));
          if (d < bd) { bd = d; best = m; }
        }
        host = best;
      }
      if (host) kidsOf.get(host.id).push(n);
    });

    // 列宽按「最宽的主线列」决定，列间留出间距
    const widths = main.map((m) => Math.max(1, kidsOf.get(m.id).length));
    // 列宽 = 最宽一行的实际跨度 + 两侧留白
    const slotsW = widths.map((c) => {
      const used = Math.min(2, c);
      return Math.max(190, (used - 1) * 128 + 190);
    });
    const totalW = slotsW.reduce((a, b) => a + b, 0) + (main.length + 1) * 40;
    let cursor = -totalW / 2;

    // 第二层 + 第三层
    let maxKids = 0;
    main.forEach((m, i) => {
      m.ax = cursor + slotsW[i] / 2; m.ay = 210; m.ly = 210;
      if (!m.pinned) { m.x = m.ax; m.y = m.ay; m.fx = m.ax; m.fy = m.ay; }
      const kids = kidsOf.get(m.id)
        .sort((a, b) => (seqOf(a) || 1e9) - (seqOf(b) || 1e9) || timeOf(a) - timeOf(b) || a.idx - b.idx);
      maxKids = Math.max(maxKids, kids.length);
      let minKidX = Infinity, maxKidX = -Infinity;
      const perRow = 2;   // 纵向列表式：每列两个，更像大纲而非横向铺开
      const colGap = 128, rowGap = 104;
      kids.forEach((n, k) => {
        const row = Math.floor(k / perRow), col = k % perRow;
        const rowCount = Math.min(perRow, kids.length - row * perRow);
        n._host = m.id;
        n.ax = m.ax + (col - (rowCount - 1) / 2) * colGap;
        n.ay = 470 + row * rowGap;
        n.ly = n.ay;
        if (!n.pinned) { n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay; }
        minKidX = Math.min(minKidX, n.ax); maxKidX = Math.max(maxKidX, n.ax);
      });
      // 该主线列的视觉范围（供大纲分组底板使用）
      const half = Math.max(112, (isFinite(minKidX) ? (maxKidX - minKidX) / 2 + 86 : 112));
      m._colX0 = m.ax - half; m._colX1 = m.ax + half;
      cursor += slotsW[i] + 46;
    });

    const rows = Math.ceil(maxKids / 2);
    outlineTop = 210;
    outlineBottom = 470 + Math.max(0, rows - 1) * 104;
    settleStructured();
  }
  function layoutTime() {
    view.mode = "time";
    // 按「不同时间点」等距排布：保留先后顺序，同时避免稀疏章节拉出大片空档
    const uniq = [...new Set(nodes.filter((n) => !n.hidden).map(timeOf))].sort((a, b) => a - b);
    const slots = Math.max(1, uniq.length);
    const step = clamp(1400 / slots, 46, 150);
    const W = clamp(slots * step, 820, 5200);
    const slotX = new Map(uniq.map((t, i) => [t, slots === 1 ? 0 : (i / (slots - 1)) * W - W / 2]));
    timeSlots = uniq.map((t, i) => ({ t, x: slotX.get(t), label: fmtT(t) }));
    nodes.forEach((n, i) => {
      if (n.pinned) return;
      n.ax = slotX.get(timeOf(n)) || 0;
      n.ay = null;
      const layerBand = 300;
      n.ly = ((i % 9) - 4) * layerBand * 0.5 + (n.tier - 2) * 26;
      n.fx = null; n.fy = null;
    });
    setParams({ charge: -300, linkDist: 104, radial: 0.008, anchorStrength: 0.34, yLayer: 0.09, linkStrength: 0.14 });
    reheat(0.9);
  }
  function layoutChain() {
    view.mode = "chain";
    // 主线链需要主线脊梁：若当前滤镜把主线全藏了，先恢复主线视图
    if (!nodes.some((n) => n.type === "mainline" && !n.hidden)) {
      Object.keys(TYPES).forEach((t) => (view.types[t] = true));
      Object.keys(KINDS).forEach((k) => (view.kinds[k] = true));
      const preset = (VIEWS.mainline && VIEWS.mainline.apply) || {};
      if (preset.types) { const set = new Set(preset.types); Object.keys(TYPES).forEach((t) => (view.types[t] = set.has(t))); }
      if (preset.kinds) { const set = new Set(preset.kinds); Object.keys(KINDS).forEach((k) => (view.kinds[k] = set.has(k))); }
      view.pruneOrphans = true;
      syncChips(); applyVisibility();
      say("主线链：已切换到主线图层");
    }
    // mainline nodes ordered by time along a horizontal spine; others cluster around their nearest mainline anchor
    const main = nodes.filter((n) => n.type === "mainline" && !n.hidden)
      .sort((a, b) => (seqOf(a) || 1e9) - (seqOf(b) || 1e9) || timeOf(a) - timeOf(b) || a.idx - b.idx);
    const span = Math.max(1, main.length - 1);
    const W = Math.max(760, main.length * 210);
    main.forEach((n, i) => {
      n.ax = (i / span) * W - W / 2; n.ay = 0; n.ly = 0; n.fx = null; n.fy = null;
    });
    const mainSet = new Set(main.map((n) => n.id));
    const others = nodes.filter((n) => !n.hidden && !mainSet.has(n.id));
    others.forEach((n) => {
      let best = null, bd = 1e9;
      for (const m of main) {
        let d = 1e9;
        // graph distance up to 2 hops
        if (adj.get(n.id).has(m.id)) d = 1;
        else { for (const nb of adj.get(n.id)) if (adj.get(nb).has(m.id)) { d = 2; break; } }
        if (d < bd) { bd = d; best = m; }
      }
      const anchor = best || main[0] || { ax: 0, ay: 0 };
      const ang = rnd() * TAU;
      const R = (bd === 1 ? 130 : 210) + rnd() * 70;
      n.ax = (anchor.ax || 0) + Math.cos(ang) * R;
      n.ay = (anchor.ay || 0) + Math.sin(ang) * R * 0.8;
      n.ly = n.ay; n.fx = null; n.fy = null;
    });
    if (!main.length) return layoutForce();
    setParams({ charge: -300, linkDist: 92, radial: 0.02, anchorStrength: 0.4, yLayer: 0.06, linkStrength: 0.24 });
    reheat(0.95);
  }
  /* ---------- 剧情线（编剧板）：按「线」分道，而非按节点类型 ----------
     雪花法第 4/6/8 步的合成视图：
       阶段带（arcs）= 四页大纲；每条剧情线 = 一条水平轨道；
       任务/事件/矛盾 = 垂挂在所属线轨道下的卫星；人物/势力/地点/道具/主题 = 底部卡司带。
     横轴只有一个含义：叙事时间。常驻资源不参与时间，因此沉底成带。 */
  const RAIL_GAP = 46, LANE_HEAD = 62, LANE_TAIL = 20, BAND_GAP = 70;
  const SAT_STAGGER = 48;   // 同一时间列卫星 ≥3 颗时改为双列错位，避免泳道无限增高

  function deriveThreads(vis) {
    const main = vis.filter((n) => n.type === "mainline").sort(seqOrder);
    const subs = vis.filter((n) => n.type === "subplot").sort(seqOrder);
    const cfg = (DATA.snowflake && Array.isArray(DATA.snowflake.threads)) ? DATA.snowflake.threads : [];
    const mainCfg = cfg.find((t) => t && t.kind === "main");
    const threads = [{ id: "__main__", label: (mainCfg && mainCfg.label) || "主线", kind: "main", spine: main, members: [] }];
    const byId = new Map(subs.map((s) => [s.id, s]));
    const used = new Set();
    const appendSub = (s, label) => {
      if (!s || used.has(s.id)) return;
      used.add(s.id);
      threads.push({ id: s.id, label: label || s.name || s.id, kind: "sub", spine: [s], members: [] });
    };
    // 先尊重 snowflake.threads 的显式顺序与命名；nodeId 优先，label 作为便捷匹配。
    cfg.forEach((t) => {
      if (!t || t.kind !== "sub") return;
      appendSub((t.nodeId && byId.get(t.nodeId)) || subs.find((s) => s.name === t.label), t.label);
    });
    subs.forEach((s) => appendSub(s, s.name));
    const map = new Map(threads.map((t) => [t.id, t]));
    const spineIds = new Set(main.concat(subs).map((n) => n.id));

    vis.forEach((n) => {
      if (spineIds.has(n.id) || isResident(n)) return;
      // 归属优先级：① 直接挂在某条支线  ② 直接挂在主线  ③ 与支线两跳相连  ④ 时间上最近的道
      let t = null;
      for (const sp of subs) if (adj.get(n.id).has(sp.id)) { t = map.get(sp.id); break; }
      if (!t) for (const m of main) if (adj.get(n.id).has(m.id)) { t = map.get("__main__"); break; }
      if (!t) {
        for (const sp of subs) {
          for (const nb of adj.get(n.id)) if (adj.get(nb).has(sp.id)) { t = map.get(sp.id); break; }
          if (t) break;
        }
      }
      if (!t) {
        let best = map.get("__main__"), bd = 1e9;
        threads.forEach((th) => th.spine.forEach((sp) => {
          const d = Math.abs(timeOf(n) - timeOf(sp));
          if (d < bd) { bd = d; best = th; }
        }));
        t = best;
      }
      t.members.push(n);
    });

    threads.forEach((t) => {
      t.spine.forEach((n) => { n._thread = t.id; });
      t.members.forEach((n) => { n._thread = t.id; });
    });
    return threads;
  }

  function layoutThreads() {
    view.mode = "threads";
    const vis = nodes.filter((n) => !n.hidden);
    const uniq = [...new Set(vis.map(timeOf))].sort((a, b) => a - b);
    const slots = Math.max(1, uniq.length);
    // 横向铺开：剧情线的主要信息量在「时间 → 线」的二维关系，宽高比越扁越易读
    const step = clamp(3000 / slots, 96, 240);
    const W = clamp(slots * step, 1200, 6800);
    const slotX = new Map(uniq.map((t, i) => [t, slots === 1 ? 0 : (i / (slots - 1)) * W - W / 2]));
    timeSlots = uniq.map((t) => ({ t, x: slotX.get(t), label: fmtT(t) }));
    busSpan = { x0: -W / 2, x1: W / 2, w: W };

    let threads = deriveThreads(vis).filter((t) => t.spine.length || t.members.length);
    if (!threads.length) {
      const rest = vis.filter((n) => !isResident(n));
      if (rest.length) {
        threads = [{ id: "__all__", label: "情节", kind: "main", spine: [], members: rest }];
        rest.forEach((n) => { n._thread = "__all__"; });
      }
    }
    threadSpan = threads;

    // —— 情节区：每条线一条泳道，脊梁钉在轨道上，卫星垂挂其下 ——
    let y = 0;
    threads.forEach((t) => {
      t.railY = y;
      t.spine.forEach((n) => {
        n.ax = slotX.get(timeOf(n)) || 0; n.ay = y; n.ly = y;
        if (!n.pinned) { n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay; }
      });
      // 同一时间列里的卫星纵向摊开，最多的一列决定这条道的高度
      const bySlot = new Map();
      t.members.forEach((n) => {
        const x = slotX.get(timeOf(n)) || 0;
        if (!bySlot.has(x)) bySlot.set(x, []);
        bySlot.get(x).push(n);
      });
      let rows = 0;
      t.cols = [];
      bySlot.forEach((g, x) => {
        g.sort(seqOrder);
        // ≥3 颗时双列错位：4 颗从 4 行压到 2 行，整体画布高度直接减半
        const ncol = g.length >= 3 ? 2 : 1;
        const localRows = Math.ceil(g.length / ncol);
        rows = Math.max(rows, localRows);
        g.forEach((n, i) => {
          const col = ncol === 2 ? i % 2 : 0;
          const row = ncol === 2 ? Math.floor(i / 2) : i;
          n._slotX = x;
          n.ax = x + (ncol === 2 ? (col - 0.5) * SAT_STAGGER : 0);
          n.ay = y + LANE_HEAD + row * RAIL_GAP;
          n.ly = n.ay;
          if (!n.pinned) { n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay; }
        });
        t.cols.push({ x, yEnd: y + LANE_HEAD + (localRows - 1) * RAIL_GAP });
      });
      t.rows = rows;
      t.h = LANE_HEAD + Math.max(1, rows) * RAIL_GAP + LANE_TAIL;
      // 线名与起始时间标签（画在左侧留白里）
      const first = t.spine[0] || t.members.slice().sort(seqOrder)[0] || null;
      t.tLabel = first ? (first.timeLabel || (typeof first.time === "number" ? fmtT(first.time) : "")) : "";
      y += t.h;
    });
    threadBottom = y;

    // —— 底部卡司带：常驻资源不参与时序，按类型成行 ——
    bandRows = [];
    RESIDENT_TYPES.forEach((tp) => {
      const list = vis.filter((n) => n.type === tp)
        .sort((a, b) => (b.weight || 0) - (a.weight || 0) || b.deg - a.deg || a.idx - b.idx);
      if (list.length) bandRows.push({ type: tp, label: (TYPES[tp] && TYPES[tp].label) || tp, nodes: list });
    });
    const bandW = busSpan.x1 - busSpan.x0;
    const by = y + 128;
    bandTop = bandRows.length ? by - 40 : y + 100;
    bandRows.forEach((r, ri) => {
      r.y = by + ri * BAND_GAP;
      const gap = Math.min(200, Math.max(96, (bandW - 160) / Math.max(1, r.nodes.length - 1)));
      const total = (r.nodes.length - 1) * gap;
      r.nodes.forEach((n, i) => {
        n.ax = -total / 2 + i * gap; n.ay = r.y; n.ly = r.y;
        if (!n.pinned) { n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay; }
      });
    });
    bandBottom = bandRows.length ? by + (bandRows.length - 1) * BAND_GAP + 34 : y + 160;

    settleStructured();
  }

  function setMode(m, silent) {
    if (!MODES[m]) m = "bus";
    view.mode = m;
    // 根节点标注当前模式，供 CSS 按模式淡化/隐藏元素
    ["threads", "bus", "outline", "chain", "time", "force"].forEach((k) => root.classList.toggle("mode-" + k, k === m));
    // 边的可见性依赖模式（大纲模式只保留主线链），切换后必须重算
    applyVisibility();
    modeBtn.textContent = MODES[m].label + " ▾";
    modeBtn.title = MODES[m].hint;
    modeMenu.querySelectorAll(".sm-menuitem").forEach((b) => b.classList.toggle("is-on", b.dataset.mode === m));
    autoFit = true;
    ({ force: layoutForce, time: layoutTime, chain: layoutChain, bus: layoutBus, outline: layoutOutline, threads: layoutThreads })[m]();
    tl.classList.toggle("is-slotted", m === "time");
    drawScaffold();
    if (!silent) {
      setTimeout(() => fit(), 620);
      setTimeout(() => fit(), 2600);
    }
  }

  /* ============================================================
     render
     ============================================================ */
  let nodeEls = new Map(), edgeEls = new Map(), labelEls = new Map(), edgeLabelEls = new Map();
  let lastLabelScale = -1;
  let badgeEls = new Map(), badgeTextEls = new Map();
  let lastBadgeScale = -1, lastBadgeMode = "";
  function buildGraph() {
    gEdges.innerHTML = ""; gNodes.innerHTML = ""; gEdgeLabels.innerHTML = ""; gFx.innerHTML = "";
    nodeEls = new Map(); edgeEls = new Map(); labelEls = new Map(); edgeLabelEls = new Map();
    badgeEls = new Map(); badgeTextEls = new Map();
    edges.forEach((e) => {
      const k = kindOf(e);
      const path = svg("path", { class: "sm-edge", stroke: k.color, "stroke-width": k.width, "stroke-opacity": e.weight ? clamp(0.35 + e.weight * 0.1, 0.3, 0.95) : 0.55 }, gEdges);
      path.dataset.idx = e.idx;
      path.dataset.kind = e.kind || "relation";
      if (k.dash) path.setAttribute("stroke-dasharray", k.dash);
      if (k.directed) path.setAttribute("marker-end", "url(#ar-" + (e.kind || "relation") + ")");
      edgeEls.set(e.idx, path);
      const lab = svg("text", { class: "sm-edge-label edge-label", "text-anchor": "middle" }, gEdgeLabels);
      lab.textContent = e.label || "";
      edgeLabelEls.set(e.idx, lab);
    });
    nodes.forEach((n) => {
      const t = typeOf(n);
      const g = svg("g", { class: "sm-node", tabindex: "0", role: "button" }, gNodes);
      g.dataset.id = n.id;
      g.setAttribute("aria-label", t.label + " " + (n.name || n.id));
      svg("circle", { class: "n-halo", r: n.r * 2.7, fill: "url(#sm-halo)", opacity: .5 }, g);
      svg("circle", { class: "n-ring", r: n.r + 5, stroke: t.color, "stroke-width": 1 }, g);
      svg("circle", { class: "n-core", r: n.r, fill: t.color, "fill-opacity": .92, stroke: "rgba(255,255,255,.55)", "stroke-width": .8, filter: "url(#sm-glow)" }, g);
      // 顺序标记：角标序号
      const badge = svg("g", { class: "n-badge" }, g);
      svg("circle", { class: "n-badge-bg", cx: n.r * .74, cy: -n.r * .74, r: 8.6 }, badge);
      const btxt = svg("text", { class: "n-badge-t", x: n.r * .74, y: -n.r * .74 + 3.4, "text-anchor": "middle" }, badge);
      badgeEls.set(n.id, badge);
      badgeTextEls.set(n.id, btxt);
      if (n.status) svg("circle", { class: "n-status", cx: n.r * .72, cy: -n.r * .72, r: 3.4, fill: "#ffd76a", stroke: "#1a1300", "stroke-width": .8 }, g);
      const lab = svg("text", { class: "n-label", "text-anchor": "middle", y: n.r + 15 }, g);
      lab.textContent = n.name || n.id;
      nodeEls.set(n.id, g); labelEls.set(n.id, lab);
    });
  }

  function edgePath(e) {
    const x1 = e.s.x, y1 = e.s.y, x2 = e.t.x, y2 = e.t.y;
    const dx = x2 - x1, dy = y2 - y1;
    const d = Math.hypot(dx, dy) || 1;
    // trim to node radius so arrowheads sit on the rim
    const pad = 3;
    const sx = x1 + (dx / d) * (e.s.r + pad), sy = y1 + (dy / d) * (e.s.r + pad);
    const tx = x2 - (dx / d) * (e.t.r + pad + 4), ty = y2 - (dy / d) * (e.t.r + pad + 4);
    const bend = e.bend != null ? e.bend : (e.autoBend != null ? e.autoBend : 0.12);
    if (!bend) return { d: "M" + sx + "," + sy + "L" + tx + "," + ty, mx: (sx + tx) / 2, my: (sy + ty) / 2 };
    const mx = (sx + tx) / 2 + (-dy) * bend, my = (sy + ty) / 2 + dx * bend;
    return { d: "M" + sx + "," + sy + "Q" + mx + "," + my + " " + tx + "," + ty, mx: (sx + 2 * mx + tx) / 4, my: (sy + 2 * my + ty) / 4 };
  }

  function render() {
    canvas.setAttribute("transform", "translate(" + view.tx + "," + view.ty + ") scale(" + view.k + ")");
    starLayer.setAttribute("transform", "translate(" + view.tx * 0.28 + "," + view.ty * 0.28 + ") scale(" + (0.7 + view.k * 0.3) + ")");
    for (const e of edges) {
      const p = edgeEls.get(e.idx);
      if (!p) continue;
      const hide = e.hidden || (view.focus && !focusEdges.has(e.idx));
      p.style.display = hide ? "none" : "";
      if (hide) {
        const lb = edgeLabelEls.get(e.idx);
        if (lb) lb.style.display = "none";
        continue;
      }
      p.classList.toggle("is-cross", view.mode === "threads" && isResident(e.s) !== isResident(e.t));
      p.classList.toggle("is-band-edge", view.mode === "threads" && isResident(e.s) && isResident(e.t));
      const g = edgePath(e);
      p.setAttribute("d", g.d);
      const lab = edgeLabelEls.get(e.idx);
      if (lab) {
        const hi = e._hi;
        const noLab = !view.showEdgeLabels || !lab.textContent || (view.k < 0.95 && !hi);
        lab.style.display = noLab ? "none" : "";
        if (!noLab) { lab.setAttribute("x", g.mx); lab.setAttribute("y", g.my - 3); }
      }
    }
    for (const n of nodes) {
      const g = nodeEls.get(n.id);
      if (!g) continue;
      if (n.hidden || (view.focus && !focusNodes.has(n.id))) { g.style.display = "none"; continue; }
      g.style.display = "";
      g.classList.toggle("is-band", view.mode === "threads" && isResident(n));
      g.setAttribute("transform", "translate(" + n.x.toFixed(2) + "," + n.y.toFixed(2) + ")");
    }
    // keep labels legible at any zoom: partial inverse scaling
    const ls = clamp(1 / Math.pow(view.k, 0.85), 1, 2.3);
    const farOut = view.k < 0.5;
    if (Math.abs(ls - lastLabelScale) > 0.06) {
      lastLabelScale = ls;
      const fs = (11 * ls).toFixed(1), sw = (3 * ls).toFixed(1);
      for (const n of nodes) {
        const g = nodeEls.get(n.id);
        if (!g) continue;
        const lab = g.querySelector(".n-label");
        if (!lab) continue;
        lab.setAttribute("font-size", fs);
        lab.setAttribute("stroke-width", sw);
        lab.setAttribute("y", (n.r + 13 * ls).toFixed(1));
        lab.style.opacity = farOut && n.r < 13 ? "0" : "";
      }
      for (const e of edges) {
        const lab = edgeLabelEls.get(e.idx);
        if (lab) lab.setAttribute("font-size", (9.5 * ls).toFixed(1));
      }
    }
    updateBadges();
    applyEmphasis();
    renderTimeline();
  }

  function updateBadges() {
    const show = seqMode !== "off";
    const bs = clamp(1 / Math.pow(view.k, 0.7), 1, 1.9);
    const rScaled = 8.6 * bs;
    const fsScaled = (9 * bs).toFixed(1);
    const last = lastBadgeScale;
    const need = show && (Math.abs(bs - last) > 0.06 || lastBadgeMode !== seqMode);
    for (const n of nodes) {
      const g = badgeEls.get(n.id);
      if (!g) continue;
      if (!show) { g.style.display = "none"; continue; }
      const seq = seqOf(n);
      if (seq == null) { g.style.display = "none"; continue; }
      g.style.display = "";
      if (need) {
        const txt = badgeTextEls.get(n.id);
        if (txt) { txt.textContent = seq; txt.setAttribute("font-size", fsScaled); }
        const bg = g.querySelector(".n-badge-bg");
        if (bg) { bg.setAttribute("r", rScaled.toFixed(1)); bg.setAttribute("cx", (n.r * .74).toFixed(1)); bg.setAttribute("cy", (-n.r * .74).toFixed(1)); }
        if (txt) { txt.setAttribute("x", (n.r * .74).toFixed(1)); txt.setAttribute("y", (-n.r * .74 + 3.2 * bs).toFixed(1)); }
      }
    }
    if (need) { lastBadgeScale = bs; lastBadgeMode = seqMode; }
  }

  /* emphasis: selection / neighbours / search */
  let focusNodes = new Set(), focusEdges = new Set();
  let emphDirty = true, lastEmphKey = "";
  function invalidateEmphasis() { emphDirty = true; }
  function applyEmphasis() {
    if (!emphDirty) return;
    emphDirty = false;
    const q = searchQuery.trim().toLowerCase();
    const matches = q ? nodes.filter((n) => !n.hidden && ((n.name || "") + " " + (n.id || "") + " " + (n.summary || "")).toLowerCase().includes(q)) : [];
    const matchIds = new Set(matches.map((n) => n.id));
    const nb = new Set();
    const sel = view.selected ? byId.get(view.selected) : null;
    if (sel && !sel.hidden) { nb.add(sel.id); adj.get(sel.id).forEach((id) => nb.add(id)); }
    const dimming = !!(sel || q);
    for (const n of nodes) {
      const g = nodeEls.get(n.id);
      if (!g) continue;
      g.classList.toggle("is-sel", !!sel && sel.id === n.id);
      g.classList.toggle("is-nb", nb.has(n.id) && !(sel && sel.id === n.id));
      g.classList.toggle("is-match", matchIds.has(n.id));
      g.classList.toggle("is-dim", dimming && !nb.has(n.id) && !matchIds.has(n.id));
    }
    for (const e of edges) {
      const p = edgeEls.get(e.idx);
      if (!p) continue;
      const hi = sel && (e.s.id === sel.id || e.t.id === sel.id);
      const mhi = q && (matchIds.has(e.s.id) || matchIds.has(e.t.id));
      e._hi = !!hi;
      p.classList.toggle("is-hi", !!hi);
      p.classList.toggle("is-dim", dimming && !hi && !mhi);
    }
    searchCount.textContent = q ? (matches.length ? matches.length + " 个匹配" : "无匹配") : "";
  }

  /* ============================================================
     left panel: layer filters, view presets, legend, stats
     ============================================================ */
  const searchCount = el("span", "sm-search-count", searchWrap, "");

  function buildLeftPanel() {
    lbody.innerHTML = "";
    // presets
    const vsec = el("div", "sm-sec", lbody);
    el("h4", "", vsec, "视图预设");
    const vw = el("div", "sm-views", vsec);
    Object.entries(VIEWS).forEach(([key, v]) => {
      const c = el("button", "sm-chip", vw, v.label || key);
      c.type = "button"; c.dataset.view = key;
      c.addEventListener("click", () => applyView(key));
    });
    // types
    const tsec = el("div", "sm-sec", lbody);
    el("h4", "", tsec, "节点图层");
    const tw = el("div", "sm-views", tsec);
    const used = {};
    nodes.forEach((n) => { used[n.type] = (used[n.type] || 0) + 1; });
    Object.entries(TYPES).filter(([k]) => used[k]).sort((a, b) => (a[1].tier || 3) - (b[1].tier || 3)).forEach(([k, t]) => {
      const c = el("button", "sm-chip is-on", tw);
      c.type = "button"; c.dataset.type = k; c.style.color = t.color;
      c.innerHTML = '<span class="dot" style="background:' + t.color + '"></span><span style="color:var(--ink-1)">' + esc(t.label) + '</span><span class="cnt">' + used[k] + "</span>";
      c.title = "显示/隐藏「" + t.label + "」图层";
      c.addEventListener("click", () => {
        view.types[k] = !view.types[k];
        c.classList.toggle("is-off", !view.types[k]);
        c.classList.toggle("is-on", view.types[k]);
        onFilterChange();
      });
    });
    // kinds
    const ksec = el("div", "sm-sec", lbody);
    el("h4", "", ksec, "关系类型");
    const kw = el("div", "sm-views", ksec);
    const usedK = {};
    edges.forEach((e) => { const k = e.kind || "relation"; usedK[k] = (usedK[k] || 0) + 1; });
    Object.entries(KINDS).filter(([k]) => usedK[k]).sort((a, b) => a[1].order - b[1].order).forEach(([k, v]) => {
      const c = el("button", "sm-chip is-on", kw);
      c.type = "button"; c.dataset.kind = k; c.style.color = v.color;
      c.innerHTML = '<span class="dot" style="background:' + v.color + '"></span><span style="color:var(--ink-1)">' + esc(v.label) + '</span><span class="cnt">' + usedK[k] + "</span>";
      c.addEventListener("click", () => {
        view.kinds[k] = !view.kinds[k];
        c.classList.toggle("is-off", !view.kinds[k]);
        c.classList.toggle("is-on", view.kinds[k]);
        onFilterChange();
      });
    });
    // narrative sequence index
    const qsec = el("div", "sm-sec", lbody);
    const qh = el("h4", "", qsec);
    qh.textContent = "叙事顺序";
    const qtools = el("div", "sm-views", qsec);
    const qFlow = el("button", "sm-chip is-on", qtools, "剧情流");
    const qAll = el("button", "sm-chip", qtools, "全部节点");
    const qOff = el("button", "sm-chip", qtools, "隐藏");
    [qFlow, qAll, qOff].forEach((b) => (b.type = "button"));
    const qlist = el("div", "sm-seq", qsec);
    renderSeqIndex = function () {
      [qFlow, qAll, qOff].forEach((b) => b.classList.remove("is-on"));
      ({ flow: qFlow, all: qAll, off: qOff })[seqMode].classList.add("is-on");
      btnSeq.classList.toggle("is-on", seqMode !== "off");
      btnSeq.textContent = seqMode === "off" ? "序号 关" : seqMode === "all" ? "序号 全部" : "序号 剧情流";
      qlist.innerHTML = "";
      if (seqMode === "off") { el("div", "sm-empty", qlist, "序号已隐藏。切回「剧情流」恢复编号。"); return; }
       const pool = nodes.filter((n) => seqMap.has(n.id)).sort((a, b) => seqMap.get(a.id) - seqMap.get(b.id));
      pool.forEach((n) => {
        const t = typeOf(n);
        const row = el("button", "sm-seqrow", qlist);
        row.type = "button"; row.dataset.seq = n.id;
        row.innerHTML =
          '<span class="sq" style="color:' + t.color + ';border-color:' + t.color + '55">' + seqMap.get(n.id) + "</span>" +
          '<span class="sname">' + esc(n.name || n.id) + "</span>" +
          '<span class="stime">' + esc(n.timeLabel || (typeof n.time === "number" ? fmtT(n.time) : "")) + "</span>";
        row.title = (n.summary || "") + (n.status ? "\n状态：" + n.status : "");
        row.addEventListener("click", () => { select(n.id, true); centerOn(n); });
        row.addEventListener("mouseenter", () => { view.hoverSeq = n.id; applySeqHover(); });
        row.addEventListener("mouseleave", () => { view.hoverSeq = null; applySeqHover(); });
        qlist.appendChild(row);
      });
    };
    function applySeqHover() {
      nodeEls.forEach((g, id) => g.classList.toggle("is-seqhover", id === view.hoverSeq));
    }
    qFlow.addEventListener("click", () => setSeqMode("flow"));
    qAll.addEventListener("click", () => setSeqMode("all"));
    qOff.addEventListener("click", () => setSeqMode("off"));
    renderSeqIndex();

    // arc jumps
    if (arcs.length) {
      const asec = el("div", "sm-sec", lbody);
      el("h4", "", asec, "章节 / 阶段");
      const aw = el("div", "sm-views", asec);
      arcs.forEach((a) => {
        const c = el("button", "sm-chip", aw, a.label);
        c.type = "button"; c.style.color = "#ffd76a";
        c.addEventListener("click", () => { setTimeRange(a.from, a.to); say("已定位到：" + a.label); });
      });
    }
    // stats
    const ssec = el("div", "sm-sec", lbody);
    el("h4", "", ssec, "统计");
    const st = el("div", "sm-stats", ssec);
    st.innerHTML =
      '<div class="sm-stat"><b>' + nodes.length + "</b><span>节点</span></div>" +
      '<div class="sm-stat"><b>' + edges.length + "</b><span>关系</span></div>" +
      '<div class="sm-stat"><b>' + Object.keys(used).length + "</b><span>图层类型</span></div>" +
      '<div class="sm-stat"><b>' + nodes.filter((n) => n.status === "未解决" || n.status === "悬置").length + "</b><span>待收束</span></div>";
    const dsec = el("div", "sm-sec", lbody);
    el("h4", "", dsec, "图例");
    const lg = el("div", "sm-views", dsec);
    Object.entries(KINDS).filter(([k]) => usedK[k]).sort((a, b) => a[1].order - b[1].order).forEach(([k, v]) => {
      const c = el("span", "sm-chip", lg);
      c.style.cursor = "default";
      const dash = v.dash ? "repeating-linear-gradient(90deg," + v.color + " 0 5px,transparent 5px 8px)" : v.color;
      c.innerHTML = '<span style="width:16px;height:2px;border-radius:2px;background:' + dash + '"></span><span style="color:var(--ink-2)">' + esc(v.label) + "</span>";
      lg.appendChild(c);
    });
  }

  function syncChips() {
    lbody.querySelectorAll(".sm-chip[data-type]").forEach((c) => {
      const on = !!view.types[c.dataset.type];
      c.classList.toggle("is-off", !on); c.classList.toggle("is-on", on);
    });
    lbody.querySelectorAll(".sm-chip[data-kind]").forEach((c) => {
      const on = !!view.kinds[c.dataset.kind];
      c.classList.toggle("is-off", !on); c.classList.toggle("is-on", on);
    });
  }

  function applyView(key) {
    const v = VIEWS[key];
    if (!v) return;
    const a = v.apply || {};
    // reset
    Object.keys(TYPES).forEach((t) => (view.types[t] = true));
    Object.keys(KINDS).forEach((k) => (view.kinds[k] = true));
    view.timeRange = [tMin, tMax];
    view.pruneOrphans = a.prune !== false && !!(a.types || a.kinds);
    if (a.types) { const set = new Set(a.types); Object.keys(TYPES).forEach((t) => (view.types[t] = set.has(t))); }
    if (a.kinds) { const set = new Set(a.kinds); Object.keys(KINDS).forEach((k) => (view.kinds[k] = set.has(k))); }
    if (a.range) view.timeRange = a.range.slice();
    lbody.querySelectorAll(".sm-chip[data-view]").forEach((c) => c.classList.toggle("is-on", c.dataset.view === key));
    const wantMode = a.mode || view.mode;
    syncChips();
    if (wantMode !== view.mode) setMode(wantMode);
    else { onFilterChange(); reheat(0.5); }
    say("视图：" + (v.label || key));
  }
  function onFilterChange(live) {
    invalidateEmphasis();
    applyVisibility();
    if (view.selected && byId.get(view.selected).hidden) select(null);
    // live=true 表示正在拖动时间轴：只重排不重新适配，避免画面跳动
    if (view.mode === "time") { layoutTime(); if (!live) fit(); }
    else if (view.mode === "chain") layoutChain();
    else if (view.mode === "bus") { layoutBus(); drawScaffold(); if (!live) fit(); }
    else if (view.mode === "outline") { layoutOutline(); drawScaffold(); if (!live) fit(); }
    else if (view.mode === "threads") { layoutThreads(); drawScaffold(); if (!live) fit(); }
    else if (!live) reheat(0.45);
    render();
  }

  /* ============================================================
     right panel: node detail
     ============================================================ */
  function renderDetail(n) {
    rbody.innerHTML = "";
    if (!n) {
      el("div", "sm-empty", rbody, "在星图中单击任意节点查看详情；双击可只显示其邻域。\n\n也可以从左栏切换视图预设（主线脉络 / 关系网 / 矛盾冲突 / 世界观 / 时间轴）。");
      return;
    }
    const t = typeOf(n);
    const dt = el("span", "sm-dtype", rbody);
    dt.style.color = t.color;
    dt.innerHTML = '<span class="dot" style="width:7px;height:7px;border-radius:50%;background:' + t.color + ';display:inline-block;box-shadow:0 0 8px ' + t.color + '"></span>' + esc(t.label);
    el("div", "sm-dname", rbody, n.name || n.id);
    const meta = el("div", "sm-dmeta", rbody);
    const sq = seqOf(n);
    if (sq != null) el("span", "sm-tag is-seq", meta, "顺序 #" + sq);
    if (n.timeLabel) el("span", "sm-tag", meta, n.timeLabel);
    else if (typeof n.time === "number" && DATA.meta.timeUnit) el("span", "sm-tag", meta, DATA.meta.timeUnit + " " + n.time);
    if (n.chapter) el("span", "sm-tag", meta, n.chapter);
    if (n.arc) el("span", "sm-tag", meta, n.arc);
    if (n.status) el("span", "sm-tag is-status", meta, n.status);
    if (n.pov) el("span", "sm-tag", meta, "视角：" + n.pov);
    if (n.summary) el("p", "sm-dsum", rbody, n.summary);
    if (n.beats && n.beats.length) {
      const sec = el("div", "sm-sec", rbody);
      el("h4", "", sec, "关键节点");
      const ul = el("ul", "sm-bullets", sec);
      n.beats.forEach((b) => el("li", "", ul, b));
    }
    if (n.notes && n.notes.length) {
      const sec = el("div", "sm-sec", rbody);
      el("h4", "", sec, "写作备注");
      const ul = el("ul", "sm-bullets", sec);
      n.notes.forEach((b) => el("li", "", ul, b));
    }
    // relations grouped
    const raw = linksOf(n.id).filter((e) => !e.s.hidden && !e.t.hidden && view.kinds[e.kind || "relation"]);
    const merged = new Map();
    raw.forEach((e) => {
      const other = e.s.id === n.id ? e.t : e.s;
      const dir = e.s.id === n.id ? "out" : "in";
      const key = other.id + "|" + (e.kind || "relation");
      if (!merged.has(key)) merged.set(key, { e, other, labels: [], dirs: [] });
      const m = merged.get(key);
      m.labels.push(e.label || kindOf(e).label);
      m.dirs.push(dir);
    });
    const ls = [...merged.values()].map((m) => ({ e: m.e, other: m.other, label: [...new Set(m.labels)].join(" / "), dir: m.dirs[0] }));
    const sec = el("div", "sm-sec", rbody);
    el("h4", "", sec, "关联 (" + ls.length + ")");
    const wrap = el("div", "sm-links", sec);
    if (!ls.length) el("div", "sm-empty", wrap, "当前图层下没有可见关联。");
    ls.sort((a, b) => kindOf(a.e).order - kindOf(b.e).order).forEach(({ e, other, label, dir }) => {
      const ot = typeOf(other);
      const k = kindOf(e);
      const row = el("button", "sm-linkrow", wrap);
      row.type = "button";
      const arrow = dir === "out" ? (k.directed ? "→" : "↔") : (k.directed ? "←" : "↔");
      row.innerHTML =
        '<span class="ldot" style="background:' + ot.color + '"></span>' +
        '<span class="lname">' + esc(other.name || other.id) + "</span>" +
        '<span class="lkind">' + esc(label) + " " + arrow + "</span>";
      row.title = (e.note || "") + (other.summary ? "\n" + other.summary : "");
      row.addEventListener("click", () => { select(other.id, true); });
    });
    const act = el("div", "sm-views", rbody);
    const bFocus = el("button", "sm-chip", act, "只看邻域"); bFocus.type = "button";
    const bCenter = el("button", "sm-chip", act, "居中"); bCenter.type = "button";
    const bPin = el("button", "sm-chip", act, n.pinned ? "取消钉住" : "钉住位置"); bPin.type = "button";
    bFocus.addEventListener("click", () => toggleFocus(n.id));
    bCenter.addEventListener("click", () => centerOn(n));
    bPin.addEventListener("click", () => {
      n.pinned = !n.pinned;
      if (n.pinned) { n.fx = n.x; n.fy = n.y; } else { n.fx = null; n.fy = null; reheat(0.4); }
      bPin.textContent = n.pinned ? "取消钉住" : "钉住位置";
    });
  }

  function select(id, openPanel) {
    invalidateEmphasis();
    view.selected = id;
    const n = id ? byId.get(id) : null;
    renderDetail(n);
    if (n && (openPanel || view.panelR)) showPanel("right", true);
    applyEmphasis();
  }
  function toggleFocus(id) {
    invalidateEmphasis();
    if (view.focus === id) { view.focus = null; say("已恢复全图"); }
    else {
      view.focus = id;
      focusNodes = new Set([id]); focusEdges = new Set();
      adj.get(id).forEach((nb) => {
        if (!byId.get(nb).hidden) focusNodes.add(nb);
      });
      edges.forEach((e) => { if (!e.hidden && (e.s.id === id || e.t.id === id)) focusEdges.add(e.idx); });
      say("聚焦：" + (byId.get(id).name || id) + " 的邻域");
    }
    render();
    if (view.focus) setTimeout(() => fit(focusNodes), 30);
  }
  function centerOn(n) {
    const rect = stage.getBoundingClientRect();
    view.k = clamp(view.k, 0.9, 1.6);
    view.tx = rect.width / 2 - n.x * view.k;
    view.ty = rect.height / 2 - n.y * view.k;
    render();
  }

  /* ============================================================
     timeline
     ============================================================ */
  const tlPos = (v) => ((v - tMin) / Math.max(1e-6, tMax - tMin)) * 100;
  let tlTicks = [];
  function buildTimeline() {
    if (!times.length) { tl.classList.add("is-hidden"); view.timeline = false; return; }
    tlTrack.querySelectorAll(".sm-tl-tick").forEach((n) => n.remove());
    tlLabels.innerHTML = ""; tlTicks = [];
    nodes.filter((n) => typeof n.time === "number").forEach((n) => {
      const t = el("div", "sm-tl-tick", tlTrack);
      t.style.left = tlPos(n.time) + "%";
      t.style.background = typeOf(n).color;
      t.title = (seqOf(n) != null ? "#" + seqOf(n) + " " : "") + (n.timeLabel || "") + " · " + (n.name || n.id);
      if (n.type === "mainline") t.classList.add("is-arc");
      t.addEventListener("click", () => { select(n.id, true); centerOn(n); });
      tlTrack.appendChild(t); tlTicks.push({ el: t, p: tlPos(n.time) });
    });
    arcs.forEach((a) => {
      const l = el("div", "sm-tl-lab", tlLabels, a.label);
      l.style.left = (tlPos(a.from) + tlPos(a.to)) / 2 + "%";
      l.title = a.label;
      l.addEventListener("click", () => setTimeRange(a.from, a.to));
      tlLabels.appendChild(l);
    });
  }
  function renderTimeline() {
    if (!view.timeline) return;
    const a = tlPos(view.timeRange[0]), b = tlPos(view.timeRange[1]);
    tlFill.style.left = a + "%"; tlFill.style.width = Math.max(0, b - a) + "%";
    tlHandleA.style.left = a + "%"; tlHandleB.style.left = b + "%";
    const full = view.timeRange[0] <= tMin + 1e-9 && view.timeRange[1] >= tMax - 1e-9;
    tlRange.textContent = full ? "全部时段" : fmtT(view.timeRange[0]) + " — " + fmtT(view.timeRange[1]);
    for (const t of tlTicks) t.el.classList.toggle("is-in", t.p >= a - 0.4 && t.p <= b + 0.4);
    tlReset.disabled = full;
  }
  function fmtT(v) {
    if (DATA.meta.timeFormat === "chapter") return "第" + v + "章";
    if (DATA.meta.timeUnit) return v + DATA.meta.timeUnit;
    return String(v);
  }
  function setTimeRange(a, b, live) {
    view.timeRange = [Math.min(a, b), Math.max(a, b)];
    onFilterChange(!!live);
  }
  (function tlDrag() {
    let dragging = null;
    const val = (ev) => {
      const r = tlTrack.getBoundingClientRect();
      const p = clamp((ev.clientX - r.left) / r.width, 0, 1);
      return tMin + p * (tMax - tMin);
    };
    const down = (which) => (ev) => { dragging = which; ev.preventDefault(); ev.target.setPointerCapture && ev.target.setPointerCapture(ev.pointerId); };
    tlHandleA.addEventListener("pointerdown", down("a"));
    tlHandleB.addEventListener("pointerdown", down("b"));
    tlTrack.addEventListener("pointerdown", (ev) => {
      if (ev.target.classList.contains("sm-tl-tick")) return;
      const v = val(ev);
      dragging = Math.abs(v - view.timeRange[0]) < Math.abs(v - view.timeRange[1]) ? "a" : "b";
      setTimeRange(dragging === "a" ? v : view.timeRange[0], dragging === "b" ? v : view.timeRange[1], true);
    });
    window.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const v = val(ev);
      if (dragging === "a") setTimeRange(Math.min(v, view.timeRange[1] - 0.001), view.timeRange[1], true);
      else setTimeRange(view.timeRange[0], Math.max(v, view.timeRange[0] + 0.001), true);
    });
    window.addEventListener("pointerup", () => { if (dragging) { dragging = null; fit(); } });
    tlReset.addEventListener("click", () => setTimeRange(tMin, tMax));
  })();

  /* ============================================================
     viewport: pan / zoom / fit
     ============================================================ */
  function drawScaffold() {
    gFx.innerHTML = "";
    gBase.innerHTML = "";
    const m = view.mode;
    if (m === "bus" && busSpan) {
      // 总线
      svg("line", { x1: busSpan.x0 - 60, y1: 0, x2: busSpan.x1 + 60, y2: 0, stroke: "#f5b301", "stroke-width": 2.4, "stroke-opacity": .5, "stroke-linecap": "round" }, gFx);
      svg("line", { x1: busSpan.x0 - 60, y1: 0, x2: busSpan.x1 + 60, y2: 0, stroke: "#f5b301", "stroke-width": 9, "stroke-opacity": .08, "stroke-linecap": "round" }, gFx);
      LANES.forEach((lane) => {
        if (!nodes.some((n) => !n.hidden && lane.types.indexOf(n.type) >= 0)) return;
        const y = lane.y;
        if (y !== 0) svg("line", { x1: busSpan.x0 - 40, y1: y, x2: busSpan.x1 + 40, y2: y, stroke: "#8ea0ff", "stroke-width": 1, "stroke-opacity": .16, "stroke-dasharray": "1 7", "stroke-linecap": "round" }, gFx);
        const t = svg("text", { x: busSpan.x0 - 52, y: y + 4, "text-anchor": "end", class: "sm-lane-label" }, gFx);
        t.textContent = lane.label;
      });
      // 时间列（年份/章节刻度）
      timeSlots.forEach((slot, i) => {
        if (i % Math.max(1, Math.ceil(timeSlots.length / 12)) !== 0) return;
        svg("line", { x1: slot.x, y1: -540, x2: slot.x, y2: 960, stroke: "#8ea0ff", "stroke-width": .8, "stroke-opacity": .1 }, gFx);
        const t = svg("text", { x: slot.x, y: -560, "text-anchor": "middle", class: "sm-lane-label" }, gFx);
        t.textContent = slot.label;
      });
    } else if (m === "threads" && threadSpan && threadSpan.length) {
      const X0 = busSpan.x0, X1 = busSpan.x1, PAD = 44;
      const tieBot = bandRows.length ? bandTop - BAND_GAP / 2 : bandBottom;

      /* —— 北极星：雪花法第 ① 层的唯一锚点 —— */
      const nstar = (DATA.snowflake && DATA.snowflake.logline) || DATA.meta.summary || "";
      if (nstar) {
        const ny = -300;
        svg("rect", { x: X0 - 30, y: ny - 40, width: (X1 - X0) + 60, height: 80, rx: 16,
          fill: "#f5b301", "fill-opacity": .06, stroke: "#f5b301", "stroke-opacity": .34, "stroke-dasharray": "6 5" }, gBase);
        const cap = svg("text", { x: X0 - 28, y: ny - 52, class: "sm-northstar-cap", "text-anchor": "start" }, gFx);
        cap.textContent = "北极星 · 一句话核心";
        const t = svg("text", { x: (X0 + X1) / 2, y: ny + 16, "text-anchor": "middle", class: "sm-northstar" }, gFx);
        t.textContent = nstar;
      }

      /* —— 阶段带（雪花法第 ⑥ 层：四页大纲）—— */
      if (arcs.length) {
        arcs.forEach((a) => {
          const xs = timeSlots.filter((s) => s.t >= a.from - 1e-9 && s.t <= a.to + 1e-9);
          if (!xs.length) return;
          const x0 = Math.min.apply(null, xs.map((s) => s.x)) - 90;
          const x1 = Math.max.apply(null, xs.map((s) => s.x)) + 90;
          svg("rect", { x: x0, y: -238, width: x1 - x0, height: 40, rx: 11,
            fill: "#f5b301", "fill-opacity": .05, stroke: "#f5b301", "stroke-opacity": .22, "stroke-dasharray": "4 4" }, gFx);
          const t = svg("text", { x: (x0 + x1) / 2, y: -212, "text-anchor": "middle", class: "sm-outline-label" }, gFx);
          t.textContent = a.label;
        });
      }

      /* —— 唯一的时间轴：顶部章节标尺，竖线作为全图网格 —— */
      const stride = Math.max(1, Math.ceil(timeSlots.length / 16));
      timeSlots.forEach((slot, i) => {
        if (i % stride !== 0 && i !== timeSlots.length - 1) return;
        svg("line", { x1: slot.x, y1: -166, x2: slot.x, y2: tieBot, stroke: "#8ea0ff", "stroke-width": .8, "stroke-opacity": .09 }, gFx);
        const t = svg("text", { x: slot.x, y: -178, "text-anchor": "middle", class: "sm-axis-label" }, gFx);
        t.textContent = slot.label;
      });
      svg("line", { x1: X0 - 30, y1: -166, x2: X1 + 30, y2: -166, stroke: "#8ea0ff", "stroke-width": 1, "stroke-opacity": .22 }, gFx);

      /* —— 情节区：每条剧情线一条轨道 —— */
      threadSpan.forEach((t) => {
        const top = t.railY - 32;
        const bot = t.railY + LANE_HEAD + Math.max(0, t.rows - 1) * RAIL_GAP + 36;
        // 泳道底板：相邻两条线交替着色，边界一眼可辨
        svg("rect", { x: X0 - 150, y: top, width: (X1 - X0) + 260, height: bot - top, rx: 12,
          fill: t.kind === "main" ? "#f5b301" : "#7dd3fc", "fill-opacity": t.kind === "main" ? .045 : .028,
          stroke: "#8ea0ff", "stroke-opacity": .08 }, gBase);
        // 轨道
        svg("line", { x1: X0 - 30, y1: t.railY, x2: X1 + 30, y2: t.railY,
          stroke: t.kind === "main" ? "#f5b301" : "#38bdf8", "stroke-width": t.kind === "main" ? 2.2 : 1.5,
          "stroke-opacity": t.kind === "main" ? .5 : .3, "stroke-linecap": "round" }, gFx);
        // 线名 + 起始时间（左侧留白区）
        const lb = svg("text", { x: X0 - 46, y: t.railY + 4, "text-anchor": "end",
          class: "sm-thread-label" + (t.kind === "main" ? " is-main" : "") }, gFx);
        lb.textContent = t.label;
        if (t.tLabel) {
          const st = svg("text", { x: X0 - 46, y: t.railY + 20, "text-anchor": "end", class: "sm-thread-time" }, gFx);
          st.textContent = t.tLabel;
        }
        // 卫星垂挂线：从轨道落到该时间列最深的那颗卫星
        const cols = new Map();
        nodes.forEach((n) => {
          if (n.hidden || n._thread !== t.id) return;
          if (t.spine.indexOf(n) >= 0) return;
          const k = n.ax.toFixed(1);
          cols.set(k, Math.max(cols.has(k) ? cols.get(k) : -1e9, n.ay));
        });
        cols.forEach((deepY, kx) => {
          const x = parseFloat(kx);
          svg("line", { x1: x, y1: t.railY + 12, x2: x, y2: deepY + 18,
            stroke: t.kind === "main" ? "#f5b301" : "#38bdf8", "stroke-width": 1, "stroke-opacity": .16, "stroke-dasharray": "2 5" }, gFx);
        });
      });

      /* —— 分区：情节区 ↔ 世界·卡司带 —— */
      if (bandRows.length) {
        svg("line", { x1: X0 - 40, y1: tieBot + 16, x2: X1 + 40, y2: tieBot + 16, stroke: "#8ea0ff", "stroke-width": 1, "stroke-opacity": .18 }, gFx);
        const cap = svg("text", { x: X0 - 46, y: tieBot + 52, "text-anchor": "end", class: "sm-band-cap" }, gFx);
        cap.textContent = "世界 · 卡司带";
        bandRows.forEach((r) => {
          svg("rect", { x: X0 - 130, y: r.y - 30, width: (X1 - X0) + 240, height: 60, rx: 10,
            fill: (TYPES[r.type] && TYPES[r.type].color) || "#8ea0ff", "fill-opacity": .045,
            stroke: "#8ea0ff", "stroke-opacity": .07 }, gBase);
          const t = svg("text", { x: X0 - 46, y: r.y + 4, "text-anchor": "end",
            class: "sm-band-label", fill: (TYPES[r.type] && TYPES[r.type].color) || "#8ea0ff" }, gFx);
          t.textContent = r.label + " · " + r.nodes.length;
        });
      }
    } else if (m === "outline") {
      const main = nodes.filter((n) => !n.hidden && n.type === "mainline");
      // 主线列底板：把「阶段→主线→挂载节点」的归属关系画清楚
      main.forEach((n, i) => {
        if (n._colX0 == null) return;
        const x = n._colX0, w = n._colX1 - n._colX0, h = outlineBottom - 150 + 120;
        svg("rect", { x, y: 150, width: w, height: h, rx: 14, fill: i % 2 ? "#7dd3fc" : "#8b5cf6", "fill-opacity": .035, stroke: "#8ea0ff", "stroke-opacity": .1, "stroke-dasharray": "2 6" }, gBase);
      });
      // 阶段层
      const acts = (arcs.length ? arcs : [{ label: DATA.meta.title || "全部", from: tMin, to: tMax }]);
      acts.forEach((a) => {
        const covered = main.filter((x) => timeOf(x) >= a.from - 1e-9 && timeOf(x) <= a.to + 1e-9);
        if (!covered.length) return;
        const x0 = Math.min(...covered.map((x) => x.ax)) - 110;
        const x1 = Math.max(...covered.map((x) => x.ax)) + 110;
        svg("rect", { x: x0, y: 96, width: x1 - x0, height: 46, rx: 12, fill: "#f5b301", "fill-opacity": .07, stroke: "#f5b301", "stroke-opacity": .28, "stroke-dasharray": "4 4" }, gFx);
        const t = svg("text", { x: (x0 + x1) / 2, y: 124, "text-anchor": "middle", class: "sm-outline-label" }, gFx);
        t.textContent = a.label;
      });
      // 归属连接：主线 → 挂载节点（比全量关系线更能表达大纲结构）
      nodes.forEach((n) => {
        if (n.hidden || n.type === "mainline" || !n._host) return;
        const host = byId.get(n._host);
        if (!host || host.hidden) return;
        const y0 = host.ay + host.r + 6, y1 = n.ay - n.r - 5;
        const mid = y0 + (y1 - y0) * 0.5;
        svg("path", {
          d: "M" + host.ax + "," + y0 + " C" + host.ax + "," + mid + " " + n.ax + "," + mid + " " + n.ax + "," + y1,
          fill: "none", stroke: "#8ea0ff", "stroke-width": .9, "stroke-opacity": .34,
        }, gBase);
      });
      // 主线层
      main.forEach((n) => {
        svg("line", { x1: n.ax, y1: 142, x2: n.ax, y2: outlineBottom + 90, stroke: "#8ea0ff", "stroke-width": 1, "stroke-opacity": .13 }, gFx);
        const t = svg("text", { x: n.ax, y: 186, "text-anchor": "middle", class: "sm-outline-label is-main" }, gFx);
        t.textContent = (seqOf(n) != null ? "#" + seqOf(n) + " " : "") + (n.name || n.id);
      });
    }
  }

  function fit(set) {
    autoFit = true;
    fitDone = true;
    const rect = stage.getBoundingClientRect();
    const list = (set ? nodes.filter((n) => set.has(n.id)) : nodes).filter((n) => !n.hidden);
    if (!list.length || !rect.width) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    list.forEach((n) => {
      x0 = Math.min(x0, n.x - n.r - 24); x1 = Math.max(x1, n.x + n.r + 24);
      y0 = Math.min(y0, n.y - n.r - 26); y1 = Math.max(y1, n.y + n.r + 26);
    });
    // 结构化布局的参考线/阶段标签也要进画面，否则「适应」会把它们裁掉
    if (view.mode === "bus" && busSpan) {
      x0 = Math.min(x0, busSpan.x0 - 150); x1 = Math.max(x1, busSpan.x1 + 90);
      const ys = LANES.filter((l) => nodes.some((n) => !n.hidden && l.types.indexOf(n.type) >= 0)).map((l) => l.y);
      if (ys.length) { y0 = Math.min(y0, Math.min.apply(null, ys) - 96); y1 = Math.max(y1, Math.max.apply(null, ys) + 70); }
      if (timeSlots.length) y0 = Math.min(y0, -600);
    } else if (view.mode === "threads" && threadSpan && threadSpan.length) {
      // 左侧线名/时间/卡司带标签的留白，加上右侧对称留白
      x0 = Math.min(x0, busSpan.x0 - 150);
      x1 = Math.max(x1, busSpan.x1 + 90);
      y0 = Math.min(y0, (DATA.snowflake && DATA.snowflake.logline) ? -360 : -210);
      y1 = Math.max(y1, bandRows.length ? bandBottom + 60 : threadBottom + 90);
    } else if (view.mode === "outline") {
      const cols = nodes.filter((n) => !n.hidden && n.type === "mainline" && n._colX0 != null);
      cols.forEach((m) => { x0 = Math.min(x0, m._colX0 - 20); x1 = Math.max(x1, m._colX1 + 20); });
      y0 = Math.min(y0, 70); y1 = Math.max(y1, outlineBottom + 120);
    }
    const w = Math.max(1, x1 - x0), h = Math.max(1, y1 - y0);
    const padX = view.panelL ? 268 : 24, padR = view.panelR ? 322 : 24;
    const availW = Math.max(120, rect.width - padX - padR), availH = Math.max(120, rect.height - (view.timeline ? 96 : 32) - 24);
    view.k = clamp(Math.min(availW / w, availH / h), 0.07, 2.4);
    view.tx = padX + availW / 2 - ((x0 + x1) / 2) * view.k;
    view.ty = 16 + availH / 2 - ((y0 + y1) / 2) * view.k;
    render();
  }
  function zoomBy(f, cx, cy) {
    const rect = stage.getBoundingClientRect();
    const px = cx == null ? rect.width / 2 : cx, py = cy == null ? rect.height / 2 : cy;
    const k2 = clamp(view.k * f, 0.12, 4);
    const ratio = k2 / view.k;
    view.tx = px - (px - view.tx) * ratio;
    view.ty = py - (py - view.ty) * ratio;
    view.k = k2;
    render();
  }
  (function panZoom() {
    let panning = false, sx = 0, sy = 0, ox = 0, oy = 0, moved = 0;
    s.addEventListener("pointerdown", (ev) => {
      if (ev.target.closest(".sm-node")) return;
      panning = true; moved = 0; sx = ev.clientX; sy = ev.clientY; ox = view.tx; oy = view.ty; autoFit = false;
      s.classList.add("is-panning");
      s.setPointerCapture(ev.pointerId);
    });
    s.addEventListener("pointermove", (ev) => {
      if (!panning) return;
      view.tx = ox + (ev.clientX - sx); view.ty = oy + (ev.clientY - sy);
      moved += Math.abs(ev.clientX - sx) + Math.abs(ev.clientY - sy);
      render();
    });
    s.addEventListener("pointerup", (ev) => {
      if (panning && moved < 4) select(null);
      panning = false; s.classList.remove("is-panning");
    });
    s.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const rect = s.getBoundingClientRect();
      autoFit = false;
      const f = Math.pow(0.9988, ev.deltaY * (ev.deltaMode === 1 ? 16 : 1));
      zoomBy(f, ev.clientX - rect.left, ev.clientY - rect.top);
    }, { passive: false });
    zoomIn.addEventListener("click", () => zoomBy(1.25));
    zoomOut.addEventListener("click", () => zoomBy(0.8));
  })();

  /* node drag + click + dblclick + hover */
  (function nodeInteract() {
    let drag = null;
    gNodes.addEventListener("pointerdown", (ev) => {
      const g = ev.target.closest(".sm-node");
      if (!g) return;
      const n = byId.get(g.dataset.id);
      ev.stopPropagation();
      autoFit = false;
      drag = { n, id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, moved: 0, clicks: 0, t0: Date.now() };
      g.setPointerCapture(ev.pointerId);
      n.fx = n.x; n.fy = n.y;
      if (!isStructured()) reheat(0.3);
    });
    gNodes.addEventListener("pointermove", (ev) => {
      if (!drag || ev.pointerId !== drag.id) return;
      const dx = ev.clientX - drag.sx, dy = ev.clientY - drag.sy;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      drag.sx = ev.clientX; drag.sy = ev.clientY;
      drag.n.x += dx / view.k; drag.n.y += dy / view.k;
      drag.n.fx = drag.n.x; drag.n.fy = drag.n.y;
      drag.n.vx = 0; drag.n.vy = 0;
      render();
    });
    const end = (ev) => {
      if (!drag) return;
      const n = drag.n, moved = drag.moved;
      if (moved > 6) { n.pinned = true; }
      else if (isStructured()) {
        // 结构化布局靠硬锚点定位：单击只选中，不能解除锚定
        n.x = n.ax; n.y = n.ay; n.fx = n.ax; n.fy = n.ay;
        select(n.id, true);
      } else { n.fx = null; n.fy = null; if (!n.pinned) reheat(0.25); select(n.id, true); }
      drag = null;
    };
    gNodes.addEventListener("pointerup", end);
    gNodes.addEventListener("pointercancel", end);
    gNodes.addEventListener("dblclick", (ev) => {
      const g = ev.target.closest(".sm-node");
      if (!g) return;
      toggleFocus(g.dataset.id);
    });
    gNodes.addEventListener("pointerover", (ev) => {
      const g = ev.target.closest(".sm-node");
      if (!g) return;
      showTip(byId.get(g.dataset.id), ev);
    });
    gNodes.addEventListener("pointermove", (ev) => { if (tip.classList.contains("is-on")) moveTip(ev); });
    gNodes.addEventListener("pointerout", (ev) => { if (!ev.relatedTarget || !ev.relatedTarget.closest || !ev.relatedTarget.closest(".sm-node")) hideTip(); });
    gNodes.addEventListener("keydown", (ev) => {
      const g = ev.target.closest(".sm-node");
      if (!g) return;
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); select(g.dataset.id, true); }
    });
  })();

  function showTip(n, ev) {
    if (!n) return;
    const t = typeOf(n);
    tip.innerHTML =
      '<div class="t-name"><span style="width:8px;height:8px;border-radius:50%;background:' + t.color + ';display:inline-block;box-shadow:0 0 8px ' + t.color + '"></span>' +
      (seqOf(n) != null ? '<span class="t-seq">#' + seqOf(n) + "</span>" : "") +
      esc(n.name || n.id) + '<span class="t-kind">' + esc(t.label) + "</span></div>" +
      (n.timeLabel || n.chapter || n.status ? '<div class="t-sum" style="color:var(--ink-3)">' + esc([n.timeLabel, n.chapter, n.status].filter(Boolean).join(" · ")) + "</div>" : "") +
      (n.summary ? '<div class="t-sum">' + esc(n.summary).slice(0, 160) + "</div>" : "") +
      '<div class="t-hint">单击查看 · 双击聚焦邻域 · 拖动钉住</div>';
    tip.classList.add("is-on");
    moveTip(ev);
  }
  function moveTip(ev) {
    const pad = 14, r = tip.getBoundingClientRect();
    let x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - pad;
    if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - pad;
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  const hideTip = () => tip.classList.remove("is-on");
  s.addEventListener("pointerleave", hideTip);

  /* ============================================================
     panels / toolbar / search / keyboard / export
     ============================================================ */
  function showPanel(which, on) {
    if (which === "left") { view.panelL = on; panelL.classList.toggle("is-closed", !on); btnLeft.classList.toggle("is-on", on); }
    else { view.panelR = on; panelR.classList.toggle("is-closed", !on); btnRight.classList.toggle("is-on", on); }
    setTimeout(() => fit(), 300);
  }
  btnLeft.addEventListener("click", () => showPanel("left", !view.panelL));
  btnRight.addEventListener("click", () => showPanel("right", !view.panelR));
  rx.addEventListener("click", () => showPanel("right", false));
  btnLabels.addEventListener("click", () => {
    view.showLabels = !view.showLabels;
    view.showEdgeLabels = view.showLabels;
    root.classList.toggle("hide-labels", !view.showLabels);
    root.classList.toggle("hide-edges-labels", !view.showEdgeLabels);
    btnLabels.classList.toggle("is-on", view.showLabels);
    render();
  });
  btnLabels.classList.add("is-on");
  btnSeq.addEventListener("click", () => setSeqMode(seqMode === "flow" ? "all" : seqMode === "all" ? "off" : "flow"));
  function setSeqMode(m) {
    seqMode = m;
    if (m !== "off") seqMap = computeSeq(m);
    lastBadgeMode = "";
    renderSeqIndex();
    render();
    say(m === "off" ? "已隐藏顺序标记" : "顺序标记：" + (m === "all" ? "全部节点（按时间）" : "剧情流（主线/支线/任务/事件/矛盾）"));
  }
  btnFit.addEventListener("click", () => fit());
  btnReset.addEventListener("click", () => {
    nodes.forEach((n) => { n.pinned = false; n.fx = null; n.fy = null; });
    view.focus = null; view.selected = null;
    _seed = 20240101;
    setMode(view.mode);
    renderDetail(null);
    say("已重新排布");
  });
  Object.entries(MODES).forEach(([key, m]) => {
    const b = el("button", "sm-menuitem", modeMenu);
    b.type = "button"; b.dataset.mode = key;
    b.innerHTML = '<b>' + m.label + "</b><span>" + m.hint + "</span>";
    b.addEventListener("click", () => { setMode(key); modeMenu.classList.remove("is-open"); });
  });
  modeBtn.addEventListener("click", (ev) => { ev.stopPropagation(); modeMenu.classList.toggle("is-open"); });
  document.addEventListener("pointerdown", (ev) => { if (!modeWrap.contains(ev.target)) modeMenu.classList.remove("is-open"); });

  let searchQuery = "";
  let searchIdx = 0, searchMatches = [];
  searchInput.addEventListener("input", () => {
    searchQuery = searchInput.value || "";
    searchClear.style.display = searchQuery ? "" : "none";
    invalidateEmphasis(); applyEmphasis();
  });
  searchInput.addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return;
    searchMatches = nodes.filter((n) => !n.hidden && ((n.name || "") + (n.summary || "")).toLowerCase().includes(searchQuery.trim().toLowerCase()));
    if (!searchMatches.length) { say("没有匹配的节点"); return; }
    searchIdx = (searchIdx + (ev.shiftKey ? -1 : 1) + searchMatches.length) % searchMatches.length;
    const n = searchMatches[searchIdx];
    select(n.id, true); centerOn(n);
    say((searchIdx + 1) + "/" + searchMatches.length + " · " + (n.name || n.id));
  });
  searchClear.addEventListener("click", () => {
    searchInput.value = ""; searchQuery = ""; searchClear.style.display = "none"; invalidateEmphasis(); applyEmphasis(); searchInput.focus();
  });
  searchClear.style.display = "none";

  document.addEventListener("keydown", (ev) => {
    if (ev.target === searchInput) { if (ev.key === "Escape") { searchInput.blur(); searchClear.click(); } return; }
    const k = ev.key.toLowerCase();
    if (k === "f") { ev.preventDefault(); fit(); }
    else if (k === "l") { btnLabels.click(); }
    else if (k === "s") { btnSeq.click(); }
    else if (k === "escape") { view.focus = null; select(null); render(); }
    else if (k === "1") setMode("bus");
    else if (k === "2") setMode("outline");
    else if (k === "3") setMode("chain");
    else if (k === "4") setMode("time");
    else if (k === "5") setMode("force");
    else if (k === "/" || (k === "k" && (ev.metaKey || ev.ctrlKey))) { ev.preventDefault(); searchInput.focus(); }
    else if (ev.key === "+" || ev.key === "=") zoomBy(1.2);
    else if (ev.key === "-") zoomBy(0.83);
  });

  /* export */
  const exportWrap = el("div", "sm-btns", btns);
  function serializeSVG() {
    const rect = stage.getBoundingClientRect();
    const clone = s.cloneNode(true);
    clone.setAttribute("width", rect.width); clone.setAttribute("height", rect.height);
    clone.setAttribute("viewBox", "0 0 " + rect.width + " " + rect.height);
    clone.setAttribute("xmlns", NS);
    clone.querySelectorAll("[style*='display: none']").forEach((n) => n.remove());
    const css = document.getElementById("sm-style").textContent;
    const st = document.createElementNS(NS, "style");
    st.textContent = css + "\n.sm-svg{background:#05060f}";
    clone.insertBefore(st, clone.firstChild);
    return { str: new XMLSerializer().serializeToString(clone), w: rect.width, h: rect.height };
  }
  function download(name, blob) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  const base = (DATA.meta.slug || "starmap");
  btnExport.addEventListener("click", async (ev) => {
    // small menu
    const menu = el("div", "sm-tip is-on", document.body);
    menu.style.pointerEvents = "auto";
    menu.style.left = ev.clientX - 120 + "px"; menu.style.top = ev.clientY + 12 + "px";
    menu.innerHTML = "";
    const items = [["PNG 图片 (2x)", png], ["SVG 矢量", svgOut], ["JSON 数据", json], ["Markdown 大纲", md]];
    items.forEach(([label, fn]) => {
      const b = el("button", "sm-linkrow", menu); b.type = "button";
      b.innerHTML = '<span class="lname">' + label + "</span>";
      b.addEventListener("click", () => { menu.remove(); fn(); });
    });
    setTimeout(() => document.addEventListener("pointerdown", function once(e) { if (!menu.contains(e.target)) { menu.remove(); document.removeEventListener("pointerdown", once); } }), 0);
  });
  function json() { download(base + ".json", new Blob([JSON.stringify({ meta: DATA.meta, types: TYPES, kinds: KINDS, arcs: DATA.arcs || [], nodes: nodes.map((n) => { const c = Object.assign({}, n); delete c.vx; delete c.vy; delete c.fx; delete c.fy; delete c.idx; delete c.deg; delete c.hidden; return c; }), edges: edges.map((e) => ({ source: e.source, target: e.target, kind: e.kind, label: e.label, note: e.note, weight: e.weight })) }, null, 2)], { type: "application/json" })); say("已导出 JSON"); }
  function svgOut() { const o = serializeSVG(); download(base + ".svg", new Blob([o.str], { type: "image/svg+xml" })); say("已导出 SVG"); }
  function png() {
    const o = serializeSVG();
    const img = new Image();
    const url = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(o.str);
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = o.w * 2; c.height = o.h * 2;
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#05060f"; ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      c.toBlob((b) => { download(base + ".png", b); say("已导出 PNG"); });
    };
    img.onerror = () => say("PNG 导出失败，可改用 SVG");
    img.src = url;
  }
  function md() {
    const order = ["mainline", "subplot", "quest", "event", "conflict", "character", "faction", "setting", "item", "theme"];
    let out = "# " + (DATA.meta.title || "小说星图") + "\n\n";
    if (DATA.meta.summary) out += "> " + DATA.meta.summary + "\n\n";
    order.concat(Object.keys(TYPES).filter((t) => order.indexOf(t) < 0)).forEach((t) => {
      const list = nodes.filter((n) => n.type === t);
      if (!list.length) return;
      out += "## " + (TYPES[t].label || t) + "\n\n";
      list.sort((a, b) => timeOf(a) - timeOf(b)).forEach((n) => {
        out += "### " + (n.name || n.id) + (n.timeLabel ? " · " + n.timeLabel : "") + "\n";
        if (n.summary) out += n.summary + "\n";
        if (n.beats) n.beats.forEach((b) => (out += "- " + b + "\n"));
        const ls = linksOf(n.id).map((e) => {
          const o = e.s.id === n.id ? e.t : e.s;
          return (e.label || kindOf(e).label) + " → " + (o.name || o.id);
        });
        if (ls.length) out += "- 关联：" + ls.join("；") + "\n";
        out += "\n";
      });
    });
    download(base + ".md", new Blob([out], { type: "text/markdown" })); say("已导出 Markdown 大纲");
  }

  /* ============================================================
     boot
     ============================================================ */
  buildGraph();
  buildLeftPanel();
  buildTimeline();
  renderDetail(null);
  showPanel("left", true);
  showPanel("right", false);
  setMode("threads", true);
  setTimeout(() => fit(), 200);
  window.addEventListener("resize", () => fit());
  setTimeout(() => fit(), 900);
  setTimeout(() => fit(), 2200);

  window.STARMAP = {
    data: DATA, nodes, edges, view, presets: VIEWS, types: TYPES, kinds: KINDS,
    select, fit, setMode, applyView, reheat, sim,
    tune: (o) => { sim.tune = Object.assign(sim.tune || {}, o); setMode(view.mode, true); },
    spread: () => { const v = nodes.filter((n) => !n.hidden); const x = v.map((n) => n.x), y = v.map((n) => n.y); return { w: Math.round(Math.max.apply(null,x)-Math.min.apply(null,x)), h: Math.round(Math.max.apply(null,y)-Math.min.apply(null,y)), k: +view.k.toFixed(2) }; },
    setTimeRange,
    getNode: (id) => byId.get(id),
    seq: { get map() { return seqMap; }, get mode() { return seqMode; }, set: (m) => { seqMode = m === "off" ? "off" : m === "all" ? "all" : "flow"; seqMap = computeSeq(seqMode); lastBadgeMode = ""; render(); } },
  };
})();
