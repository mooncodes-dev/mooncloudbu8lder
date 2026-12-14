export default async function render(root, ctx) {
  const { params, api, logo, esc, refreshSession, toast } = ctx
  const e = value => esc(String(value ?? '')).replace(/"/g, '&quot;')
  const endpoint = '/api/billing/checkout/' + encodeURIComponent(params.id)
  const brand = typeof logo === 'function' ? logo() : logo
  root.innerHTML = `<div class="checkout-wrap">
    <main class="checkout-main">
      <a href="/" class="row" aria-label="홈">${brand || '홈'}</a>
      <h1>결제</h1>
      <p class="muted">안전한 테스트 결제 환경입니다. 아래 안내된 테스트 카드만 사용해 주세요.</p>
      <div data-content aria-live="polite"><p class="muted">결제 정보를 불러오는 중…</p></div>
    </main>
    <aside class="checkout-side" aria-label="주문 요약" hidden></aside>
  </div>`
  const main = root.querySelector('[data-content]')
  const side = root.querySelector('.checkout-side')
  let data, session
  function unavailable(expired, message) {
    main.innerHTML = `<div class="stack">
      <h2>${expired ? '결제 시간이 만료되었습니다' : '결제를 진행할 수 없습니다'}</h2>
      <p class="muted">${e(message || '요금제 화면에서 다시 결제를 시작해 주세요.')}</p>
      <a class="btn btn-primary" href="/app/billing">다시 결제</a>
    </div>`
  }
  function paid(result) {
    const invoice = result.invoice ?? result.session?.invoice ?? data.invoice ?? session.invoice
    const receipt = result.receiptUrl ?? result.session?.receiptUrl ?? invoice?.receiptUrl ?? session.receiptUrl
    const valid = /^(?:\/(?![\/\\])|https?:\/\/)/i.test(receipt || '')
    main.innerHTML = `<div class="stack">
      <h2>결제가 완료되었습니다</h2>
      <p>요금·크레딧에서 결제 내역과 잔액을 확인할 수 있습니다.</p>
      <a class="link" href="${valid ? e(receipt) : '/app/billing#invoices'}" ${valid ? 'target="_blank" rel="noopener noreferrer"' : ''}>영수증 보기</a>
      <div class="row"><a class="btn btn-primary" href="/app/billing?checkout=success">요금·크레딧</a>
      <a class="btn btn-quiet" href="/app">대시보드로 이동</a></div>
    </div>`
  }
  try {
    data = await api(endpoint)
    session = data.session ?? {}
  } catch (error) {
    unavailable(error.status === 410, error.status === 410 ? '' : error.message)
    return
  }
  if (!root.contains(main)) return
  const status = data.status ?? session.status
  const plan = data.plan ?? {}
  const cents = session.amountCents ?? plan.priceCents ?? plan.monthlyCents ?? plan.monthlyPriceCents
  const amount = cents != null ? cents / 100 : session.amountUsd ?? plan.priceUsd ?? plan.monthlyUsd ?? plan.price ?? session.amount
  const total = Number(amount).toLocaleString('en-US', { style: 'currency', currency: 'USD' })
  const credits = plan.credits ?? plan.monthlyCredits ?? plan.creditsPerMonth ?? session.credits
  const name = plan.name ?? plan.id ?? session.plan
  const cards = [['4242 4242 4242 4242', '승인'], ['4000 0000 0000 0002', '거절']]
  side.hidden = false
  side.innerHTML = `<div class="stack">
    <h2>주문 요약</h2>
    <div class="order-line"><span>요금제</span><strong>${e(name)}</strong></div>
    <div class="order-line"><span>월 요금</span><span class="num">${total}</span></div>
    <div class="order-line"><span>제공 크레딧</span><span class="num">${Number(credits).toLocaleString('ko-KR')} 크레딧</span></div>
    <div class="order-line"><span>이용 기간</span><span>1개월</span></div>
    <div class="order-total"><strong>총 결제 금액</strong><strong class="num">${total}</strong></div>
  </div>`
  if (status === 'paid') return paid(data)
  if (['expired', 'failed', 'canceled', 'cancelled'].includes(status)) return unavailable(status === 'expired')
  side.insertAdjacentHTML('beforeend', `<div class="test-card stack">
    <strong>샌드박스 결제 — 실제 카드에 청구되지 않습니다.</strong>
    <span class="small">번호를 선택하면 카드 번호가 자동 입력됩니다.</span>
    ${cards.map(([number, label], i) => `<button type="button" class="btn btn-quiet row-between" data-card="${i}">
      <span class="mono">${number}</span><span>${label}</span></button>`).join('')}
    <span class="small">유효기간은 미래 날짜로, CVC는 임의의 숫자 3자리로 입력하세요.</span>
  </div>`)
  const field = (name, label, placeholder, max, numeric = true) => `<label class="field">
    <span>${label}</span><input name="${name}" type="${name === 'cvc' ? 'password' : 'text'}"
      ${numeric ? 'inputmode="numeric"' : ''} maxlength="${max}" placeholder="${placeholder}" required aria-describedby="${name}-error">
    <span class="small bad" id="${name}-error" hidden></span></label>`
  main.innerHTML = `<form class="stack" novalidate autocomplete="off">
    <p class="small muted">결제 계정 · ${e(data.email ?? session.email)}</p>
    ${field('cardNumber', '카드 번호', '0000 0000 0000 0000', 23)}
    <div class="form-grid">${field('expiry', '유효기간', 'MM / YY', 9)}${field('cvc', 'CVC', '123', 3)}</div>
    ${field('holder', '카드 소유자 이름', '홍길동', 100, false)}
    <div class="callout bad" role="alert" hidden></div>
    <button class="btn btn-primary btn-block" type="submit">${total} 결제하기</button>
    <a class="link" href="/app/billing">요금제로 돌아가기</a>
  </form>`
  const form = main.querySelector('form')
  const input = name => form.elements.namedItem(name)
  const submit = form.querySelector('[type=submit]')
  const alert = form.querySelector('[role=alert]')
  const digits = value => value.replace(/\D/g, '')
  const cardFormat = value => digits(value).slice(0, 19).replace(/(\d{4})(?=\d)/g, '$1 ')
  const pendingIcon = `<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true">
    <circle cx="10" cy="10" r="8" stroke="currentColor" fill="none" stroke-width="2" stroke-dasharray="36 15">
      <animateTransform attributeName="transform" type="rotate" from="0 10 10" to="360 10 10" dur=".8s" repeatCount="indefinite"/>
    </circle></svg>`
  function errorFor(name, message) {
    const line = form.querySelector('#' + name + '-error')
    line.hidden = !message
    line.textContent = message || ''
    input(name).setAttribute('aria-invalid', String(!!message))
  }
  function show(message) {
    alert.textContent = message || ''
    alert.hidden = !message
  }
  form.addEventListener('input', ({ target }) => {
    if (target.tagName !== 'INPUT') return
    const { name, value, selectionStart } = target
    errorFor(name, '')
    show('')
    if (name === 'holder') return
    const count = digits(value.slice(0, selectionStart)).length
    target.value = name === 'cardNumber' ? cardFormat(value) : name === 'expiry'
      ? digits(value).slice(0, 6).replace(/^(\d{2})(?=\d)/, '$1 / ') : digits(value).slice(0, 3)
    let pos = 0
    while (pos < target.value.length && digits(target.value.slice(0, pos)).length < count) pos++
    target.setSelectionRange(pos, pos)
  })
  const testButtons = side.querySelectorAll('[data-card]')
  testButtons.forEach(button => button.addEventListener('click', () => {
    input('cardNumber').value = cards[Number(button.dataset.card)][0]
    errorFor('cardNumber', '')
    show('')
    input('expiry').focus()
  }))
  function validCard(number) {
    if (!/^\d{13,19}$/.test(number) || /^(\d)\1+$/.test(number)) return false
    return [...number].reverse().reduce((sum, digit, index) => {
      const n = Number(digit) * (index % 2 ? 2 : 1)
      return sum + (n > 9 ? n - 9 : n)
    }, 0) % 10 === 0
  }
  function serverErrors(error) {
    const fields = error.fields ?? error.errors ?? error.details?.fieldErrors ?? error.details ?? {}
    const errors = {}
    for (const [key, value] of Object.entries(fields)) {
      const name = ['expMonth', 'expYear'].includes(key) ? 'expiry' : key
      if (['cardNumber', 'expiry', 'cvc', 'holder'].includes(name)) errors[name] = Array.isArray(value) ? value[0] : value
    }
    if (!Object.keys(errors).length) {
      const code = String(error.field ?? error.code ?? '')
      const name = /expir|expMonth|expYear|exp_/i.test(code) ? 'expiry' : /cvc/i.test(code) ? 'cvc' :
        /holder/i.test(code) ? 'holder' : /card/i.test(code) ? 'cardNumber' : null
      if (name) errors[name] = error.message || '입력한 내용을 확인해 주세요.'
      else show(error.message || '카드 정보를 다시 확인해 주세요.')
    }
    for (const [name, message] of Object.entries(errors)) errorFor(name, message)
  }
  form.addEventListener('submit', async event => {
    event.preventDefault()
    if (submit.disabled) return
    show('')
    const cardNumber = digits(input('cardNumber').value)
    const expiry = digits(input('expiry').value)
    const expMonth = Number(expiry.slice(0, 2))
    const expYear = Number(expiry.slice(2)) + (expiry.length === 4 ? 2000 : 0)
    const cvc = input('cvc').value
    const holder = input('holder').value.trim()
    const validDate = [4, 6].includes(expiry.length) && expMonth >= 1 && expMonth <= 12 && new Date(expYear, expMonth, 1) > new Date()
    errorFor('cardNumber', validCard(cardNumber) ? '' : '올바른 카드 번호를 입력해 주세요.')
    errorFor('expiry', validDate ? '' : '유효기간을 MM / YY 형식의 미래 날짜로 입력해 주세요.')
    errorFor('cvc', /^\d{3}$/.test(cvc) ? '' : 'CVC 숫자 3자리를 입력해 주세요.')
    errorFor('holder', holder ? '' : '카드 소유자 이름을 입력해 주세요.')
    const invalid = form.querySelector('[aria-invalid="true"]')
    if (invalid) return invalid.focus()
    const controls = [...form.elements, ...testButtons]
    controls.forEach(el => { el.disabled = true })
    form.setAttribute('aria-busy', 'true')
    submit.innerHTML = pendingIcon + ' 결제 처리 중…'
    let result
    try {
      result = await api(endpoint + '/pay', { method: 'POST', body: { cardNumber, expMonth, expYear, cvc, holder } })
    } catch (error) {
      if (error.status === 410) {
        side.querySelector('.test-card')?.remove()
        return unavailable(true)
      }
      controls.forEach(el => { el.disabled = false })
      form.removeAttribute('aria-busy')
      submit.textContent = total + ' 결제하기'
      if (error.status === 402 || error.code === 'card_declined') errorFor('cardNumber', '결제가 거절되었습니다. 다른 테스트 카드를 사용해 주세요.')
      else if (error.status === 422) serverErrors(error)
      else show(error.message || '결제를 처리하지 못했습니다. 다시 시도해 주세요.')
      form.querySelector('[aria-invalid="true"]')?.focus()
      return
    }
    side.querySelector('.test-card')?.remove()
    paid(result ?? {})
    toast('결제가 완료되었습니다.')
    try { await refreshSession() } catch { toast('결제가 완료되었습니다. 잔액을 보려면 새로고침해 주세요.') }
  })
}
