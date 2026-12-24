// 书搭子网页界面：上传、章节勾选和费用汇总、开始翻译、补做长难句、进度轮询、暂停和继续、有声、发布到网上、删除、设置页。
// 初始数据：window.RB_WEB（页面由 Python 生成，见 web/pages.py）。页面文字一律用 textContent 写入，不拼 HTML。
(() => {
  'use strict';
  const W = window.RB_WEB || {};
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const has = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
  const page = document.body.dataset.page;
  const HDR = {'X-Requested-With': 'readbuddy'};

  function toast(text) {
    const t = $('#toast');
    if (!t) return;
    t.textContent = text;
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove('show'), 4000);
  }
  // 发请求：返回 JSON（204 时返回 null）；出错时抛出带中文原因的 Error
  async function api(method, url, body) {
    const opt = {method, headers: {...HDR}};
    if (body instanceof FormData) opt.body = body;
    else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    if (r.status === 204) return null;
    let data = null;
    try { data = await r.json(); } catch { /* 不是 JSON */ }
    if (!r.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : `请求失败（${r.status}）`);
    return data;
  }
  const label = s => (has(W.labels, s) ? W.labels[s] : s);
  const isBusy = s => (W.busy || []).includes(s);
  const money = x => (typeof x === 'number' ? `$${x.toFixed(2)}` : '—');
  const fmtInt = n => (typeof n === 'number' ? n.toLocaleString('zh-CN') : '0');
  function setBadge(el, status) {
    if (!el) return;
    el.textContent = '';
    const b = document.createElement('span');
    b.className = `badge s-${status}`;
    b.textContent = label(status);
    el.append(b);
  }

  // ---------- 书架 ----------
  function initShelf() {
    const drop = $('#drop'), input = $('#file'), msg = $('#uploadMsg');
    async function upload(file) {
      if (!file) return;
      if (!/\.epub$/i.test(file.name)) { msg.textContent = '只接受 .epub 文件'; return; }
      if (file.size > 200 * 1024 * 1024) { msg.textContent = '文件超过 200 MB'; return; }
      const fd = new FormData();
      fd.append('file', file);
      msg.textContent = `正在上传《${file.name}》…`;
      drop.classList.add('busy');
      try {
        const r = await api('POST', '/api/books', fd);
        location.href = `/book/${encodeURIComponent(r.id)}`;
      } catch (e) {
        msg.textContent = e instanceof TypeError ? '网络错误，上传没有完成' : `上传失败：${e.message}`;
        drop.classList.remove('busy');
      }
    }
    $('#pick').addEventListener('click', () => input.click());
    input.addEventListener('change', () => upload(input.files[0]));
    ['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', e => upload(e.dataTransfer.files[0]));

    // 有书在分析或翻译时，每 3 秒刷新卡片上的状态和进度
    let timer = 0;
    async function poll() {
      let books;
      try { books = await api('GET', '/api/books'); } catch { books = null; }
      if (books) {
        for (const b of books) {
          const card = $$('.card').find(c => c.dataset.id === b.id);
          if (!card) continue;
          setBadge(card.querySelector('.js-badge'), b.status);
          card.querySelector('.js-done').textContent = `已译 ${b.done} / ${b.total} 章`;
          card.querySelector('.js-cost').textContent = money(b.cost);
        }
        if (!books.some(b => isBusy(b.status))) return;
      }
      timer = setTimeout(poll, 3000);
    }
    if ($$('.card .badge').some(b => isBusy(b.className.replace(/.*s-/, '')))) timer = setTimeout(poll, 3000);
  }

  // ---------- 书的详情 ----------
  function initBook() {
    const id = W.id;
    const base = `/api/books/${encodeURIComponent(id)}`;
    const spread = typeof W.spread === 'number' ? W.spread : 0.3;
    let status = W.status || {};
    const range = c => `$${(c * (1 - spread)).toFixed(2)}～$${(c * (1 + spread)).toFixed(2)}`;

    // 勾选与费用汇总
    const rows = $$('#rows tr');
    const start = $('#start');
    const withLong = $('#withLong');
    function chosen() { return rows.filter(r => r.querySelector('input').checked); }
    // 长难句单独一行：所选章节的候选句数和预估费用（勾了「同时解析长难句」才算进总数）
    function longPart(sel) {
      const longSum = $('#longSum');
      if (!withLong || !withLong.checked || !sel.length) { if (longSum) longSum.textContent = ''; return {cost: 0, priced: true}; }
      const n = sel.reduce((a, r) => a + (+r.querySelector('input').dataset.lc || 0), 0);
      const costs = sel.map(r => r.querySelector('input').dataset.lcost);
      const priced = costs.every(c => c !== '' && c !== undefined);
      const cost = costs.reduce((a, c) => a + (c ? +c : 0), 0);
      if (longSum) longSum.textContent = priced ? `长难句：候选句 ${n} 句，约 ${range(cost)}` : `长难句：候选句 ${n} 句`;
      return {cost, priced};
    }
    function updateSum() {
      if (!start) return;
      const sel = chosen();
      const costs = sel.map(r => r.dataset.cost);
      const lp = longPart(sel);
      const priced = costs.every(c => c !== '') && lp.priced;
      const sum = costs.reduce((a, c) => a + (c === '' ? 0 : +c), 0) + (sel.length ? (+W.light || 0) : 0) + lp.cost;
      const sumEl = $('#selSum');
      if (!sel.length) {
        sumEl.textContent = '还没有选章节';
        start.textContent = '开始翻译';
      } else if (priced) {
        sumEl.textContent = `已选 ${sel.length} 章，预估约 ${range(sum)}`;
        start.textContent = `开始翻译（约 ${range(sum)}）`;
      } else {
        sumEl.textContent = `已选 ${sel.length} 章（这个模型没有价目，无法估算费用）`;
        start.textContent = '开始翻译';
      }
      start.disabled = !sel.length || isBusy(status.status);
    }
    rows.forEach(r => r.querySelector('input').addEventListener('change', updateSum));
    withLong?.addEventListener('change', updateSum);
    $('#selAll')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = true; }); updateSum(); });
    $('#selNone')?.addEventListener('click', () => { rows.forEach(r => { r.querySelector('input').checked = false; }); updateSum(); });
    start?.addEventListener('click', async () => {
      const ids = chosen().map(r => r.dataset.id);
      if (!ids.length) return;
      start.disabled = true;
      try {
        render(await api('POST', `${base}/translate`, {chapters: ids, long: withLong ? withLong.checked : true}));
        schedule();
        showPanel();
      } catch (e) { toast(e.message); updateSum(); }
    });
    // 补做长难句：只处理已翻译、还没做过长难句的章节（服务端挑）
    const longBtn = $('#longBtn');
    longBtn?.addEventListener('click', async () => {
      longBtn.disabled = true;
      try { render(await api('POST', `${base}/long`)); schedule(); showPanel(); }
      catch (e) { toast(e.message); longBtn.disabled = false; }
    });
    // 按钮在页面下方，进度面板在章节表上方：滚过去让人看到任务已经开始
    function showPanel() {
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (panel && !panel.hidden) panel.scrollIntoView({behavior: still ? 'auto' : 'smooth', block: 'start'});
    }

    // 删除（二次确认）
    $('#del')?.addEventListener('click', async () => {
      if (isBusy(status.status)) { toast('这本书正在翻译或排队，请先暂停再删除'); return; }
      if (!confirm('删除这本书？原书、译文和阅读页都会删掉，不能恢复。')) return;
      try { await api('DELETE', base); location.href = '/'; } catch (e) { toast(e.message); }
    });

    // 进度面板
    const panel = $('#progress'), pauseBtn = $('#pauseBtn'), resumeBtn = $('#resumeBtn');
    function render(st) {
      status = st;
      setBadge($('#statusBadge'), st.status);
      const done = $('#doneCount');
      if (done) done.textContent = String(st.done);
      const p = st.progress || {};
      const active = isBusy(st.status);
      const resumable = ['paused', 'interrupted', 'error'].includes(st.status);
      if (!panel) return;
      panel.hidden = !(active || resumable) || (st.kind === 'analyze' && st.status === 'preparing');
      let text = '';
      if (st.status === 'queued') text = st.position > 1 ? `排队中（前面还有 ${st.position - 1} 个任务）` : '排队中…';
      else if (st.status === 'preparing') text = '正在重新分析全书（约 20 秒）…';
      else if (p.stage === 'glossary') text = '统一专名译名、翻译章节标题…';
      else if (p.stage === 'render') text = st.status === 'running' ? '生成阅读页…' : label(st.status);
      else if (p.stage === 'long') {
        text = `解析长难句 · 已完成 ${p.done} / ${p.total} 章`;
        if (!active) text = `${label(st.status)} · 停在${text}`;
      }
      else if (p.stage === 'translate') {
        const n = (p.chapter || '').replace(/^c/, '');
        text = `第 ${n} 章 · 第 ${p.batch} / ${p.batches} 批`;
        if (!active) text = `${label(st.status)} · 停在${text}`;
      } else text = label(st.status);
      if (st.stopping) text += '（正在暂停：等这一批翻完）';
      $('#pText').textContent = text;
      const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
      const bar = $('#pBar');
      bar.setAttribute('aria-valuenow', String(pct));
      bar.firstElementChild.style.width = `${pct}%`;
      const u = p.usage || {};
      const unit = p.stage === 'long' ? '章' : '批';
      $('#pMeta').textContent = p.total
        ? `${p.done} / ${p.total} ${unit} · 本次已用 ${fmtInt(u.input_tokens)} + ${fmtInt(u.output_tokens)} tokens · ${money(u.cost)}`
        : '';
      $('#pMsg').textContent = st.status === 'error' || st.status === 'interrupted' ? (st.message || '')
        : (typeof p.notice === 'string' ? p.notice : '');
      pauseBtn.hidden = !active || st.stopping;
      resumeBtn.hidden = !resumable;
      if (!rows.length) {                      // 没有章节表：分析阶段，按钮是「重新分析」
        resumeBtn.textContent = '重新分析';
        if ($('#analyzing')) $('#analyzing').hidden = !active;
        if ($('#failed')) $('#failed').hidden = true;      // 有脚本时由进度面板显示失败原因和按钮，不重复
        if (st.status === 'error' || st.status === 'interrupted') $('#pText').textContent = '分析失败';
      }
      if (start) start.disabled = !chosen().length || active;
      if (longBtn && active) longBtn.disabled = true;
      renderAudio(st);
      renderPublish(st);
    }

    // 有声：生成、停止、进度（状态在 st.audio，和翻译状态分开）
    const audioBtn = $('#audioBtn'), audioStop = $('#audioStop');
    const audioBusy = st => ['queued', 'running'].includes((st.audio || {}).state) || !!st.audio_stopping;
    const m4bBusy = st => ['queued', 'running'].includes((st.audio || {}).m4b_state);
    const anyAudio = st => audioBusy(st) || m4bBusy(st);
    function renderAudio(st) {
      if (!audioBtn) return;
      const a = st.audio || {}, p = a.progress || {};
      const busy = audioBusy(st);
      const labels = W.audioLabels || {};
      let text = has(labels, a.state) ? labels[a.state] : '';
      if (a.state === 'running' && p.total) text = `正在生成 · 第 ${(p.chapters_done || 0) + 1} / ${p.chapters_total} 章`;
      if (st.audio_stopping) text += '（正在停止）';
      const show = busy || ['stopped', 'error', 'interrupted'].includes(a.state);
      const t = $('#aText'), bar = $('#aBar');
      t.hidden = !show;
      t.textContent = text;
      bar.hidden = !busy;
      const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
      bar.setAttribute('aria-valuenow', String(pct));
      bar.firstElementChild.style.width = `${pct}%`;
      $('#aMsg').textContent = a.message || '';
      audioBtn.disabled = busy || m4bBusy(st) || isBusy(st.status);
      const mk = $('#m4bMake');
      if (mk) { mk.disabled = m4bBusy(st) || busy || isBusy(st.status); if (m4bBusy(st)) mk.textContent = '正在合成 m4b…'; }
      const mm = $('#m4bMsg');
      if (mm && a.m4b_message !== undefined) { mm.textContent = a.m4b_message || ''; mm.className = `msg ${a.m4b_state === 'error' ? 'err' : 'ok'}`; }
      audioStop.hidden = !busy || !!st.audio_stopping;
    }
    // 试听：取回一句的 mp3 再播放（用 fetch 才能拿到出错原因）；再点一次停止
    const voiceTry = $('#voiceTry');
    let tryAudio = null;
    const stopTry = () => {
      if (tryAudio) { tryAudio.pause(); URL.revokeObjectURL(tryAudio.src); tryAudio = null; }
      if (voiceTry) { voiceTry.textContent = '试听'; voiceTry.disabled = false; }
    };
    voiceTry?.addEventListener('click', async () => {
      if (tryAudio) { stopTry(); return; }
      voiceTry.disabled = true;
      voiceTry.textContent = '合成中…';
      try {
        const r = await fetch(`${base}/audio/preview?voice=${encodeURIComponent($('#voice').value)}`, {headers: HDR});
        if (!r.ok) {
          let msg = `试听失败（${r.status}）`;
          try { const d = await r.json(); if (typeof d.detail === 'string') msg = d.detail; } catch { /* 不是 JSON */ }
          throw new Error(msg);
        }
        tryAudio = new Audio(URL.createObjectURL(await r.blob()));
        tryAudio.addEventListener('ended', stopTry);
        voiceTry.textContent = '停止试听';
        voiceTry.disabled = false;
        await tryAudio.play();
      } catch (e) { stopTry(); toast(e instanceof TypeError ? '网络错误，试听没有完成' : e.message); }
    });
    $('#voice')?.addEventListener('change', stopTry);
    // AI 推荐音色：选中推荐的音色、在选项后标「（AI 推荐）」、显示理由
    const voiceAi = $('#voiceAi');
    voiceAi?.addEventListener('click', async () => {
      voiceAi.disabled = true;
      voiceAi.textContent = 'AI 思考中…';
      try {
        const r = await api('POST', `${base}/audio/suggest`);
        const sel = $('#voice');
        const o = [...sel.options].find(x => x.value === r.voice);
        if (o) { o.textContent += '（AI 推荐）'; sel.value = r.voice; stopTry(); }
        $('#aiReason').textContent = `AI 推荐 ${r.voice.split('-')[2].replace(/Neural$/, '')}：${r.reason}`;
        voiceAi.remove();
        sel.focus();                              // 按钮没了，焦点交给音色下拉框
      } catch (e) { toast(e.message); voiceAi.disabled = false; voiceAi.textContent = 'AI 推荐'; }
    });
    audioBtn?.addEventListener('click', async () => {
      audioBtn.disabled = true;
      const body = {voice: $('#voice').value};
      if ($('#audioSel')?.checked) {          // 只做章节表里勾选的已译章节
        body.chapters = chosen().filter(r => r.classList.contains('is-done')).map(r => r.dataset.id);
        if (!body.chapters.length) { toast('请在下面的章节表里勾选已翻译的章节'); audioBtn.disabled = false; return; }
      }
      try { render(await api('POST', `${base}/audio`, body)); schedule(); }
      catch (e) { toast(e.message); audioBtn.disabled = false; }
    });
    // 「只做章节表里勾选的」后面实时显示勾了几章（只算已翻译的）
    function selCount() {
      const c = $('#selCount');
      if (c) c.textContent = `已勾 ${chosen().filter(r => r.classList.contains('is-done')).length} 章`;
    }
    rows.forEach(r => r.querySelector('input').addEventListener('change', selCount));
    $('#selAll')?.addEventListener('click', selCount);
    $('#selNone')?.addEventListener('click', selCount);
    selCount();
    const m4bMake = $('#m4bMake');
    m4bMake?.addEventListener('click', async () => {
      m4bMake.disabled = true;
      try { render(await api('POST', `${base}/audio/m4b`)); schedule(); }
      catch (e) { toast(e.message); m4bMake.disabled = false; }
    });
    audioStop?.addEventListener('click', async () => {
      audioStop.disabled = true;
      try { render(await api('POST', `${base}/audio/stop`)); schedule(); } catch (e) { toast(e.message); }
      audioStop.disabled = false;
    });
    // 发布到 Cloudflare Pages：第一次先弹确认框（项目名可改、显示要传什么），以后点一下直接发
    const pubBtn = $('#pubBtn'), pubDialog = $('#pubDialog');
    const mb = n => `${((n || 0) / 1048576).toFixed(1)} MB`;
    function renderPublish(st) {
      if (!pubBtn) return;
      const pub = st.publish || {}, p = pub.progress || {};
      const busy = !!st.publishing;
      const t = $('#pubText'), bar = $('#pubBar');
      let text = '';
      if (busy && p.stage === 'upload') text = p.files ? `正在上传 · ${p.done_files} / ${p.files} 个文件（${mb(p.done_bytes)} / ${mb(p.bytes)}）` : '线上已有全部文件，准备部署…';
      else if (busy && p.stage === 'deploy') text = '正在部署…';
      else if (busy) text = '正在生成要上传的阅读页…';
      t.hidden = !busy;
      t.textContent = text;
      bar.hidden = !busy;
      const pct = p.stage === 'deploy' ? 100 : (p.bytes ? Math.round(100 * p.done_bytes / p.bytes) : 0);
      bar.setAttribute('aria-valuenow', String(pct));
      bar.firstElementChild.style.width = `${pct}%`;
      const msg = $('#pubMsg');
      msg.textContent = busy ? '' : (pub.message || '');
      msg.className = `msg ${pub.state === 'error' ? 'err' : 'ok'}`;
      const stale = $('#pubStale');
      if (stale) stale.hidden = !st.publish_stale || busy;
      if (pubBtn.dataset.blocked !== '1') pubBtn.disabled = busy || isBusy(st.status) || audioBusy(st) || m4bBusy(st);
    }
    if (pubBtn && pubBtn.disabled) pubBtn.dataset.blocked = '1';      // 没配置 Cloudflare：一直灰着
    async function startPublish(project) {
      pubBtn.disabled = true;
      try { render(await api('POST', `${base}/publish`, project ? {project} : {})); schedule(); return true; }
      catch (e) { toast(e.message); pubBtn.disabled = false; return false; }
    }
    pubBtn?.addEventListener('click', async () => {
      if (pubBtn.dataset.first !== '1' || !pubDialog) { startPublish(''); return; }
      const name = $('#pubName'), planEl = $('#pubPlan'), skip = $('#pubSkip');
      planEl.textContent = '正在统计要上传的内容…';
      skip.hidden = true;
      pubDialog.showModal();
      try {
        const r = await api('GET', `${base}/publish/plan`);
        if (!name.value) name.value = r.project;
        planEl.textContent = `将发布 ${r.chapters} 章的阅读页，其中 ${r.audio} 章带朗读；图片和音频共 ${r.size_text}。`;
        skip.textContent = '';
        for (const x of r.skipped || []) {
          const li = document.createElement('li');
          li.textContent = `${x.title || x.id}：音频 ${x.size_text}，超过 25 MB，这一章不带朗读`;
          skip.append(li);
        }
        skip.hidden = !(r.skipped || []).length;
        name.select();
      } catch (e) { planEl.textContent = e.message; }
    });
    $('#pubCancel')?.addEventListener('click', () => pubDialog.close());
    $('#pubForm')?.addEventListener('submit', async e => {
      e.preventDefault();
      const name = $('#pubName');
      name.value = name.value.trim().toLowerCase();
      if (!name.reportValidity()) return;
      const go = $('#pubGo');
      go.disabled = true;
      if (await startPublish(name.value)) pubDialog.close();
      go.disabled = false;
    });

    pauseBtn?.addEventListener('click', async () => {
      pauseBtn.disabled = true;
      try {
        const st = await api('POST', `${base}/pause`);
        render(st);
        if (st.status === 'paused') { location.reload(); return; }     // 排队中的任务直接暂停：刷新页面
      } catch (e) { toast(e.message); }
      pauseBtn.disabled = false;
    });
    resumeBtn?.addEventListener('click', async () => {
      resumeBtn.disabled = true;
      try { render(await api('POST', `${base}/resume`)); schedule(); } catch (e) { toast(e.message); }
      resumeBtn.disabled = false;
    });

    // 每 2 秒查一次状态；任务结束（从忙变成不忙）时刷新整页，章节表和按钮跟着更新
    let timer = 0;
    function schedule() { clearTimeout(timer); timer = setTimeout(poll, 2000); }
    async function poll() {
      let st;
      try { st = await api('GET', `${base}/status`); } catch { schedule(); return; }
      const was = working(status);
      render(st);
      if (working(st)) schedule();
      else if (was) location.reload();
    }
    const working = st => isBusy(st.status) || st.stopping || anyAudio(st) || !!st.publishing;
    render(status);
    updateSum();
    if (working(status)) schedule();
  }

  // ---------- 设置 ----------
  function initSettings() {
    const testBtn = $('#testBtn'), testMsg = $('#testMsg');
    testBtn.addEventListener('click', async () => {
      testBtn.disabled = true;
      testMsg.textContent = '正在测试…';
      try { const r = await api('POST', '/api/settings/test'); testMsg.textContent = r.message; testMsg.className = `msg ${r.ok ? 'ok' : 'err'}`; }
      catch (e) { testMsg.textContent = e.message; testMsg.className = 'msg err'; }
      testBtn.disabled = false;
    });
    const cfBtn = $('#cfTestBtn'), cfMsg = $('#cfTestMsg');
    cfBtn?.addEventListener('click', async () => {
      cfBtn.disabled = true;
      cfMsg.textContent = '正在测试…';
      try { const r = await api('POST', '/api/settings/test-cloudflare'); cfMsg.textContent = r.message; cfMsg.className = `msg ${r.ok ? 'ok' : 'err'}`; }
      catch (e) { cfMsg.textContent = e.message; cfMsg.className = 'msg err'; }
      cfBtn.disabled = false;
    });
    const dictBtn = $('#dictBtn'), dictMsg = $('#dictMsg');
    const STATES = {idle: '', queued: '已排队，等前面的任务做完…', running: '正在下载和建库…', done: '词库已重建', error: '重建失败：'};
    let fails = 0;
    function showDict(r) {
      dictMsg.textContent = (has(STATES, r.state) ? STATES[r.state] : '') + (r.state === 'error' ? r.message : '');
      dictBtn.disabled = r.state === 'queued' || r.state === 'running';
      if (dictBtn.disabled) pollDict();
      else if (r.state === 'done') {
        const dd = dictBtn.closest('section').querySelector('dd');
        if (dd) dd.textContent = '正常';
        dictBtn.classList.remove('primary');
      }
    }
    function pollDict() {
      setTimeout(async () => {
        try { showDict((await api('GET', '/api/settings')).rebuild); fails = 0; }
        catch {
          fails += 1;
          dictMsg.textContent = '暂时连不上服务，稍后自动重试…';
          pollDict();
        }
      }, Math.min(3000 * 2 ** fails, 30000));
    }
    dictBtn.addEventListener('click', async () => {
      try { showDict(await api('POST', '/api/settings/rebuild-dict')); } catch (e) { toast(e.message); }
    });
    showDict(W.rebuild || {state: 'idle'});
  }

  if (page === 'shelf') initShelf();
  else if (page === 'book') initBook();
  else if (page === 'settings') initSettings();
})();
