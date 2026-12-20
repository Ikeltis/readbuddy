// 书搭子阅读页交互：难度筛选、中文显示模式、底色、字号、目录、正文与边注联动、点词弹窗、阅读进度。
// 数据：window.RB_CH（本章词条与专名，书名页没有）、window.RB_DICT（本书小词典）。
(() => {
  'use strict';
  const D = window.RB_CH || null;
  const DICT = window.RB_DICT || {};
  const LV = {2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'};
  const root = document.documentElement;
  const book = root.dataset.book || 'book';
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const get = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } };
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const set = (k, v) => { try { localStorage.setItem(k, v); } catch { /* 隐私模式等无法存储时忽略 */ } };

  // ---- 外观设置（全局，所有书共用）----
  function setSeg(group, v) {
    $$(`.seg[data-group="${group}"] button`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === v)));
    if (group === 'zh') { root.dataset.zh = v; $$('.zh.shown').forEach(e => e.classList.remove('shown')); }
    else root.dataset.theme = v;
    set(`rb.${group}`, v);
  }
  $$('.seg[data-group] button').forEach(b => b.addEventListener('click', () => setSeg(b.parentElement.dataset.group, b.dataset.v)));
  const pick = (k, ok, d) => { const v = get(k, d); return ok.includes(v) ? v : d; };
  setSeg('zh', pick('rb.zh', ['on', 'blur', 'off'], 'on'));
  setSeg('theme', pick('rb.theme', ['paper', 'white', 'night'], 'paper'));

  let fs = +get('rb.fs', 19);
  if (!(fs >= 15 && fs <= 26)) fs = 19;
  const setFs = v => { fs = Math.min(26, Math.max(15, v)); root.style.setProperty('--fs', fs + 'px'); set('rb.fs', fs); };
  setFs(fs);
  $('#fsDown')?.addEventListener('click', () => setFs(fs - 1));
  $('#fsUp')?.addEventListener('click', () => setFs(fs + 1));

  // ---- 难度 ----
  const level = $('#level');
  function applyLevel(t) {
    $$('.v[data-lv], .note[data-lv], .vocab tr[data-lv]').forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
    const c = $('#vcount');
    if (c) c.textContent = `（${$$('.vocab tr[data-lv]:not(.off)').length} 条）`;
  }
  if (level) {
    const lv = get('rb.level', level.value);
    if ([...level.options].some(o => o.value === lv)) level.value = lv;
    level.addEventListener('change', () => { set('rb.level', level.value); applyLevel(+level.value); });
    applyLevel(+level.value);
  }

  // ---- 目录抽屉 ----
  const toc = $('#toc');
  $('#tocBtn')?.addEventListener('click', e => { e.stopPropagation(); toc?.classList.toggle('open'); });

  // ---- 正文 ↔ 边注联动 ----
  const hot = (id, on) => $$(`[data-n="${id}"]`).forEach(e => e.classList.toggle('hot', on));
  document.addEventListener('mouseover', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, true); });
  document.addEventListener('mouseout', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, false); });

  // ---- 点词弹窗 ----
  const pop = $('#pop');
  function showPop(anchor, html) {
    pop.innerHTML = html;
    pop.classList.add('show');
    const r = anchor.getBoundingClientRect();
    const pw = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(scrollX + r.left, scrollX + innerWidth - pw - 8)) + 'px';
    pop.style.top = (scrollY + r.bottom + 6) + 'px';
  }
  const hidePop = () => pop?.classList.remove('show');
  function noteHtml(n, off) {
    const tags = `<span class="tag">${LV[n.lv] || ''}</span>` + (n.key ? '<span class="tag k">重点</span>' : '')
      + (n.rare ? '<span class="tag">熟词僻义</span>' : '');
    return `<div class="hw" lang="en">${esc(n.hw)}${tags}</div><div>${n.pos ? `<i>${esc(n.pos)}</i> ` : ''}${esc(n.gl)}</div>`
      + (n.key && n.us ? `<div class="src">${esc(n.us)}</div>` : '')
      + `<div class="src">${off ? '低于当前难度 · 仍可查看' : '语境释义'}</div>`;
  }
  function wordHtml(w) {
    const raw = w.textContent;
    const low = raw.toLowerCase();
    const bare = low.replace(/['’]s$/, '');
    const key = w.dataset.l || (has(DICT, low) ? low : bare);
    const d = has(DICT, key) ? DICT[key] : null;
    return d
      ? `<div class="hw" lang="en">${esc(key)}<span class="ph">${esc(d[0])}</span></div><div>${esc(d[1])}</div><div class="src">词典 · ECDICT</div>`
      : `<div class="hw" lang="en">${esc(raw)}</div><div class="src">词典里没有这个词</div>`;
  }
  document.addEventListener('click', e => {
    const t = e.target;
    if (toc && !t.closest('#toc') && !t.closest('#tocBtn')) toc.classList.remove('open');
    const zh = t.closest('.zh');
    if (zh && root.dataset.zh === 'blur') { zh.classList.toggle('shown'); return; }
    const back = t.closest('.back');
    if (back) {
      e.preventDefault();
      const row = document.getElementById(back.getAttribute('href').slice(1));
      if (row) {
        row.scrollIntoView({behavior: 'smooth', block: 'center'});
        row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
      }
      return;
    }
    if (!D || !pop) return;
    const v = t.closest('.v'), p = t.closest('.pn'), w = t.closest('.w');
    if (v) { const n = has(D.notes, v.dataset.n) ? D.notes[v.dataset.n] : null; if (n) showPop(v, noteHtml(n, v.classList.contains('off'))); return; }
    if (p) {
      const n = has(D.names, p.dataset.p) ? D.names[p.dataset.p] : null;
      if (n) showPop(p, `<div class="hw" lang="en">${esc(p.textContent)}</div><div><b>${esc(n[0])}</b>${n[1] ? '　' + esc(n[1]) : ''}</div><div class="src">专有名词 · 全书统一译名</div>`);
      return;
    }
    if (w) { showPop(w, wordHtml(w)); return; }
    if (!t.closest('.pop')) hidePop();
  });
  addEventListener('scroll', hidePop, {passive: true});
  addEventListener('keydown', e => { if (e.key === 'Escape') { hidePop(); toc?.classList.remove('open'); } });

  // ---- 阅读进度（按书记）----
  const posKey = `rb.${book}.pos`;
  const rows = $$('.row[id]');
  if (D && rows.length) {
    let timer = 0;
    addEventListener('scroll', () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const r = rows.find(x => x.getBoundingClientRect().bottom > 80);
        if (r) set(posKey, JSON.stringify({ch: D.chapter, p: r.id}));
      }, 300);
    }, {passive: true});
    if (!location.hash) {
      try {
        const pos = JSON.parse(get(posKey, 'null'));
        if (pos && pos.ch === D.chapter) document.getElementById(pos.p)?.scrollIntoView({block: 'start'});
      } catch { /* 进度数据坏了就从头读 */ }
    }
  }
  const resume = $('#resume');
  if (resume) {
    try {
      const pos = JSON.parse(get(posKey, 'null'));
      if (pos) { resume.href = `${pos.ch}.html#${pos.p}`; resume.hidden = false; }
    } catch { /* 没有进度 */ }
  }
})();
