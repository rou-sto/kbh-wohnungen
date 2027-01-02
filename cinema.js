/* Cinema: Programmkinos in Kopenhagen, aus cinema.json (wird mit dem Wohnungs-Lauf aktualisiert).
   Eigenständig: bringt eigenes CSS mit und nutzt nur die Variablen und Grundklassen der Seite. */
(() => {
  const css = `
  .hd{position:relative}
  .cine-btn{position:absolute;right:var(--pad);top:calc(env(safe-area-inset-top) + 34px);border:0;background:none;
    padding:6px;margin:-6px;color:var(--ink);cursor:pointer;line-height:0}
  .cine-btn svg{width:22px;height:22px}
  #cinema .hd .back{border:0;background:none;padding:0;font-size:13px;color:var(--ink);cursor:pointer}
  #cinema .chips + .chips{border-top:1px solid var(--hair);padding-top:10px}
  #cvenues{display:contents}
  #cinema .chip.sep{color:var(--hair);cursor:default}
  #cinema .chip[data-v]{color:var(--faint);text-decoration:line-through}
  #cinema .chip[data-v][aria-pressed=true]{color:var(--ink);text-decoration:none}
  .cf{padding:16px var(--pad) 20px;border-bottom:1px solid var(--rule)}
  .cf h2{font-size:22px;line-height:1.15;font-weight:700;letter-spacing:-.02em;margin:0}
  .cf .sub{font-size:13px;color:var(--muted);margin-top:4px}
  .cf .feat{margin-top:10px}
  .cf .feat .film{color:var(--red);font-weight:600}
  .cf .feat .en{font-weight:600}
  .cf .rows{margin-top:12px;border-top:1px solid var(--hair)}
  .cf .row{display:flex;gap:14px;align-items:baseline;padding-top:8px;font-size:14px}
  .cf .row .where{flex:0 0 38%;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .cf .row .times{display:flex;flex-wrap:wrap;gap:4px 14px}
  .cf .row a{font-weight:600;text-decoration:none}
  .cf .row a:hover{text-decoration:underline}
  .cf .row .x{font-weight:400;font-size:11px;letter-spacing:.04em;margin-left:3px}
  .cf .row .x.f{color:var(--red);font-weight:600}
  .cf .row .x.m{color:var(--faint)}
  @media (min-width:700px){ .cf .row .where{flex-basis:200px} }
  .cine-venues{margin:0;padding:0;list-style:none}
  .cine-venues li{padding:6px 0;border-bottom:1px solid var(--hair)}
  `;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  const icon = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
    <rect x="3" y="4" width="18" height="16"/><path d="M7 4v16M17 4v16M3 8h4M3 12h4M3 16h4M17 8h4M17 12h4M17 16h4"/></svg>`;

  const app = document.getElementById('app');
  const hd = app.querySelector('.hd');
  const btn = document.createElement('button');
  btn.className = 'cine-btn'; btn.setAttribute('aria-label', 'Cinema'); btn.title = 'Cinema'; btn.innerHTML = icon;
  hd.appendChild(btn);

  const view = document.createElement('div');
  view.id = 'cinema'; view.className = 'hidden';
  view.innerHTML = `
    <header class="hd">
      <div class="eyebrow">Cinema · Arthouse Copenhagen</div>
      <h1>Cinema</h1>
      <div class="meta"><span id="cmeta"></span><button class="back" id="cback">← Apartments</button></div>
    </header>
    <div class="bar">
      <div class="chips" id="cdays"></div>
      <div class="chips" id="cfilt">
        <button class="chip" data-f="en" aria-pressed="false">English-friendly</button>
        <button class="chip" data-f="film" aria-pressed="false">On film (35/70mm)</button>
        <span class="chip sep">|</span>
        <span id="cvenues"></span>
      </div>
    </div>
    <main>
      <div id="clist"></div>
      <details class="info">
        <summary>About this programme</summary>
        <p>Arthouse and repertory cinemas in Copenhagen, next 7 days. Films in Denmark are almost never dubbed
        (except children’s films), so they run in the original language, usually with Danish subtitles.
        “English-friendly” means English is spoken or the screening has English subtitles.
        <b style="color:var(--red)">35mm</b> / <b style="color:var(--red)">70mm</b> marks screenings from real film prints.</p>
        <ul class="cine-venues" id="cvlist"></ul>
        <p>Sources: kino.dk (showtimes) and the Danish Film Institute (Cinemateket). Times link to the ticket page.</p>
        <div id="clog"></div>
      </details>
    </main>`;
  app.after(view);

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const cphNow = () => new Date().toLocaleString('sv-SE', {timeZone:'Europe/Copenhagen'}).replace(' ', 'T').slice(0, 16);
  const dayKey = s => s.slice(0, 10);
  const LS = 'kbh.cinema';
  const state = Object.assign({en:false, film:false, off:[]}, JSON.parse(localStorage.getItem(LS) || '{}'));
  let D = null, day = null;

  function dayLabel(k, today){
    const d = new Date(k + 'T12:00:00');
    const diff = Math.round((d - new Date(today + 'T12:00:00')) / 864e5);
    if(diff === 0) return 'Today';
    if(diff === 1) return 'Tomorrow';
    return d.toLocaleDateString('en-GB', {weekday:'short', day:'numeric'});
  }
  function ago(iso){
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if(m < 60) return `${m} min ago`;
    const h = Math.round(m / 60); return h < 36 ? `${h} h ago` : `${Math.round(h/24)} days ago`;
  }
  const save = () => localStorage.setItem(LS, JSON.stringify({en:state.en, film:state.film, off:state.off}));
  const isEn = s => s.subs === 'en' || /English|No dialogue|Silent/.test(s.lang || '');

  function shows(){
    const now = cphNow();
    return D.shows.filter(s => s.start >= now.slice(0, 11) + '00:00' && !(dayKey(s.start) === dayKey(now) && s.start < now)
      && !state.off.includes(s.cinema)
      && (!state.en || isEn(s)) && (!state.film || s.format));
  }

  function render(){
    const now = cphNow(), today = dayKey(now);
    const all = shows();
    const days = [...new Set(all.map(s => dayKey(s.start)))].sort();
    if(!days.includes(day)) day = days[0] || today;
    document.getElementById('cdays').innerHTML = days.length ? days.map(k =>
      `<button class="chip" data-d="${k}" aria-pressed="${k === day}">${dayLabel(k, today)}</button>`).join('')
      : '<span class="chip">No dates</span>';
    document.getElementById('cvenues').innerHTML = Object.entries(D.cinemas).filter(([, c]) => !c.link_only).map(([k, c]) =>
      `<button class="chip" data-v="${k}" aria-pressed="${!state.off.includes(k)}">${esc(c.name)}</button>`).join('');
    document.querySelectorAll('#cfilt [data-f]').forEach(b => b.setAttribute('aria-pressed', state[b.dataset.f]));

    // pro Film gruppieren, nach erster Vorstellung sortiert
    const films = new Map();
    for(const s of all.filter(s => dayKey(s.start) === day)){
      const k = (s.title || '').toLowerCase();
      if(!films.has(k)) films.set(k, []);
      films.get(k).push(s);
    }
    const list = [...films.values()].sort((a, b) => a[0].start.localeCompare(b[0].start));
    document.getElementById('clist').innerHTML = list.length ? list.map(film).join('') :
      '<div class="empty">No screenings with these filters.</div>';
    const n = all.filter(s => dayKey(s.start) === day).length;
    document.getElementById('cmeta').textContent = `${list.length} film${list.length === 1 ? '' : 's'} · ${n} screening${n === 1 ? '' : 's'} · ${ago(D.updated)}`;
  }

  function film(ss){
    const f = ss[0];
    const sub = [f.local_title, f.year, f.minutes ? f.minutes + ' min' : null].filter(Boolean).map(esc).join(' · ');
    const langs = [...new Set(ss.map(s => s.lang).filter(Boolean))];
    const subs = [...new Set(ss.map(s => s.subs).filter(Boolean))];
    const fmts = [...new Set(ss.map(s => s.format).filter(Boolean))];
    const feat = [];
    if(langs.length) feat.push(esc(langs.join(', ')));
    if(subs.includes('en')) feat.push(`<span class="en">English subtitles${subs.length > 1 ? ' (times marked EN)' : ''}</span>`);
    else if(subs.includes('da')) feat.push('Danish subtitles');
    else if(subs.includes('none')) feat.push('No subtitles');
    fmts.forEach(x => feat.push(`<span class="film">${esc(x)}</span>`));
    const byC = new Map();
    for(const s of ss){ if(!byC.has(s.cinema)) byC.set(s.cinema, []); byC.get(s.cinema).push(s); }
    const mixed = subs.length > 1, mixedF = fmts.length && ss.some(s => !s.format);
    const rows = [...byC].map(([c, xs]) => `<div class="row"><span class="where">${esc(D.cinemas[c]?.name || c)}</span>
      <span class="times">${xs.map(s => {
        const t = s.start.slice(11, 16);
        const x = (mixed && s.subs === 'en' ? '<span class="x">EN</span>' : '') +
          (mixedF && s.format ? `<span class="x f">${esc(s.format)}</span>` : '') +
          (s.note ? `<span class="x m">${esc(s.note)}</span>` : '');
        return s.url ? `<span><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${t}</a>${x}</span>` : `<span>${t}${x}</span>`;
      }).join('')}</span></div>`).join('');
    return `<article class="cf"><h2>${esc(f.title)}</h2>${sub ? `<div class="sub">${sub}</div>` : ''}
      ${feat.length ? `<div class="feat">${feat.join(' — ')}</div>` : ''}<div class="rows">${rows}</div></article>`;
  }

  function venues(){
    document.getElementById('cvlist').innerHTML = Object.values(D.cinemas).map(c =>
      `<li><a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${esc(c.name)}</a>
       <span style="color:var(--faint)"> · ${esc(c.area)}${c.note ? ' · ' + esc(c.note) : ''}</span></li>`).join('');
    const stale = (D.stale || []).map(k => D.cinemas[k]?.name || k);
    document.getElementById('clog').innerHTML = (stale.length ? `<p class="warn">Not refreshed in the last run: ${esc(stale.join(', '))}</p>` : '') +
      '<p>Last run:</p><pre style="white-space:pre-wrap;font-size:11px">' + esc((D.log || []).join('\n')) + '</pre>';
  }

  async function open(push){
    if(push) history.pushState({cinema:1}, '', '#cinema');
    app.classList.add('hidden'); view.classList.remove('hidden'); window.scrollTo(0, 0);
    if(!D){
      document.getElementById('clist').innerHTML = '<div class="empty">Loading…</div>';
      try{
        const r = await fetch('cinema.json?t=' + Date.now(), {cache:'no-store'});
        if(!r.ok) throw new Error('programme not found');
        D = await r.json(); venues();
      }catch(e){
        document.getElementById('clist').innerHTML = `<div class="empty">Programme not available yet (${esc(e.message)}).</div>`;
        return;
      }
    }
    render();
  }
  function close(){ view.classList.add('hidden'); app.classList.remove('hidden'); }

  btn.addEventListener('click', () => open(true));
  document.getElementById('cback').addEventListener('click', () => history.state?.cinema ? history.back() : (history.replaceState(null, '', location.pathname), close()));
  window.addEventListener('popstate', () => location.hash === '#cinema' ? open(false) : close());
  document.getElementById('cdays').addEventListener('click', e => { const d = e.target.dataset?.d; if(d){ day = d; render(); } });
  document.getElementById('cfilt').addEventListener('click', e => {
    const f = e.target.dataset?.f, v = e.target.dataset?.v;
    if(f){ state[f] = !state[f]; }
    else if(v){ state.off = state.off.includes(v) ? state.off.filter(x => x !== v) : [...state.off, v]; }
    else return;
    save(); render();
  });
  // Direkt mit #cinema geöffnet: warten, bis die Seite entsperrt ist
  if(location.hash === '#cinema'){
    const go = () => { if(!app.classList.contains('hidden')){ obs.disconnect(); open(false); } };
    const obs = new MutationObserver(go); obs.observe(app, {attributes:true}); go();
  }
})();
