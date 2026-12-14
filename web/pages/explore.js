const kinds = new Map([
  ['dashboard', ['대시보드', '#e1eaff', '#8979de', '▥']],
  ['list', ['목록', '#d7f3ec', '#46a397', '☷']],
  ['board', ['보드', '#f0e5ff', '#a172ce', '▤']],
  ['form', ['폼', '#ffecdc', '#dd9562', '✎']],
  ['landing', ['랜딩', '#fce2ec', '#dd7b9d', '✦']],
  ['chat', ['채팅', '#d8f1ff', '#63a1cf', '◌']],
  ['calendar', ['캘린더', '#fff1cf', '#dca744', '▦']],
  ['store', ['스토어', '#dff4dc', '#66a75b', '◇']]
])
const aliases = new Map([['kanban', 'board'], ['table', 'list'], ['landing-page', 'landing']])

function kindOf(item) {
  const key = String(item.kind || '').trim().toLowerCase()
  return aliases.get(key) || key || 'other'
}

function kindInfo(key) {
  return kinds.get(key) || [key === 'other' ? '기타' : key, '#e7eaf0', '#8692a8', '◇']
}

function publicUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return ''
  try {
    const url = new URL(value, window.location.origin)
    return ['https:', 'http:'].includes(url.protocol) ? url.href : ''
  } catch {
    return ''
  }
}

export default async function render(root, ctx) {
  const { state, logo, api, icon, esc } = ctx
  const mark = typeof logo === 'function' ? logo() : logo
  const brand = /^\s*<a\b/i.test(mark) ? mark : `<a class="brand" href="/" aria-label="Moon Builder Cloud 홈">${mark}</a>`
  const numbers = new Intl.NumberFormat('ko-KR')

  root.innerHTML = `
    <div class="site">
      <nav class="site-nav" aria-label="주 메뉴">
        <div class="container site-nav-inner">
          ${brand}
          <div class="row">
            <a href="/pricing">요금제</a>
            <a href="/explore" aria-current="page">둘러보기</a>
          </div>
          <div class="site-actions">
            ${state.user ? '<a class="btn btn-primary" href="/app">대시보드</a>' :
              '<a href="/login">로그인</a><a class="btn btn-primary" href="/signup">무료로 시작하기</a>'}
          </div>
        </div>
      </nav>
      <main class="site-main">
        <section class="container section stack">
          <header class="section-head">
            <h1>퍼블리시된 앱</h1>
            <p class="lead">Moon Builder Cloud로 만든 앱을 직접 열어 볼 수 있습니다.</p>
          </header>
          <div class="row" style="flex-wrap:wrap" role="group" aria-label="앱 종류" data-filters hidden></div>
          <div data-results aria-live="polite"></div>
        </section>
      </main>
      <footer class="site-footer">
        <div class="container row-between">
          <span>© 2026 Moon Builder Cloud</span>
          <div class="row"><a href="/terms">이용약관</a><a href="/privacy">개인정보처리방침</a></div>
        </div>
      </footer>
    </div>`

  const title = root.querySelector('h1')
  const filters = root.querySelector('[data-filters]')
  const results = root.querySelector('[data-results]')

  function card(item) {
    const key = kindOf(item)
    const [label, background, accent, fallback] = kindInfo(key)
    const name = String(item.title || '제목 없는 앱')
    const glyph = String(item.icon || fallback)
    const symbol = /^[a-z][a-z0-9-]{0,39}$/i.test(glyph) ? icon(glyph, 20) || fallback : esc(glyph)
    const url = publicUrl(item.url)
    const views = Number(item.views)
    const count = Number.isSafeInteger(views) && views > 0 ? views : 0
    return `
      <article class="tpl-card">
        <div class="tpl-thumb" aria-hidden="true" style="background:linear-gradient(135deg,${background},${accent})">
          <div class="bar"><i></i><i></i><i></i></div>
          <div class="rowmini"><i></i><i></i><i></i></div>
          <div class="rowmini"><i></i><i></i></div>
        </div>
        <div class="tpl-body stack">
          <div class="row">
            <span class="tpl-icon" aria-hidden="true">${symbol}</span>
            <span class="badge">${esc(label)}</span>
          </div>
          <h2>${esc(name)}</h2>
          <p class="muted">${esc(String(item.description || '앱을 열어 직접 살펴보세요.'))}</p>
          <div class="row-between">
            <span class="small muted">조회 ${numbers.format(count)}회</span>
            ${url ? `<a class="btn btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer"
              aria-label="${esc(name)} 열기 (새 창)">열기</a>` : '<span class="small muted">링크 없음</span>'}
          </div>
          <footer class="small muted">Moon Builder Cloud로 만듦</footer>
        </div>
      </article>`
  }

  async function loadGallery() {
    results.setAttribute('aria-busy', 'true')
    results.innerHTML = '<p class="muted">앱을 불러오는 중입니다…</p>'
    let items
    try {
      const data = await api('/api/public/gallery?limit=24', { method: 'GET' })
      if (!Array.isArray(data.items)) throw new Error()
      items = data.items
    } catch {
      results.innerHTML = `<div class="empty"><p>앱을 불러오지 못했습니다.</p>
        <button class="btn" type="button">다시 시도</button></div>`
      results.querySelector('button').addEventListener('click', loadGallery, { once: true })
      return
    } finally {
      results.removeAttribute('aria-busy')
    }
    title.textContent = `퍼블리시된 앱 ${items.length}개`
    if (!items.length) {
      results.innerHTML = `<div class="empty"><p>아직 퍼블리시된 앱이 없습니다.</p>
        <a class="btn btn-primary" href="/signup">첫 앱 만들기</a></div>`
      return
    }

    const present = new Set(items.map(kindOf))
    const choices = [null, ...[...kinds.keys()].filter(key => present.has(key)),
      ...[...present].filter(key => !kinds.has(key))]
    const buttons = choices.map(key => {
      const button = document.createElement('button')
      button.type = 'button'
      button.className = 'btn'
      button.textContent = key === null ? '전체' : kindInfo(key)[0]
      button.addEventListener('click', () => filter(key))
      return button
    })
    function filter(key) {
      buttons.forEach((button, i) => {
        const active = choices[i] === key
        button.classList.toggle('btn-primary', active)
        button.setAttribute('aria-pressed', String(active))
      })
      const visible = key === null ? items : items.filter(item => kindOf(item) === key)
      results.innerHTML = `<div class="gallery">${visible.map(card).join('')}</div>`
    }
    filters.replaceChildren(...buttons)
    filters.hidden = false
    filter(null)
  }

  await loadGallery()
}
