/* FlashPad 2 前端
   状态都在内存里，落盘交给 Python 端（Debounce 700ms 自动保存）。
   没有 pywebview 时自动进入 mock 模式，方便用浏览器预览界面。 */

const $ = (s) => document.querySelector(s);
const native = () => !!(window.pywebview && window.pywebview.api);
const api = (name, ...args) => window.pywebview.api[name](...args);

const S = {
  pages: [],
  sel: null,
  query: '',
  conf: {},
  sync: {},
  timer: null,
  saving: false,
  lastSaved: 0,
};

/* ------------------------------------------------------------ mock 数据 */
const MOCK = {
  ok: true,
  version: '0.3.0',
  conf: { data_root: 'C:////Users////you////AppData////Roaming////FlashNote////Data', theme: 'auto', auto_sync: true },
  sync: { configured: true, state: 'ok', text: '已同步' },
  pages: [
    { id: 'a', title: '今天要做的事', excerpt: '把同步跑通 · 写完说明 · 顺手截图',
      body: '- 把同步跑通，两端各确认一遍\n- 写一页说明，别让人猜怎么用\n- 把手头的稿子过一遍，标出要改的三处\n- 顺手截一张图\n- 周五前把机酒定下来\n- 给妈回个电话\n\n三点前做完，剩下的时间留给别的事。', updated: 0 },
    { id: 'b', title: 'Markdown 试用', excerpt: '表格、代码、引用都能用',
      body: '| 快捷键 | 作用 |\n|---|---|\n| Ctrl+E | 预览 |\n| Ctrl+O | 打开 .md |\n\n```python\nprint("hello")\n```\n\n> 引用只留一根竖线，看着比整块底色安静。', updated: 0 },
    { id: 'c', title: '读书摘录', excerpt: '把复杂留给自己，把简单留给别人。',
      body: '"把复杂留给自己，把简单留给别人。"\n\n好工具的标准不是功能多，是你不用读说明书。', updated: 0 },
    { id: 'd', title: '出行清单', excerpt: '身份证 · 充电头 · 耳机 · 伞',
      body: '- 身份证\n- 充电头\n- 耳机\n- 伞', updated: 0 },
    { id: 'e', title: '一条灵感', excerpt: '窗口应该比念头更快',
      body: '窗口应该比念头更快。\n\n按下去就出现，写完就没有负担 —— 这一条比任何功能都重要。', updated: 0 },
  ],
  recycle: [],
};


/* ------------------------------------------------------------- 启动 */
async function boot() {
  let d = MOCK;
  if (native()) {
    try { d = await api('boot'); } catch (e) { console.error(e); }
  }
  S.pages = d.pages || [];
  S.conf = d.conf || {};
  S.sync = d.sync || {};
  // ?theme=dark 之类用于预览
  const qp = new URLSearchParams(location.search);
  if (qp.get('theme')) S.conf.theme = qp.get('theme');
  if (!d.ok) toast('还没找到 FlashPad 数据目录，去设置里选一个');
  const panel = qp.get('panel');
  if (panel === 'settings') setTimeout(() => openDrawer('#drawer'), 30);
  if (panel === 'recycle') setTimeout(() => openDrawer('#recycle'), 30);

  applyTheme(S.conf.theme || 'auto');
  $('#dataPath').textContent = S.conf.data_root || '未设置';
  $('#verText').textContent = d.version || '0.1.0';
  fillSyncForm(S.conf.sync || {});
  $('#hotkeyInput').value = S.conf.hotkey_display || 'Alt + Z';
  $('#mdDefault').checked = !!S.conf.md_preview_default;
  renderSync();
  renderList();
  if (S.pages.length) select(S.pages[0].id);
  else showEmpty(true);
  if (S.conf.md_preview_default && S.pages.length) setView('preview');
  if (native()) api('ready', `pages=${S.pages.length} sel=${S.sel} first=${S.pages[0] && S.pages[0].id} titles=${S.pages.map(p=>p.title).join('|')}`).catch(() => {});
}

/* ------------------------------------------------------------- 列表 */
function visiblePages() {
  const q = S.query.trim().toLowerCase();
  if (!q) return S.pages;
  return S.pages.filter((p) =>
    (p.title || '').toLowerCase().includes(q) || (p.body || '').toLowerCase().includes(q));
}

function renderList() {
  const box = $('#list');
  const items = visiblePages();
  box.innerHTML = '';
  if (!items.length) {
    const d = document.createElement('div');
    d.className = 'list-empty';
    d.innerHTML = S.query ? '没有匹配的页面' : '按 <kbd>Ctrl</kbd> <kbd>N</kbd> 新建一页';
    box.appendChild(d);
    return;
  }
  for (const p of items) {
    const el = document.createElement('div');
    el.className = 'item' + (p.id === S.sel ? ' sel' : '');
    el.dataset.id = p.id;
    const t = document.createElement('div');
    t.className = 't';
    t.textContent = p.title || '未命名';
    const s = document.createElement('div');
    s.className = 's';
    s.textContent = p.excerpt || (S.query ? '' : '空页面');
    const del = document.createElement('button');
    del.className = 'del';
    del.title = '删除到回收站  Ctrl+W';
    del.innerHTML = '<svg viewBox="0 0 16 16" width="12" height="12"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    del.onclick = (e) => { e.stopPropagation(); removePage(p.id); };
    el.append(t, s, del);
    el.onclick = () => select(p.id);
    box.appendChild(el);
  }
}

function showEmpty(on) { $('#empty').classList.toggle('show', on); }

/* ------------------------------------------------------------- 编辑 */
function select(id) {
  flush();
  S.sel = id;
  const p = S.pages.find((x) => x.id === id);
  showEmpty(!p);
  if (!p) { $('#title').value = ''; $('#body').value = ''; return; }
  $('#title').value = p.title || '';
  $('#body').value = p.body || '';
  S.dirty = false;
  $('#charCount').textContent = `${(p.body || '').length} 字`;
  renderList();
  if (MD.mode === 'preview') renderMd(p.body || '');
  $('#body').scrollTop = 0;
  setTimeout(() => $('#body').focus(), 30);
}

function markDirty() {
  S.dirty = true;
  $('#savedAt').textContent = '编辑中…';
  clearTimeout(S.timer);
  S.timer = setTimeout(flush, 700);
}

function flush() {
  clearTimeout(S.timer);
  if (!S.dirty || !S.sel) return;
  const p = S.pages.find((x) => x.id === S.sel);
  if (!p) return;
  const title = $('#title').value;
  const body = $('#body').value;
  p.title = title;
  p.body = body;
  p.excerpt = body.split('\n').map((x) => x.trim()).find((x) => x) || '';
  S.dirty = false;
  const stamp = new Date();
  const hh = String(stamp.getHours()).padStart(2, '0');
  const mm = String(stamp.getMinutes()).padStart(2, '0');
  $('#savedAt').textContent = `已保存 ${hh}:${mm}`;
  $('#charCount').textContent = `${body.length} 字`;
  if (native()) {
    api('save_page', S.sel, title, body).catch(() => toast('保存失败'));
  }
  renderList();
}

async function newPage() {
  flush();
  let p = { id: 'm' + Date.now(), title: '新建项', body: '', excerpt: '' };
  if (native()) {
    const r = await api('create_page', '新建项');
    if (!r.ok) { toast(r.error || '新建失败'); return; }
    p = r.page;
  }
  S.pages.unshift({ ...p, updated: Date.now() / 1000 });
  renderList();
  select(p.id);
  $('#title').select();
}

async function removePage(id) {
  const i = S.pages.findIndex((x) => x.id === id);
  if (i < 0) return;
  if (S.sel === id) S.dirty = false;
  S.pages.splice(i, 1);
  if (native()) await api('delete_page', id);
  if (S.sel === id) {
    S.sel = null;
    if (S.pages.length) select(S.pages[0].id);
    else { showEmpty(true); $('#title').value = ''; $('#body').value = ''; }
  }
  renderList();
  toast('已移到回收站');
}

/* ------------------------------------------------------------- 同步 */
function renderSync() {
  const map = { ok: ['ok', '已同步'], busy: ['busy', '同步中'], err: ['err', '同步失败'], off: ['', '未同步'] };
  const st = S.sync.state || 'off';
  const [cls, text] = map[st] || map.off;
  $('#syncDot').className = cls;
  $('#syncText').textContent = S.sync.configured ? (S.sync.text || text) : '未同步';
  const tag = $('#syncState');
  tag.textContent = S.sync.configured ? (st === 'ok' ? '正常' : st === 'err' ? '异常' : '已配置') : '未配置';
  tag.className = 'tag' + (st === 'ok' ? ' ok' : st === 'err' ? ' err' : '');
}

async function doSync() {
  if (!native()) { toast('预览模式，同步不可用'); return; }
  if (!S.sync.configured) { openDrawer('#drawer'); return; }
  S.sync = { configured: true, state: 'busy', text: '同步中' };
  renderSync();
  const r = await api('sync_now');
  if (r.ok) {
    S.sync = { configured: true, state: 'ok', text: '已同步' };
    const rep = r.report || {};
    const n = (rep.pushed || []).length + (rep.pulled || []).length;
    toast(n ? `同步完成，${n} 个文件有更新` : '已是最新');
    // 远端拉下来的内容要刷新
    await reloadPages();
  } else {
    S.sync = { configured: true, state: 'err', text: '同步失败' };
    toast(r.error || '同步失败');
  }
  renderSync();
}

async function reloadPages() {
  if (!native()) return;
  const keep = S.sel;
  const d = await api('boot');
  S.pages = d.pages || [];
  renderList();
  if (keep && S.pages.some((p) => p.id === keep)) select(keep);
}


/* ------------------------------------------------------------- Markdown */
const MD = { mode: 'edit', reader: null };

function stripFrontMatter(text) {
  if (!/^---\r?\n/.test(text)) return text;
  const end = text.indexOf('\n---', 4);
  if (end < 0) return text;
  return text.slice(text.indexOf('\n', end + 1) + 1);
}

function renderMd(text) {
  const target = $('#mdView');
  if (!window.marked) {
    target.textContent = text;
    return;
  }
  const src = stripFrontMatter(text || '');
  try {
    target.innerHTML = window.marked.parse(src, { gfm: true, breaks: false });
  } catch (e) {
    target.textContent = text;
  }
  // 外链在应用里点会跳走，拦掉
  target.querySelectorAll('a[href]').forEach((a) => {
    a.addEventListener('click', (ev) => {
      ev.preventDefault();
      if (native()) api('open_external', a.getAttribute('href'));
    });
  });
}

function setView(kind) {
  MD.mode = kind;
  const inEditor = kind === 'edit';
  // 阅读外部文件时把侧栏和标题栏一起收掉，只留一页纸
  document.body.classList.toggle('reading', kind === 'reader');
  $('#readerBar').classList.toggle('show', kind === 'reader');
  $('#readerName').textContent = kind === 'reader' && MD.reader ? MD.reader.name : '';
  $('.editor-wrap').classList.toggle('hide', !inEditor);
  $('#previewWrap').classList.toggle('show', !inEditor);
  $('#btnPreview').classList.toggle('on', kind !== 'edit');
  $('#empty').classList.toggle('show', inEditor && !S.pages.length);

  if (kind === 'preview') {
    renderMd($('#body').value);
    $('#savedAt').textContent = 'Markdown 预览 · Ctrl+E 返回';
    $('#previewWrap').scrollTop = 0;
  } else if (kind === 'reader') {
    renderMd(MD.reader ? MD.reader.text : '');
    $('#savedAt').textContent = '只读预览 · Esc 返回';
    $('#previewWrap').scrollTop = 0;
  } else {
    $('#savedAt').textContent = '';
  }
}

function togglePreview() {
  if (MD.mode === 'reader') { closeReader(); return; }
  setView(MD.mode === 'preview' ? 'edit' : 'preview');
}

function closeReader() {
  MD.reader = null;
  setView('edit');
  if (S.sel) select(S.sel);
}

async function openMd() {
  if (!native()) { toast('预览模式没有文件对话框'); return; }
  const r = await api('open_md');
  if (!r) { toast('打开文件没有响应'); return; }
  if (!r.ok) { toast(r.error || '已取消'); return; }
  MD.reader = { name: r.name, text: r.text };
  setView('reader');
}

/* ------------------------------------------------------------- 抽屉 */
function openDrawer(sel) {
  document.querySelectorAll('.drawer').forEach((d) => d.classList.remove('show'));
  $(sel).classList.add('show');
  $('#mask').classList.add('show');
}
function closeDrawers() {
  document.querySelectorAll('.drawer').forEach((d) => d.classList.remove('show'));
  $('#mask').classList.remove('show');
}

/* ------------------------------------------------------------- 设置 */
function applyTheme(t) {
  document.documentElement.dataset.theme = t === 'auto' ? '' : t;
  if (t === 'auto') delete document.documentElement.dataset.theme;
  document.querySelectorAll('#themeSeg button').forEach((b) =>
    b.classList.toggle('on', b.dataset.theme === t));
}

function fillSyncForm(s) {
  $('#syncUrl').value = s.url || '';
  $('#syncUser').value = s.user || '';
  $('#syncPass').value = s.pass ? '********' : '';
  $('#syncDir').value = s.remote_dir || 'flashpad';
  $('#syncCrypto').value = s.crypto ? '********' : '';
  $('#autoSync').checked = !!S.conf.auto_sync;
}

async function saveSync() {
  const patch = {
    url: $('#syncUrl').value.trim(),
    user: $('#syncUser').value.trim(),
    remote_dir: $('#syncDir').value.trim() || 'flashpad',
  };
  // 星号表示没改，别把 ******** 写回去
  if ($('#syncPass').value !== '********') patch.pass = $('#syncPass').value;
  if ($('#syncCrypto').value !== '********') patch.crypto = $('#syncCrypto').value;

  if (!native()) { toast('预览模式'); return; }
  await api('set_sync', patch);
  const btn = $('#btnSaveSync');
  btn.disabled = true;
  btn.textContent = '同步中…';
  const r = await api('sync_now');
  btn.disabled = false;
  btn.textContent = '保存并同步';
  const msg = $('#syncMsg');
  if (r.ok) {
    msg.className = 'tip ok';
    const rep = r.report || {};
    msg.textContent = `连接成功，推送 ${(rep.pushed || []).length} 个，拉取 ${(rep.pulled || []).length} 个`;
    S.sync = { configured: true, state: 'ok', text: '已同步' };
    await reloadPages();
  } else {
    msg.className = 'tip err';
    msg.textContent = r.error || '连接失败';
    S.sync = { configured: true, state: 'err', text: '同步失败' };
  }
  renderSync();
}

async function testSync() {
  if (!native()) { toast('预览模式'); return; }
  const patch = { url: $('#syncUrl').value.trim(), user: $('#syncUser').value.trim() };
  if ($('#syncPass').value !== '********') patch.pass = $('#syncPass').value;
  await api('set_sync', patch);
  const r = await api('test_sync');
  const msg = $('#syncMsg');
  msg.className = 'tip ' + (r.ok ? 'ok' : 'err');
  msg.textContent = r.ok ? 'WebDAV 连接正常' : (r.error || '连接失败');
}

/* ------------------------------------------------------------- 回收站 */
function renderRecycle(items) {
  const box = $('#recycleList');
  box.innerHTML = '';
  if (!items || !items.length) {
    box.innerHTML = '<p class="tip">回收站是空的</p>';
    return;
  }
  for (const it of items) {
    const el = document.createElement('div');
    el.className = 'recycle-item';
    el.innerHTML = `<div class="rm"><div class="t"></div><div class="d"></div></div>`;
    el.querySelector('.t').textContent = it.title || '未命名';
    el.querySelector('.d').textContent = it.deleted_at || '';
    const b = document.createElement('button');
    b.className = 'text-btn';
    b.textContent = '恢复';
    b.onclick = async () => {
      if (native()) await api('restore_page', it.pid);
      toast('已恢复');
      closeDrawers();
      await reloadPages();
    };
    el.appendChild(b);
    box.appendChild(el);
  }
}

/* ------------------------------------------------------------- toast */
let toastTimer = null;
function toast(text) {
  const t = $('#toast');
  t.textContent = text;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
}


/* ------------------------------------------------------------- 热键录制 */
const HK_MOD_NAMES = { Control: 'Ctrl', Alt: 'Alt', Shift: 'Shift', Meta: 'Win' };

function hkHint(text, bad) {
  const el = $('#hotkeyMsg');
  el.textContent = text;
  el.className = 'tip' + (bad ? ' err' : '');
}

(function setupHotkeyRecorder() {
  const el = $('#hotkeyInput');
  if (!el) return;

  el.addEventListener('focus', () => {
    el.dataset.rec = '1';
    el.value = '按下组合键…';
    hkHint('按下组合键（要含 Ctrl / Alt / Shift / Win）。Esc 取消。');
  });

  el.addEventListener('blur', () => {
    delete el.dataset.rec;
    el.value = S.conf.hotkey_display || 'Alt + Z';
    hkHint('点右边那个框，然后按下你要的组合键即可更换。');
  });

  el.addEventListener('keydown', async (e) => {
    if (!el.dataset.rec) return;
    e.preventDefault();
    e.stopPropagation();

    if (e.key === 'Escape') { el.blur(); return; }
    if (e.key === 'Tab') { el.blur(); return; }

    const mods = [];
    if (e.ctrlKey) mods.push('ctrl');
    if (e.altKey) mods.push('alt');
    if (e.shiftKey) mods.push('shift');
    if (e.metaKey) mods.push('win');
    const shown = mods.map((m) => m[0].toUpperCase() + m.slice(1)).join(' + ');

    // 只按下修饰键，先回显中间状态
    if (HK_MOD_NAMES[e.key]) {
      el.value = shown + ' + …';
      return;
    }
    if (!mods.length) {
      hkHint('必须带 Ctrl / Alt / Shift / Win 之一，否则会和输入冲突。', true);
      el.value = shown + ' + ' + (e.key.length === 1 ? e.key.toUpperCase() : e.key);
      return;
    }

    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key.toLowerCase();
    const spec = mods.concat([key]).join('+');
    const label = shown + ' + ' + (e.key.length === 1 ? e.key.toUpperCase() : e.key);

    if (!native()) {
      S.conf.hotkey_display = label;
      hkHint('预览模式，实际不会注册。');
      el.value = label;
      return;
    }

    el.value = '注册中…';
    const r = await api('set_hotkey', spec);
    if (r.ok) {
      S.conf.hotkey = r.hotkey;
      S.conf.hotkey_display = r.display;
      hkHint('已生效：' + r.display);
      toast('热键改为 ' + r.display);
      el.blur();
      el.value = r.display;
    } else {
      hkHint(r.error || '这个组合注册不上', true);
      el.blur();
      el.value = S.conf.hotkey_display || 'Alt + Z';
    }
  });
})();

/* ------------------------------------------------------------- 事件 */
$('#title').addEventListener('input', markDirty);
$('#body').addEventListener('input', markDirty);
$('#btnNew').onclick = newPage;
$('#btnPreview').onclick = togglePreview;
$('#btnCloseReader').onclick = closeReader;
$('#btnOpenMd').onclick = openMd;
$('#btnOpenDoc').onclick = openMd;
$('#btnSettings').onclick = () => openDrawer('#drawer');
$('#btnSync').onclick = doSync;
$('#btnRecycle').onclick = async () => {
  if (native()) renderRecycle((await api('boot')).recycle);
  openDrawer('#recycle');
};
$('#mask').onclick = closeDrawers;
document.querySelectorAll('[data-close]').forEach((b) => (b.onclick = closeDrawers));
$('#btnPick').onclick = async () => {
  if (!native()) return toast('预览模式');
  const r = await api('choose_dir');
  if (r.ok) {
    $('#dataPath').textContent = r.data_root;
    await reloadPages();
    toast('数据目录已切换');
  } else if (r.error) toast(r.error);
};
$('#btnSaveSync').onclick = saveSync;
$('#btnTest').onclick = testSync;
$('#autoSync').onchange = () => native() && api('set_conf', { auto_sync: $('#autoSync').checked });
$('#mdDefault').onchange = () => native() && api('set_conf', { md_preview_default: $('#mdDefault').checked });
$('#themeSeg').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  applyTheme(b.dataset.theme);
  native() && api('set_conf', { theme: b.dataset.theme });
});

$('#search').addEventListener('input', (e) => {
  S.query = e.target.value;
  renderList();
});

document.addEventListener('keydown', (e) => {
  if (e.target && e.target.id === 'hotkeyInput') return;
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 'n') { e.preventDefault(); newPage(); }
  else if (mod && e.key.toLowerCase() === 'o') { e.preventDefault(); openMd(); }
  else if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); $('#search').focus(); $('#search').select(); }
  else if (mod && e.key.toLowerCase() === 'e') { e.preventDefault(); togglePreview(); }
  else if (mod && e.key.toLowerCase() === 'w' && S.sel) { e.preventDefault(); removePage(S.sel); }
  else if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); flush(); }
  else if (e.key === 'Escape') {
    if (MD.mode !== 'edit') { closeReader(); }
    else if (document.querySelector('.drawer.show')) closeDrawers();
    else if (S.query) { S.query = ''; $('#search').value = ''; renderList(); }
    else if (native()) api('hide_window');
  }
});

window.addEventListener('beforeunload', flush);

/* 启动：pywebview 会先注入 window.pywebview，再派发 pywebviewready。
   只有完全没有宿主（浏览器直接打开）时才在 1.5 秒后走 mock 预览。 */
let started = false;
function startApp() {
  if (started) return;
  started = true;
  boot();
}
if (window.pywebview && window.pywebview.api) startApp();
else {
  window.addEventListener('pywebviewready', startApp);
  setTimeout(() => { if (!started && !window.pywebview) startApp(); }, 1500);
}
