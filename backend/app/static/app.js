/* 纪录片听写练习 — 前端交互 */

const state = {
  docs: [],
  doc: null,
  mode: 'cloze',
  practice: null,
  seed: 42,
  activeSeg: -1,
  activeEl: null,
  inSilence: false,
  pollTimer: null,
  revealed: false,
  wordbook: [],
  webTimer: null,
};

const $ = (id) => document.getElementById(id);
const video = $('video');

const LAST_DOC_KEY = 'docdict.lastDoc';

const EMPTY_HTML = (msg) => `<p class="empty">${msg}</p>`;

/* ---------------- 工具 ---------------- */

function fmt(t) {
  if (!isFinite(t)) t = 0;
  const m = Math.floor(t / 60), s = Math.floor(t % 60);
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function fmtLong(t) {
  if (!isFinite(t) || t <= 0) return '--:--';
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = Math.floor(t % 60);
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function fmtSize(bytes) {
  const b = Number(bytes) || 0;
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(1)}GB`;
  if (b >= 1024 ** 2) return `${Math.round(b / 1024 ** 2)}MB`;
  return `${Math.round(b / 1024)}KB`;
}

let toastTimer = null;
function toast(msg, isErr = false) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  el.classList.toggle('err', isErr);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), isErr ? 5000 : 2600);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (res.status === 401) {
    let detail = '需要访问口令';
    try { detail = (await res.json()).detail || detail; } catch (e) { /* 忽略 */ }
    if (!path.startsWith('/api/auth/login')) showLogin();
    throw new Error(detail);
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch (e) { /* 忽略 */ }
    throw new Error(detail);
  }
  return res.status === 204 ? null : res.json();
}

/* ---------------- 访问口令 ---------------- */

function showLogin() {
  $('loginGate').classList.remove('hidden');
  const input = $('loginPassword');
  if (input) setTimeout(() => input.focus(), 30);
}

async function checkAuth() {
  try {
    const info = await api('/api/auth');
    $('logoutBtn').classList.toggle('hidden', !info.required);
    if (info.required && !info.ok) {
      showLogin();
      return false;
    }
    return true;
  } catch (e) {
    showLogin();
    return false;
  }
}

$('loginForm').onsubmit = async (e) => {
  e.preventDefault();
  const hint = $('loginHint');
  try {
    await api('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: $('loginPassword').value }),
    });
    $('loginPassword').value = '';
    hint.textContent = '';
    hint.classList.remove('err');
    $('loginGate').classList.add('hidden');
    $('logoutBtn').classList.remove('hidden');
    await loadDocs();
    toast('已登录');
  } catch (err) {
    hint.textContent = err.message;
    hint.classList.add('err');
  }
};

$('logoutBtn').onclick = async () => {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* 忽略 */ }
  location.reload();
};

/* ---------------- 文档列表 ---------------- */

async function loadDocs(selectId) {
  state.docs = await api('/api/documents');
  renderSwitcher();
  // 刷新后自动回到上次看的那部片子，不然页面看着像什么都没了
  const wanted = selectId || localStorage.getItem(LAST_DOC_KEY);
  if (wanted && state.docs.some(d => d.id === wanted)) {
    await openDocument(wanted);
  } else if (wanted) {
    localStorage.removeItem(LAST_DOC_KEY);
  }
}

/* ---------------- 顶栏视频切换器 ---------------- */

function updateSwitcherLabel() {
  const doc = state.doc;
  $('switcherTitle').textContent = doc ? doc.title : '还没选片子';
  $('switcherMeta').textContent = doc
    ? (doc.status === 'ready' ? `${fmtLong(doc.duration)} · 点击换片` : statusText(doc.status))
    : '点这里换一部';
}

function renderSwitcher() {
  const panel = $('switcherList');
  panel.innerHTML = '';
  if (!state.docs.length) {
    panel.innerHTML = '<p class="empty">还没有上传任何片子。</p>';
    updateSwitcherLabel();
    return;
  }
  for (const d of state.docs) {
    const item = document.createElement('div');
    item.className = 'sw-item';
    item.tabIndex = 0;
    item.setAttribute('role', 'button');
    if (state.doc && d.id === state.doc.id) item.classList.add('active');
    if (d.status === 'ready') item.classList.add('done');
    if (d.status === 'error') item.classList.add('bad');

    const main = document.createElement('span');
    main.className = 'sw-main';

    const title = document.createElement('span');
    title.className = 'sw-title';
    title.textContent = d.title;

    const meta = document.createElement('span');
    meta.className = 'sw-meta';
    const dur = d.duration ? fmtLong(d.duration) : '--:--';
    const when = d.created_at
      ? new Date(d.created_at * 1000).toLocaleString('zh-CN', {
          month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
        })
      : '';
    meta.textContent = `${dur}${when ? ' · ' + when : ''}`;

    const badge = document.createElement('span');
    badge.className = 'sw-badge';
    badge.textContent = statusText(d.status);

    main.append(title, meta, badge);

    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'sw-del';
    del.textContent = '删除';
    del.title = '删掉这部片子';
    del.onclick = (e) => { e.stopPropagation(); deleteDocument(d); };

    item.append(main, del);
    item.onclick = () => { closeSwitcher(); openDocument(d.id); };
    item.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        closeSwitcher();
        openDocument(d.id);
      }
    };
    panel.appendChild(item);
  }
  updateSwitcherLabel();
}

function openSwitcher() {
  renderSwitcher();
  $('switcherPanel').classList.remove('hidden');
  $('switcherBtn').setAttribute('aria-expanded', 'true');
  loadTunnelUrl();
}

/* ---------------- 当前公网地址 ---------------- */

async function loadTunnelUrl() {
  const el = $('tunnelUrl');
  try {
    const data = await api('/api/tunnel');
    el.textContent = data.url || '隧道没开（双击 tunnel.bat）';
    el.title = data.url || '';
  } catch (e) {
    el.textContent = '—';
  }
}

$('tunnelCopy').onclick = async () => {
  const el = $('tunnelUrl');
  const url = el.textContent.trim();
  if (!url.startsWith('http')) { toast('现在没有可用的公网地址', true); return; }
  try {
    await navigator.clipboard.writeText(url);
    toast('公网地址已复制，发给同学就行');
  } catch (e) {
    // 剪贴板被浏览器拦了就把地址选中，让用户自己按 Ctrl+C
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    toast('地址已选中，按 Ctrl+C 复制');
  }
};

function closeSwitcher() {
  $('switcherPanel').classList.add('hidden');
  $('switcherBtn').setAttribute('aria-expanded', 'false');
}

$('switcherBtn').onclick = (e) => {
  e.stopPropagation();
  if ($('switcherPanel').classList.contains('hidden')) openSwitcher();
  else closeSwitcher();
};

document.addEventListener('click', (e) => {
  if (!$('switcher').contains(e.target)) closeSwitcher();
});

function statusText(s) {
  return { pending: '等待中', processing: '转写中', ready: '就绪', error: '出错' }[s] || s;
}

async function openDocument(id) {
  const doc = await api(`/api/documents/${id}`);
  state.doc = doc;
  state.practice = null;
  state.revealed = false;
  localStorage.setItem(LAST_DOC_KEY, id);

  $('dropZone').classList.add('hidden');
  $('noMediaBadge').classList.add('hidden');
  $('downloadSrt').href = `/api/documents/${id}/subtitle.srt`;
  updateSwitcherLabel();
  renderWebButton(doc);

  if (doc.status === 'ready') {
    hideProgress();
    // 有字幕但原片没了：播放器放不了，得告诉用户去把原片传回来
    if (doc.has_media === false) $('noMediaBadge').classList.remove('hidden');
    video.src = `/api/documents/${id}/media`;
    $('rangeEnd').value = Math.floor(doc.duration || 0);
    $('timeDisplay').textContent = `${fmt(0)} / ${fmt(doc.duration || 0)}`;
    updateSeekBar();
    renderStats(doc);
    renderSubtitles();
    buildCloze();
    loadWordbook();
  } else if (doc.status === 'processing' || doc.status === 'pending') {
    video.removeAttribute('src');
    showProgress(doc);
    renderStats(doc);
    startPolling(id);
  } else {
    hideProgress();
    toast(`${doc.title} 转写失败：${doc.error || '未知错误'}`, true);
  }
}

/* ---- 删除片子 ---- */

async function deleteDocument(doc) {
  if (!doc) return;
  const size = doc.file_size ? `（${fmtSize(doc.file_size)}）` : '';
  if (!confirm(`删掉《${doc.title}》${size}？\n视频文件、字幕和生词本都会一起没了，删了就找不回来。`)) return;
  try {
    const res = await api(`/api/documents/${doc.id}`, { method: 'DELETE' });
    toast(`已删除《${doc.title}》`);
    if (state.doc && state.doc.id === doc.id) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      state.doc = null;
      state.practice = null;
      state.revealed = false;
      state.activeSeg = -1;
      state.wordbook = [];
      localStorage.removeItem(LAST_DOC_KEY);
      video.removeAttribute('src');
      video.load();
      $('downloadSrt').href = '#';
      $('rangeEnd').value = 0;
      $('subtitleList').innerHTML = EMPTY_HTML('还没有字幕。');
      $('clozeBody').innerHTML = EMPTY_HTML('选择一部纪录片，或先上传一段视频。');
      $('wbList').innerHTML = '';
      $('wbCount').textContent = '还没有错词。';
      renderStats(null);
      renderWebButton(null);
    }
    await loadDocs();
  } catch (e) {
    toast(`删除失败：${e.message}`, true);
  }
}

$('deleteBtn').onclick = () => {
  if (!state.doc) { toast('还没选片子', true); return; }
  deleteDocument(state.doc);
};

/* ---- 进度条 ---- */

function showProgress(doc) {
  $('transcribePanel').classList.remove('hidden');
  updateProgress(doc?.progress || '正在准备…', doc?.progress_pct || 0);
}

function updateProgress(msg, pct) {
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  $('tpMsg').textContent = msg || '正在处理…';
  $('tpPct').textContent = `${Math.round(p)}%`;
  $('tpFill').style.width = `${p}%`;
}

function hideProgress() {
  $('transcribePanel').classList.add('hidden');
  $('tpFill').style.width = '0%';
  $('tpMsg').textContent = '';
  $('tpPct').textContent = '0%';
}

/* ---- 统计小卡 ---- */

function renderStats(doc) {
  if (!doc) {
    $('statDuration').textContent = '--:--';
    $('statTitle').textContent = '未选择影片';
    $('statSegments').textContent = '0';
    $('statWords').textContent = '0';
    $('statSilence').textContent = '0s';
    $('statSilenceSub').textContent = '无语音片段';
    return;
  }
  const segs = doc.segments || [];
  const words = segs.reduce((n, s) => n + (s.words?.length || 0), 0);
  const silences = doc.silences || [];
  const silenceSec = silences.reduce((n, s) => n + (s.end - s.start), 0);

  $('statDuration').textContent = fmtLong(doc.duration);
  $('statTitle').textContent = doc.title;
  $('statSegments').textContent = segs.length;
  $('statWords').textContent = words;
  $('statSilence').textContent = `${silenceSec.toFixed(1)}s`;
  $('statSilenceSub').textContent = silences.length ? `${silences.length} 段无语音` : '无空镜';
}

function startPolling(id) {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const doc = await api(`/api/documents/${id}`);
      if (doc.status === 'ready' || doc.status === 'error') {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        hideProgress();
        await loadDocs(id);
        if (doc.status === 'error') toast(`转写失败：${doc.error}`, true);
        else toast('字幕已生成，开始练习吧');
      } else {
        updateProgress(doc.progress || '正在转写…', doc.progress_pct || 0);
      }
    } catch (e) { /* 轮询失败忽略，等下一轮 */ }
  }, 2000);
}

/* ---------------- 上传 ---------------- */

async function uploadFile(file) {
  if (!file) return;
  showProgress({ progress: `正在上传 ${file.name}…`, progress_pct: 0 });
  toast(`正在上传 ${file.name}…`);
  try {
    const res = await uploadInChunks(file);
    await loadDocs(res.id);
    toast(res.duplicate ? '这部片子之前转写过了，直接用之前那份' : '上传完成，正在转写字幕…');
  } catch (e) {
    hideProgress();
    toast(`上传失败：${e.message}`, true);
  }
}

/* 分片上传：一次只发 16MB。
   Cloudflare 免费版单次请求体上限 100MB，原片动辄几个 G，整传会被拒。 */
async function uploadInChunks(file) {
  const init = await api('/api/uploads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filename: file.name, size: file.size }),
  });

  const chunkSize = init.chunk_size || 16 * 1024 * 1024;
  const total = Math.max(1, Math.ceil(file.size / chunkSize));

  for (let i = 0; i < total; i++) {
    const blob = file.slice(i * chunkSize, Math.min((i + 1) * chunkSize, file.size));
    updateProgress(`正在上传 ${file.name}（第 ${i + 1}/${total} 片）`, (i / total) * 100);
    const res = await fetch(`/api/uploads/${init.upload_id}/chunk/${i}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: blob,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try { detail = (await res.json()).detail || detail; } catch (e) { /* 忽略 */ }
      throw new Error(detail);
    }
  }

  updateProgress('上传完成，正在合并文件…', 99);
  return api(`/api/uploads/${init.upload_id}/complete`, { method: 'POST' });
}

/* ---------------- 字幕列表 ---------------- */

function mergedTimeline() {
  const doc = state.doc;
  if (!doc) return [];
  const items = [];
  doc.segments.forEach((s, i) => items.push({ kind: 'seg', start: s.start, end: s.end, seg: s, index: i }));
  (doc.silences || []).forEach((s, i) => items.push({ kind: 'silence', start: s.start, end: s.end, sil: s, index: i }));
  items.sort((a, b) => a.start - b.start);
  return items;
}

function renderSubtitles() {
  const list = $('subtitleList');
  const onlySil = $('onlySilences').checked;
  const q = $('subSearch').value.trim().toLowerCase();
  const items = mergedTimeline().filter(it => {
    if (onlySil && it.kind !== 'silence') return false;
    if (!q) return true;
    const text = it.kind === 'silence' ? '无语音片段' : it.seg.text;
    return text.toLowerCase().includes(q);
  });

  $('searchCount').textContent = q ? `${items.length} 条命中` : '';

  if (!items.length) {
    list.innerHTML = EMPTY_HTML(q ? `没有包含「${q}」的字幕。` : '还没有字幕。');
    return;
  }

  list.innerHTML = '';
  for (const it of items) {
    const div = document.createElement('div');
    div.className = 'sub-item' + (it.kind === 'silence' ? ' silence' : '');
    if (it.kind === 'silence') {
      div.innerHTML = `<div class="sub-text">· 无语音片段 ·</div>
        <div class="sub-time">${fmt(it.start)} → ${fmt(it.end)} (${(it.end - it.start).toFixed(1)}s)</div>`;
      div.onclick = () => playRange(it.start, it.end);
    } else {
      div.dataset.segIndex = it.index;
      div.innerHTML = `<div class="sub-text">${highlight(it.seg.text, q)}</div>
        <div class="sub-time">${fmt(it.start)} → ${fmt(it.end)}</div>`;
      div.onclick = () => playRange(it.seg.start, it.seg.end);
      div.onmouseenter = () => previewAt(it.seg.start);
    }
    list.appendChild(div);
  }

  /* 列表重建了，之前记住的那个元素作废，重新标一次高亮 */
  state.activeEl = null;
  highlightActive();
}

/* 把命中的关键词标出来 */
function highlight(text, q) {
  const escaped = escapeHtml(text);
  if (!q) return escaped;
  const idx = text.toLowerCase().indexOf(q);
  if (idx < 0) return escaped;
  const before = escapeHtml(text.slice(0, idx));
  const hit = escapeHtml(text.slice(idx, idx + q.length));
  const after = escapeHtml(text.slice(idx + q.length));
  return `${before}<mark>${hit}</mark>${after}`;
}

function escapeHtml(s) {
  return s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

let previewTimer = null;
function previewAt(t) {
  if (state.mode === 'cloze' && state.practice) return; // 挖空模式下不要剧透
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => {
    if (!video.paused) return;
    const was = video.currentTime;
    video.currentTime = t;
    setTimeout(() => { if (video.paused) video.currentTime = was; }, 120);
  }, 220);
}

/* 播到某个时间点后自动暂停：点字幕听一句、点空格听一个词都用它 */
let stopAt = null;
/* 开了「循环本句」时，这一句要反复播 */
let loopRange = null;

function clearStop() {
  stopAt = null;
}

/* 播放一小段音频，到末尾自动停 */
function playRange(start, end) {
  clearStop();
  video.currentTime = start;
  video.play();
  stopAt = end + 0.05;
  loopRange = $('loopSeg').checked ? { start, end } : null;
}

/* ---------------- 播放控制 ---------------- */

video.addEventListener('timeupdate', () => {
  const t = video.currentTime;

  if (stopAt !== null && t >= stopAt) {
    if (loopRange) {
      video.currentTime = loopRange.start;
      video.play();
    } else {
      video.pause();
      clearStop();
    }
  } else if ($('skipSilence').checked && !video.paused) {
    for (const s of (state.doc?.silences || [])) {
      if (t >= s.start && t < s.end) {
        video.currentTime = (stopAt !== null && s.end > stopAt) ? stopAt : s.end;
        break;
      }
    }
  }

  $('timeDisplay').textContent = `${fmt(t)} / ${fmt(state.doc?.duration || 0)}`;
  updateSeekBar();

  const segs = state.doc?.segments || [];
  let idx = -1;
  for (let i = 0; i < segs.length; i++) {
    if (t >= segs[i].start && t < segs[i].end) { idx = i; break; }
  }
  if (idx !== state.activeSeg) {
    state.activeSeg = idx;
    highlightActive();
  }
  renderOverlay();
  updateSilenceBadge();
});

function highlightActive() {
  /* 只动上一个和这一个元素。
     原来每次都 querySelectorAll 全表再逐个 toggle，长片子几百条字幕时很卡 */
  const prev = state.activeEl;
  if (prev) prev.classList.remove('active');
  state.activeEl = null;
  if (state.activeSeg < 0) return;
  const el = $('subtitleList').querySelector(`.sub-item[data-seg-index="${state.activeSeg}"]`);
  if (!el) return;
  el.classList.add('active');
  state.activeEl = el;
  el.scrollIntoView({ block: 'nearest' });
}

function updateSilenceBadge() {
  const t = video.currentTime;
  const inSilence = (state.doc?.silences || []).some(s => t >= s.start && t < s.end);
  if (inSilence === state.inSilence) return;
  state.inSilence = inSilence;
  $('silenceBadge').classList.toggle('hidden', !inSilence);
}

function togglePlay() {
  if (video.paused) { clearStop(); loopRange = null; video.play(); }
  else video.pause();
}

$('playBtn').onclick = togglePlay;
// 点画面切换播放/暂停。字幕浮层是 pointer-events:none，
// 所以点在字幕上也等于点在视频上，一并算作切换。
video.addEventListener('click', () => {
  if (!video.getAttribute('src')) return;
  togglePlay();
});
video.addEventListener('play', () => { $('playBtn').textContent = '⏸'; });
video.addEventListener('pause', () => { $('playBtn').textContent = '▶'; });

$('playSpeed').onchange = (e) => { video.playbackRate = Number(e.target.value) || 1; };
$('loopSeg').onchange = () => { if (!$('loopSeg').checked) loopRange = null; };

function stepSegment(dir) {
  const segs = state.doc?.segments || [];
  if (!segs.length) return;
  let idx = state.activeSeg;
  if (idx < 0) {
    idx = segs.findIndex(s => s.start > video.currentTime);
    if (idx < 0) idx = 0;
    else idx -= 1;
  }
  const next = Math.min(Math.max(idx + dir, 0), segs.length - 1);
  playRange(segs[next].start, segs[next].end);
}
$('prevSeg').onclick = () => stepSegment(-1);
$('nextSeg').onclick = () => stepSegment(1);

/* ---------------- 进度条 ---------------- */

const seekBar = $('seekBar');
const seekFill = $('seekFill');
const seekBuffered = $('seekBuffered');
const seekKnob = $('seekKnob');
const seekTip = $('seekTip');
/* 拖动中的位置（0~1）。拖的时候不让播放器的进度覆盖它 */
let dragRatio = null;

function videoDuration() {
  const d = video.duration;
  if (Number.isFinite(d) && d > 0) return d;
  return state.doc?.duration || 0;
}

function updateSeekBar() {
  const dur = videoDuration();
  const ratio = dragRatio !== null
    ? dragRatio
    : (dur ? Math.min(1, Math.max(0, video.currentTime / dur)) : 0);
  seekFill.style.width = (ratio * 100).toFixed(2) + '%';
  seekKnob.style.left = (ratio * 100).toFixed(2) + '%';

  /* 缓冲到哪里了：灰色那段是已经下好的 */
  let bufferedEnd = 0;
  try {
    const b = video.buffered;
    const t = video.currentTime;
    for (let i = 0; i < b.length; i++) {
      if (b.start(i) <= t && t < b.end(i)) { bufferedEnd = b.end(i); break; }
    }
  } catch (e) { /* 忽略 */ }
  seekBuffered.style.width = dur ? Math.min(100, (bufferedEnd / dur) * 100).toFixed(2) + '%' : '0%';
}

function ratioAt(clientX) {
  const rect = seekBar.getBoundingClientRect();
  if (!rect.width) return 0;
  return Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
}

seekBar.addEventListener('pointerdown', (e) => {
  const dur = videoDuration();
  if (!dur) return;
  dragRatio = ratioAt(e.clientX);
  try { seekBar.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
  seekTip.textContent = fmt(dragRatio * dur);
  seekTip.style.left = (dragRatio * 100).toFixed(2) + '%';
  seekTip.classList.remove('hidden');
  updateSeekBar();
  e.preventDefault();
});

seekBar.addEventListener('pointermove', (e) => {
  const dur = videoDuration();
  if (!dur) return;
  const r = ratioAt(e.clientX);
  seekTip.textContent = fmt(r * dur);
  seekTip.style.left = (r * 100).toFixed(2) + '%';
  seekTip.classList.remove('hidden');
  if (dragRatio !== null) {
    /* 拖动过程中只动画面，松手才真跳转：
       每移动一格就发一次 Range 请求，公网隧道上会卡得没法用 */
    dragRatio = r;
    updateSeekBar();
  }
});

seekBar.addEventListener('pointerup', (e) => {
  if (dragRatio === null) return;
  const dur = videoDuration();
  const target = dragRatio * dur;
  dragRatio = null;
  try { seekBar.releasePointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
  if (dur) video.currentTime = target;
  updateSeekBar();
});

seekBar.addEventListener('pointerleave', () => {
  if (dragRatio === null) seekTip.classList.add('hidden');
});

/* 缓冲提示：公网隧道上传不快，卡住的时候得让人知道是在缓冲而不是死了 */
video.addEventListener('waiting', () => $('bufferBadge').classList.remove('hidden'));
video.addEventListener('seeking', () => $('bufferBadge').classList.remove('hidden'));
video.addEventListener('playing', () => $('bufferBadge').classList.add('hidden'));
video.addEventListener('canplay', () => { updateSeekBar(); $('bufferBadge').classList.add('hidden'); });
video.addEventListener('seeked', () => updateSeekBar());
video.addEventListener('durationchange', updateSeekBar);
video.addEventListener('progress', updateSeekBar);

/* ---------------- 快捷键 ---------------- */

function isTyping(el) {
  if (!el) return false;
  return el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable;
}

/* 回车：跳到下一个空，顺带把那个词重播一遍 */
function focusNextBlank() {
  const inputs = [...document.querySelectorAll('.blank-input')].filter(i => !i.disabled);
  if (!inputs.length) return;
  const cur = inputs.indexOf(document.activeElement);
  const next = inputs[cur + 1] || inputs[0];
  next.focus();
  next.select();
  const start = Number(next.dataset.start);
  const end = Number(next.dataset.end);
  if (Number.isFinite(start) && Number.isFinite(end)) playRange(start, end);
}

document.addEventListener('keydown', (e) => {
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  const el = document.activeElement;

  if (e.key === 'Enter' && state.mode === 'cloze') {
    // 盲听输入框里的回车是换行，不抢
    if (isTyping(el) && !el.classList.contains('blank-input')) return;
    e.preventDefault();
    focusNextBlank();
    return;
  }

  if (isTyping(el)) return;

  if (e.code === 'Space') {
    // 空格留给聚焦着的按钮，否则「导出」这种按钮会被误触
    if (el && (el.tagName === 'BUTTON' || el.tagName === 'A')) return;
    e.preventDefault();
    togglePlay();
  } else if (e.key === 'ArrowLeft') {
    e.preventDefault();
    stepSegment(-1);
  } else if (e.key === 'ArrowRight') {
    e.preventDefault();
    stepSegment(1);
  }
});

/* ---------------- 视频上的字幕 ---------------- */

let lastOverlayHtml = null;

function renderOverlay() {
  const ov = $('overlay');
  const segs = state.doc?.segments || [];
  const seg = state.activeSeg >= 0 ? segs[state.activeSeg] : null;
  let html = '';

  if (seg) {
    if (state.mode === 'cloze' && state.practice) {
      const sentence = state.practice.sentences.find(s => s.id === seg.id);
      html = sentence
        ? sentence.tokens.map(t =>
            t.type === 'blank'
              ? `<span class="blank-mask${state.revealed ? ' revealed' : ''}">${state.revealed ? escapeHtml(t.text) : '　'.repeat(Math.min(t.text.length, 12))}</span>`
              : escapeHtml(t.text)
          ).join(' ')
        : escapeHtml(seg.text);
    } else {
      html = escapeHtml(seg.text);
    }
  }

  /* 内容没变就别碰 DOM。timeupdate 一秒触发好几次，
     每次都重写 innerHTML 是页面卡顿的主因 */
  if (html === lastOverlayHtml) return;
  lastOverlayHtml = html;
  ov.innerHTML = html;
}

/* ---------------- 挖空听写 ---------------- */

async function buildCloze() {
  const doc = state.doc;
  if (!doc || doc.status !== 'ready') return;
  const start = Number($('rangeStart').value) || 0;
  const end = Number($('rangeEnd').value) || doc.duration || 0;
  const ratio = Number($('blankRatio').value) / 100;

  try {
    const data = await api(`/api/documents/${doc.id}/practice?start=${start}&end=${end}&ratio=${ratio}&seed=${state.seed}`, { method: 'POST' });
    state.practice = data;
    state.revealed = false;
    renderCloze();
  } catch (e) {
    toast(`出题失败：${e.message}`, true);
  }
}

function renderCloze() {
  const body = $('clozeBody');
  body.innerHTML = '';
  const sents = state.practice?.sentences || [];
  if (!sents.length) {
    body.innerHTML = EMPTY_HTML('这个范围内没有可挖空的句子，换个时间范围试试。');
    return;
  }
  for (const s of sents) {
    const p = document.createElement('p');
    p.className = 'cloze-line';
    const time = document.createElement('span');
    time.className = 'seg-time';
    time.textContent = fmt(s.start);
    p.appendChild(time);
    for (const t of s.tokens) {
      if (t.type === 'text') {
        p.appendChild(document.createTextNode(t.text + ' '));
      } else {
        const inp = document.createElement('input');
        inp.className = 'blank-input';
        inp.type = 'text';
        inp.dataset.index = t.index;
        inp.dataset.start = t.start;
        inp.dataset.end = t.end;
        inp.autocomplete = 'off';
        inp.spellcheck = false;
        inp.title = '回车跳到下一个空并重播这个词';
        inp.addEventListener('click', () => playRange(t.start, t.end));
        p.appendChild(inp);
        const note = document.createElement('span');
        note.className = 'answer-note';
        note.dataset.for = t.index;
        p.appendChild(note);
        p.appendChild(document.createTextNode(' '));
      }
    }
    body.appendChild(p);
  }
  $('clozeResult').classList.add('hidden');
  $('clozeHint').textContent = `共 ${state.practice.blanks.length} 个空`;
}

async function submitCloze() {
  const doc = state.doc;
  if (!doc || !state.practice) return;
  const answers = {};
  document.querySelectorAll('.blank-input').forEach(inp => {
    answers[inp.dataset.index] = inp.value;
  });
  const start = Number($('rangeStart').value) || 0;
  const end = Number($('rangeEnd').value) || doc.duration || 0;
  const ratio = Number($('blankRatio').value) / 100;

  try {
    const result = await api(`/api/documents/${doc.id}/practice/grade`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ start, end, ratio, seed: state.seed, answers }),
    });
    renderGrade(result);
    loadWordbook();
  } catch (e) {
    toast(`判分失败：${e.message}`, true);
  }
}

function renderGrade(result) {
  for (const r of result.results) {
    const inp = document.querySelector(`.blank-input[data-index="${r.index}"]`);
    if (inp) {
      inp.classList.add(r.status);
      inp.disabled = true;
    }
    const note = document.querySelector(`.answer-note[data-for="${r.index}"]`);
    if (note) note.textContent = r.status === 'correct' ? '' : r.answer;
  }
  const pct = Math.round(result.score * 100);
  const box = $('clozeResult');
  box.classList.remove('hidden');
  box.innerHTML = `<div class="score">${result.correct} / ${result.total} <small>正确 · ${pct}%</small></div>
    <div class="muted" style="margin-top:6px">标黄的是漏写，标红的是写错。</div>`;
  $('clozeHint').textContent = `得分 ${pct}%`;
}

async function revealCloze() {
  const doc = state.doc;
  if (!doc || !state.practice) return;
  const start = Number($('rangeStart').value) || 0;
  const end = Number($('rangeEnd').value) || doc.duration || 0;
  const ratio = Number($('blankRatio').value) / 100;
  // 空答案请求判分接口，借它把标准答案取回来
  const result = await api(`/api/documents/${doc.id}/practice/grade`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ start, end, ratio, seed: state.seed, answers: {} }),
  });
  for (const r of result.results) {
    const note = document.querySelector(`.answer-note[data-for="${r.index}"]`);
    if (note) note.textContent = r.answer;
  }
  state.revealed = true;
  renderOverlay();
}

/* ---------------- 盲听听写 ---------------- */

async function submitBlind() {
  const doc = state.doc;
  if (!doc) return;
  const text = $('blindInput').value.trim();
  if (!text) { toast('先写点什么再提交', true); return; }
  const start = Number($('rangeStart').value) || 0;
  const end = Number($('rangeEnd').value) || doc.duration || 0;
  try {
    const result = await api(`/api/documents/${doc.id}/blind/grade`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ start, end, text }),
    });
    renderBlind(result);
  } catch (e) {
    toast(`比对失败：${e.message}`, true);
  }
}

function renderBlind(result) {
  const box = $('blindResult');
  box.classList.remove('hidden');
  const pct = Math.round(result.accuracy * 100);
  const html = result.ops.map(op => {
    if (op.op === 'equal') return `<span class="diff-word diff-equal">${escapeHtml(op.ref)}</span>`;
    if (op.op === 'wrong') return `<span class="diff-word diff-wrong" title="应为 ${escapeHtml(op.ref)}">${escapeHtml(op.user)}</span>`;
    if (op.op === 'missing') return `<span class="diff-word diff-missing">${escapeHtml(op.ref)}</span>`;
    return `<span class="diff-word diff-extra">${escapeHtml(op.user)}</span>`;
  }).join(' ');
  box.innerHTML = `<div class="score">${pct}% <small>命中率 · 对 ${result.matched}/${result.total_ref} 词</small></div>
    <div style="margin-top:10px;line-height:2">${html}</div>
    <div class="muted" style="margin-top:8px">红色=写错，黄色=漏写，蓝色=多余</div>`;
  $('blindHint').textContent = `命中率 ${pct}%`;
}

/* ---------------- 生词本 ---------------- */

async function loadWordbook() {
  const doc = state.doc;
  if (!doc || doc.status !== 'ready') {
    state.wordbook = [];
    renderWordbook();
    return;
  }
  try {
    const data = await api(`/api/documents/${doc.id}/wordbook`);
    state.wordbook = data.words || [];
  } catch (e) {
    state.wordbook = [];
  }
  renderWordbook();
}

function renderWordbook() {
  const list = $('wbList');
  const words = state.wordbook || [];
  const pending = words.filter(w => !w.mastered);
  const mastered = words.filter(w => w.mastered);

  $('wbCount').textContent = words.length
    ? `错词 ${pending.length} 个，已掌握 ${mastered.length} 个`
    : '还没有错词。练一轮挖空，写错和漏写的词会自动收进来。';

  const show = $('showMastered').checked ? words : pending;
  if (!show.length) {
    list.innerHTML = EMPTY_HTML(
      words.length ? '错词都掌握了，勾上「显示已掌握」可以回看。' : '还没有错词。练一轮挖空，写错和漏写的词会自动收进来。'
    );
    return;
  }

  list.innerHTML = '';
  for (const w of show) {
    const div = document.createElement('div');
    div.className = 'wb-item' + (w.mastered ? ' mastered' : '');

    const word = document.createElement('div');
    word.className = 'wb-word';
    word.textContent = w.word;

    const mid = document.createElement('div');
    const ctx = document.createElement('div');
    ctx.className = 'wb-context';
    ctx.textContent = w.context || '';
    const meta = document.createElement('div');
    meta.className = 'wb-meta';
    meta.textContent = `${fmt(w.start)} · 错 ${w.misses} 次`;
    mid.append(ctx, meta);

    const actions = document.createElement('div');
    actions.className = 'wb-actions';
    const replay = document.createElement('button');
    replay.className = 'btn btn-ghost btn-sm';
    replay.textContent = '重听';
    replay.onclick = () => playRange(w.start, w.end);
    const known = document.createElement('button');
    known.className = 'btn btn-ghost btn-sm';
    known.textContent = w.mastered ? '再练练' : '会了';
    known.onclick = async () => {
      try {
        await api(`/api/documents/${state.doc.id}/wordbook/mastered`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ word: w.word, mastered: !w.mastered }),
        });
        await loadWordbook();
      } catch (e) { toast(`操作失败：${e.message}`, true); }
    };
    actions.append(replay, known);

    div.append(word, mid, actions);
    list.appendChild(div);
  }
}

function wordbookText() {
  const words = (state.wordbook || []).filter(w => !w.mastered);
  if (!words.length) return '';
  return words
    .map(w => `${w.word}\t${fmt(w.start)}\t错${w.misses}次\t${w.context || ''}`)
    .join('\n');
}

$('showMastered').onchange = renderWordbook;

$('wbCopy').onclick = async () => {
  const text = wordbookText();
  if (!text) { toast('没有要复制的错词'); return; }
  try {
    await navigator.clipboard.writeText(text);
    toast('错词已复制到剪贴板');
  } catch (e) {
    toast('复制失败，浏览器不让访问剪贴板', true);
  }
};

$('wbExport').onclick = () => {
  const text = wordbookText();
  if (!text) { toast('没有可导出的错词'); return; }
  const name = (state.doc?.title || 'documentary') + '-生词本.txt';
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
  toast('已导出生词本');
};

$('wbClear').onclick = async () => {
  if (!state.doc) return;
  if (!confirm('清空这部片子的生词本？')) return;
  try {
    await api(`/api/documents/${state.doc.id}/wordbook`, { method: 'DELETE' });
    await loadWordbook();
    toast('生词本已清空');
  } catch (e) { toast(`清空失败：${e.message}`, true); }
};

/* ---------------- 手机可播版 ---------------- */

/* 片子常常是 HEVC（H.265），安卓微信和电脑 Chrome 放不了。
   点一下转成 H.264 720p，播放器自动换过去，原片不动。 */
function renderWebButton(doc) {
  const btn = $('webVersionBtn');
  const status = doc?.web_status || '';
  if (status === 'processing') {
    btn.textContent = `手机版 ${Math.round(doc.web_progress_pct || 0)}%`;
    btn.disabled = true;
    btn.title = '正在转码，几分钟后好';
  } else if (status === 'ready') {
    btn.textContent = '手机版已就绪';
    btn.disabled = true;
    btn.title = '播放器已经在用手机可播版';
  } else {
    btn.textContent = '手机可播版';
    btn.disabled = false;
    btn.title = status === 'error'
      ? `上次转码失败：${doc.web_error || '未知错误'}，可以再点一次`
      : '转一份 H.264 720p，手机微信里也能播';
  }
}

$('webVersionBtn').onclick = async () => {
  const doc = state.doc;
  if (!doc) { toast('先选一部纪录片', true); return; }

  $('webVersionBtn').disabled = true;
  showProgress({ progress: '正在生成手机可播版…', progress_pct: 0 });
  try {
    const res = await api(`/api/documents/${doc.id}/web-version`, { method: 'POST' });
    if (res.status === 'ready') {
      hideProgress();
      await openDocument(doc.id);
      toast(res.reused ? '这部片子本来就是手机能播的格式' : '手机可播版已就绪');
      return;
    }
    pollWebVersion(doc.id);
  } catch (e) {
    hideProgress();
    toast(`转码失败：${e.message}`, true);
    renderWebButton(state.doc);
  }
};

function pollWebVersion(id) {
  clearInterval(state.webTimer);
  state.webTimer = setInterval(async () => {
    try {
      const doc = await api(`/api/documents/${id}`);
      renderWebButton(doc);
      if (doc.web_status === 'processing') {
        const pct = Math.round(doc.web_progress_pct || 0);
        updateProgress(`正在生成手机可播版 ${pct}%`, pct);
        return;
      }
      clearInterval(state.webTimer);
      state.webTimer = null;
      hideProgress();
      if (doc.web_status === 'ready') {
        swapToWebVersion(id);
        toast('手机可播版好了，播放器已经换过去');
      } else {
        toast(`转码失败：${doc.web_error || '未知错误'}`, true);
      }
    } catch (e) { /* 忽略，等下一轮 */ }
  }, 2000);
}

/* 换视频源，并保住当前播放位置 */
function swapToWebVersion(id) {
  const wasTime = video.currentTime;
  video.addEventListener('loadedmetadata', () => {
    if (wasTime > 0) video.currentTime = wasTime;
  }, { once: true });
  video.src = `/api/documents/${id}/media?v=${Date.now()}`;
}

/* ---------------- 模式切换 ---------------- */

document.querySelectorAll('.tab').forEach(tab => {
  tab.onclick = () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    state.mode = tab.dataset.mode;
    $('paneCloze').classList.toggle('hidden', state.mode !== 'cloze');
    $('paneBrowse').classList.toggle('hidden', state.mode !== 'browse');
    $('paneBlind').classList.toggle('hidden', state.mode !== 'blind');
    $('paneWordbook').classList.toggle('hidden', state.mode !== 'wordbook');
    if (state.mode === 'wordbook') loadWordbook();
    renderOverlay();
  };
});

/* ---------------- 字幕大小 ---------------- */

const SUB_SIZE_KEY = 'docdict.subSize';
const SUB_SIZE_MIN = 60;
const SUB_SIZE_MAX = 200;

/* 缩放视频字幕、字幕列表和挖空练习文字，记在本地 */
function applySubSize(pct) {
  const v = Math.min(SUB_SIZE_MAX, Math.max(SUB_SIZE_MIN, Math.round(pct || 100)));
  document.documentElement.style.setProperty('--sub-scale', v / 100);
  $('subSize').value = v;
  $('subSizeLabel').textContent = v + '%';
  localStorage.setItem(SUB_SIZE_KEY, v);
}

function initSubSize() {
  const saved = Number(localStorage.getItem(SUB_SIZE_KEY)) || 100;
  applySubSize(saved);
  $('subSize').oninput = (e) => applySubSize(Number(e.target.value));
  $('subSmaller').onclick = () => applySubSize(Number($('subSize').value) - 10);
  $('subBigger').onclick = () => applySubSize(Number($('subSize').value) + 10);
}

/* ---------------- 杂项控件 ---------------- */

$('blankRatio').oninput = (e) => { $('ratioLabel').textContent = e.target.value + '%'; };
$('ratioLabel').textContent = $('blankRatio').value + '%';

$('newSeed').onclick = () => {
  state.seed = Math.floor(Math.random() * 100000);
  buildCloze();
};

$('submitCloze').onclick = submitCloze;
$('revealCloze').onclick = revealCloze;
$('submitBlind').onclick = submitBlind;
$('clearBlind').onclick = () => { $('blindInput').value = ''; $('blindResult').classList.add('hidden'); };

$('useSelection').onclick = () => {
  const segs = state.doc?.segments || [];
  const seg = state.activeSeg >= 0 ? segs[state.activeSeg] : null;
  if (!seg) { toast('先在字幕里选中一句', true); return; }
  $('rangeStart').value = Math.floor(seg.start);
  $('rangeEnd').value = Math.ceil(seg.end);
  buildCloze();
  toast(`范围已设为 ${fmt(seg.start)} → ${fmt(seg.end)}`);
};

$('onlySilences').onchange = renderSubtitles;
/* 搜索框每敲一个字就重建整个字幕列表，长片子会明显卡一下，延迟一点再重画 */
let searchTimer = null;
$('subSearch').oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(renderSubtitles, 160);
};

$('uploadBtn').onclick = () => $('fileInput').click();
$('fileInput').onchange = (e) => uploadFile(e.target.files[0]);

// 拖放上传
const dz = $('dropZone');
['dragenter', 'dragover'].forEach(ev => document.addEventListener(ev, e => {
  e.preventDefault();
  dz.classList.remove('hidden');
  dz.classList.add('dragover');
}));
['dragleave', 'drop'].forEach(ev => document.addEventListener(ev, e => {
  e.preventDefault();
  if (ev === 'drop' || e.relatedTarget === null) dz.classList.remove('dragover');
}));
document.addEventListener('drop', (e) => {
  e.preventDefault();
  dz.classList.add('hidden');
  const f = e.dataTransfer?.files?.[0];
  if (f) uploadFile(f);
});

/* 导出剪掉空镜的视频 */
$('exportBtn').onclick = async () => {
  if (!state.doc) { toast('先选一部纪录片', true); return; }
  toast('正在导出，可能要一会儿…');
  try {
    const res = await api(`/api/documents/${state.doc.id}/export`, { method: 'POST' });
    toast(`导出完成，剪掉 ${res.removed_seconds} 秒空镜`);
    const a = document.createElement('a');
    a.href = res.url;
    a.download = res.filename;
    a.click();
  } catch (e) {
    toast(`导出失败：${e.message}`, true);
  }
};

/* 初始化 */
initSubSize();
checkAuth().then(ok => {
  if (ok) loadDocs().catch(e => toast(`加载失败：${e.message}`, true));
});
