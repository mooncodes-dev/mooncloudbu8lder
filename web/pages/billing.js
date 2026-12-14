export default async function render(root, ctx) {
  const { api, shell, bindShell, query, navigate, refreshSession, setBadge, toast, esc } = ctx
  const e = value => esc(String(value ?? '')).replace(/"/g, '&quot;')
  const num = value => Number(value ?? 0).toLocaleString('ko-KR')
  const money = value => Number(value).toLocaleString('en-US', {
    style: 'currency', currency: 'USD', minimumFractionDigits: 0, maximumFractionDigits: 2
  })
  const price = item => {
    const cents = item.priceCents ?? item.monthlyCents ?? item.amountCents ?? item.monthlyPriceCents
    return money(cents != null ? cents / 100 : item.priceUsd ?? item.monthlyUsd ?? item.amountUsd ?? item.price ?? item.amount ?? 0)
  }
  const date = (value, time = false) => {
    if (!value) return '없음'
    const d = new Date(value)
    if (isNaN(d)) return '없음'
    return d.toLocaleDateString('ko-KR') + (time ? ' ' + d.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' }) : '')
  }
  const key = p => String(typeof p === 'object' && p ? p.id ?? p.key ?? p.slug ?? p.code ?? p.name : p ?? '').toLowerCase()
  const labels = { free: 'Free', pro: 'Pro', studio: 'Studio' }
  const credits = p => p.credits ?? p.monthlyCredits ?? p.creditsPerMonth
  const limits = p => {
    const l = { ...p, ...p.limits }
    const apps = l.maxApps ?? l.apps ?? l.maxProjects ?? l.projects ?? l.appLimit
    const custom = l.customSlug ?? l.customAddress ?? l.customDomain ?? l.customUrl
    const hide = l.removeBadge ?? l.hideBadge ?? l.canRemoveBadge
    const badge = hide != null ? !hide : l.showBadge ?? l.badge ?? l.branding
    return [
      apps == null ? (Object.values([l.maxApps, l.apps, l.maxProjects]).includes(null) ? '무제한' : '—') : apps < 0 ? '무제한' : num(apps) + '개',
      custom == null ? '—' : custom ? '사용 가능' : '미지원',
      badge == null ? '—' : badge ? '표시' : '표시 안 함'
    ]
  }
  const receipt = url => /^(?:\/(?![\/\\])|https?:\/\/)/i.test(url || '')
    ? '<a class="link" href="' + e(url) + '" target="_blank" rel="noopener noreferrer">영수증 보기</a>' : '—'
  const kinds = new Map(Object.entries({ signup: '가입', generation: '생성', refund: '환불', purchase: '결제', admin_adjust: '관리자', referral_bonus: '초대 보너스' }))
  const statuses = new Map(Object.entries({
    paid: ['ok', '결제 완료'], succeeded: ['ok', '결제 완료'], pending: ['warn', '결제 대기'],
    failed: ['bad', '결제 실패'], refunded: ['warn', '환불'], canceled: ['', '취소'], void: ['', '취소']
  }))
  const initial = '<div class="page" data-billing><div class="empty" role="status">요금 정보를 불러오는 중…</div></div>'
  root.innerHTML = shell('/app/billing', initial)
  if (!root.querySelector('[data-billing]')) (root.querySelector('main') || root).insertAdjacentHTML('beforeend', initial)
  bindShell(root)
  const page = root.querySelector('[data-billing]')
  const success = query.get('checkout') === 'success'
  let me, catalog
  try {
    ;[me, catalog] = await Promise.all([api('/api/billing/me'), api('/api/billing/plans')])
  } catch (error) {
    page.innerHTML = '<div class="callout" role="alert">' + e(error.message || '요금 정보를 불러오지 못했습니다.') +
      '</div><button class="btn" type="button">다시 시도</button>'
    page.querySelector('button').onclick = () => render(root, ctx)
    return
  }
  if (!root.contains(page)) return
  const sub = me.subscription || {}
  const source = catalog.plans ?? catalog
  const all = Array.isArray(source) ? source : Object.entries(source).map(([id, plan]) => ({ id, ...plan }))
  const currentId = key(me.plan ?? sub.plan ?? me.planId ?? me.user?.plan) || 'free'
  const plans = Object.keys(labels).map(id => {
    const item = all.find(p => key(p) === id)
    return { name: labels[id], ...item, id, available: !!item }
  })
  const current = { ...plans.find(p => p.id === currentId), ...(typeof me.plan === 'object' ? me.plan : {}) }
  const renewal = currentId === 'free' ? null : sub.currentPeriodEnd ?? sub.renewsAt ?? sub.renewAt ?? me.renewsAt ?? me.nextBillingAt ?? me.currentPeriodEnd
  const balance = me.balance ?? me.creditBalance ?? me.credits?.balance ?? me.credits ?? me.user?.credits ?? 0
  const ledger = me.ledger ?? []
  const invoices = me.invoices ?? []
  const today = new Date()
  const spent = ledger.reduce((total, row) => {
    const d = new Date(row.createdAt)
    const debit = Number(row.delta ?? row.amount)
    return d.getFullYear() === today.getFullYear() && d.getMonth() === today.getMonth() && debit < 0 ? total - debit : total
  }, 0)
  const heading = currentId === 'free' ? 'Free 요금제' : e(current.name) + ' 요금제' + (renewal ? ' · ' + date(renewal) + ' 갱신' : '')
  const kpis = [['크레딧 잔액', num(balance)], ['이번 달 사용', num(spent)], ['플랜', current.name], ['다음 결제일', date(renewal)]]
  const features = ['앱 수', '커스텀 주소', '배지']
  const featureRows = features.map((label, i) => [label, p => limits(p)[i]])
  const rows = [['월 요금', price], ['월 크레딧', p => credits(p) == null ? '—' : num(credits(p))], ...featureRows]
  function table(headers, body, empty) {
    return body ? '<div class="table-wrap"><table class="table"><thead><tr>' +
      headers.map(label => '<th scope="col">' + e(label) + '</th>').join('') +
      '</tr></thead><tbody>' + body + '</tbody></table></div>' : '<div class="empty">' + empty + '</div>'
  }
  const compare = rows.map(([label, value]) => '<tr><th scope="row">' + label + '</th>' +
    plans.map(p => '<td class="num">' + (p.available ? e(value(p)) : '—') + '</td>').join('') + '</tr>').join('') +
    '<tr><th scope="row">선택</th>' + plans.map(p => {
      const active = p.id === currentId
      const disabled = active || p.id === 'free' || !p.available
      return '<td><button type="button" class="btn btn-sm ' + (disabled ? 'btn-quiet' : 'btn-ink') + '" ' +
        (disabled ? 'disabled' : 'data-plan="' + p.id + '"') + '>' +
        (active ? '현재 요금제' : p.id === 'free' ? '기본 요금제' : !p.available ? '선택 불가' : e(p.name) + ' 선택') + '</button></td>'
    }).join('') + '</tr>'
  const history = ledger.map(row => {
    const delta = Number(row.delta ?? row.amount)
    return '<tr><td>' + date(row.createdAt, true) + '</td><td>' + e(kinds.get(row.kind) ?? row.kind) +
      '</td><td class="num">' + (delta > 0 ? '+' : '') + num(delta) + '</td><td class="num">' +
      num(row.balance ?? row.balanceAfter) + '</td><td>' + e(row.note ?? row.memo ?? '—') + '</td></tr>'
  }).join('')
  const bills = invoices.map(row => {
    const [tone, status] = statuses.get(row.status) || ['', row.status]
    const planName = row.planName ?? row.plan?.name ?? plans.find(p => p.id === key(row.plan))?.name ?? row.plan
    return '<tr><td class="mono">' + e(row.number ?? row.invoiceNumber ?? row.id) + '</td><td>' + e(planName) +
      '</td><td class="num">' + price(row) + '</td><td><span class="badge ' + tone + '">' + e(status) +
      '</span></td><td>' + (row.paidAt || row.status === 'paid' ? date(row.paidAt ?? row.createdAt) : '—') +
      '</td><td>' + receipt(row.receiptUrl) + '</td></tr>'
  }).join('')
  page.innerHTML = '<div class="page-head"><div><h1>요금·크레딧</h1><p class="muted">' + heading +
    '</p></div><button type="button" class="btn btn-primary" ' +
    (currentId === 'free' ? 'data-plan="pro">크레딧 충전' : 'data-change>요금제 변경') + '</button></div>' +
    (success ? '<div class="callout ok" role="status">결제가 완료되었습니다. 새 요금제와 크레딧 잔액을 확인하세요.</div>' : '') +
    '<div data-error role="alert" hidden></div><div class="kpis">' +
    kpis.map(([label, value]) => '<div class="kpi"><span class="muted">' + label + '</span><h2 class="num">' + e(value) + '</h2></div>').join('') +
    '</div><section class="panel"><div class="panel-head"><h2>현재 요금제</h2><span class="badge ok">' + e(current.name) +
    '</span></div><div class="stack"><strong class="num">' + price(current) + ' / 월 · ' +
    (credits(current) == null ? '—' : num(credits(current))) + ' 크레딧</strong><div class="chips">' +
    limits(current).map((v, i) => '<span class="chip">' + features[i] + ' ' + e(v) + '</span>').join('') +
    '</div><p class="muted small">변경할 요금제를 아래에서 선택하세요. 구독을 해지하면 다음 갱신일부터 Free 요금제가 적용됩니다.</p></div></section>' +
    '<section class="panel" id="plans"><div class="panel-head"><h2>요금제 비교</h2></div>' +
    table(['항목', ...plans.map(p => p.name)], compare) + '</section>' +
    '<section class="panel flush"><div class="panel-head"><h2>크레딧 내역</h2></div>' +
    table(['일시', '구분', '증감', '잔액', '메모'], history, '아직 크레딧 내역이 없습니다.') + '</section>' +
    '<section class="panel flush" id="invoices"><div class="panel-head"><h2>결제 내역</h2></div>' +
    table(['번호', '플랜', '금액 ($)', '상태', '결제일', '영수증'], bills, '아직 결제 내역이 없습니다.') + '</section>'
  const notice = page.querySelector('[data-error]')
  page.querySelector('[data-change]')?.addEventListener('click', () => page.querySelector('#plans').scrollIntoView({ block: 'start' }))
  const buttons = page.querySelectorAll('[data-plan]')
  for (const button of buttons) button.addEventListener('click', async () => {
    buttons.forEach(b => { b.disabled = true })
    notice.hidden = true
    try {
      const response = await api('/api/billing/checkout', { method: 'POST', body: { plan: button.dataset.plan, provider: 'sandbox' } })
      if (!/^(?:\/(?![\/\\])|https?:\/\/)/i.test(response.url || '')) throw new Error('결제 주소를 확인할 수 없습니다.')
      if (root.contains(page)) await navigate(response.url)
    } catch (error) {
      notice.className = 'callout bad'
      notice.textContent = error.status === 409 || error.code === 'already_on_plan' ? '이미 사용 중인 요금제입니다.' :
        error.message || '결제 화면을 열지 못했습니다. 다시 시도해 주세요.'
      notice.hidden = false
      toast(notice.textContent)
    } finally {
      buttons.forEach(b => { b.disabled = false })
    }
  })
  if (success) {
    try { await refreshSession() } catch { toast('세션을 갱신하지 못했습니다. 새로고침해 주세요.') }
    if (root.contains(page)) setBadge(balance)
  }
}
