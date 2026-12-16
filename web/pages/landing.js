/* 첫 화면은 러버블처럼 — 좌측 사이드바 + 가운데 프롬프트 입력 + 템플릿 한 블록.
   마케팅 섹션을 길게 쌓지 않는다(스크롤 없이 한 화면에서 끝나는 구성). */

const SAMPLES = [
  '요가 수업의 요일별 예약과 남은 자리를 보여 주는 앱',
  '주간 매출과 최근 주문 상태를 보여 주는 쇼핑몰 대시보드',
  '오늘 마신 물 잔 수를 기록하고 주간 그래프를 보여 주는 앱',
]

const FALLBACK_TEMPLATES = [
  ['수업 예약', '수업별 정원과 남은 자리를 확인하고 예약합니다.'],
  ['주문 관리', '결제부터 발송까지 주문 상태를 한곳에서 봅니다.'],
  ['팀 업무 보드', '담당자와 마감일을 정하고 진행 상황을 나눕니다.'],
  ['독서 기록', '읽은 책과 기억에 남는 문장을 월별로 모읍니다.'],
]

export default async function render(root, ctx) {
  const { api, state, esc, logo, icon } = ctx
  const safe = value => esc(String(value ?? ''))
  const count = value => Number.isFinite(Number(value)) && Number(value) >= 0
    ? Math.floor(Number(value)).toLocaleString('ko-KR') : '—'
  const mark = typeof logo === 'function' ? logo() : logo || ''
  const user = state.user
  const models = state.config?.models || []
  const defaultModel = state.config?.model || models[0]?.id || ''

  const apps = [
    { href: '/app', label: '내 앱', icon: 'grid' },
    { href: '/app/templates', label: '템플릿', icon: 'layers' },
    { href: '/explore', label: '공개 갤러리', icon: 'eye' },
    { href: '/app/billing', label: '요금·크레딧', icon: 'credit' },
    { href: '/app/partner', label: '파트너', icon: 'share' },
  ]
  const guest = [
    { href: '/explore', label: '템플릿 갤러리', icon: 'layers' },
    { href: '#templates', label: '예시 화면', icon: 'eye' },
    { href: '/terms', label: '이용약관', icon: 'info' },
    { href: '/privacy', label: '개인정보', icon: 'lock' },
  ]
  const nav = (user ? apps : guest).map(item =>
    `<a href="${item.href}" data-link>${icon(item.icon, 17)}<span>${item.label}</span></a>`).join('')

  function card(item) {
    const live = /^\/p\/[a-z0-9-]+\/$/i.test(String(item.liveUrl || '')) ? item.liveUrl : ''
    const href = live || '/explore'
    const link = live ? ` href="${safe(href)}" target="_blank" rel="noopener noreferrer"` : ` href="${href}" data-link`
    const glyph = /^[a-z][\w-]*$/i.test(item.icon || '') ? icon(item.icon, 17) : safe((item.title || 'A').slice(0, 1))
    return `<a class="flat-card"${link}>
      <span class="flat-ic" aria-hidden="true">${glyph}</span>
      <span class="flat-body"><b>${safe(item.title)}</b><span>${safe(item.desc)}</span></span>
      ${live ? '<span class="flat-live">라이브</span>' : ''}</a>`
  }

  root.innerHTML = `<div class="home" data-home>
    <style>
      [data-home] {display:grid;grid-template-columns:236px minmax(0,1fr);min-height:100vh;background:var(--paper)}
      [data-home].is-min {grid-template-columns:68px minmax(0,1fr)}
      [data-home] .home-side {border-right:1px solid var(--line);background:var(--paper-2);padding:16px 12px;display:flex;flex-direction:column;gap:16px;position:sticky;top:0;height:100vh}
      [data-home] .home-brand {display:flex;align-items:center;gap:9px;padding:4px 6px;font-weight:700;font-size:14.5px;letter-spacing:-0.02em;white-space:nowrap;overflow:hidden}
      [data-home].is-min .home-brand span, [data-home].is-min .home-nav span, [data-home].is-min .home-foot-text {display:none}
      [data-home].is-min .home-nav a, [data-home].is-min .home-cta a {justify-content:center;padding-left:0;padding-right:0}
      [data-home] .home-nav {display:grid;gap:2px}
      [data-home] .home-nav a {display:flex;align-items:center;gap:9px;padding:8px 10px;border-radius:8px;color:var(--ink-2);font-size:13.5px}
      [data-home] .home-nav a:hover {background:#f0eee7}
      [data-home] .home-cta {margin-top:auto;display:grid;gap:6px}
      [data-home] .home-cta a {display:flex;align-items:center;justify-content:center;gap:7px;padding:9px 10px;border-radius:8px;font-size:13px;font-weight:600;border:1px solid var(--line-strong);background:var(--surface);color:var(--ink-2)}
      [data-home] .home-cta a.primary {background:var(--ink);border-color:var(--ink);color:#fff}
      [data-home] .home-cta a.primary:hover {background:var(--accent);border-color:var(--accent)}
      [data-home] .home-foot {display:flex;align-items:center;gap:8px;padding-top:12px;border-top:1px solid var(--line);min-width:0}
      [data-home] .home-foot-text {display:grid;min-width:0}
      [data-home] .home-foot-text b {font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      [data-home] .home-foot-text span {font-size:10.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      [data-home] .home-min {margin-left:auto;width:26px;height:26px;border-radius:7px;border:1px solid var(--line);background:var(--surface);display:grid;place-items:center;color:var(--muted)}
      [data-home] .home-main {min-width:0;display:flex;flex-direction:column}
      [data-home] .home-top {display:none;align-items:center;justify-content:space-between;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line);background:var(--paper-2);position:sticky;top:0;z-index:20}
      [data-home] .home-body {flex:1;display:grid;align-content:center;justify-items:center;padding:clamp(24px,5vh,60px) 20px 28px;gap:26px}
      [data-home] .hero-inner {width:min(720px,100%);display:grid;gap:14px;justify-items:center;text-align:center}
      [data-home] .hero-inner h1 {font-size:clamp(26px,3.2vw,38px);letter-spacing:-0.035em}
      [data-home] .hero-inner p.sub {color:var(--muted);font-size:14.5px}
      [data-home] .composer {width:100%;border:1px solid var(--line-strong);border-radius:14px;background:var(--surface);box-shadow:var(--shadow);padding:12px 12px 10px;display:grid;gap:10px;text-align:left}
      [data-home] .composer textarea {width:100%;min-height:76px;max-height:220px;border:0;outline:none;resize:none;font:inherit;font-size:14.5px;line-height:1.55;color:var(--ink);background:transparent}
      [data-home] .composer-foot {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
      [data-home] .composer-foot label {display:flex;align-items:center;gap:6px;white-space:nowrap}
      [data-home] .composer select {font:inherit;font-size:12.5px;color:var(--ink-2);border:1px solid var(--line);border-radius:7px;background:var(--paper-2);padding:6px 8px;max-width:230px}
      [data-home] .chips {display:flex;gap:6px;flex-wrap:wrap;justify-content:center}
      [data-home] .chips button {font-size:12px;padding:6px 10px;border-radius:7px;border:1px solid var(--line);background:var(--surface);color:var(--muted);max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      [data-home] .chips button:hover {border-color:var(--accent);color:var(--accent)}
      [data-home] .tpl-block {width:min(880px,100%);display:grid;gap:12px}
      [data-home] .tpl-block-head {display:flex;align-items:baseline;justify-content:space-between;gap:12px}
      [data-home] .tpl-block-head h2 {font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
      [data-home] .tpl-block-head a {font-size:12.5px;color:var(--accent)}
      [data-home] .flat-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
      [data-home] .flat-grid {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
      [data-home] .flat-card {border:1px solid var(--line);border-radius:10px;background:var(--surface);padding:11px 12px;display:grid;grid-template-columns:30px minmax(0,1fr) auto;gap:10px;align-items:center}
      [data-home] .flat-card:hover {border-color:var(--line-strong);background:var(--paper-2)}
      [data-home] .flat-ic {width:30px;height:30px;border-radius:8px;background:var(--accent-soft);color:var(--accent);display:grid;place-items:center;font-size:12px;font-weight:700;flex:none}
      [data-home] .flat-body {display:grid;gap:2px;min-width:0}
      [data-home] .flat-body b {font-size:12.8px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      [data-home] .flat-body span {font-size:11.5px;color:var(--muted);overflow:hidden;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical}
      [data-home] .flat-live {font-size:10px;color:var(--accent);border:1px solid var(--accent-soft);background:var(--accent-soft);border-radius:5px;padding:2px 5px}
      [data-home] .home-note {font-size:11.5px;color:var(--faint)}
      @media (max-width:900px) {
        [data-home] {grid-template-columns:1fr}
        [data-home] .home-side {position:fixed;left:0;top:0;bottom:0;width:266px;z-index:50;transform:translateX(-102%);transition:transform .18s ease}
        [data-home] .home-side.is-open {transform:none;box-shadow:0 0 60px rgb(17 17 16 / 25%)}
        [data-home] .home-top {display:flex}
        [data-home] .flat-grid {grid-template-columns:1fr}
        [data-home] .home-body {align-content:start;padding-top:26px}
      }
    </style>
    <aside class="home-side" aria-label="사이드바">
      <a class="home-brand" href="/" data-link>${mark || ''}<span>Moon Builder <em>Cloud</em></span></a>
      <nav class="home-nav" aria-label="주요 메뉴">${nav}</nav>
      <div class="home-cta">${user
        ? `<a class="primary" href="/app?new=1" data-link>${icon('plus', 16)}<span>새 앱</span></a>
           <a href="/app" data-link>${icon('grid', 16)}<span>대시보드</span></a>`
        : `<a class="primary" href="/signup" data-link>${icon('spark', 16)}<span>무료로 시작</span></a>
           <a href="/login" data-link>${icon('user', 16)}<span>로그인</span></a>`}</div>
      <div class="home-foot">
        ${user ? `<div class="avatar">${esc((user.name || 'M').slice(0, 1))}</div>
          <div class="home-foot-text"><b>${esc(user.name || '')}</b><span>${esc(user.email || '')}</span></div>`
          : `<div class="home-foot-text"><b>Moon Builder Cloud</b><span>프롬프트로 앱을 만듭니다</span></div>`}
        <button class="home-min" type="button" data-collapse aria-label="사이드바 접기" title="사이드바 접기">${icon('menu', 15)}</button>
      </div>
    </aside>
    <div class="drawer-back" data-drawer-close hidden></div>
    <div class="home-main">
      <div class="home-top">
        <button class="icon-btn" type="button" data-drawer aria-label="메뉴 열기">${icon('menu', 21)}</button>
        <a href="/" data-link class="home-brand">${mark || ''}<span>Moon Builder</span></a>
        <a class="btn btn-sm ${user ? 'btn-primary' : ''}" href="${user ? '/app' : '/login'}" data-link>${user ? '내 앱' : '로그인'}</a>
      </div>
      <div class="home-body">
        <div class="hero-inner">
          <h1>무엇을 만들까요?</h1>
          <p class="sub">한 줄로 적으면 React 화면·데이터베이스·로그인·공유 주소까지 만들어 드립니다.</p>
          <form class="composer" novalidate>
            <textarea name="prompt" rows="3" required maxlength="12000"
              placeholder="예: 요가 수업의 요일별 예약과 남은 자리를 보여 주는 예약 앱"></textarea>
            <div class="composer-foot">
              <label class="row" style="gap:6px;align-items:center">
                <span class="small muted" style="white-space:nowrap">모델</span>
                <select name="model" aria-label="모델 선택"${models.length ? '' : ' disabled'}>
                  ${models.length
                    ? models.map(m => `<option value="${safe(m.id)}"${m.id === defaultModel ? ' selected' : ''}>${safe(m.label || m.id)}${m.credits ? ` · ${m.credits}크레딧` : ''}</option>`).join('')
                    : '<option>기본 모델</option>'}
                </select>
              </label>
              <button class="btn btn-primary btn-sm" type="submit">${icon('send', 15)} 시작하기</button>
            </div>
          </form>
          <div class="chips">${SAMPLES.map((sample, i) =>
            `<button type="button" data-sample="${i}">${safe(sample)}</button>`).join('')}</div>
          <p class="home-note" data-cost>${user ? `크레딧 ${count(user.credits)}개 남음` : 'Free 플랜은 5크레딧 — 앱 2개까지'}</p>
        </div>
        <section class="tpl-block" id="templates">
          <div class="tpl-block-head"><h2>템플릿에서 시작</h2>
            <a href="/app/templates" data-link>전체 <span data-template-count>—</span>개 보기</a></div>
          <div class="flat-grid" data-templates>${FALLBACK_TEMPLATES.map(([title, desc]) => card({ title, desc })).join('')}</div>
        </section>
      </div>
    </div>
  </div>`

  const page = root.querySelector('[data-home]')
  const side = page.querySelector('.home-side')
  const back = page.querySelector('[data-drawer-close]')
  const form = page.querySelector('.composer')
  const textarea = form.querySelector('textarea')
  const modelPick = form.querySelector('select')
  const events = new AbortController()
  const { signal } = events

  const narrow = () => window.matchMedia('(max-width: 900px)').matches
  function drawer(open) {
    if (narrow()) {
      side.classList.toggle('is-open', open)
      if (back) back.hidden = !open
      document.body.classList.toggle('drawer-open', open)
    } else {
      page.classList.toggle('is-min', open)
      try { localStorage.setItem('mb_sidebar_min', open ? '1' : '0') } catch {}
    }
  }
  page.querySelector('[data-drawer]')?.addEventListener('click', () => drawer(true), { signal })
  page.querySelector('[data-collapse]')?.addEventListener('click', () => drawer(!(narrow() ? side.classList.contains('is-open') : page.classList.contains('is-min'))), { signal })
  back?.addEventListener('click', () => drawer(false), { signal })
  side.querySelectorAll('a[data-link]').forEach(a => a.addEventListener('click', () => drawer(false), { signal }))
  if (!narrow()) {
    try { if (localStorage.getItem('mb_sidebar_min') === '1') page.classList.add('is-min') } catch {}
  }

  function costNote() {
    const picked = models.find(m => m.id === modelPick?.value) || models[0];
    const note = page.querySelector('[data-cost]');
    if (!note || !picked) return;
    const base = picked.credits || 1;
    const rule = state.config?.creditRule || {};
    const freeTokens = count(rule.tokenFree ?? 4000);
    const stepTokens = count(rule.tokenStep ?? 40000);
    note.textContent = `${picked.label || picked.id} · 기본 ${base}크레딧 (${freeTokens}토큰 초과 ${stepTokens}토큰마다 +1)` +
      (user ? ` · 보유 ${count(user.credits)}크레딧` : '');
  }
  modelPick?.addEventListener('change', costNote, { signal });
  costNote();

  page.querySelectorAll('[data-sample]').forEach(button => button.addEventListener('click', () => {
    textarea.value = SAMPLES[button.dataset.sample]
    textarea.focus()
  }, { signal }))

  function start() {
    const prompt = textarea.value.trim()
    if (prompt.length < 10) {
      textarea.value = prompt
      textarea.focus()
      textarea.setAttribute('aria-invalid', 'true')
      return
    }
    try {
      sessionStorage.setItem('mb_prompt', prompt)
      if (modelPick?.value) sessionStorage.setItem('mb_model', modelPick.value)
    } catch {}
    ctx.navigate(user ? '/app?new=1' : '/signup')
  }
  form.addEventListener('submit', event => { event.preventDefault(); start() }, { signal })

  async function load(path, update) {
    try {
      const data = await api(path)
      if (!signal.aborted && page.parentNode === root) update(data)
    } catch { /* 공개 API가 없으면 예시 카드를 그대로 둔다 */ }
  }
  load('/api/templates', ({ templates }) => {
    const items = (templates || []).filter(t => t?.title).slice(0, 4)
    if (items.length) page.querySelector('[data-templates]').innerHTML = items.map(card).join('')
    page.querySelectorAll('[data-template-count]').forEach(el => { el.textContent = count((templates || []).length) })
  })

  return () => events.abort()
}
