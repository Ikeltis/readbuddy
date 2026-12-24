// 书搭子阅读页交互：难度筛选、中文显示模式、底色、字号、目录、正文与边注联动、点词弹窗、长难句解析、阅读进度。
// 数据：window.RB_CH（本章词条、专名、脚注，书名页没有）、window.RB_DICT（本书小词典）。
(() => {
  'use strict';
  const D = window.RB_CH || null;
  const DICT = window.RB_DICT || {};
  const LV = {0: '基础', 1: '高考', 2: '四级', 3: '六级', 4: '考研', 5: '雅思/托福', 6: 'GRE', 7: '超纲'};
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
    if (group === 'zh') {
      root.dataset.zh = v;
      // 模糊模式下每段译文可用 Tab 聚焦、回车展开；其他模式不占 Tab 位
      $$('.zh').forEach(e => {
        e.classList.remove('shown');
        if (v === 'blur') { e.tabIndex = 0; e.setAttribute('role', 'button'); e.setAttribute('aria-expanded', 'false'); }
        else { e.removeAttribute('tabindex'); e.removeAttribute('role'); e.removeAttribute('aria-expanded'); }
      });
    }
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
    // 短语的 data-lv 已取「短语级别」和「最高子词级别」中较大的；子条目（.part）按自己的级别单独显示或隐藏
    $$('.v[data-lv], .note[data-lv], .part[data-lv], .vocab tr[data-lv], .ls[data-lv], .lslist li[data-lv]')
      .forEach(el => el.classList.toggle('off', +el.dataset.lv < t));
    $$('.ls.off[aria-expanded="true"]').forEach(b => setLs(b, false));      // 按钮被筛掉时收起它的解析
    const c = $('#vcount');
    if (c) c.textContent = `（${$$('.vocab tr[data-lv]:not(.off)').length} 条）`;
  }
  if (level) {
    const lv = get('rb.level', level.value);
    if ([...level.options].some(o => o.value === lv)) level.value = lv;
    level.addEventListener('change', () => { set('rb.level', level.value); applyLevel(+level.value); hidePop(); });
    applyLevel(+level.value);
  }

  // ---- 长难句：句末「析」展开或收起解析面板（面板由服务端生成，这里只切换 hidden）----
  function setLs(b, open) {
    const panel = document.getElementById(b.getAttribute('aria-controls') || '');
    if (!panel) return;
    panel.hidden = !open;
    b.setAttribute('aria-expanded', String(open));
    b.previousElementSibling?.classList.toggle('open', open);         // 句子本身轻微着色
  }

  // ---- 网页模式：「返回书架」只在通过书搭子网页服务打开时显示（file:// 打开下载的 zip 时不显示）----
  if (location.protocol === 'http:' || location.protocol === 'https:') $$('a.shelf').forEach(a => { a.hidden = false; });

  // ---- 目录抽屉 ----
  const toc = $('#toc'), tocBtn = $('#tocBtn');
  function setToc(open, refocus) {
    if (!toc || toc.classList.contains('open') === open) return;
    toc.classList.toggle('open', open);
    tocBtn?.setAttribute('aria-expanded', String(open));
    if (open) (toc.querySelector('a.cur') || toc.querySelector('a:not([hidden])'))?.focus({preventScroll: true});
    else if (refocus) tocBtn?.focus();
  }
  tocBtn?.addEventListener('click', e => { e.stopPropagation(); setToc(!toc?.classList.contains('open')); });

  // ---- 正文 ↔ 边注联动 ----
  const hot = (id, on) => $$(`[data-n="${id}"]`).forEach(e => e.classList.toggle('hot', on));
  document.addEventListener('mouseover', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, true); });
  document.addEventListener('mouseout', e => { const t = e.target.closest('.v, .note'); if (t) hot(t.dataset.n, false); });
  document.addEventListener('focusin', e => { const t = e.target.closest('.v'); if (t) hot(t.dataset.n, true); });
  document.addEventListener('focusout', e => { const t = e.target.closest('.v'); if (t) hot(t.dataset.n, false); });

  // ---- 点词弹窗 ----
  const pop = $('#pop');
  // 朗读模块挂的钩子：popExtra(anchor) 往弹窗末尾追加内容（「从这句读」），onPopHide() 在弹窗关掉时调用
  let popExtra = null, onPopHide = null, autoScrollAt = 0;
  function showPop(anchor, html) {
    pop.innerHTML = html + (popExtra?.(anchor) || '');
    pop.classList.add('show');
    const r = anchor.getBoundingClientRect();
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(scrollX + r.left, scrollX + innerWidth - pw - 8)) + 'px';
    // 下方放不下就翻到词的上方
    const below = r.bottom + 6 + ph <= innerHeight || r.top - 6 - ph < 0;
    pop.style.top = (scrollY + (below ? r.bottom + 6 : r.top - 6 - ph)) + 'px';
  }
  const hidePop = () => {
    if (!pop?.classList.contains('show')) return;
    pop.classList.remove('show');
    onPopHide?.();
  };
  function noteHtml(n, off) {
    const tags = `<span class="tag">${LV[n.lv] || ''}</span>` + (n.key ? '<span class="tag k">重点</span>' : '')
      + (n.rare ? '<span class="tag">熟词僻义</span>' : '');
    // 子条目只列当前难度下可见的（和边注一致）
    const t = level ? +level.value : 0;
    const parts = (n.parts || []).filter(x => x.lv >= t).map(x => `<div class="part"><b lang="en">${esc(x.hw)}</b> `
      + `${x.pos ? `<i>${esc(x.pos)}</i> ` : ''}${esc(x.gl)}<span class="tag">${LV[x.lv] || ''}</span></div>`).join('');
    return `<div class="hw" lang="en">${esc(n.hw)}${tags}</div><div>${n.pos ? `<i>${esc(n.pos)}</i> ` : ''}${esc(n.gl)}</div>`
      + parts
      + (n.key && n.us ? `<div class="src">${esc(n.us)}</div>` : '')
      + `<div class="src">${off ? '低于当前难度 · 仍可查看' : '语境释义'}</div>`;
  }
  // 脚注弹窗：注释的英文原文和中文译文（从注释段落取），加「跳到注释」
  function fnHtml(f) {
    return `<div class="hw">注释 ${esc(f.label)}</div><div class="fn-en" lang="en">${esc(f.en)}</div>`
      + (f.zh ? `<div class="fn-zh">${esc(f.zh)}</div>` : '<div class="src">（注释还没翻译）</div>')
      + `<div class="src"><a class="fnjump" href="${esc(f.href)}">跳到注释</a></div>`;
  }
  function wordHtml(w) {
    const raw = w.textContent;
    const low = raw.toLowerCase();
    const bare = low.replace(/['’]s$/, '');
    const key = w.dataset.l || (has(DICT, low) ? low : bare);
    const d = has(DICT, key) ? DICT[key] : null;
    if (!d) return `<div class="hw" lang="en">${esc(raw)}</div><div class="src">词典里没有这个词</div>`;
    // 释义一行一个词性；data-s = 和这个词在句中词性对得上的那一行，放到最前面，最多显示 3 行
    let lines = String(d[1] ?? '').split('\n');
    const s = +(w.dataset.s || 0);
    if (s > 0 && s < lines.length) lines = [lines[s], ...lines.slice(0, s), ...lines.slice(s + 1)];
    return `<div class="hw" lang="en">${esc(key)}<span class="ph">${esc(d[0])}</span></div>`
      + lines.slice(0, 3).map(x => `<div>${esc(x)}</div>`).join('') + '<div class="src">词典 · ECDICT</div>';
  }
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  // 查词：鼠标和键盘共用；返回 true 表示点中了可查的词
  function lookup(t) {
    if (!D || !pop) return false;
    const v = t.closest('.v'), p = t.closest('.pn'), w = t.closest('.w'), fn = t.closest('.fn[data-f]');
    if (fn) { const f = D.fns && has(D.fns, fn.dataset.f) ? D.fns[fn.dataset.f] : null; if (f) showPop(fn, fnHtml(f)); return true; }
    if (v) { const n = has(D.notes, v.dataset.n) ? D.notes[v.dataset.n] : null; if (n) showPop(v, noteHtml(n, v.classList.contains('off'))); return true; }
    if (p) {
      const n = has(D.names, p.dataset.p) ? D.names[p.dataset.p] : null;
      if (n) showPop(p, `<div class="hw" lang="en">${esc(p.textContent)}</div><div><b>${esc(n[0])}</b>${n[1] ? '　' + esc(n[1]) : ''}</div><div class="src">专有名词 · 全书统一译名</div>`);
      return true;
    }
    if (w) { showPop(w, wordHtml(w)); return true; }
    return false;
  }
  const toggleZh = zh => { zh.classList.toggle('shown'); zh.setAttribute('aria-expanded', String(zh.classList.contains('shown'))); };
  document.addEventListener('click', e => {
    const t = e.target;
    if (toc && !t.closest('#toc') && !t.closest('#tocBtn')) setToc(false);
    const zh = t.closest('.zh');
    if (zh && root.dataset.zh === 'blur') { toggleZh(zh); return; }
    const back = t.closest('.back');
    if (back) {
      e.preventDefault();
      const row = document.getElementById(back.getAttribute('href').slice(1));
      if (row) {
        row.scrollIntoView({behavior: reduceMotion ? 'auto' : 'smooth', block: 'center'});
        row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
      }
      return;
    }
    const ls = t.closest('.ls');
    if (ls) { setLs(ls, ls.getAttribute('aria-expanded') !== 'true'); hidePop(); return; }
    const jump = t.closest('.lsjump');
    if (jump) {                                 // 章末「本章长难句」：跳回原文并展开解析
      e.preventDefault();
      const b = $$('.ls').find(x => x.getAttribute('aria-controls') === jump.dataset.a);
      if (b) {
        setLs(b, true);
        (b.previousElementSibling || b).scrollIntoView({behavior: reduceMotion ? 'auto' : 'smooth', block: 'center'});
        b.focus({preventScroll: true});
      }
      return;
    }
    if (lookup(t)) return;
    if (!t.closest('.pop')) hidePop();
  });
  // 键盘：只让高亮词和专名进 Tab 顺序（每章几十个）；普通词每章上千个，逐个占 Tab 位反而没法用
  if (D) $$('.v, .pn, .fn[data-f]').forEach(el => { el.tabIndex = 0; el.setAttribute('role', 'button'); });
  addEventListener('keydown', e => {
    if (e.key === 'Escape') { hidePop(); setToc(false, toc?.contains(document.activeElement)); return; }
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const t = e.target;
    if (!(t instanceof Element)) return;
    if (t.matches('.zh[tabindex]')) { e.preventDefault(); toggleZh(t); }
    else if (t.matches('.v[tabindex], .pn[tabindex], .fn[tabindex]')) { e.preventDefault(); lookup(t); }
  });
  // 手动滚动关掉弹窗；朗读自动滚动（刚开始的 1.2 秒内）不算
  addEventListener('scroll', () => { if (Date.now() - autoScrollAt > 1200) hidePop(); }, {passive: true});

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
  // ---- 朗读（audio/<章>.js 提供 window.RB_AUDIO = {src, dur, s: [[句子 id, 起始秒, 读完秒, [[词起, 词止, 几成]...]]...]}）----
  // 打开「朗读」进入听读模式：点词照常查词（声音不停）；跳到某句从那里读有三个入口——鼠标移到句子上时左边露出的 ▶、
  // 查词弹窗里的「从这句读」、← → 上一句 / 下一句。当前句铺浅底色、读过的部分深一档跟着声音走，
  // 句子跑出视口时自动滚过去（刚手动滚过、或查词弹窗开着时不抢；弹窗关掉后再跟上）。快捷键：空格 / K 播放暂停，← → 上一句 / 下一句。
  // 一章读完就停在这一章（不自动跳到下一章），播放器里提示「本章读完了」。
  const AU = window.RB_AUDIO || null;
  if (D && AU && typeof AU.src === 'string' && Array.isArray(AU.s)) {
    // 旧的时间表只有 [id, 起始秒]：没有读完秒和逐词进度时，按「到下一句起点」平均推进
    const sents = AU.s.map(([id, t, e, w]) => ({el: document.getElementById(id), t: +t,
      e: typeof e === 'number' ? e : null, w: Array.isArray(w) ? w : []})).filter(x => x.el && x.t >= 0);
    const byId = new Map(sents.map((x, i) => [x.el.id, i]));
    const audio = new Audio();
    audio.preload = 'none';
    audio.src = AU.src;
    const RATES = ['0.75', '0.9', '1', '1.1', '1.25', '1.5'];
    const listenKey = `rb.${book}.audio`;
    const fmt = s => { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
    const ICON = {         // 20×20 线框图标；按钮的意思由 aria-label 给出，图标本身对读屏隐藏
      play: '<path d="M6 3.8v12.4a.8.8 0 0 0 1.2.7l10-6.2a.8.8 0 0 0 0-1.4l-10-6.2A.8.8 0 0 0 6 3.8z"/>',
      pause: '<rect x="5" y="3.5" width="3.6" height="13" rx="1"/><rect x="11.4" y="3.5" width="3.6" height="13" rx="1"/>',
      prev: '<rect x="3.5" y="4" width="2.2" height="12" rx=".8"/><path d="M16.5 4.6v10.8a.7.7 0 0 1-1.1.6L7.6 10.6a.7.7 0 0 1 0-1.2l7.8-5.4a.7.7 0 0 1 1.1.6z"/>',
      next: '<rect x="14.3" y="4" width="2.2" height="12" rx=".8"/><path d="M3.5 4.6v10.8a.7.7 0 0 0 1.1.6l7.8-5.4a.7.7 0 0 0 0-1.2L4.6 4a.7.7 0 0 0-1.1.6z"/>',
      close: '<path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/>',
    };
    const svg = k => `<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">${ICON[k]}</svg>`;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'iconbtn listen';
    btn.id = 'listenBtn';
    btn.textContent = '朗读';
    btn.setAttribute('aria-pressed', 'false');
    btn.setAttribute('aria-controls', 'player');
    btn.title = '听读模式：点词查词，点句子左边的 ▶ 从这句开始读。快捷键：空格 播放/暂停，← → 上一句/下一句';
    $('.bar .sp')?.after(btn);

    const pl = document.createElement('div');
    pl.className = 'player';
    pl.id = 'player';
    pl.hidden = true;
    pl.setAttribute('role', 'region');
    pl.setAttribute('aria-label', '朗读');
    pl.innerHTML = '<div class="pin">'
      + `<button type="button" class="pbtn main" id="plPlay" aria-label="播放" aria-keyshortcuts="Space K">${svg('play')}</button>`
      + `<button type="button" class="pbtn" id="plPrev" aria-label="上一句" aria-keyshortcuts="ArrowLeft">${svg('prev')}</button>`
      + `<button type="button" class="pbtn" id="plNext" aria-label="下一句" aria-keyshortcuts="ArrowRight">${svg('next')}</button>`
      + '<span class="pcount" id="plCount" aria-live="polite"></span>'
      + '<input type="range" id="plSeek" min="0" step="0.1" value="0" aria-label="进度">'
      + '<span class="ptime"><span id="plTime">0:00</span><span id="plDur"></span></span>'
      + `<select id="plRate" aria-label="语速">${RATES.map(r => `<option value="${r}">${r}×</option>`).join('')}</select>`
      + `<button type="button" class="pbtn" id="plClose" aria-label="关闭朗读">${svg('close')}</button>`
      + '</div>';
    document.body.append(pl);
    const plPlay = $('#plPlay'), seek = $('#plSeek'), rate = $('#plRate'), count = $('#plCount');
    const setDur = d => { seek.max = String(d || 0); $('#plDur').textContent = ` / ${fmt(d)}`; };
    setDur(AU.dur);
    const r0 = get('rb.rate', '1');
    rate.value = RATES.includes(r0) ? r0 : '1';
    const applyRate = () => { audio.playbackRate = +rate.value; audio.defaultPlaybackRate = +rate.value; };
    applyRate();
    rate.addEventListener('change', () => { applyRate(); set('rb.rate', rate.value); });

    // 当前句：起始秒不超过当前时间的最后一句（二分）
    const at = t => { let lo = 0, hi = sents.length - 1, k = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (sents[m].t <= t + 0.05) { k = m; lo = m + 1; } else hi = m - 1; } return k; };
    let cur = -1, userScroll = 0, note = '';
    // 不是我们自己滚的（滚轮、触摸、键盘、拖滚动条都算）：记下来，4 秒内不抢滚动
    addEventListener('scroll', () => { if (Date.now() - autoScrollAt > 1200) userScroll = Date.now(); }, {passive: true});
    const popOpen = () => pop.classList.contains('show');
    // 当前句跑出视口就滚过去：在放、刚才没手动滚、没在看查词弹窗时才滚
    function follow() {
      const el = sents[cur]?.el;
      if (!el || audio.paused || popOpen() || Date.now() - userScroll <= 4000) return;
      const r = el.getBoundingClientRect();
      if (r.top < 70 || r.bottom > innerHeight - 110) {
        autoScrollAt = Date.now();
        el.scrollIntoView({behavior: reduceMotion ? 'auto' : 'smooth', block: 'center'});
      }
    }
    const showCount = () => { count.textContent = note || (cur >= 0 ? `第 ${cur + 1} / ${sents.length} 句` : ''); };
    function mark(k) {
      if (k === cur) return;
      const old = sents[cur]?.el;
      if (old) { old.classList.remove('speaking'); old.style.removeProperty('--sp'); }
      cur = k;
      showCount();
      const el = sents[k]?.el;
      if (!el) return;
      el.classList.add('speaking');
      follow();
    }
    // 进度：本句读到几成，每帧更新一次，CSS 据此把读过的部分染深。
    // 有逐词时间时跟着词走（正在读的词按时间在词内推进，词与词之间的停顿不动），最后一个词读完就铺满；
    // 没有时按「起点 → 下一句起点」平均推进（旧的时间表）。
    function progress(s, t) {
      if (s.w.length) {
        if (s.e !== null && t >= s.e) return 1;
        let j = -1;
        while (j + 1 < s.w.length && s.w[j + 1][0] <= t) j++;
        if (j < 0) return 0;
        const [a, b, f] = s.w[j], f0 = j ? s.w[j - 1][2] : 0;
        return t >= b ? f : f0 + (f - f0) * (t - a) / Math.max(0.01, b - a);
      }
      const end = s.e ?? sents[cur + 1]?.t ?? (audio.duration || AU.dur || s.t + 1);
      return (t - s.t) / Math.max(0.1, end - s.t);
    }
    function ink() {
      const t = audio.currentTime;
      mark(at(t));
      const s = sents[cur];
      if (s) {
        const p = Math.min(1, Math.max(0, progress(s, t)));
        s.el.style.setProperty('--sp', `${(p * 100).toFixed(1)}%`);
      }
    }
    let raf = 0;
    const loop = () => { ink(); raf = audio.paused ? 0 : requestAnimationFrame(loop); };
    let saveT = 0;
    audio.addEventListener('timeupdate', () => {
      const t = audio.currentTime;
      if (document.activeElement !== seek) seek.value = String(t);
      $('#plTime').textContent = fmt(t);
      if (audio.paused) ink();
      if (Date.now() - saveT > 3000) { saveT = Date.now(); set(listenKey, JSON.stringify({ch: D.chapter, t})); }
    });
    const syncBtn = () => {
      const p = audio.paused;
      plPlay.innerHTML = svg(p ? 'play' : 'pause');
      plPlay.setAttribute('aria-label', p ? '播放' : '暂停');
      if (!p) { note = ''; showCount(); if (!raf) raf = requestAnimationFrame(loop); }
    };
    audio.addEventListener('play', syncBtn);
    audio.addEventListener('pause', syncBtn);
    audio.addEventListener('loadedmetadata', () => { if (audio.duration && isFinite(audio.duration)) setDur(audio.duration); });
    audio.addEventListener('ended', () => {
      set(listenKey, JSON.stringify({ch: D.chapter, t: 0}));      // 下次打开从头读
      note = '本章读完了';
      showCount();
    });
    const play = t => {
      if (t !== undefined) audio.currentTime = Math.max(0, t);
      audio.play().catch(() => { syncBtn(); note = '点 ▶ 开始听'; showCount(); });   // 浏览器拦了播放
    };
    function setListen(on) {
      root.dataset.listen = on ? 'on' : '';
      btn.setAttribute('aria-pressed', String(on));
      pl.hidden = !on;
      if (on) { hidePop(); if (audio.preload === 'none') audio.preload = 'metadata'; }
      else { audio.pause(); hideGo(); }
    }
    const step = d => {
      const k = at(audio.currentTime);
      // 上一句：本句已经读了 1.5 秒以上就回到本句开头，否则回上一句
      const to = d < 0 ? (audio.currentTime - (sents[k]?.t ?? 0) > 1.5 ? k : k - 1) : k + 1;
      if (sents[Math.max(0, to)]) play(sents[Math.max(0, to)].t);
    };
    btn.addEventListener('click', () => {
      const on = root.dataset.listen !== 'on';
      setListen(on);
      if (!on) return;
      // 上次在这一章听到哪里就从哪里接着；没有记录就从屏幕上第一句开始
      let t = 0;
      try { const s = JSON.parse(get(listenKey, 'null')); if (s && s.ch === D.chapter && s.t > 0) t = +s.t; } catch { /* 没有记录 */ }
      if (!t) { const vis = sents.find(x => x.el.getBoundingClientRect().top > 70); if (vis && vis !== sents[0]) t = vis.t; }
      play(t);
    });
    plPlay.addEventListener('click', () => (audio.paused ? play() : audio.pause()));
    $('#plPrev').addEventListener('click', () => step(-1));
    $('#plNext').addEventListener('click', () => step(1));
    $('#plClose').addEventListener('click', () => { setListen(false); btn.focus(); });
    seek.addEventListener('input', () => { $('#plTime').textContent = fmt(+seek.value); });
    seek.addEventListener('change', () => play(+seek.value));
    const sentOf = el => {                      // 词所在的、有时间的句子
      const x = el.closest('.en .s');
      return x && byId.has(x.id) ? sents[byId.get(x.id)] : null;
    };
    // 查词弹窗里的「从这句读」（只在听读模式下；脚注不加）
    popExtra = a => (root.dataset.listen === 'on' && !a.closest('.fn') && sentOf(a)
      ? `<div class="pfrom"><button type="button" class="fromhere" data-s="${esc(sentOf(a).el.id)}">${svg('play')}从这句读</button></div>` : '');
    pop.addEventListener('click', e => {
      const b = e.target instanceof Element && e.target.closest('.fromhere');
      if (!b || !byId.has(b.dataset.s)) return;
      hidePop();
      play(sents[byId.get(b.dataset.s)].t);
    });
    // 弹窗关掉后：读到的句子已经跑出屏幕就跟过去（等这次滚动事件把「手动滚过」记完再判断）
    onPopHide = () => setTimeout(follow, 0);

    // 鼠标移到句子上：正文左边、这句开头那一行露出 ▶，点它从这句开始读（触屏没有悬停，不显示）
    const go = document.createElement('button');
    go.type = 'button';
    go.className = 'sgo';
    go.hidden = true;
    go.innerHTML = svg('play');
    go.setAttribute('aria-label', '从这句读');
    go.title = '从这句开始读';
    document.body.append(go);
    let goTimer = 0, goSent = null;
    function hideGo() { clearTimeout(goTimer); go.hidden = true; goSent = null; }
    function showGo(s) {
      clearTimeout(goTimer);
      if (goSent === s && !go.hidden) return;
      const line = s.el.getClientRects()[0], col = (s.el.closest('.pair') || s.el.closest('.en')).getBoundingClientRect();
      if (!line) return;
      goSent = s;
      go.hidden = false;
      const size = go.offsetWidth;
      go.style.left = (scrollX + Math.max(2, col.left - size - 6)) + 'px';
      go.style.top = (scrollY + line.top + line.height / 2 - size / 2) + 'px';
    }
    {
      // 按每次指针的类型判断（触屏笔记本上手指点不出 ▶，鼠标移过去才有）
      document.addEventListener('pointerover', e => {
        if (root.dataset.listen !== 'on' || e.pointerType !== 'mouse') return;
        const t = e.target;
        if (!(t instanceof Element)) return;
        if (t.closest('.sgo')) { clearTimeout(goTimer); return; }
        const s = sentOf(t);
        if (s) showGo(s);
        else if (!go.hidden) { clearTimeout(goTimer); goTimer = setTimeout(hideGo, 300); }   // 留时间把鼠标挪到 ▶ 上
      });
    }
    go.addEventListener('click', () => { if (goSent) play(goSent.t); });

    // 快捷键（只在听读模式下；焦点在输入框、下拉框、按钮或可点的词条上时让给它们）
    addEventListener('keydown', e => {
      if (root.dataset.listen !== 'on' || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const t = e.target;
      if (t instanceof Element && t.closest('input, select, textarea, [contenteditable]')) return;
      const own = t instanceof Element && t.closest('button, a, [tabindex]');      // 空格留给按钮、链接、词条自己
      if (e.key === 'k' || e.key === 'K' || (e.key === ' ' && !own)) { e.preventDefault(); audio.paused ? play() : audio.pause(); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
    });
  }

  const resume = $('#resume');
  if (resume) {
    try {
      const pos = JSON.parse(get(posKey, 'null'));
      const ok = x => typeof x === 'string' && /^[\w-]+$/.test(x);
      if (pos && ok(pos.ch) && ok(pos.p)) { resume.href = `${pos.ch}.html#${pos.p}`; resume.hidden = false; }
    } catch { /* 没有进度 */ }
  }
})();
