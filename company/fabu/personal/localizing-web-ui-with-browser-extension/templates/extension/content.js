// FMS Display 中文化：内容脚本。
// 原理：不碰页面源码，只在 DOM 层把英文文案替换成字典里的中文；每个被改过的节点都记住原文，关闭开关即恢复。
// 覆盖范围：文本节点、placeholder/title/aria-label/alt 属性、antd 挂在 body 下的弹窗/下拉/提示；MutationObserver 监听后续变化。
(() => {
  'use strict';
  const STORAGE_KEY = 'fmsI18nEnabled';
  const MARK = '__fmsI18n';          // 节点上记原文的属性名
  const ATTRS = ['placeholder', 'title', 'aria-label', 'alt'];
  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEXTAREA', 'CODE', 'PRE', 'CANVAS', 'SVG']);

  let dict = null;
  let enabled = true;
  let observer = null;
  const exactMap = new Map();
  const patterns = [];
  const skipRes = [];
  const missCache = new Set();      // 已确认无翻译的文本，避免重复匹配正则
  const stats = { hits: 0, miss: new Set() };

  // ---------- 字典加载 ----------
  async function loadDict() {
    const url = chrome.runtime.getURL('dict/zh-CN.json');
    const res = await fetch(url);
    dict = await res.json();
    for (const [k, v] of Object.entries(dict.exact || {})) exactMap.set(norm(k), v);
    for (const [k, v] of Object.entries(dict.antd || {})) if (!exactMap.has(norm(k))) exactMap.set(norm(k), v);
    for (const p of dict.patterns || []) {
      try { patterns.push({ re: new RegExp(p.re), zh: p.zh }); } catch (e) { console.warn('[fms-i18n] bad pattern', p.re); }
    }
    for (const s of dict.skip || []) { try { skipRes.push(new RegExp(s)); } catch (e) { /* ignore */ } }
  }
  const norm = (s) => s.replace(/\s+/g, ' ').trim();

  // ---------- 翻译一段文本 ----------
  function translate(text) {
    const t = norm(text);
    if (!t || !/[A-Za-z]{2,}/.test(t)) return null;
    if (/[一-鿿]/.test(t)) return null;              // 已是中文
    const hit = exactMap.get(t);           // 精确命中优先于 skip（如按钮上的 POWER / RTO）
    if (hit) return hit;
    if (skipRes.some((re) => re.test(t))) return null;
    if (missCache.has(t)) return null;
    // 冒号/星号变体：'Foo:' 'Foo：' '*Foo'
    const m = t.match(/^(\*?)(.+?)\s*[:：]$/);
    if (m) { const base = exactMap.get(m[2]); if (base) return m[1] + base + '：'; }
    for (const p of patterns) {
      const mm = t.match(p.re);
      if (mm) return p.zh
        .replace(/\$(\d)/g, (_, i) => mm[Number(i)] ?? '')
        .replace(/\$\{(\w+):([^}]*)\}/g, (_, name, val) => (dict.vars?.[name]?.[val]) ?? val);
    }
    missCache.add(t);
    if (t.length < 120) stats.miss.add(t);
    return null;
  }

  // ---------- DOM 应用 ----------
  function inDebugPage() { return false; } // 2026-10-03 起 Debug 页同样翻译

  function translateTextNode(node) {
    const parent = node.parentElement;
    if (!parent || SKIP_TAGS.has(parent.tagName)) return;
    if (parent.closest('[contenteditable="true"], input, textarea')) return;
    const original = node[MARK] ?? node.nodeValue;
    const zh = translate(original);
    if (zh && node.nodeValue !== zh) {
      if (node[MARK] === undefined) node[MARK] = node.nodeValue;
      // 保留原有首尾空白
      const lead = original.match(/^\s*/)[0], tail = original.match(/\s*$/)[0];
      node.nodeValue = lead + zh + tail;
      stats.hits++;
    }
  }
  function translateAttrs(el) {
    for (const a of ATTRS) {
      if (!el.hasAttribute(a)) continue;
      const key = MARK + ':' + a;
      const original = el[key] ?? el.getAttribute(a);
      const zh = translate(original);
      if (zh && el.getAttribute(a) !== zh) { if (el[key] === undefined) el[key] = el.getAttribute(a); el.setAttribute(a, zh); }
    }
    // antd Select 的已选项用 title 展示原值，input 的 value 不动
  }
  function walk(root) {
    if (!root) return;
    if (root.nodeType === Node.TEXT_NODE) { translateTextNode(root); return; }
    if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE && root.nodeType !== Node.DOCUMENT_FRAGMENT_NODE) return;
    if (root.nodeType === Node.ELEMENT_NODE) {
      if (SKIP_TAGS.has(root.tagName)) return;
      translateAttrs(root);
    }
    const it = document.createNodeIterator(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (n) => (n.nodeType === Node.ELEMENT_NODE && SKIP_TAGS.has(n.tagName)) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
    });
    let n;
    while ((n = it.nextNode())) {
      if (n === root) continue;
      if (n.nodeType === Node.TEXT_NODE) translateTextNode(n);
      else translateAttrs(n);
    }
  }
  function restore(root) {
    const it = document.createNodeIterator(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = it.nextNode())) {
      if (n.nodeType === Node.TEXT_NODE && n[MARK] !== undefined) { n.nodeValue = n[MARK]; delete n[MARK]; }
      else if (n.nodeType === Node.ELEMENT_NODE) for (const a of ATTRS) { const k = MARK + ':' + a; if (n[k] !== undefined) { n.setAttribute(a, n[k]); delete n[k]; } }
    }
  }

  let scheduled = false; const pending = new Set();
  function schedule(target) {
    pending.add(target);
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; const list = [...pending]; pending.clear(); for (const t of list) walk(t); });
  }
  function start() {
    if (observer) return;
    walk(document.documentElement);
    observer = new MutationObserver((muts) => {
      if (!enabled || inDebugPage()) return;
      for (const m of muts) {
        if (m.type === 'characterData') { const n = m.target; if (n[MARK] !== undefined && n.nodeValue === n[MARK]) continue; delete n[MARK]; schedule(n); }
        else if (m.type === 'attributes') { const k = MARK + ':' + m.attributeName; const el = m.target; if (el[k] !== undefined && el.getAttribute(m.attributeName) === el[k]) continue; delete el[k]; schedule(el); }
        else for (const n of m.addedNodes) schedule(n);
      }
    });
    observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    document.documentElement.setAttribute('data-fms-i18n', 'zh-CN');
  }
  function stop() {
    if (observer) { observer.disconnect(); observer = null; }
    restore(document.documentElement);
    document.documentElement.removeAttribute('data-fms-i18n');
  }

  // ---------- 开关与消息 ----------
  function applyState() {
    if (enabled && !inDebugPage()) start(); else stop();
  }
  // 开关变化：先就地切换（无闪烁），再整页刷新，保证 antd 已缓存的渲染结果（下拉选项、Tooltip 等）也同步
  chrome.storage?.onChanged?.addListener((changes, area) => {
    if (area === 'local' && changes[STORAGE_KEY]) {
      enabled = changes[STORAGE_KEY].newValue !== false;
      applyState();
      setTimeout(() => location.reload(), 150);
    }
  });
  chrome.runtime?.onMessage?.addListener((msg, _sender, reply) => {
    if (msg?.type === 'fms-i18n:stats') reply({ enabled, hits: stats.hits, miss: [...stats.miss].slice(0, 200), dict: dict?.meta });
    return true;
  });
  // 页面内路由切换（SPA）：保留钩子，便于将来按路径开关
  let lastPath = location.pathname;
  setInterval(() => { if (location.pathname !== lastPath) { lastPath = location.pathname; applyState(); } }, 800);
  // 调试：window.__fmsI18n.miss() 查看未翻译文本
  window.__fmsI18n = { miss: () => [...stats.miss], stats: () => ({ hits: stats.hits, miss: stats.miss.size }), translate };

  (async () => {
    try {
      await loadDict();
      const st = await new Promise((r) => chrome.storage.local.get([STORAGE_KEY], r));
      enabled = st[STORAGE_KEY] !== false;
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', applyState, { once: true }); else applyState();
    } catch (e) { console.error('[fms-i18n] init failed', e); }
  })();
})();
