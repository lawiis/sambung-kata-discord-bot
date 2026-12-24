(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------------- tema terang / gelap ---------------- */
  const THEME_KEY = 'sk_theme';
  const darkMedia = matchMedia('(prefers-color-scheme: dark)');
  let theme = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';

  function storedTheme() {
    try {
      const v = localStorage.getItem(THEME_KEY);
      return v === 'light' || v === 'dark' ? v : null;
    } catch (err) {
      return null; // browser memblokir penyimpanan
    }
  }

  function readSnowColor() {
    return getComputedStyle(document.documentElement).getPropertyValue('--snow').trim() || '#6d7f8c';
  }

  // Salju harus tetap tipis di mode terang tapi kelihatan di mode gelap.
  let snowColor = readSnowColor();
  let snowBoost = theme === 'dark' ? 1.5 : 1;

  function paintThemeButtons() {
    $$('.js-theme-toggle').forEach((btn) => {
      const next = theme === 'dark' ? 'light' : 'dark';
      btn.setAttribute('aria-pressed', String(theme === 'dark'));
      const ico = btn.querySelector('.theme-ico');
      const label = btn.querySelector('.theme-label');
      if (ico) ico.textContent = next === 'dark' ? '☾' : '☀';
      if (label) label.textContent = next === 'dark' ? 'Gelap' : 'Terang';
    });
  }

  function applyTheme(next, animate) {
    theme = next === 'dark' ? 'dark' : 'light';
    if (animate && !reduceMotion) {
      document.documentElement.classList.add('theme-anim');
      setTimeout(() => document.documentElement.classList.remove('theme-anim'), 260);
    }
    document.documentElement.dataset.theme = theme;
    snowColor = readSnowColor();
    snowBoost = theme === 'dark' ? 1.5 : 1;
    paintThemeButtons();
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch (err) {
      /* tanpa penyimpanan tema tetap berlaku sampai halaman dimuat ulang */
    }
  }

  $$('.js-theme-toggle').forEach((btn) => {
    btn.addEventListener('click', () => applyTheme(theme === 'dark' ? 'light' : 'dark', true));
  });

  // Selama owner belum memilih manual, ikuti pengaturan OS.
  if (darkMedia.addEventListener) {
    darkMedia.addEventListener('change', (e) => {
      if (!storedTheme()) applyTheme(e.matches ? 'dark' : 'light', true);
    });
  }
  paintThemeButtons();

  /* ---------------- salju ---------------- */
  const canvas = $('#snow');
  const ctx = canvas.getContext('2d');
  let flakes = [], vw = 0, vh = 0, last = 0, running = true;

  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    vw = window.innerWidth;
    vh = window.innerHeight;
    canvas.width = Math.floor(vw * dpr);
    canvas.height = Math.floor(vh * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    seed();
  }

  function seed() {
    const count = Math.round(Math.min(68, Math.max(24, (vw * vh) / 26000)));
    flakes = Array.from({ length: count }, () => {
      const r = 0.6 + Math.random() * 2.0;
      return {
        x: Math.random() * vw,
        y: Math.random() * vh,
        r,
        vy: 7 + Math.random() * 17,
        amp: 5 + Math.random() * 14,
        phase: Math.random() * Math.PI * 2,
        spin: 0.18 + Math.random() * 0.5,
        alpha: 0.09 + Math.random() * 0.19,
        star: r > 1.75 && Math.random() < 0.45,
      };
    });
  }

  function drawFlake(f) {
    ctx.globalAlpha = Math.min(0.42, f.alpha * snowBoost);
    ctx.strokeStyle = snowColor;
    ctx.fillStyle = snowColor;
    if (!f.star) {
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    ctx.lineWidth = 0.7;
    const a = f.phase;
    ctx.beginPath();
    for (let i = 0; i < 3; i++) {
      const ang = a + (i * Math.PI) / 3;
      ctx.moveTo(f.x - Math.cos(ang) * f.r * 1.9, f.y - Math.sin(ang) * f.r * 1.9);
      ctx.lineTo(f.x + Math.cos(ang) * f.r * 1.9, f.y + Math.sin(ang) * f.r * 1.9);
    }
    ctx.stroke();
  }

  function tick(now) {
    if (!running) return;
    const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    ctx.clearRect(0, 0, vw, vh);
    for (const f of flakes) {
      f.phase += f.spin * dt;
      f.y += f.vy * dt;
      f.x += Math.sin(f.phase) * f.amp * dt;
      if (f.y - f.r > vh) { f.y = -f.r * 2; f.x = Math.random() * vw; }
      if (f.x < -20) f.x = vw + 10;
      else if (f.x > vw + 20) f.x = -10;
      drawFlake(f);
    }
    ctx.globalAlpha = 1;
    requestAnimationFrame(tick);
  }

  if (reduceMotion) {
    canvas.remove();
  } else {
    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { running = false; return; }
      running = true; last = performance.now(); requestAnimationFrame(tick);
    });
    resize();
    requestAnimationFrame((t) => { last = t; tick(t); });
  }

  /* ---------------- tombol magnetik ---------------- */
  function magnetize(el) {
    const MAX = 6, PULL = 0.26;
    const clamp = (v) => Math.max(-MAX, Math.min(MAX, v));
    el.addEventListener('pointermove', (e) => {
      if (reduceMotion || el.disabled) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', clamp((e.clientX - (r.left + r.width / 2)) * PULL).toFixed(2) + 'px');
      el.style.setProperty('--my', clamp((e.clientY - (r.top + r.height / 2)) * PULL).toFixed(2) + 'px');
    });
    const release = () => { el.style.setProperty('--mx', '0px'); el.style.setProperty('--my', '0px'); };
    el.addEventListener('pointerleave', release);
    el.addEventListener('blur', release);
  }
  $$('[data-magnetic]').forEach(magnetize);

  /* ---------------- util ---------------- */
  function toast(message, bad = false) {
    const box = $('#toasts');
    const el = document.createElement('div');
    el.className = 'toast' + (bad ? ' bad' : '');
    el.textContent = message;
    box.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 320); }, 3600);
  }

  function fmtUptime(seconds) {
    if (seconds == null) return '—';
    const d = Math.floor(seconds / 86400), h = Math.floor((seconds % 86400) / 3600), m = Math.floor((seconds % 3600) / 60);
    if (d) return `${d} hari ${h} jam`;
    if (h) return `${h} jam ${m} mnt`;
    return `${m} mnt ${seconds % 60} dtk`;
  }

  function fmtBytes(n) {
    if (!n) return '0 B';
    return n > 1048576 ? (n / 1048576).toFixed(2) + ' MB' : (n / 1024).toFixed(0) + ' KB';
  }

  function fmtTime(ts) {
    return new Date(ts * 1000).toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  async function api(path, opts = {}) {
    const headers = {};
    if (opts.body) headers['Content-Type'] = 'application/json';
    const stored = sessionStorage.getItem('sk_token');
    if (stored) headers.Authorization = 'Bearer ' + stored;

    const res = await fetch(path, { credentials: 'same-origin', ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
    if (res.status === 401 && path !== '/api/login') { showGate(); throw new Error('Sesi dashboard berakhir.'); }

    const type = res.headers.get('content-type') || '';
    if (!type.includes('json')) {
      const text = await res.text();
      if (!res.ok) throw new Error(text.slice(0, 300) || `HTTP ${res.status}`);
      return { text };
    }

    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.errors = data.errors;
      throw err;
    }
    return data;
  }

  /* ---------------- auth ---------------- */
  function showGate() {
    $('#gate').hidden = false;
    $('#shell').hidden = true;
    $('#gate-token').focus();
  }

  function showShell() {
    $('#gate').hidden = true;
    $('#shell').hidden = false;
    route();
    refreshStatus();
  }

  $('#gate-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = $('#gate-error');
    err.hidden = true;
    try {
      const token = $('#gate-token').value.trim();
      await api('/api/login', { method: 'POST', body: { token } });
      sessionStorage.setItem('sk_token', token);
      $('#gate-token').value = '';
      showShell();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });

  $('#btn-logout').addEventListener('click', async () => {
    try { await api('/api/logout', { method: 'POST' }); } catch { /* abaikan */ }
    sessionStorage.removeItem('sk_token');
    showGate();
  });

  /* ---------------- router ---------------- */
  const TITLES = {
    ringkasan: ['Ringkasan', 'Kondisi bot dan kamus saat ini.'],
    kamus: ['Kamus', 'Cari, telusuri, dan kurasi isi kamus lokal.'],
    tambah: ['Tambah Kata', 'Masukkan kata baru ke kamus, satu per satu atau massal.'],
    penalaan: ['Penalaan', 'Atur perilaku bot. Perubahan langsung aktif tanpa restart.'],
    channel: ['Channel Pribadi', 'Kelola channel privat yang dibuat user.'],
    log: ['Log & Aktivitas', 'Jejak kejadian bot dan dashboard.'],
  };
  const LOADERS = {
    ringkasan: loadOverview,
    kamus: loadWords,
    tambah: () => $('#a-single').focus(),
    penalaan: loadSettings,
    channel: loadChannels,
    log: loadLog,
  };

  function currentView() {
    const name = (location.hash || '#/ringkasan').replace('#/', '');
    return TITLES[name] ? name : 'ringkasan';
  }

  function route() {
    const view = currentView();
    $('#page-title').textContent = TITLES[view][0];
    $('#page-sub').textContent = TITLES[view][1];
    $$('.view').forEach((s) => { s.hidden = s.dataset.view !== view; });
    $$('#nav a').forEach((a) => a.classList.toggle('active', a.dataset.view === view));
    LOADERS[view]();
  }

  window.addEventListener('hashchange', route);
  $$('[data-goto]').forEach((b) => b.addEventListener('click', () => { location.hash = b.dataset.goto; }));

  /* ---------------- ringkasan ---------------- */
  function tile(label, value, sub) {
    const el = document.createElement('div');
    el.className = 'tile';
    const s = document.createElement('span'); s.textContent = label;
    const b = document.createElement('b'); b.textContent = value;
    el.append(s, b);
    if (sub) { const m = document.createElement('small'); m.textContent = sub; el.appendChild(m); }
    return el;
  }

  function feedItem(item) {
    const li = document.createElement('li');
    const t = document.createElement('time'); t.textContent = fmtTime(item.at);
    const k = document.createElement('span'); k.className = 'kind ' + item.kind; k.textContent = item.kind;
    const d = document.createElement('div'); d.textContent = item.detail;
    li.append(t, k, d);
    return li;
  }

  function renderFeed(target, items) {
    target.replaceChildren();
    if (!items.length) {
      const li = document.createElement('li');
      li.className = 'empty';
      li.textContent = 'Belum ada aktivitas.';
      target.appendChild(li);
      return;
    }
    items.forEach((i) => target.appendChild(feedItem(i)));
  }

  async function refreshStatus() {
    try {
      const data = await api('/api/overview');
      const bot = data.bot, dict = data.dictionary;
      const dot = $('#rail-dot');
      dot.className = 'dot ' + (bot.ready ? 'on' : 'off');
      $('#rail-status').textContent = bot.ready ? (bot.name || 'bot siap') : 'bot belum siap';
      $('#rail-count').textContent = `${dict.active.toLocaleString('id-ID')} kata aktif`;
      const pill = $('#pill-bot');
      pill.className = 'pill ' + (bot.ready ? 'on' : 'off');
      pill.textContent = bot.ready ? `${bot.prefix}prefix · ${bot.latency_ms ?? '—'} ms` : 'terputus';
      return data;
    } catch (ex) {
      $('#rail-dot').className = 'dot off';
      $('#rail-status').textContent = 'tidak terhubung';
      return null;
    }
  }

  async function loadOverview() {
    const data = (await refreshStatus()) || await api('/api/overview');
    const { bot, dictionary } = data;
    const box = $('#tiles');
    box.replaceChildren(
      tile('Kata aktif', dictionary.active.toLocaleString('id-ID'), `engine ${dictionary.engine}`),
      tile('Entri non-standar', dictionary.extras.toLocaleString('id-ID'), 'ikut tersimpan di file'),
      tile('Latency', bot.latency_ms != null ? bot.latency_ms + ' ms' : '—', 'gateway Discord'),
      tile('Uptime', fmtUptime(bot.uptime_s), 'sejak bot dimulai'),
      tile('Server', String(bot.guilds.length), 'tempat bot berada'),
      tile('Ukuran kamus', fmtBytes(dictionary.file_bytes), dictionary.file),
    );

    const guilds = $('#guild-list');
    guilds.replaceChildren();
    if (!bot.guilds.length) {
      const li = document.createElement('li'); li.className = 'empty'; li.textContent = 'Bot belum masuk server.';
      guilds.appendChild(li);
    }
    bot.guilds.forEach((g) => {
      const li = document.createElement('li');
      const b = document.createElement('b'); b.textContent = g.name;
      const s = document.createElement('small'); s.textContent = `${g.members.toLocaleString('id-ID')} anggota · ID ${g.id}`;
      li.append(b, s);
      guilds.appendChild(li);
    });

    renderFeed($('#feed'), data.activity);
  }

  $('#btn-reload').addEventListener('click', async () => {
    const btn = $('#btn-reload');
    btn.disabled = true;
    try {
      const r = await api('/api/dictionary/reload', { method: 'POST' });
      toast(`Kamus dimuat ulang: ${r.count.toLocaleString('id-ID')} kata (${r.ms} ms).`);
      refreshStatus();
      if (!$('.view[data-view="kamus"]').hidden) loadWords();
    } catch (ex) { toast(ex.message, true); }
    finally { btn.disabled = false; }
  });

  /* ---------------- kamus ---------------- */
  const wState = { page: 0, size: 60, pages: 1, total: 0 };

  async function loadWords() {
    const params = new URLSearchParams({
      q: $('#w-q').value.trim().toLowerCase(),
      mode: $('#w-mode').value,
      sort: $('#w-sort').value,
      page: String(wState.page),
      size: String(wState.size),
    });
    let data;
    try { data = await api('/api/words?' + params); }
    catch (ex) { toast(ex.message, true); return; }

    wState.pages = data.pages;
    wState.total = data.total;
    wState.page = data.page;

    const list = $('#w-list');
    list.replaceChildren();
    const offset = data.page * data.size;
    data.items.forEach((word, i) => {
      const cell = document.createElement('label');
      cell.className = 'wordcell';
      const cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = word;
      cb.addEventListener('change', updateDeleteBtn);
      const idx = document.createElement('i'); idx.textContent = String(offset + i + 1).padStart(3, '0');
      const span = document.createElement('span'); span.textContent = word; span.title = word;
      cell.append(cb, idx, span);
      list.appendChild(cell);
    });
    if (!data.items.length) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = 'Tidak ada kata yang cocok.';
      list.appendChild(p);
    }

    $('#w-summary').textContent = `${data.total.toLocaleString('id-ID')} kata cocok · halaman ${data.page + 1} dari ${data.pages}`;
    $('#w-pager').textContent = `${data.page + 1} / ${data.pages}`;
    $('#w-prev').disabled = data.page <= 0;
    $('#w-next').disabled = data.page >= data.pages - 1;
    updateDeleteBtn();
  }

  function updateDeleteBtn() {
    $('#w-delete').disabled = $$('#w-list input:checked').length === 0;
  }

  function searchFromStart() { wState.page = 0; loadWords(); }
  $('#w-search').addEventListener('click', searchFromStart);
  $('#w-q').addEventListener('keydown', (e) => { if (e.key === 'Enter') searchFromStart(); });
  $('#w-mode').addEventListener('change', searchFromStart);
  $('#w-sort').addEventListener('change', searchFromStart);
  $('#w-prev').addEventListener('click', () => { if (wState.page > 0) { wState.page--; loadWords(); } });
  $('#w-next').addEventListener('click', () => { if (wState.page < wState.pages - 1) { wState.page++; loadWords(); } });

  $('#w-delete').addEventListener('click', async () => {
    const picked = $$('#w-list input:checked').map((i) => i.value);
    if (!picked.length) return;
    if (!confirm(`Hapus ${picked.length} kata dari kamus?\n\n${picked.slice(0, 12).join(', ')}${picked.length > 12 ? ', …' : ''}`)) return;
    try {
      const r = await api('/api/words', { method: 'POST', body: { remove: picked } });
      toast(`${r.removed.length} kata dihapus${r.missing.length ? `, ${r.missing.length} tidak ditemukan` : ''}.`);
      refreshStatus();
      loadWords();
    } catch (ex) { toast(ex.message, true); }
  });

  $('#c-check').addEventListener('click', async () => {
    const word = $('#c-word').value.trim().toLowerCase();
    const out = $('#c-result');
    out.className = 'result';
    if (!/^[a-z]+$/.test(word)) { out.textContent = 'Masukkan satu kata dengan huruf a–z.'; out.classList.add('bad'); return; }
    out.textContent = 'Memeriksa…';
    try {
      const r = await api('/api/words/check', { method: 'POST', body: { word } });
      const apiText = r.api === true ? 'ADA' : r.api === false ? 'TIDAK ADA' : 'gagal / dimatikan';
      out.textContent = `${r.word} — kamus lokal: ${r.local ? 'ADA' : 'TIDAK ADA'} · API: ${apiText}`;
      out.className = 'result ' + (r.local ? 'ok' : 'bad');
    } catch (ex) { out.textContent = ex.message; out.className = 'result bad'; }
  });
  $('#c-word').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#c-check').click(); });

  /* ---------------- tambah kata ---------------- */
  let pendingFresh = [];

  function countBulk() {
    const parts = $('#a-bulk').value.split(/[\s,;]+/).filter(Boolean);
    $('#a-count').textContent = `${parts.length.toLocaleString('id-ID')} kata terdeteksi`;
  }
  $('#a-bulk').addEventListener('input', () => { countBulk(); pendingFresh = []; $('#a-commit').disabled = true; $('#a-preview-box').hidden = true; });

  async function addSingle() {
    const input = $('#a-single');
    const out = $('#a-single-result');
    const word = input.value.trim().toLowerCase();
    out.className = 'result';
    if (!word) return;
    try {
      const r = await api('/api/words', { method: 'POST', body: { add: [word] } });
      if (r.added.length) { out.textContent = `${word} ditambahkan. Total aktif ${r.total.toLocaleString('id-ID')} kata.`; out.classList.add('ok'); input.value = ''; }
      else if (r.duplicates.length) { out.textContent = `${word} sudah ada di kamus.`; out.classList.add('bad'); }
      else { out.textContent = 'Kata ditolak: hanya huruf a–z, satu kata saja.'; out.classList.add('bad'); }
      refreshStatus();
    } catch (ex) { out.textContent = ex.message; out.className = 'result bad'; }
    input.focus();
  }
  $('#a-single-btn').addEventListener('click', addSingle);
  $('#a-single').addEventListener('keydown', (e) => { if (e.key === 'Enter') addSingle(); });

  function fillChips(target, items, bad) {
    target.replaceChildren();
    items.slice(0, 400).forEach((w) => {
      const s = document.createElement('span');
      s.className = 'chip' + (bad ? ' bad' : '');
      s.textContent = w;
      target.appendChild(s);
    });
    if (items.length > 400) {
      const s = document.createElement('span');
      s.className = 'chip';
      s.textContent = `+${items.length - 400} lainnya`;
      target.appendChild(s);
    }
  }

  $('#a-preview').addEventListener('click', async () => {
    const text = $('#a-bulk').value;
    if (!text.trim()) { toast('Tempel daftar kata dulu.', true); return; }
    const btn = $('#a-preview');
    btn.disabled = true;
    try {
      const r = await api('/api/words/preview', { method: 'POST', body: { text } });
      pendingFresh = r.fresh;
      $('#a-preview-box').hidden = false;
      $('#p-fresh').textContent = `${r.fresh.length.toLocaleString('id-ID')} baru`;
      $('#p-dup').textContent = `${r.duplicates.length.toLocaleString('id-ID')} duplikat`;
      $('#p-bad').textContent = `${r.invalid.length.toLocaleString('id-ID')} tidak valid`;
      fillChips($('#p-fresh-list'), r.fresh, false);
      $('#p-fresh-box').hidden = !r.fresh.length;
      fillChips($('#p-dup-list'), r.duplicates, false);
      $('#p-dup-box').hidden = !r.duplicates.length;
      fillChips($('#p-bad-list'), r.invalid, true);
      $('#p-bad-box').hidden = !r.invalid.length;
      $('#a-commit').disabled = !r.fresh.length;
      $('#a-commit').textContent = r.fresh.length ? `Simpan ${r.fresh.length.toLocaleString('id-ID')} kata` : 'Simpan ke kamus';
    } catch (ex) { toast(ex.message, true); }
    finally { btn.disabled = false; }
  });

  $('#a-commit').addEventListener('click', async () => {
    if (!pendingFresh.length) return;
    const btn = $('#a-commit');
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Menyimpan…';
    try {
      const r = await api('/api/words', { method: 'POST', body: { add: pendingFresh } });
      const skipped = r.rejected && r.rejected.length ? ` (${r.rejected.length} ditolak)` : '';
      toast(`${r.added.length.toLocaleString('id-ID')} kata disimpan dalam ${r.ms} ms${skipped}. Total ${r.total.toLocaleString('id-ID')}.`);
      $('#a-bulk').value = '';
      countBulk();
      pendingFresh = [];
      $('#a-preview-box').hidden = true;
      btn.textContent = 'Simpan ke kamus';
      refreshStatus();
    } catch (ex) {
      toast(ex.message, true);
      btn.textContent = label;
      btn.disabled = false;
    }
  });

  $('#d-commit').addEventListener('click', async () => {
    const words = $('#d-bulk').value.split(/[\s,;]+/).map((w) => w.trim().toLowerCase()).filter(Boolean);
    if (!words.length) { toast('Tulis kata yang mau dihapus.', true); return; }
    if (!confirm(`Hapus ${words.length} kata dari kamus?\n\n${words.slice(0, 12).join(', ')}${words.length > 12 ? ', …' : ''}`)) return;
    const out = $('#d-result');
    try {
      const r = await api('/api/words', { method: 'POST', body: { remove: words } });
      out.className = 'result ok';
      const skipped = r.rejected && r.rejected.length ? `, ${r.rejected.length} ditolak (bukan a–z)` : '';
      out.textContent = `${r.removed.length} terhapus, ${r.missing.length} tidak ditemukan${skipped}. Total aktif ${r.total.toLocaleString('id-ID')} kata.`;
      $('#d-bulk').value = '';
      refreshStatus();
    } catch (ex) { out.className = 'result bad'; out.textContent = ex.message; }
  });

  /* ---------------- penalaan ---------------- */
  const LETTERS = 'abcdefghijklmnopqrstuvwxyz'.split('');

  const BW_PARAMS = [
    { key: 'brightness', label: 'Brightness', min: 0, max: 200 },
    { key: 'contrast', label: 'Contrast', min: 0, max: 300 },
    { key: 'grain', label: 'Grain', min: 0, max: 100 },
    { key: 'sharpness', label: 'Sharpness', min: 0, max: 300 },
  ];

  function buildBwRanges(ranges) {
    const box = $('#bw-random-ranges');
    if (!box) return;
    box.replaceChildren();
    BW_PARAMS.forEach((p) => {
      const cur = Array.isArray(ranges && ranges[p.key]) ? ranges[p.key] : null;
      const row = document.createElement('label');
      row.className = 'range-row';
      const name = document.createElement('span');
      name.className = 'range-name';
      name.textContent = p.label;
      const lo = document.createElement('input');
      lo.type = 'number'; lo.min = String(p.min); lo.max = String(p.max); lo.step = '1';
      lo.dataset.bwRange = p.key; lo.dataset.bwBound = 'min'; lo.placeholder = 'min';
      lo.value = cur ? String(cur[0]) : '';
      const hi = document.createElement('input');
      hi.type = 'number'; hi.min = String(p.min); hi.max = String(p.max); hi.step = '1';
      hi.dataset.bwRange = p.key; hi.dataset.bwBound = 'max'; hi.placeholder = 'max';
      hi.value = cur ? String(cur[1]) : '';
      row.append(name, lo, hi);
      box.appendChild(row);
    });
  }

  function buildWeights(weights) {
    const box = $('#weights');
    box.replaceChildren();
    LETTERS.forEach((letter) => {
      const label = document.createElement('label');
      const wrap = document.createElement('span');
      wrap.className = 'letter';
      const b = document.createElement('b'); b.textContent = letter;
      const input = document.createElement('input');
      input.type = 'number'; input.min = '0'; input.max = '999'; input.step = '1';
      input.dataset.letter = letter;
      input.value = letter in weights ? String(weights[letter]) : '';
      input.placeholder = '0';
      wrap.append(b, input);
      const cap = document.createElement('span');
      cap.textContent = `akhiran ${letter}`;
      label.append(wrap, cap);
      box.appendChild(label);
    });
  }

  function fillSettings(s) {
    const f = $('#settings-form');
    f.page_size.value = s.page_size;
    f.default_mode.value = s.default_mode;
    f.default_sort.value = s.default_sort;
    f.min_query_length.value = s.min_query_length;
    f.command_prefix.value = s.command_prefix;
    f.auto_panel_on_ready.checked = s.auto_panel_on_ready;
    f.api_validation.checked = s.api_validation;
    f.api_url.value = s.api_url;
    f.panel_title.value = s.embed.panel_title;
    f.panel_description.value = s.embed.panel_description;
    f.result_title.value = s.embed.result_title;
    f.empty_hint.value = s.embed.empty_hint;
    f.footer_credit.value = s.embed.footer_credit;
    f.panel_color.value = s.embed.panel_color;
    f.result_color.value = s.embed.result_color;
    f.empty_color.value = s.embed.empty_color;
    f.dash_host.value = s.dashboard.host;
    f.dash_port.value = s.dashboard.port;
    const conv = s.converter || {};
    f.conv_enabled.checked = conv.enabled !== false;
    f.conv_max_mb.value = conv.max_mb ?? 10;
    f.conv_quality.value = conv.quality ?? 90;
    const bw = s.bw_studio || {};
    f.bw_enabled.checked = bw.enabled !== false;
    f.bw_auto_detect.checked = bw.auto_detect !== false;
    f.bw_max_mb.value = bw.max_mb ?? 8;
    f.bw_max_mp.value = bw.max_megapixels ?? 20;
    const dp = bw.default_params || {};
    f.bw_def_brightness.value = dp.brightness ?? 105;
    f.bw_def_contrast.value = dp.contrast ?? 125;
    f.bw_def_grain.value = dp.grain ?? 35;
    f.bw_def_sharpness.value = dp.sharpness ?? 120;
    buildBwRanges(bw.random_ranges || {});
    buildWeights(s.difficulty_weights);
  }

  async function loadSettings() {
    try { fillSettings((await api('/api/settings')).settings); }
    catch (ex) { toast(ex.message, true); }
  }

  function collectSettings() {
    const f = $('#settings-form');
    const weights = {};
    $$('#weights input[data-letter]').forEach((input) => {
      if (input.value.trim() !== '') weights[input.dataset.letter] = parseInt(input.value, 10) || 0;
    });
    const bwRanges = {};
    BW_PARAMS.forEach((p) => {
      const lo = $(`#bw-random-ranges input[data-bw-range="${p.key}"][data-bw-bound="min"]`);
      const hi = $(`#bw-random-ranges input[data-bw-range="${p.key}"][data-bw-bound="max"]`);
      bwRanges[p.key] = [parseInt(lo.value, 10), parseInt(hi.value, 10)];
    });
    return {
      page_size: parseInt(f.page_size.value, 10),
      default_mode: f.default_mode.value,
      default_sort: f.default_sort.value,
      min_query_length: parseInt(f.min_query_length.value, 10),
      command_prefix: f.command_prefix.value.trim(),
      auto_panel_on_ready: f.auto_panel_on_ready.checked,
      api_validation: f.api_validation.checked,
      api_url: f.api_url.value.trim(),
      difficulty_weights: weights,
      embed: {
        panel_title: f.panel_title.value,
        panel_description: f.panel_description.value,
        result_title: f.result_title.value,
        empty_hint: f.empty_hint.value,
        footer_credit: f.footer_credit.value,
        panel_color: f.panel_color.value,
        result_color: f.result_color.value,
        empty_color: f.empty_color.value,
      },
      dashboard: { host: f.dash_host.value.trim(), port: parseInt(f.dash_port.value, 10) },
      converter: {
        enabled: f.conv_enabled.checked,
        max_mb: parseInt(f.conv_max_mb.value, 10),
        quality: parseInt(f.conv_quality.value, 10),
      },
      bw_studio: {
        enabled: f.bw_enabled.checked,
        auto_detect: f.bw_auto_detect.checked,
        max_mb: parseInt(f.bw_max_mb.value, 10),
        max_megapixels: parseInt(f.bw_max_mp.value, 10),
        default_params: {
          brightness: parseInt(f.bw_def_brightness.value, 10),
          contrast: parseInt(f.bw_def_contrast.value, 10),
          grain: parseInt(f.bw_def_grain.value, 10),
          sharpness: parseInt(f.bw_def_sharpness.value, 10),
        },
        random_ranges: bwRanges,
      },
    };
  }

  $('#settings-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const note = $('#s-note');
    try {
      const r = await api('/api/settings', { method: 'PUT', body: collectSettings() });
      fillSettings(r.settings);
      note.textContent = 'Tersimpan — perubahan sudah aktif di bot.';
      note.style.color = 'var(--accent-text)';
      toast('Setting bot disimpan.');
      refreshStatus();
    } catch (ex) {
      const detail = ex.errors && ex.errors.length ? ex.errors.join(' ') : ex.message;
      note.textContent = detail;
      note.style.color = 'var(--danger-text)';
      toast(detail, true);
    }
  });

  $('#s-reset').addEventListener('click', async () => {
    if (!confirm('Kembalikan semua setting ke bawaan?')) return;
    try {
      const r = await api('/api/settings/reset', { method: 'POST' });
      fillSettings(r.settings);
      toast('Setting dikembalikan ke bawaan.');
      refreshStatus();
    } catch (ex) { toast(ex.message, true); }
  });

  /* ---------------- channel ---------------- */
  async function loadChannels() {
    const body = $('#ch-body');
    try {
      const { channels } = await api('/api/channels');
      body.replaceChildren();
      if (!channels.length) {
        body.innerHTML = '<tr><td colspan="5" class="empty">Belum ada channel pribadi.</td></tr>';
        return;
      }
      channels.forEach((c) => {
        const tr = document.createElement('tr');
        const cells = [
          { text: c.user_name || '(tidak ter-cache)' },
          { text: String(c.user_id), cls: 'mono' },
          { text: c.channel_name ? '#' + c.channel_name : '(tidak ter-cache)', cls: 'mono' },
          { text: c.alive ? 'aktif' : 'sudah hilang' },
        ];
        cells.forEach((cell) => {
          const td = document.createElement('td');
          td.textContent = cell.text;
          if (cell.cls) td.className = cell.cls;
          tr.appendChild(td);
        });
        const td = document.createElement('td');
        const btn = document.createElement('button');
        btn.className = 'btn btn-danger btn-sm';
        btn.textContent = 'Hapus';
        btn.addEventListener('click', async () => {
          if (!confirm(`Hapus channel pribadi milik ${c.user_name || c.user_id}?`)) return;
          btn.disabled = true;
          try {
            const r = await api('/api/channels/delete', { method: 'POST', body: { user_id: c.user_id } });
            toast(r.message, !r.ok);
            loadChannels();
          } catch (ex) { toast(ex.message, true); btn.disabled = false; }
        });
        td.appendChild(btn);
        tr.appendChild(td);
        body.appendChild(tr);
      });
    } catch (ex) {
      body.replaceChildren();
      const tr = document.createElement('tr');
      const td = document.createElement('td');
      td.colSpan = 5; td.className = 'empty'; td.textContent = ex.message;
      tr.appendChild(td); body.appendChild(tr);
    }
  }

  /* ---------------- log ---------------- */
  let logTimer = null;

  async function loadLog() {
    renderFeed($('#log-feed'), (await api('/api/activity?limit=80')).activity);
    try {
      $('#log-body').textContent = (await api('/api/log?lines=250')).text.trim() || '(bot.log masih kosong)';
    } catch (ex) { $('#log-body').textContent = ex.message; }
    $('#log-body').scrollTop = $('#log-body').scrollHeight;
  }

  $('#log-refresh').addEventListener('click', loadLog);
  $('#log-auto').addEventListener('change', (e) => {
    clearInterval(logTimer);
    logTimer = e.target.checked ? setInterval(loadLog, 4000) : null;
  });

  /* ---------------- boot ---------------- */
  countBulk();
  api('/api/session')
    .then((r) => (r.authenticated ? showShell() : showGate()))
    .catch(() => showGate());
})();
