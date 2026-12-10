#!/usr/bin/env node
// 从 fms-display 指定分支（默认 test）抽取界面英文文案，不切换工作区、不改仓库。
// 用法：node tools/extract-strings.mjs --repo <源码仓路径> --branch <分支> [--src src] [--exclude 'submodules|mock|pages/Label'] [--dict extension/dict/zh-CN.json]
// 产物：build/en.json（{ text: [sources...] }）、build/en.txt（纯文本清单）、build/report.json（与 dict 的差异）
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs';
import { dirname, resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const BRANCH = opt('--branch', 'test');
const REPO = resolve(root, opt('--repo', '../<app-repo>'));
const SRC = opt('--src', 'src');
const EXCLUDE = new RegExp(`/${SRC}/(${opt('--exclude', 'submodules|reflections|mock|scripts/menuBatchEdit|pages/Label|pages/BlueprintEditor').replace(/\//g, '\\/')})/`);
const DICT = resolve(root, opt('--dict', 'extension/dict/zh-CN.json'));
mkdirSync(join(root, 'build'), { recursive: true });

const git = (...a) => execFileSync('git', ['-C', REPO, ...a], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
const head = git('rev-parse', '--short', BRANCH).trim();
const files = git('ls-tree', '-r', '--name-only', BRANCH, '--', SRC).split('\n').filter((f) =>
  /\.(tsx|ts|jsx|js|vue)$/.test(f) && !/\.d\.ts$/.test(f) && !EXCLUDE.test('/' + f) && !/\.(test|spec)\.[tj]sx?$/.test(f));

// 识别规则：JSX 文本、常见属性/对象键、message.* 调用、模板串
const RULES = [
  { name: 'jsx', re: /(?<=>)\s*([A-Za-z][^<>{}\n]{1,140}?)\s*(?=<)/g },
  { name: 'attr', re: /\b(?:label|title|placeholder|description|tooltip|customTooltipTitle|okText|cancelText|addonBefore|suffix|text|content|name|message|header|extra)\s*[:=]\s*(['"`])((?:(?!\1)[^\n\\]|\\.){2,160})\1/g, group: 2 },
  { name: 'call', re: /\b(?:message|notification)\.(?:success|warning|error|info|open)\(\s*(['"`])((?:(?!\1)[^\n\\]|\\.){3,200})\1/g, group: 2 },
  { name: 'modal', re: /\b(?:title|content|okText|cancelText)\s*:\s*(['"`])((?:(?!\1)[^\n\\]|\\.){2,200})\1/g, group: 2 },
  { name: 'jsxexpr', re: /\{\s*(['"`])((?:(?!\1)[^\n\\]|\\.){2,160})\1\s*\}/g, group: 2 },
  { name: 'ternary', re: /\?\s*(['"`])([A-Z][^'"`\n]{1,120})\1\s*:\s*(['"`])([A-Z][^'"`\n]{1,120})\3/g, groups: [2, 4] },
];
const looksEnglish = (t) => /[A-Za-z]{2,}/.test(t) && !/[一-鿿]/.test(t);
const isCodeLike = (t) =>
  /^[A-Z0-9_]+$/.test(t) ||                      // 枚举常量
  /^[a-z][A-Za-z0-9]*$/.test(t) ||               // 变量名/驼峰
  /^[\w-]+\.(png|svg|ttf|js|json|css|less)$/.test(t) ||
  /^(?:https?:|\/|#|\.\/|@|\$\{)/.test(t) ||
  /^[A-Za-z]+[A-Z][a-z]+(?:[A-Z][a-z]+)*$/.test(t) && !/\s/.test(t) ||  // PascalCase 单词
  /^\d+(\.\d+)?(px|em|rem|%|vw|vh|ms|s)?$/.test(t) ||
  /^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+$/.test(t) ||  // a.b.c
  /^(?:true|false|null|undefined|none|auto|inherit|center|left|right|top|bottom|flex|block|inline|absolute|relative|fixed|hidden|visible|pointer|default|primary|secondary|danger|link|text|small|middle|large|vertical|horizontal|circle|round|dashed|solid|ghost|outlined|filled|column|row|wrap|nowrap|start|end|baseline|stretch|cover|contain|ltr|rtl|utf-8|get|post|put|delete|json|blob|arraybuffer)$/i.test(t);

const found = new Map(); // text -> Set(sources)
const add = (text, src) => {
  let t = text.replace(/\s+/g, ' ').trim();
  t = t.replace(/^\{['"` ]*|['"` ]*\}$/g, '').trim();
  if (t.length < 2 || !looksEnglish(t) || isCodeLike(t)) return;
  if (/[{}<>]/.test(t) && !/\$\{/.test(t)) return;
  if (!found.has(t)) found.set(t, new Set());
  found.get(t).add(src);
};
for (const f of files) {
  const src = git('show', `${BRANCH}:${f}`);
  for (const rule of RULES) {
    for (const m of src.matchAll(rule.re)) {
      const groups = rule.groups || [rule.group || 1];
      for (const g of groups) if (m[g]) add(m[g], f);
    }
  }
}
const en = {};
for (const [t, s] of [...found.entries()].sort((a, b) => a[0].localeCompare(b[0]))) en[t] = [...s].sort();
writeFileSync(join(root, 'build/en.json'), JSON.stringify({ branch: BRANCH, commit: head, count: Object.keys(en).length, strings: en }, null, 2));
writeFileSync(join(root, 'build/en.txt'), Object.keys(en).join('\n') + '\n');

// 与现有字典比对
const dictPath = DICT;
if (existsSync(dictPath)) {
  const dict = JSON.parse(readFileSync(dictPath, 'utf8'));
  const have = new Set(Object.keys(dict.exact || {}));
  const missing = Object.keys(en).filter((t) => !have.has(t));
  const stale = [...have].filter((t) => !(t in en));
  writeFileSync(join(root, 'build/report.json'), JSON.stringify({ branch: BRANCH, commit: head, missing, stale }, null, 2));
  console.log(`branch ${BRANCH}@${head}: ${Object.keys(en).length} strings; dict has ${have.size}; missing ${missing.length}; stale ${stale.length} -> build/report.json`);
} else {
  console.log(`branch ${BRANCH}@${head}: ${Object.keys(en).length} strings -> build/en.json (no dict yet)`);
}
