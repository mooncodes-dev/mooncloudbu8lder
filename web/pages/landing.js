import { thumbMarkup } from './template-preview.js'
const PLANS = [
  { name: 'Free', usd: 0, items: ['5크레딧', '앱 2개', 'Moon Builder 배지 표시'] },
  { name: 'Pro', usd: 19, items: ['100크레딧', '앱 20개', '커스텀 주소', '배지 제거'] },
  { name: 'Studio', usd: 49, items: ['400크레딧', '앱 무제한', '우선 큐'] },
]

const STEPS = [
  ['프롬프트', '00:00', '“수업별 정원과 남은 자리를 보여 주는 예약 앱을 만들어 줘”처럼 필요한 화면을 적으세요.'],
  ['생성', '00:30', 'React 화면과 예약 정보를 담을 데이터베이스가 만들어집니다. 미리보기에서 직접 예약해 보세요.'],
  ['배포', '03:00', '퍼블리시를 누르면 공유 주소가 생깁니다. 수강생은 링크를 열고 로그인해 수업을 고릅니다.'],
]

const FEATURES = [
  ['데이터베이스', '예약 날짜, 인원, 연락처를 저장합니다. 페이지를 다시 열어도 입력한 내역이 남습니다.'],
  ['로그인과 인증', '회원가입과 로그인 화면을 붙이고, 로그인한 회원에게 본인의 예약 내역을 보여 주세요.'],
  ['버전 복원', '수정 전 화면이 더 좋았다면 버전 기록에서 원하는 시점을 골라 앱을 되돌리세요.'],
  ['퍼블리시와 OG 미리보기', '호스팅된 앱 주소를 공유하면 메신저에서 앱 제목과 설명을 미리 볼 수 있습니다.'],
  ['MCP 도구 7종', 'MCP를 지원하는 편집기에서 Moon Builder Cloud에 연결해 프로젝트를 다루세요.'],
  ['크레딧 원장', '생성에 쓴 크레딧과 충전 내역을 날짜별로 확인하고 남은 잔액을 살펴보세요.'],
]

const FAQ = [
  ['처음에 얼마나 쓸 수 있나요?', 'Free로 가입하면 5크레딧이 제공됩니다. 앱은 2개까지 만들 수 있습니다.'],
  ['프롬프트에는 무엇을 적나요?', '누가 어떤 정보를 입력하고 무엇을 확인할지 적어 주세요. 예를 들어 “회원이 수업을 예약하면 강사가 날짜별 명단을 볼 수 있게 해 줘”라고 써 보세요.'],
  ['3분 안에 어떤 앱이 만들어지나요?', '3분은 간단한 앱을 만들어 링크를 받는 예시 시간입니다. 화면 수와 요청 내용, 대기 중인 작업 수에 따라 달라집니다.'],
  ['서버를 따로 준비해야 하나요?', '데이터베이스와 로그인, 호스팅이 포함됩니다. 퍼블리시하면 브라우저에서 열 수 있는 주소가 생깁니다.'],
  ['수정하기 전으로 돌아갈 수 있나요?', '버전 기록에서 이전 버전을 선택해 복원할 수 있습니다.'],
  ['내 주소로 앱을 공유할 수 있나요?', 'Pro에서는 커스텀 주소를 설정하고 앱에 표시되는 Moon Builder 배지를 제거할 수 있습니다.'],
  ['초대해서 수익을 받을 수 있나요?', '내 추천 링크로 가입한 사람이 유료 요금제를 결제하면 결제액의 25%가 파트너 커미션으로 쌓입니다. 대시보드의 파트너 메뉴에서 링크를 복사하고 정산을 요청할 수 있습니다. 직접 추천한 1단계만 해당합니다.'],
]

const SAMPLE_TEMPLATES = [
  ['수업 예약', '수업별 정원과 남은 자리를 확인하고 예약합니다.'],
  ['주문 관리', '결제부터 발송까지 주문 상태를 한곳에서 확인합니다.'],
  ['팀 업무 보드', '담당자와 마감일을 정하고 진행 상황을 나눕니다.'],
  ['독서 기록', '읽은 책과 기억에 남는 문장을 월별로 모읍니다.'],
  ['고객 상담 일지', '고객별 문의 내용과 다음 연락 날짜를 기록합니다.'],
  ['행사 참가 신청', '참가 신청을 받고 회차별 명단을 확인합니다.'],
].map(([title, desc]) => ({ title, desc }))

const SAMPLE_APPS = [
  ['연남 공방', '주말 도예 수업 예약과 잔여석 안내'],
  ['목요일 독서회', '매주 읽은 책과 모임별 토론 기록'],
  ['동네 마켓', '농산물 공동 주문과 수령 일정 관리'],
].map(([title, description]) => ({ title, description }))

const DEMOS = [
  {
    label: '주문 관리', prompt: '쇼핑몰의 주간 매출과 최근 주문을 보여 줘', title: '주문 현황',
    kpis: [['주간 매출', '₩2,840,000'], ['주문', '86건'], ['발송 대기', '12건']],
    bars: [42, 61, 38, 70, 59, 94, 82], rows: [['린넨 셔츠 · 2장', '결제 완료'], ['캔버스 백 · 1개', '발송 대기']],
  },
  {
    label: '수업 예약', prompt: '요가 수업의 요일별 예약과 남은 자리를 보여 줘', title: '수업 예약',
    kpis: [['이번 주', '70석'], ['예약', '56명'], ['남은 자리', '14석']],
    bars: [60, 90, 70, 80, 60, 100, 100], rows: [['09:00 아침 요가', '2석 남음'], ['19:00 빈야사', '예약 마감']],
  },
  {
    label: '팀 업무', prompt: '우리 팀의 업무 진행률과 오늘 할 일을 정리해 줘', title: '팀 업무',
    kpis: [['전체 업무', '32건'], ['완료', '24건'], ['진행률', '75%']],
    bars: [20, 35, 42, 51, 67, 68, 75], rows: [['첫 화면 시안 검토', '진행 중'], ['주간 보고서 작성', '완료']],
  },
]

export default async function render(root, ctx) {
  const { api, state, esc, logo } = ctx
  const safe = value => esc(String(value ?? ''))
  const count = value => Number.isFinite(Number(value)) && Number(value) >= 0
    ? Math.floor(Number(value)).toLocaleString('ko-KR') : '—'
  const mark = typeof logo === 'function' ? logo() : logo || ''
  const brand = `<a class="brand" href="/" data-link>${mark}${/Moon Builder/i.test(mark) ? '' : 'Moon Builder Cloud'}</a>`
  const signup = '<a class="btn btn-primary btn-lg" href="/signup" data-link>무료로 시작 — 5크레딧</a>'
  const explore = '<a class="btn btn-lg" href="/explore" data-link>템플릿 <span data-template-count>33</span>개 보기</a>'
  const heading = (label, title, link = '') => `<div class="section-head"><div>
    <div class="eyebrow">${label}</div><h2>${title}</h2></div>${link}</div>`

  function publicUrl(value) {
    if (typeof value !== 'string' || !value.trim()) return '/explore'
    try {
      const url = new URL(value, window.location.origin)
      if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return safe(url.href)
    } catch {}
    return '/explore'
  }

  function cards(items, gallery = false) {
    return items.map((item, i) => {
      const live = !gallery && /^\/p\/[a-z0-9-]+\/$/i.test(String(item.liveUrl || '')) ? item.liveUrl : ''
      const href = live || (gallery ? publicUrl(item.url) : '/explore')
      const meta = gallery && item.views != null ? `조회 ${count(item.views)}회` : ''
      const link = live ? ` href="${safe(href)}" target="_blank" rel="noopener noreferrer"` : ` href="${href}" data-link`
      const shot = gallery
        ? `<div class="tpl-thumb" aria-hidden="true">
          <div class="bar" style="width:${42 + i * 5}%"></div>
          ${[0, 1, 2].map(n => `<div class="rowmini"><span style="width:${30 + (i * 17 + n * 23) % 50}%"></span><span></span></div>`).join('')}
        </div>`
        : thumbMarkup(item, live ? '라이브 예시' : '템플릿')
      const badge = live ? '<span class="badge ok">예시 열기</span>' : ''
      return `<a class="tpl-card"${link}>
        ${shot}
        <div class="tpl-body"><span class="tpl-icon tpl-icon-sm" aria-hidden="true">0${i + 1}</span>
          <div><h3>${safe(item.title)}</h3><p>${safe(gallery ? item.description : item.desc)}</p>
          ${meta ? `<span class="small muted">${meta}</span>` : ''}${badge}</div></div>
      </a>`
    }).join('')
  }

  function stats(data) {
    return [['가입자', data.users], ['프로젝트', data.projects], ['배포된 앱', data.published], ['생성 횟수', data.generations]]
      .map(([label, value]) => `<div><strong>${count(value)}</strong><span>${label}</span></div>`).join('')
  }

  function preview(demo) {
    return `<div class="demo-top"><strong>${safe(demo.title)}</strong><span>이번 주</span></div>
      <div class="demo-content">
        <div class="demo-kpis">${demo.kpis.map(([k, v]) => `<div class="demo-kpi"><small>${k}</small><strong>${v}</strong></div>`).join('')}</div>
        <div class="demo-chart" role="img" aria-label="월요일부터 일요일까지의 추이">
          ${demo.bars.map((height, i) => `<i title="${'월화수목금토일'[i]}요일" style="height:${height}%"></i>`).join('')}
        </div>
        <div class="demo-list">${demo.rows.map(([name, status]) => `<div><span>${name}</span><span>${status}</span></div>`).join('')}</div>
      </div>`
  }

  root.innerHTML = `<div class="site" data-landing lang="ko">
    <style>
      [data-landing] .feature-grid {grid-template-columns:repeat(2,minmax(0,1fr))}
      [data-landing] section[id] {scroll-margin-top:5rem}
      [data-landing] .prompt-line {display:flex;align-items:center;gap:8px}
      [data-landing] .prompt-line input {flex:1;min-width:0;width:100%;font:inherit;color:inherit;background:transparent;border:0}
      [data-landing] [data-suggestions] {display:flex;gap:6px;flex-wrap:wrap;margin:10px 0 16px}
      [data-landing] [data-suggestions] button {border-radius:4px}
      [data-landing] .demo-chart i {display:block;flex:1;background:var(--accent,#16543f)}
      [data-landing] .demo-top strong {overflow:hidden;white-space:nowrap;text-overflow:ellipsis;max-width:75%}
      [data-landing] .demo-kpi strong {font-size:clamp(.75rem,1.12vw,1rem)}
      [data-landing] .tpl-body {overflow-wrap:anywhere}
      @media (max-width:680px) {[data-landing] .feature-grid {grid-template-columns:1fr}}
    </style>
    <header class="site-nav"><div class="container site-nav-inner">
      ${brand}
      <nav class="site-links" aria-label="페이지 목차">
        <a href="#features" data-link>기능</a><a href="#templates" data-link>템플릿</a><a href="#pricing" data-link>요금제</a>
      </nav>
      <div class="site-actions">${state.user
        ? '<a class="btn btn-primary btn-sm" href="/dashboard" data-link>대시보드</a>'
        : '<a class="btn btn-sm" href="/login" data-link>로그인</a><a class="btn btn-ink btn-sm" href="/signup" data-link>시작하기</a>'}
      </div>
    </div></header>
    <main class="site-main">
      <section class="hero"><div class="container hero-grid">
        <div class="hero-copy">
          <div class="eyebrow">Moon Builder Cloud</div>
          <h1>말로 쓰면,<br> 앱이 됩니다.</h1>
          <p class="lead">프롬프트 한 줄로 React 앱과 데이터베이스, 로그인, 배포까지. 3분이면 링크가 생깁니다.</p>
          <div class="hero-actions">${signup}${explore}</div>
          <p class="hero-note">무료 플랜으로 앱 2개까지 만들 수 있습니다.</p>
        </div>
        <div class="prompt-card">
          <div class="prompt-card-head"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span role="status" data-status>앱 미리보기 예시</span></div>
          <div class="prompt-body">
            <form class="prompt-line"><input type="text" aria-label="앱 프롬프트" maxlength="100" required
              placeholder="만들고 싶은 앱을 적으세요" value="${safe(DEMOS[0].prompt)}">
              <button class="btn btn-ink btn-sm" type="submit">실행</button></form>
            <div data-suggestions>${DEMOS.map((d, i) => `<button class="btn btn-sm" type="button" data-demo="${i}">${d.label}</button>`).join('')}</div>
            <div class="demo-app">${preview(DEMOS[0])}</div>
          </div>
        </div>
      </div></section>
      <div class="container">
        <div class="stat-row" data-stats>${stats({ users: 1240, projects: 3280, published: 910, generations: 8640 })}</div>
        <p class="small muted" data-uptime>서비스 이용 통계 예시</p>
        <section class="section">
          ${heading('만드는 순서', '첫 문장부터 공유 링크까지 3분')}
          <div class="steps">${STEPS.map(([title, time, desc], i) => `<div class="step">
            <div class="step-num">0${i + 1}</div><h3>${title}</h3><span class="small muted">${time}</span><p>${desc}</p></div>`).join('')}</div>
        </section>
        <section class="section" id="features">
          ${heading('기능', '앱을 만들고 운영하는 6가지 기능')}
          <div class="feature-grid">${FEATURES.map(([title, desc]) => `<div class="feature"><div><h3>${title}</h3><p>${desc}</p></div></div>`).join('')}</div>
        </section>
        <section class="section" id="templates">
          ${heading('템플릿', '첫 화면을 골라 시작하세요', '<a class="btn btn-sm" href="/explore" data-link>전체 <span data-template-count>33</span>개</a>')}
          <div class="card-grid" data-templates>${cards(SAMPLE_TEMPLATES)}</div>
        </section>
        <section class="section">
          ${heading('공개 갤러리', 'Moon Builder Cloud로 만든 앱')}
          <p class="rule-label" data-sample>앱 구성 예시</p>
          <div class="card-grid" data-gallery>${cards(SAMPLE_APPS, true)}</div>
        </section>
        <section class="section" id="pricing">
          ${heading('요금제', '한 달에 몇 개의 앱을 만드시나요?')}
          <div class="price-grid">${PLANS.map(plan => `<article class="price">
            <div class="price-head"><h3>${plan.name}</h3></div>
            <div class="amount">USD ${plan.usd} <small>/ 월</small></div>
            <ul>${plan.items.map(item => `<li>${item}</li>`).join('')}</ul>
            <a class="btn ${plan.name === 'Pro' ? 'btn-primary' : 'btn-ink'}" href="/signup" data-link>시작하기</a></article>`).join('')}</div>
        </section>
        <section class="section">
          ${heading('FAQ', '자주 묻는 질문')}
          <div class="faq">${FAQ.map(([question, answer]) => `<details><summary>${question}</summary><p>${answer}</p></details>`).join('')}</div>
        </section>
      </div>
      <section class="cta-band"><div class="container cta-inner">
        <h2>첫 앱을 한 줄로 적어 보세요.</h2>${signup}
      </div></section>
    </main>
    <footer class="site-footer"><div class="container footer-grid">
      <div>${brand}<p class="small muted">Moon Builder Cloud · 대한민국</p></div>
      <nav class="footer-links" aria-label="하단 메뉴"><a href="/terms" data-link>이용약관</a><a href="/privacy" data-link>개인정보처리방침</a>
        <a href="/explore" data-link>템플릿</a><a href="/pricing" data-link>요금제</a>
        <a href="/app/partner" data-link>파트너</a></nav>
    </div></footer>
  </div>`

  const page = root.querySelector('[data-landing]')
  const find = selector => page.querySelector(selector)
  const input = find('input')
  const app = find('.demo-app')
  const status = find('[data-status]')
  const events = new AbortController()
  const { signal } = events
  let timer, pending = ''

  function stop() {
    clearInterval(timer)
    pending = ''
    app.style.visibility = ''
    status.textContent = '앱 미리보기 예시'
  }

  function play(prompt, demo) {
    if (!prompt) return input.focus()
    stop()
    const letters = Array.from(prompt)
    let cursor = 0
    function reveal() {
      stop()
      input.value = prompt
      app.innerHTML = preview(demo)
      status.textContent = '미리보기 예시 완성'
    }
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return reveal()
    pending = prompt
    app.style.visibility = 'hidden'
    status.textContent = '프롬프트 입력 중…'
    input.value = ''
    timer = setInterval(() => {
      input.value += letters[cursor++]
      if (cursor === letters.length) reveal()
    }, 28)
  }

  find('.site-links').addEventListener('click', event => event.stopPropagation(), { signal })
  input.addEventListener('input', stop, { signal })
  find('[data-suggestions]').addEventListener('click', event => {
    const button = event.target.closest('[data-demo]')
    if (!button) return
    const demo = DEMOS[button.dataset.demo]
    play(demo.prompt, demo)
  }, { signal })
  find('form').addEventListener('submit', event => {
    event.preventDefault()
    const prompt = pending || input.value.trim()
    const demo = DEMOS.find(d => d.prompt === prompt)
      || (/예약|수업|일정/.test(prompt) ? DEMOS[1] : /주문|매출|쇼핑/.test(prompt) ? DEMOS[0] : DEMOS[2])
    play(prompt, prompt === demo.prompt ? demo : { ...demo, title: prompt })
  }, { signal })

  async function load(path, update) {
    try {
      const data = await api(path)
      if (!signal.aborted && page.parentNode === root) update(data)
    } catch { /* Keep the examples visible when the public endpoint is unavailable. */ }
  }
  load('/api/public/stats', data => {
    if (![data.users, data.projects, data.published, data.generations].every(n => Number.isFinite(n) && n >= 0)) return
    find('[data-stats]').innerHTML = stats(data)
    find('[data-uptime]').textContent = Number.isFinite(data.uptimeDays) ? `서비스 운영 ${count(data.uptimeDays)}일` : ''
  })
  load('/api/templates', ({ templates }) => {
    const items = templates.filter(t => t?.title).slice(0, 6)
    if (items.length) find('[data-templates]').innerHTML = cards(items)
    root.querySelectorAll('[data-template-count]').forEach(el => { el.textContent = String(templates.length) })
  })
  load('/api/public/gallery', ({ items }) => {
    const published = items.filter(item => item?.title && item.url).slice(0, 3)
    if (!published.length) return
    find('[data-gallery]').innerHTML = cards(published, true)
    find('[data-sample]').remove()
  })

  return () => {
    events.abort()
    stop()
  }
}
