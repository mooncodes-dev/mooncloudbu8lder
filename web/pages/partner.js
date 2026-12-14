export default async function render(root, ctx) {
  const { api, esc, fmt, icon, shell, bindShell, toast } = ctx
  const e = value => esc(String(value ?? ''))
  const money = cents => fmt.money(Number(cents || 0))
  const num = value => Number(value || 0).toLocaleString('ko-KR')
  const statuses = { pending: ['warn', '처리 중'], paid: ['ok', '지급 완료'], rejected: ['bad', '반려'] }

  root.innerHTML = shell('/app/partner', `<section class="page" data-partner aria-busy="true">
    <div class="stack"><span class="skeleton" style="height:34px;width:220px"></span>
    <div class="kpis">${'<div class="kpi"><span class="skeleton" style="height:12px;width:60%"></span></div>'.repeat(4)}</div></div>
  </section>`)
  const unbind = bindShell(root)
  const page = root.querySelector('[data-partner]')
  let data = null, disposed = false, busy = false
  const alive = () => !disposed && root.contains(page)

  const statusBadge = (status, label) => {
    const [tone, text] = statuses[status] || ['', status]
    return `<span class="badge ${tone}">${e(label || text)}</span>`
  }

  function headline(p) {
    const cards = [
      ['초대 가입', `${num(p.joined)}명`, '내 링크로 가입한 사람'],
      ['유료 전환', `${num(p.converted)}명`, `전환율 ${p.joined ? Math.round((p.converted / p.joined) * 100) : 0}%`],
      ['정산 가능', money(p.availableCents), `최소 ${money(p.minPayoutCents)}부터`],
      ['누적 커미션', money(p.earnedCents), `지급 완료 ${money(p.paidOutCents)}`],
    ]
    return `<div class="kpis">${cards.map(([label, value, sub]) => `<div class="kpi">
      <span>${label}</span><b>${value}</b><em>${e(sub)}</em></div>`).join('')}</div>`
  }

  function linkPanel(p) {
    return `<section class="panel">
      <div class="panel-head"><h2>내 추천 링크</h2><span class="badge ok">요율 ${num(p.rate)}%</span></div>
      <p class="small muted">이 링크로 가입한 사람이 유료 요금제를 결제하면 결제액의 ${num(p.rate)}%가 커미션으로 쌓입니다.
        초대받은 사람에게도 가입 보너스 ${num(p.bonusCredits)}크레딧이 지급됩니다.</p>
      <div class="copy-row">
        <input class="input" data-link-input readonly value="${e(p.link)}" aria-label="내 추천 링크">
        <button class="btn btn-ink" type="button" data-copy="link">${icon('copy', 16)} 링크 복사</button>
      </div>
      <div class="row wrap">
        <span class="small muted">추천 코드</span>
        <span class="code-pill" data-code>${e(p.code)}</span>
        <button class="btn btn-sm btn-quiet" type="button" data-copy="code">${icon('copy', 15)} 코드 복사</button>
      </div>
    </section>`
  }

  function referralPanel(p) {
    const rows = (data.referrals || []).map(r => `<tr>
      <td>${e(r.name || '—')}<div class="small muted">${e(r.email)}</div></td>
      <td>${r.convertedAt ? statusBadge('paid', '유료 전환') : '<span class="badge">가입</span>'}</td>
      <td class="num">${money(r.paidCents)}</td>
      <td>${e(fmt.date(r.joinedAt))}</td>
    </tr>`).join('')
    return `<section class="panel flush"><div class="panel-head"><h2>초대한 사용자</h2>
      <span class="small muted">${num(p.joined)}명</span></div>
      ${rows ? `<div class="table-wrap"><table class="table">
        <thead><tr><th scope="col">사용자</th><th scope="col">상태</th><th scope="col" class="num">커미션</th><th scope="col">가입일</th></tr></thead>
        <tbody>${rows}</tbody></table></div>`
        : `<div class="empty">${icon('user', 22)}<p>아직 초대한 사람이 없습니다. 링크를 공유해 보세요.</p></div>`}
    </section>`
  }

  function commissionPanel() {
    const rows = (data.commissions || []).map(c => `<tr>
      <td>${e(c.referee)}<div class="small muted">${e(c.invoice || '—')}</div></td>
      <td class="num">${money(c.baseCents)}</td>
      <td class="num">${num(c.rate)}%</td>
      <td class="num"><strong>${money(c.amountCents)}</strong></td>
      <td>${e(fmt.date(c.createdAt))}</td>
    </tr>`).join('')
    return `<section class="panel flush"><div class="panel-head"><h2>커미션 내역</h2>
      <span class="small muted">최근 50건</span></div>
      ${rows ? `<div class="table-wrap"><table class="table">
        <thead><tr><th scope="col">결제자</th><th scope="col" class="num">결제액</th><th scope="col" class="num">요율</th>
        <th scope="col" class="num">커미션</th><th scope="col">일자</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : `<div class="empty">${icon('credit', 22)}<p>아직 커미션이 없습니다. 초대한 사람이 유료 요금제를 결제하면 여기에 쌓입니다.</p></div>`}
    </section>`
  }

  function payoutPanel(p) {
    const pending = (data.payouts || []).find(row => row.status === 'pending')
    const rows = (data.payouts || []).map(row => `<li>
      <div class="list-main"><strong>${money(row.amountCents)} · ${e(row.bank)} ${e(row.accountMasked)}</strong>
        <span>${e(row.holder)} · ${e(fmt.date(row.createdAt, true))}${row.reason ? ` · ${e(row.reason)}` : ''}</span></div>
      ${statusBadge(row.status)}</li>`).join('')
    const canRequest = p.availableCents >= p.minPayoutCents && !pending
    return `<section class="panel">
      <div class="panel-head"><h2>정산</h2><span class="small muted">정산 가능 ${money(p.availableCents)}</span></div>
      ${pending ? `<div class="callout">${money(pending.amountCents)} 정산 요청이 처리 중입니다. 지급이 끝나면 다시 요청할 수 있습니다.</div>` : ''}
      ${!pending && p.availableCents < p.minPayoutCents
        ? `<div class="callout">정산은 ${money(p.minPayoutCents)}부터 요청할 수 있습니다. 현재 ${money(p.availableCents)}입니다.</div>` : ''}
      <form class="stack-sm" data-payout novalidate>
        <div class="form-grid">
          <label class="field"><span class="label">은행</span>
            <input class="input" name="bank" list="bank-list" maxlength="40" placeholder="국민은행" required ${canRequest ? '' : 'disabled'}>
            <datalist id="bank-list">${['국민은행', '신한은행', '우리은행', '하나은행', '농협은행', '기업은행', '카카오뱅크', '토스뱅크']
              .map(bank => `<option value="${bank}"></option>`).join('')}</datalist>
          </label>
          <label class="field"><span class="label">예금주</span>
            <input class="input" name="holder" maxlength="40" placeholder="예금주 이름" required ${canRequest ? '' : 'disabled'}>
          </label>
          <label class="field"><span class="label">계좌번호</span>
            <input class="input" name="accountNumber" inputmode="numeric" maxlength="30" placeholder="123-456-789012" required ${canRequest ? '' : 'disabled'}>
          </label>
          <label class="field"><span class="label">요청 금액 (USD)</span>
            <input class="input" name="amount" inputmode="decimal" placeholder="${(p.availableCents / 100).toFixed(2)}" required ${canRequest ? '' : 'disabled'}>
          </label>
        </div>
        <div id="payout-error" class="form-error" role="alert" hidden></div>
        <div class="row-between">
          <span class="small muted">지급은 확인 후 영업일 기준 3~5일 걸립니다.</span>
          <button class="btn btn-primary" type="submit" ${canRequest ? '' : 'disabled'}>정산 요청</button>
        </div>
      </form>
      ${rows ? `<div><div class="small muted" style="margin-bottom:6px">정산 내역</div><ul class="list">${rows}</ul></div>`
        : `<p class="small muted">정산 내역이 없습니다.</p>`}
    </section>`
  }

  function draw() {
    const p = data.partner
    page.innerHTML = `<div class="page-head">
        <div><div class="small muted">파트너</div><h1>초대하고 커미션 받기</h1>
          <p class="muted">직접 추천 1단계만 인정됩니다. 초대한 사람이 결제하면 결제액의 ${num(p.rate)}%가 쌓입니다.</p></div>
        <span class="badge ok">추천 코드 ${e(p.code)}</span>
      </div>
      ${headline(p)}
      ${linkPanel(p)}
      <div class="split-2">${referralPanel(p)}${payoutPanel(p)}</div>
      ${commissionPanel()}
      <p class="small muted">커미션은 실제 결제가 확인된 뒤 적립되며, 2단계 이상 하위 추천에는 지급되지 않습니다.
        자기 추천·중복 계정 등 부정한 유입으로 확인되면 커미션이 취소될 수 있습니다.</p>`
  }

  async function load() {
    page.setAttribute('aria-busy', 'true')
    try {
      data = await api('/api/partner/summary')
      if (!alive()) return
      draw()
    } catch (error) {
      if (!alive()) return
      page.innerHTML = `<div class="panel"><div class="empty" role="alert">${icon('info', 22)}
        <h2>파트너 정보를 불러오지 못했습니다</h2><p>${e(error.message)}</p>
        <button class="btn btn-quiet" data-retry>다시 시도</button></div></div>`
    } finally {
      page.setAttribute('aria-busy', 'false')
    }
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text)
      toast(`${label} 복사했습니다.`)
    } catch {
      const input = page.querySelector('[data-link-input]')
      if (input) {
        input.removeAttribute('readonly')
        input.select()
        const ok = document.execCommand?.('copy')
        input.setAttribute('readonly', '')
        if (ok) return toast(`${label} 복사했습니다.`)
      }
      toast('복사하지 못했습니다. 직접 선택해 주세요.', 'error')
    }
  }

  async function submit(form) {
    if (busy || !data) return
    const errorBox = form.querySelector('#payout-error')
    const button = form.querySelector('[type="submit"]')
    const amount = Math.round(Number(String(form.elements.amount.value).replace(/[,\s$]/g, '')) * 100)
    const p = data.partner
    const fail = message => {
      errorBox.textContent = message
      errorBox.hidden = false
    }
    errorBox.hidden = true
    if (!Number.isFinite(amount) || amount <= 0) return fail('요청 금액을 숫자로 입력해 주세요.')
    if (amount < p.minPayoutCents) return fail(`최소 ${money(p.minPayoutCents)}부터 요청할 수 있습니다.`)
    if (amount > p.availableCents) return fail(`정산 가능 금액(${money(p.availableCents)})보다 큽니다.`)
    busy = true
    button.disabled = true
    button.textContent = '요청 중…'
    try {
      const body = {
        amountCents: amount,
        bank: form.elements.bank.value.trim(),
        holder: form.elements.holder.value.trim(),
        accountNumber: form.elements.accountNumber.value.trim(),
      }
      await api('/api/partner/payout', { method: 'POST', body })
      if (!alive()) return
      toast('정산을 요청했습니다. 확인 후 지급됩니다.')
      await load()
    } catch (error) {
      if (alive()) fail(error.message || '정산을 요청하지 못했습니다.')
    } finally {
      busy = false
      if (button.isConnected) {
        button.disabled = false
        button.textContent = '정산 요청'
      }
    }
  }

  function onClick(event) {
    const copy = event.target.closest('[data-copy]')
    if (copy && data) {
      return copyText(copy.dataset.copy === 'code' ? data.partner.code : data.partner.link,
        copy.dataset.copy === 'code' ? '추천 코드를' : '추천 링크를')
    }
    if (event.target.closest('[data-retry]')) return load()
  }

  function onSubmit(event) {
    const form = event.target.closest('[data-payout]')
    if (!form) return
    event.preventDefault()
    submit(form)
  }

  page.addEventListener('click', onClick)
  page.addEventListener('submit', onSubmit)
  await load()
  return () => {
    disposed = true
    page.removeEventListener('click', onClick)
    page.removeEventListener('submit', onSubmit)
    if (typeof unbind === 'function') unbind()
  }
}
