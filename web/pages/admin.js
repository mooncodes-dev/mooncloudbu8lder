export default async function render(root, ctx) {
  const { api, fmt, esc, shell, bindShell, toast, confirmDialog } = ctx
  const tabs = { users: '사용자', projects: '프로젝트', jobs: '생성 작업', ledger: '크레딧 원장',
    partners: '파트너', payouts: '정산', health: '시스템' }
  const plans = { free: '무료', pro: 'Pro', studio: 'Studio' }
  const filters = { users: '', projects: '', plan: '', status: '', partners: '', payoutStatus: '' }
  const rateSteps = [20, 25, 30, 35]
  const payoutLabels = { pending: '대기', paid: '지급 완료', rejected: '반려' }
  const busy = new Set()
  let tab = 'users', items = [], timer, disposed = false, listVersion = 0, summaryVersion = 0
  const text = v => esc(String(v ?? '—'))
  const formatNumber = fmt.num || fmt.number || fmt.int || fmt.n || (n => n.toLocaleString('ko-KR'))
  const num = v => text(formatNumber(Number(v ?? 0)))
  const money = v => text(fmt.money(Number(v ?? 0)))
  const date = v => v ? text((fmt.dateTime || fmt.datetime || fmt.date || (d => new Date(d).toLocaleString('ko-KR')))(v)) : '—'
  const owner = v => text(v?.email || v?.name || v)
  const small = s => `<div class="small muted">${s}</div>`
  const empty = label => `<div class="empty">${label}</div>`
  const skeleton = `<div class="stack" aria-busy="true" aria-label="불러오는 중">${'<progress class="progress"></progress>'.repeat(3)}</div>`
  const button = (action, label, cls = 'btn-quiet', attrs = '') =>
    `<button type="button" class="btn btn-sm ${cls}" data-action="${action}" ${attrs}>${label}</button>`
  const failure = err => `<div class="callout bad">${text(err?.message || '데이터를 불러오지 못했습니다.')} ${button('refresh', '다시 시도')}</div>`
  const options = value => Object.entries(plans).map(([key, label]) =>
    `<option value="${key}" ${value === key ? 'selected' : ''}>${label}</option>`).join('')
  const labels = { active: '활성', suspended: '정지', done: '완료', error: '오류', failed: '실패', running: '실행 중',
    queued: '대기 중', pending: '대기 중', paid: '지급 완료', rejected: '반려', canceled: '취소', cancelled: '취소', published: '공개', draft: '초안',
    building: '빌드 중', ready: '준비 완료', unpublished: '비공개', archived: '보관', disabled: '비활성' }
  function badge(status) {
    const cls = ['active', 'done', 'published', 'ready'].includes(status) ? 'ok'
      : ['error', 'failed', 'suspended', 'disabled'].includes(status) ? 'bad' : 'warn'
    return `<span class="badge ${cls}">${text(Object.hasOwn(labels, status) ? labels[status] : status)}</span>`
  }
  function table(headings, rows) {
    const heads = headings.map(h => `<th scope="col">${h}</th>`).join('')
    return `<div class="table-wrap"><table class="table"><thead><tr>${heads}</tr></thead><tbody>${rows}</tbody></table></div>`
  }
  const tr = (cells, id = null) => `<tr${id == null ? '' : ` data-id="${text(id)}"`}>${cells.map(c => `<td>${c}</td>`).join('')}</tr>`
  const numeric = s => `<span class="num">${s}</span>`
  const green = '#139865', ink = '#22332e'
  const dot = color => `<svg width="10" height="10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="${color}"/></svg>`
  function chart(data, grouped) {
    if (!data.length) return empty('표시할 데이터가 없습니다.')
    const format = grouped ? num : money
    const step = Math.max(1, Math.ceil(Math.max(...data.flatMap(d => d.values)) / 3))
    const left = grouped ? 46 : Math.min(145, Math.max(68, format(step * 3).length * 7 + 14))
    const slot = (514 - left) / data.length, width = Math.min(grouped ? 11 : 38, slot * (grouped ? .34 : .58))
    const grid = [0, 1, 2, 3].map(i => {
      const y = 140 - i * 40
      return `<line x1="${left}" x2="514" y1="${y}" y2="${y}" stroke="currentColor" stroke-opacity=".16" stroke-width=".7"/>
        <text x="${left - 8}" y="${y + 4}" text-anchor="end">${format(step * i)}</text>`
    }).join('')
    const bars = data.map(({ label, values }, i) => {
      const x = left + slot * (i + .5)
      const rects = values.map((value, j) => {
        const h = 40 * value / step, offset = grouped ? (j ? 1 : -width - 1) : -width / 2
        return `<rect x="${x + offset}" y="${140 - h}" width="${width}" height="${h}" rx="2" fill="${j ? ink : green}">
          <title>${text(label)} ${grouped ? (j ? '생성' : '가입') : '결제'} ${format(value)}</title></rect>`
      }).join('')
      return `${rects}<text x="${x}" y="161" text-anchor="middle">${text(label)}</text>`
    }).join('')
    return `<svg viewBox="0 0 520 170" width="100%" fill="currentColor" font-size="10" role="img"
      aria-label="${grouped ? '최근 14일 일별 가입 및 생성 수' : '최근 6개월 월별 결제액'}">${grid}${bars}</svg>`
  }
  function summary({ kpis: k, plans: p, series }) {
    const rate = k.successRate > 0 && k.successRate <= 1 ? k.successRate * 100 : k.successRate
    const cards = [
      ['사용자', num(k.users), `최근 7일 +${num(k.newUsers7d)}`],
      ['유료 구독', num(k.payingUsers), `Pro ${num(p.pro)} · Studio ${num(p.studio)}`],
      ['MRR', money(k.mrrCents), `누적 결제 ${money(k.revenueCents)}`],
      ['퍼블리시 앱', num(k.published), `전체 프로젝트 ${num(k.projects)}`],
      ['생성 성공률', `${num(Math.round(rate * 10) / 10)}%`, `전체 생성 ${num(k.generations)}건`],
      ['크레딧 사용', num(k.creditsSpent), `발급 ${num(k.creditsIssued)} 대비`]
    ]
    const daily = series.signups.map((count, i) => {
      const day = new Date()
      day.setDate(day.getDate() - series.signups.length + 1 + i)
      return { label: `${day.getMonth() + 1}/${day.getDate()}`, values: [count, series.generations[i] ?? 0] }
    })
    const monthly = series.revenue.slice(-6).map(({ label, cents }) => ({ label, values: [cents] }))
    return `<div class="kpis">${cards.map(([label, value, sub]) =>
      `<div class="kpi"><span class="muted small">${label}</span><strong class="num">${value}</strong>${small(sub)}</div>`).join('')}</div>
      <div class="split-2"><section class="panel"><div class="panel-head"><h2>14일 가입·생성</h2>
      <div class="row small">${dot(green)} 가입 ${dot(ink)} 생성</div></div>${chart(daily, true)}</section>
      <section class="panel"><div class="panel-head"><h2>최근 6개월 결제</h2></div>${chart(monthly, false)}</section></div>`
  }
  function usersRow({ user: u, projects, spent, generations }) {
    const admin = u.role === 'admin', suspended = u.status === 'suspended'
    const disabled = busy.has(`users/${u.id}`) ? 'disabled' : ''
    const controls = `<div class="row">${button('role', admin ? '관리자 해제' : '관리자 지정', 'btn-quiet', disabled)}
      ${button('status', suspended ? '활성화' : '정지', suspended ? 'btn-quiet' : 'btn-danger', disabled)}</div>`
    return tr([
      `${text(u.name || u.email)} ${admin ? '<span class="badge">관리자</span>' : ''}${small(text(u.email))}`,
      `<select class="select" aria-label="${text(u.email)} 요금제" data-action="plan" ${disabled}>${options(u.plan)}</select>`,
      `<div class="row">${numeric(num(u.credits))}${button('credits', '+10', 'btn-quiet', `data-delta="10" ${disabled}`)}
        ${button('credits', '-10', 'btn-quiet', `data-delta="-10" ${disabled}`)}</div>${small(`사용 ${num(spent)}`)}`,
      numeric(num(projects)), numeric(num(generations)), badge(u.status),
      `${date(u.createdAt)}${small(`최근 로그인 ${date(u.lastLoginAt)}`)}`, controls
    ], u.id)
  }
  function projectRow(p) {
    return tr([`${text(p.title || p.name)}${small(text(p.slug || p.name))}`, owner(p.owner), badge(p.status),
      p.built ? '완료' : '미빌드', p.published ? badge('published') : badge('unpublished'), numeric(num(p.views)), date(p.updatedAt),
      p.published ? button('unpublish', '공개 중지', 'btn-danger', busy.has(`projects/${p.id}`) ? 'disabled' : '') : '—'], p.id)
  }
  function jobRow(j) {
    const error = String(j.error || '')
    return tr([`${text(j.kind)}${small(text(j.id))}`, owner(j.owner), text(j.projectId), badge(j.status),
      text(j.stage), text(j.provider), date(j.createdAt), numeric(j.ms == null ? '—' : `${num(Math.round(j.ms / 10) / 100)}s`),
      error ? `<span class="small" title="${text(error)}">${text(error.slice(0, 64))}${error.length > 64 ? '…' : ''}</span>` : '—'])
  }
  function ledgerRow(l) {
    return tr([date(l.createdAt), text(l.email), text(l.kind), numeric(`${l.delta > 0 ? '+' : ''}${num(l.delta)}`),
      numeric(num(l.balanceAfter)), text(l.note || '—')])
  }
  function partnerRow(p) {
    const u = p.user || {}
    const rateControl = `<select class="select" aria-label="${text(u.email)} 파트너 요율" data-action="rate"
      ${busy.has(`partners/${u.id}`) ? 'disabled' : ''}>${rateSteps.map(step =>
        `<option value="${step}" ${p.rate === step ? 'selected' : ''}>${step}%</option>`).join('')}</select>`
    return tr([
      `${text(u.name || u.email)}${small(text(u.email))}`,
      `<span class="mono">${text(p.code || '—')}</span>`,
      rateControl,
      numeric(num(p.joined)), numeric(num(p.converted)),
      numeric(money(p.earnedCents)), numeric(money(p.availableCents))
    ], u.id)
  }
  function payoutRow(p) {
    const status = p.status
    const controls = status === 'pending'
      ? `<div class="row">${button('payout-paid', '지급 완료', 'btn-primary')}${button('payout-reject', '반려', 'btn-danger')}</div>`
      : `<span class="small muted">${p.reason ? text(p.reason) : '—'}</span>`
    return tr([
      `${date(p.createdAt)}${small(p.reviewedAt ? `처리 ${date(p.reviewedAt)}` : '')}`,
      `${text(p.user?.name || p.user?.email)}${small(text(p.user?.email))}`,
      numeric(money(p.amountCents)),
      `${text(p.bank)} ${text(p.accountNumber)}${small(`예금주 ${text(p.holder)}`)}`,
      badge(status), controls
    ], p.id)
  }
  function healthTable(h) {
    const warnings = [
      !h.providerConfigured && '생성 서비스 연결이 설정되지 않았습니다. 제공업체 설정과 API 키를 확인하세요.',
      h.secretKeyEphemeral && '임시 비밀 키를 사용 중입니다. 재시작 후에도 같은 키를 사용할 수 있도록 고정 비밀 키를 설정하세요.'
    ].filter(Boolean).map(s => `<div class="callout warn">${s}</div>`).join('')
    const rows = [
      ['버전', text(h.version)], ['실행 환경', text(h.env)], ['가동 시간', `${num(Math.floor(h.uptimeSec / 86400))}일 ${num(Math.floor(h.uptimeSec / 3600) % 24)}시간`],
      ['생성 서비스', `${text(h.provider)} · ${h.providerConfigured ? '설정 완료' : '미설정'}`], ['모델', text(h.model)],
      ['데이터베이스 크기', `${num(h.db.sizeBytes)} 바이트`], ['진행 중인 작업', num(h.jobs.active)],
      ['Node.js', text(h.build.node)], ['빌드 런타임', h.build.runtimeReady ? badge('ready') : badge('pending')],
      ['앱 DB · 앱 수', num(h.appDb.apps)], ['앱 DB · 레코드 수', num(h.appDb.records)], ['비밀 키', h.secretKeyEphemeral ? '임시' : '고정']
    ]
    return warnings + table(['항목', '값'], rows.map(row => tr(row)).join(''))
  }
  const tables = {
    users: [['사용자', '요금제', '크레딧', '프로젝트', '생성', '상태', '가입일', '관리'], usersRow],
    projects: [['프로젝트', '소유자', '상태', '빌드', '공개 여부', '조회수', '수정일', '관리'], projectRow],
    jobs: [['작업', '소유자', '프로젝트', '상태', '단계', '제공업체', '시작일', '소요 시간', '오류'], jobRow],
    ledger: [['일시', '사용자', '유형', '변동', '잔액', '메모'], ledgerRow],
    partners: [['파트너', '추천 코드', '요율', '초대', '유료 전환', '누적 커미션', '정산 가능'], partnerRow],
    payouts: [['요청일', '파트너', '금액', '계좌', '상태', '관리'], payoutRow]
  }
  root.innerHTML = shell('/admin', `<div class="page stack" data-admin>
    <header class="page-head"><div><div class="small muted mono">OPERATIONS</div><h1>관리자 콘솔</h1>
    <div class="small muted" data-time>데이터를 불러오는 중입니다.</div></div>
    <button type="button" class="btn btn-primary" data-action="refresh">새로고침</button></header>
    <div class="stack" data-summary><div class="kpis">${`<div class="kpi">${skeleton}</div>`.repeat(6)}</div>
    <div class="split-2">${`<div class="panel">${skeleton}</div>`.repeat(2)}</div></div>
    <section class="panel stack"><nav class="tabs" aria-label="관리 메뉴" data-tabs></nav>
    <div data-tools></div><div class="stack" data-results aria-live="polite">${skeleton}</div></section></div>`)
  const unbind = bindShell(root)
  const page = root.querySelector('[data-admin]')
  const find = key => page.querySelector(`[data-${key}]`)
  const results = find('results')
  function controls() {
    find('tabs').innerHTML = Object.entries(tabs).map(([key, label]) =>
      `<button type="button" class="tab${tab === key ? ' is-active' : ''}" data-action="tab" data-tab="${key}" aria-pressed="${tab === key}">${label}</button>`).join('')
    let html = ''
    if (tab === 'users' || tab === 'projects') {
      const placeholder = tab === 'users' ? '이름 또는 이메일 검색' : '프로젝트 검색'
      html = `<div class="row"><label class="searchbox grow"><input type="search" data-action="search" aria-label="${placeholder}"
        placeholder="${placeholder}" value="${text(filters[tab])}"></label>${tab === 'users' ? `<select class="select" data-action="plan-filter"
        aria-label="요금제 필터"><option value="">전체 요금제</option>${options(filters.plan)}</select>` : ''}</div>`
    } else if (tab === 'jobs') {
      html = `<div class="chips">${['', 'done', 'error', 'running'].map(s =>
        `<button type="button" class="chip${filters.status === s ? ' is-active' : ''}" data-action="job-filter" data-status="${s}"
        aria-pressed="${filters.status === s}">${labels[s] || '전체'}</button>`).join('')}</div>`
    } else if (tab === 'partners') {
      html = `<div class="row"><label class="searchbox grow"><input type="search" data-action="search"
        aria-label="파트너 이메일·이름·추천 코드 검색" placeholder="이메일·이름·추천 코드 검색" value="${text(filters.partners)}"></label></div>`
    } else if (tab === 'payouts') {
      html = `<div class="chips">${['pending', 'paid', 'rejected', ''].map(s =>
        `<button type="button" class="chip${filters.payoutStatus === s ? ' is-active' : ''}" data-action="payout-filter" data-status="${s}"
        aria-pressed="${filters.payoutStatus === s}">${s ? payoutLabels[s] : '전체'}</button>`).join('')}</div>`
    }
    find('tools').hidden = !html
    find('tools').innerHTML = html
  }
  function drawRows() {
    const [heads, row] = tables[tab]
    results.innerHTML = items.length ? table(heads, items.map(row).join('')) : empty(`${tabs[tab]} 내역이 없습니다.`)
  }
  async function loadList() {
    clearTimeout(timer)
    const version = ++listVersion
    const query = { users: { q: filters.users.trim(), plan: filters.plan }, projects: { q: filters.projects.trim() },
      jobs: { status: filters.status }, ledger: { limit: 60 }, partners: { q: filters.partners.trim() },
      payouts: { status: filters.payoutStatus } }[tab]
    items = []
    results.innerHTML = skeleton
    try {
      const data = await api(`/api/admin/${tab}${query ? '?' + new URLSearchParams(query) : ''}`, { method: 'GET' })
      if (disposed || version !== listVersion) return
      if (tab === 'health') results.innerHTML = healthTable(data)
      else { items = data.items; drawRows() }
    } catch (err) {
      if (!disposed && version === listVersion) results.innerHTML = failure(err)
    }
  }
  async function loadSummary() {
    const version = ++summaryVersion
    try {
      const data = await api('/api/admin/overview', { method: 'GET' })
      if (disposed || version !== summaryVersion) return
      find('summary').innerHTML = summary(data)
      find('time').textContent = `마지막 새로고침 ${new Date().toLocaleTimeString('ko-KR')}`
    } catch (err) {
      if (disposed || version !== summaryVersion) return
      find('summary').innerHTML = failure(err)
      find('time').textContent = '개요를 불러오지 못했습니다.'
    }
  }
  function refresh() { loadSummary(); loadList() }
  async function confirm(title, message, run, danger = false) {
    let started = false
    const onConfirm = () => {
      if (disposed || started) return
      started = true
      return run()
    }
    const ok = await (confirmDialog.length >= 2 ? confirmDialog(title, message)
      : confirmDialog({ title, message, confirmText: '확인', danger, onConfirm }))
    if (ok === true) await onConfirm()
  }
  async function save(section, id, patch) {
    const key = `${section}/${id}`, user = section === 'users'
    if (disposed || busy.has(key)) return
    busy.add(key)
    const version = listVersion
    if (tab === section && items.length) drawRows()
    try {
      const path = `/api/admin/${section}/${encodeURIComponent(id)}`
      const data = await api(user ? path : `${path}/unpublish`, user ? { method: 'PATCH', body: patch } : { method: 'POST' })
      if (disposed) return
      toast(user ? '사용자 정보를 변경했습니다.' : '프로젝트 공개를 중지했습니다.')
      if (tab === section) {
        if (!user || version !== listVersion) loadList()
        else {
          const row = items.find(r => String(r.user.id) === id)
          if (row) Object.assign(row.user, data.user)
          if (filters.plan) items = items.filter(r => r.user.plan === filters.plan)
        }
      }
      loadSummary()
    } catch (err) {
      if (!disposed) toast(err?.message || '변경 사항을 저장하지 못했습니다.', 'error')
    } finally {
      busy.delete(key)
      if (!disposed && tab === section && version === listVersion) drawRows()
      else if (!disposed && tab === section && items.length) drawRows()
    }
  }
  async function savePartnerRate(partner, rate) {
    const key = `partners/${partner.user.id}`
    if (disposed || busy.has(key) || rate === partner.rate) return
    busy.add(key)
    try {
      await api(`/api/admin/partners/${encodeURIComponent(partner.user.id)}`, { method: 'PATCH', body: { rate } })
      if (disposed) return
      partner.rate = rate
      toast(`${partner.user.email} 요율을 ${rate}%로 바꿨습니다.`)
    } catch (err) {
      if (!disposed) toast(err?.message || '요율을 바꾸지 못했습니다.', 'error')
    } finally {
      busy.delete(key)
      if (!disposed && tab === 'partners' && items.length) drawRows()
    }
  }
  async function reviewPayout(payout, status) {
    const key = `payouts/${payout.id}`
    if (disposed || busy.has(key)) return
    busy.add(key)
    try {
      await api(`/api/admin/payouts/${encodeURIComponent(payout.id)}`, { method: 'PATCH', body: { status } })
      if (disposed) return
      toast(status === 'paid' ? '지급 완료로 표시했습니다.' : '정산 요청을 반려했습니다.')
      if (tab === 'payouts') loadList()
    } catch (err) {
      if (!disposed) toast(err?.message || '정산 요청을 처리하지 못했습니다.', 'error')
    } finally {
      busy.delete(key)
    }
  }
  function handle(event) {
    const el = event.target.closest('[data-action]')
    if (!el || el.disabled) return
    const { action, delta, status } = el.dataset
    if (action === 'search') {
      if (event.type === 'input') {
        filters[tab === 'partners' ? 'partners' : tab] = el.value
        clearTimeout(timer)
        ++listVersion
        timer = setTimeout(loadList, 300)
      } else if (event.type === 'keydown' && event.key === 'Enter' && !event.isComposing) {
        event.preventDefault()
        filters[tab === 'partners' ? 'partners' : tab] = el.value
        loadList()
      }
      return
    }
    if (event.type !== (el.matches('select') ? 'change' : 'click')) return
    if (action === 'refresh') return refresh()
    if (action === 'tab') { tab = el.dataset.tab; controls(); return loadList() }
    if (action === 'job-filter') { filters.status = status; controls(); return loadList() }
    if (action === 'payout-filter') { filters.payoutStatus = status; controls(); return loadList() }
    if (action === 'plan-filter') { filters.plan = el.value; return loadList() }
    const id = el.closest('[data-id]')?.dataset.id
    if (action === 'rate') {
      const partner = items.find(item => String(item.user?.id) === id)
      return partner ? savePartnerRate(partner, Number(el.value)) : undefined
    }
    if (action === 'payout-paid' || action === 'payout-reject') {
      const payout = items.find(item => String(item.id) === id)
      if (!payout) return
      const paid = action === 'payout-paid'
      const who = payout.user?.email || payout.user?.name || ''
      return confirm(paid ? '정산 지급 완료' : '정산 요청 반려',
        `${who} · ${fmt.money(payout.amountCents)} 요청을 ${paid ? '지급 완료로 표시' : '반려'}할까요?`,
        () => reviewPayout(payout, paid ? 'paid' : 'rejected'), !paid)
    }
    if (action === 'unpublish') {
      const project = items.find(p => String(p.id) === id)
      return confirm('프로젝트 공개 중지', `${project.title || project.name}의 공개를 중지할까요?`, () => save('projects', id), true)
    }
    const u = items.find(r => String(r.user?.id) === id)?.user
    if (!u) return
    const patch = body => save('users', id, body)
    if (action === 'plan') return patch({ plan: el.value })
    if (action === 'status') return patch({ status: u.status === 'suspended' ? 'active' : 'suspended' })
    if (action === 'credits') return confirm('크레딧 조정', `${u.email} 계정의 크레딧을 10만큼 ${delta > 0 ? '추가' : '차감'}할까요?`,
      () => patch({ creditsDelta: Number(delta) }), delta < 0)
    if (action === 'role') {
      const role = u.role === 'admin' ? 'user' : 'admin'
      return confirm('권한 변경', `${u.email} 계정의 관리자 권한을 ${role === 'admin' ? '부여' : '해제'}할까요?`, () => patch({ role }), true)
    }
  }
  const events = ['click', 'change', 'input', 'keydown']
  events.forEach(type => page.addEventListener(type, handle))
  controls()
  refresh()
  return () => {
    disposed = true
    clearTimeout(timer)
    events.forEach(type => page.removeEventListener(type, handle))
    if (typeof unbind === 'function') unbind()
  }
}
