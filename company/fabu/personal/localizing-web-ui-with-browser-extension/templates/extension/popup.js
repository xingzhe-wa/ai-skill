const STORAGE_KEY = 'fmsI18nEnabled';
const toggle = document.getElementById('toggle');
const statsEl = document.getElementById('stats');
const missBox = document.getElementById('missBox');
const missList = document.getElementById('missList');
const missCount = document.getElementById('missCount');

chrome.storage.local.get([STORAGE_KEY], (st) => { toggle.checked = st[STORAGE_KEY] !== false; });
toggle.addEventListener('change', () => chrome.storage.local.set({ [STORAGE_KEY]: toggle.checked }));

async function refresh() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id || !/<APP_HOST_REGEX>/.test(tab.url || '')) { statsEl.textContent = '当前标签页不是云控平台页面。'; return; }
  try {
    const r = await chrome.tabs.sendMessage(tab.id, { type: 'fms-i18n:stats' });
    statsEl.innerHTML = `字典：${r.dict?.source || '-'}<br>已替换 <b>${r.hits}</b> 处，未命中 <b>${r.miss.length}</b> 条`;
    missCount.textContent = r.miss.length;
    missList.innerHTML = r.miss.map((t) => `<li>${t.replace(/[<>&]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]))}</li>`).join('');
    missBox.hidden = r.miss.length === 0;
  } catch (e) { statsEl.textContent = '内容脚本未就绪，请刷新页面后再打开。'; }
}
refresh();
