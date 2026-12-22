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
  sideCollapsed: false,
};

/* ------------------------------------------------------------ mock 数据 */
const MOCK_T = (s) => Date.parse('2026-12-21T' + s + ':00+08:00') / 1000;
const MOCK = {
  ok: true,
  version: '0.6.0',
  conf: { data_root: 'C:////Users////you////AppData////Roaming////FlashNote////Data', theme: 'auto', auto_sync: true },
  sync: { configured: true, state: 'ok', text: '已同步' },
  pages: [
    { id: 'a', title: '今天要做的事', excerpt: '把同步跑通，两端各确认一遍 · 写完说明 · 顺手截图\nhttps://example.com/docs/guide 里有一份现成的表格模板',
      body: '# 今天要做的事\n\n- 把同步跑通，两端各确认一遍\n- 写一页说明，别让人猜怎么用\n- 把手头的稿子过一遍，标出要改的三处\n- 顺手截一张图\n- 周五前把机酒定下来\n- 给妈回个电话\n\n三点前做完，剩下的时间留给别的事。\n\n详情看 https://example.com/docs/guide', updated: MOCK_T('11:35') },
    { id: 'b', title: 'Markdown 试用', excerpt: '表格、代码、引用都能用，正文里有 **加粗** 和 `行内代码`',
      body: '# 标题一\n\n正文里有 **加粗**、*斜体* 和 `行内代码`，还有 [链接](https://example.com)。\n\n## 二级标题\n\n- 列表项一\n  - 嵌套项\n- 列表项二\n\n> 引用只留一根竖线，看着比整块底色安静。\n\n```python\nprint("hello")\n```\n\n| 快捷键 | 作用 |\n|---|---|\n| Ctrl+E | 切源码 |\n| Ctrl+O | 打开 .md |', updated: MOCK_T('11:20') },
    { id: 'c', title: '读书摘录', excerpt: '把复杂留给自己，把简单留给别人。好工具的标准不是功能多，是你不用读说明书。',
      body: '"把复杂留给自己，把简单留给别人。"\n\n好工具的标准不是功能多，是你不用读说明书。', updated: MOCK_T('10:42') },
    { id: 'd', title: '出行清单', excerpt: '身份证 · 充电头 · 耳机 · 伞',
      body: '- 身份证\n- 充电头\n- 耳机\n- 伞', updated: MOCK_T('09:18') },
    { id: 'e', title: '一条灵感', excerpt: '窗口应该比念头更快。按下去就出现，写完就没有负担。',
      body: '窗口应该比念头更快。\n\n按下去就出现，写完就没有负担 —— 这一条比任何功能都重要。', updated: MOCK_T('08:05') },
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
  applySide(!!S.conf.side_collapsed);
  renderSync();
  renderList();
  if (S.pages.length) {
    const pi = Math.max(0, parseInt(qp.get('page') || '0', 10) || 0);
    select((S.pages[pi] || S.pages[0]).id);
  }
  else { showEmpty(true); pushEditor(''); setView('edit'); }
  if (native()) api('ready', `pages=${S.pages.length} sel=${S.sel} first=${S.pages[0] && S.pages[0].id} titles=${S.pages.map(p=>p.title).join('|')}`).catch(() => {});
}

/* ------------------------------------------------------------- 列表 */
function visiblePages() {
  const q = S.query.trim().toLowerCase();
  if (!q) return S.pages;
  return S.pages.filter((p) =>
    (p.title || '').toLowerCase().includes(q) || (p.body || '').toLowerCase().includes(q));
}

function fmtTime(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  if (isNaN(d.getTime())) return '';
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function escHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/* 卡片预览：把 http(s) 链接染成强调色，其余纯文本 */
function linkify(text) {
  return escHtml(text).replace(/(https?:\/\/[^\s<]+)/g, '<span class="lnk">$1</span>');
}

const DOTS_SVG = '<svg viewBox="0 0 16 16" width="14" height="14"><circle cx="3.6" cy="8" r="1.3" fill="currentColor"/><circle cx="8" cy="8" r="1.3" fill="currentColor"/><circle cx="12.4" cy="8" r="1.3" fill="currentColor"/></svg>';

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
    s.innerHTML = linkify(p.excerpt || (S.query ? '' : '空页面'));

    const foot = document.createElement('div');
    foot.className = 'foot';
    const when = document.createElement('span');
    when.className = 'when';
    when.textContent = fmtTime(p.updated) || (S.query ? '' : '刚刚');
    const del = document.createElement('button');
    del.className = 'del';
    del.title = '删除到回收站  Ctrl+W';
    del.innerHTML = DOTS_SVG;
    del.onclick = (e) => { e.stopPropagation(); removePage(p.id); };
    foot.append(when, del);

    el.append(t, s, foot);
    el.onclick = () => select(p.id);
    box.appendChild(el);
  }
}

/* 顶栏元信息里的时间 */
function updateMeta(p) {
  const el = $('#metaTime');
  if (el) el.textContent = p ? fmtTime(p.updated) : '';
}

function showEmpty(on) { $('#empty').classList.toggle('show', on); }

/* ------------------------------------------------------------- 编辑 */
function updateCount(text) {
  const n = (text || '').length;
  const el = $('#charCount');
  if (el) el.textContent = `${n} 字`;
}

function currentBody() {
  if (MD.mode === 'source' || !ED.ready || !ED.vd) return $('#body').value;
  try { return ED.vd.getValue(); } catch (e) { return $('#body').value; }
}

function select(id, opts = {}) {
  if (!opts.force && id === S.sel && MD.mode !== 'reader') { renderList(); return; }
  flush();
  S.sel = id;
  const p = S.pages.find((x) => x.id === id);
  showEmpty(!p);
  if (!p) {
    $('#title').value = '';
    pushEditor('');
    updateCount('');
    updateMeta(null);
    setView('edit', { noFocus: true });
    return;
  }
  $('#title').value = p.title || '';
  updateCount(p.body || '');
  updateMeta(p);
  renderList();
  pushEditor(p.body || '');
  S.dirty = false;
  setView('edit', { focus: !opts.noFocus });
  if (ED.ready && ED.vd && ED.vd.vditor && ED.vd.vditor.ir) {
    try { ED.vd.vditor.ir.element.scrollTop = 0; } catch (e) {}
  }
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
  const body = currentBody();
  $('#body').value = body;
  p.title = title;
  p.body = body;
  p.excerpt = body.split('\n').map((x) => x.trim()).find((x) => x) || '';
  p.updated = Date.now() / 1000;
  S.dirty = false;
  const stamp = new Date();
  const hh = String(stamp.getHours()).padStart(2, '0');
  const mm = String(stamp.getMinutes()).padStart(2, '0');
  $('#savedAt').textContent = `已保存 ${hh}:${mm}`;
  updateCount(body);
  updateMeta(p);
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
    else { showEmpty(true); $('#title').value = ''; pushEditor(''); updateCount(''); setView('edit'); }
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
  const keepMode = MD.mode === 'source' ? 'source' : 'edit';
  const d = await api('boot');
  S.pages = d.pages || [];
  renderList();
  if (keep && S.pages.some((p) => p.id === keep)) {
    select(keep, { force: true, noFocus: true });
    if (keepMode === 'source') setView('source', { focus: false });
  }
}


/* ------------------------------------------------------------- Markdown */
const MD = { mode: 'edit', reader: null };
const ED = { vd: null, ready: false, pending: '', muted: false, expect: null, failed: '', muteTimer: null };

function effectiveDark() {
  const t = document.documentElement.dataset.theme;
  if (t === 'dark') return true;
  if (t === 'light') return false;
  return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
}

function applyVditorTheme() {
  if (!ED.vd || !ED.ready) return;
  const dark = effectiveDark();
  try {
    ED.vd.setTheme(dark ? 'dark' : 'classic', dark ? 'dark' : 'light', dark ? 'github-dark' : 'github');
  } catch (e) {}
}

/* Typora 风格：Vditor 即时渲染（IR），编辑的就是最终版式 */
function initVditor() {
  if (ED.vd || ED.failed) return;
  if (!window.Vditor) { ED.failed = 'Vditor 脚本未加载'; return; }
  try {
    ED.vd = new Vditor('vditor', {
      cdn: 'vendor/vditor',
      lang: 'zh_CN',
      icon: 'ant',
      mode: 'ir',
      theme: effectiveDark() ? 'dark' : 'classic',
      height: '100%',
      placeholder: '随手记点什么…账号、密码、临时清单，写完自动保存。',
      cache: { enable: false },
      counter: { enable: false },
      outline: { enable: false },
      toolbar: ['headings', 'bold', 'italic', 'strike', 'inline-code', 'code', '|',
        'list', 'ordered-list', 'check', 'outdent', 'indent', '|',
        'quote', 'link', 'image', 'table'],
      toolbarConfig: { hide: false, pin: true },
      preview: {
        delay: 180,
        hljs: { enable: true, style: 'github', lineNumber: false },
        markdown: { toc: true, mark: true, footnotes: true, autoSpace: false },
      },
      input: onEditorInput,
      after: () => {
        ED.ready = true;
        applyVditorTheme();
        pushEditor(ED.pending || '', true);
      },
    });
  } catch (e) {
    ED.failed = String(e);
    toast('即时渲染初始化失败，已退回源码编辑');
    setView('source');
  }
}

function pushEditor(text, force) {
  text = text || '';
  $('#body').value = text;
  ED.pending = text;
  if (!ED.vd || !ED.ready) return;
  ED.expect = text;
  ED.muted = true;
  try {
    if (force || ED.vd.getValue() !== text) ED.vd.setValue(text, true);
  } catch (e) {}
  ED.muted = false;
  clearTimeout(ED.muteTimer);
  ED.muteTimer = setTimeout(() => { ED.expect = null; }, 160);
}

function onEditorInput(v) {
  if (ED.muted) return;
  if (ED.expect !== null) {
    const exp = ED.expect;
    ED.expect = null;
    if (v === exp) return;
  }
  if (MD.mode !== 'edit') return;
  $('#body').value = v;
  updateCount(v);
  markDirty();
}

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

function setView(kind, opts = {}) {
  const prev = MD.mode;
  const isSource = kind === 'source' || (!!ED.failed && kind === 'edit');
  MD.mode = isSource ? 'source' : kind;
  // 阅读外部文件时把侧栏和标题栏一起收掉，只留一页纸
  document.body.classList.toggle('reading', kind === 'reader');
  document.body.classList.toggle('mode-edit', MD.mode === 'edit');
  document.body.classList.toggle('mode-source', MD.mode === 'source');
  document.body.classList.toggle('mode-reader', kind === 'reader');
  $('#readerBar').classList.toggle('show', kind === 'reader');
  $('#readerName').textContent = kind === 'reader' && MD.reader ? MD.reader.name : '';

  const title = $('#title');
  title.readOnly = kind === 'reader';
  $('#empty').classList.toggle('show', kind !== 'reader' && !S.pages.length);

  $('#editorWrap').classList.toggle('hide', kind === 'reader');
  $('#previewWrap').classList.toggle('show', kind === 'reader');
  $('#vditor').classList.toggle('hide', isSource);
  $('#body').classList.toggle('hide', !isSource);
  const tabEdit = $('#tabEdit');
  const tabSource = $('#tabSource');
  if (tabEdit) tabEdit.classList.toggle('on', !isSource);
  if (tabSource) tabSource.classList.toggle('on', isSource);
  if (tabEdit) tabEdit.classList.toggle('src-off', isSource);

  if (kind === 'reader') {
    renderMd(MD.reader ? MD.reader.text : '');
    $('#savedAt').textContent = '只读预览 · Esc 返回';
    $('#previewWrap').scrollTop = 0;
  } else if (isSource) {
    if (!ED.failed && ED.ready && ED.vd) {
      const v = ED.vd.getValue();
      $('#body').value = v;
      updateCount(v);
    }
    $('#savedAt').textContent = '源码模式 · Ctrl+E 回到即时渲染';
    if (opts.focus) setTimeout(() => { const b = $('#body'); if (b) b.focus(); }, 30);
  } else {
    if (prev === 'source' || opts.forcePush) pushEditor($('#body').value, true);
    $('#savedAt').textContent = '即时渲染 · 直接输入 Markdown，Ctrl+E 切源码';
    if (opts.focus) {
      setTimeout(() => {
        if (ED.ready && ED.vd) { try { ED.vd.focus(); } catch (e) {} }
        else $('#body').focus();
      }, 40);
    }
  }
}

function applySide(collapsed) {
  S.sideCollapsed = !!collapsed;
  document.body.classList.toggle('side-collapsed', S.sideCollapsed);
  const b = $('#btnSide');
  if (b) b.title = (S.sideCollapsed ? '展开侧栏' : '收起侧栏') + '  Ctrl+\\';
}

function toggleSide() {
  applySide(!S.sideCollapsed);
  if (native()) api('set_conf', { side_collapsed: S.sideCollapsed }).catch(() => {});
}

function toggleSource() {
  if (MD.mode === 'reader') { closeReader(); return; }
  if (MD.mode === 'source') { setView('edit', { focus: true }); return; }
  if (ED.failed) { toast('即时渲染不可用：' + ED.failed); return; }
  setView('source', { focus: true });
}

/* ------------------------------------------------------------- 顶栏动作 */
function openSearch(focus) {
  const row = $('#searchRow');
  if (row) row.classList.remove('hide');
  if (focus) {
    const s = $('#search');
    if (s) { s.focus(); s.select(); }
  }
}
function closeSearch() {
  const row = $('#searchRow');
  if (row) row.classList.add('hide');
}
function toggleSearch() {
  const row = $('#searchRow');
  if (!row) return;
  if (row.classList.contains('hide')) openSearch(true);
  else {
    S.query = '';
    $('#search').value = '';
    renderList();
    closeSearch();
  }
}

function doUndoRedo(redo) {
  if (MD.mode === 'source' || !ED.ready || !ED.vd) {
    if (MD.mode === 'source') {
      const b = $('#body');
      b.focus();
      try { document.execCommand(redo ? 'redo' : 'undo'); } catch (e) {}
    }
    return;
  }
  try {
    const vd = ED.vd.vditor;
    if (redo) vd.undo.redo(vd);
    else vd.undo.undo(vd);
  } catch (e) {
    toast(redo ? '没有可重做的操作' : '没有可撤销的操作');
  }
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch (e) {
    toast('当前环境不支持全屏');
  }
}

function closeReader() {
  const back = MD.returnMode || 'edit';
  MD.reader = null;
  if (S.sel) {
    select(S.sel, { force: true, noFocus: !(back === 'source') });
    if (back === 'source') setView('source', { focus: true });
    else setView('edit', { focus: false });
  } else {
    setView('edit');
  }
}

async function openMd() {
  if (!native()) { toast('预览模式没有文件对话框'); return; }
  const r = await api('open_md');
  if (!r) { toast('打开文件没有响应'); return; }
  if (!r.ok) { toast(r.error || '已取消'); return; }
  MD.returnMode = MD.mode === 'source' ? 'source' : 'edit';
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
  applyVditorTheme();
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
$('#btnSide').onclick = toggleSide;
$('#btnSideShow').onclick = toggleSide;
$('#btnSearch').onclick = toggleSearch;
$('#tabEdit').onclick = () => { if (MD.mode !== 'reader') setView('edit', { focus: true }); };
$('#tabSource').onclick = () => {
  if (MD.mode === 'reader') return;
  if (ED.failed) { toast('即时渲染不可用：' + ED.failed); return; }
  setView('source', { focus: true });
};
$('#btnUndo').onclick = () => doUndoRedo(false);
$('#btnRedo').onclick = () => doUndoRedo(true);
$('#btnFull').onclick = toggleFullscreen;
$('#btnCloseReader').onclick = closeReader;
$('#btnOpenMd').onclick = openMd;
$('#btnOpenDoc').onclick = openMd;
$('#btnSettings').onclick = () => openDrawer('#drawer');
$('#btnSync').onclick = doSync;
const openRecycle = async () => {
  if (native()) renderRecycle((await api('boot')).recycle);
  openDrawer('#recycle');
};
$('#btnMore').onclick = openRecycle;
$('#btnRecycle').onclick = openRecycle;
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
  else if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); openSearch(true); }
  else if (mod && e.key.toLowerCase() === 'e') { e.preventDefault(); toggleSource(); }
  else if (mod && (e.key === '\\' || e.code === 'Backslash')) { e.preventDefault(); toggleSide(); }
  else if (mod && e.key.toLowerCase() === 'w' && S.sel) { e.preventDefault(); removePage(S.sel); }
  else if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); flush(); }
  else if (e.key === 'Escape') {
    if (document.querySelector('.drawer.show')) closeDrawers();
    else if (MD.mode === 'reader') closeReader();
    else if (MD.mode === 'source') setView('edit', { focus: true });
    else if (S.query) { S.query = ''; $('#search').value = ''; renderList(); }
    else if ($('#searchRow') && !$('#searchRow').classList.contains('hide')) closeSearch();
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
  initVditor();
  boot();
}
if (window.matchMedia) {
  const mq = window.matchMedia('(prefers-color-scheme: dark)');
  const onScheme = () => applyVditorTheme();
  if (mq.addEventListener) mq.addEventListener('change', onScheme);
  else if (mq.addListener) mq.addListener(onScheme);
}
if (window.pywebview && window.pywebview.api) startApp();
else {
  window.addEventListener('pywebviewready', startApp);
  setTimeout(() => { if (!started && !window.pywebview) startApp(); }, 1500);
}
