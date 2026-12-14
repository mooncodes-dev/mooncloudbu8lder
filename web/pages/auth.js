function nextPath(query) {
  const value = query?.get?.('next') ?? query?.next
  if (typeof value !== 'string' || !value.startsWith('/') || /^\/\//.test(value) ||
      /[\\\u0000-\u001f\u007f]/.test(value)) return '/app'
  try {
    const url = new URL(value, window.location.origin)
    if (url.origin === window.location.origin && !url.pathname.startsWith('//')) {
      return url.pathname + url.search + url.hash
    }
  } catch {
    return '/app'
  }
  return '/app'
}

export default async function render(root, ctx) {
  const { state, api, navigate, toast, icon, logo, esc } = ctx
  if (state.user) return navigate('/app')

  const signup = ctx.options.mode === 'signup'
  const next = nextPath(ctx.query)
  const refRe = /^[A-Za-z0-9]{4,16}$/
  const queryRef = String(ctx.query?.get?.('ref') || '').trim().toUpperCase()
  let storedRef = ''
  try { storedRef = (localStorage.getItem('mb_ref') || '').toUpperCase() } catch {}
  const refCode = refRe.test(queryRef) ? queryRef : (refRe.test(storedRef) ? storedRef : '')
  const switchQuery = next === '/app' ? '' : '?next=' + encodeURIComponent(next)
  const action = signup ? '회원가입' : '로그인'
  const mark = typeof logo === 'function' ? logo() : logo
  const brand = /^\s*<a\b/i.test(mark) ? mark : `<a class="brand" href="/" aria-label="Moon Builder Cloud 홈">${mark}</a>`
  const passwordField = (name, label) => `
    <div class="field">
      <label for="auth-${name}">${label}</label>
      <div class="row">
        <input class="input" id="auth-${name}" name="${name}" type="password" required
          autocomplete="${signup ? 'new-password' : 'current-password'}" ${signup ? 'minlength="8"' : ''}>
        <button type="button" class="btn" data-toggle="${name}" aria-controls="auth-${name}"
          aria-label="${label} 표시" title="${label} 표시" aria-pressed="false">${icon('eye', 18)}</button>
      </div>
      ${signup && name === 'password' ? '<span class="small muted">문자와 숫자를 포함해 8자 이상 입력해 주세요.</span>' : ''}
    </div>`

  root.innerHTML = `
    <div class="auth-wrap">
      <aside class="auth-side">
        ${brand}
        <div class="stack">
          <h2>말로 쓰면, 앱이 됩니다.</h2>
          <ol class="stack">
            <li>가입 시 5크레딧</li>
            <li>React + 서버 DB + 배포 포함</li>
            <li>실패한 생성은 자동 환불</li>
          </ol>
        </div>
        <blockquote style="margin-top:auto">“매일 쓰던 예약 장부를 팀이 함께 보는 앱으로 바꿨어요.”</blockquote>
      </aside>
      <main class="auth-main">
        <div class="auth-card">
          <h1>${action}</h1>
          <p class="lead">${signup ? '가입하고 5크레딧으로 첫 앱을 만들어 보세요.' : '만든 앱과 크레딧이 그대로 있습니다.'}</p>
          <form class="stack" novalidate>
            ${signup ? `<div class="field">
              <label for="auth-name">이름</label>
              <input class="input" id="auth-name" name="name" autocomplete="name" required maxlength="40">
            </div>
            <div class="field">
              <label for="auth-ref">초대 코드 <span class="muted">(선택)</span></label>
              <input class="input" id="auth-ref" name="ref" maxlength="16" autocomplete="off"
                spellcheck="false" autocapitalize="characters" value="${esc(refCode)}" placeholder="친구에게 받은 코드">
              <span class="small muted" data-ref-hint>${refCode ? '초대 코드를 확인하는 중입니다…' : '초대 코드가 있으면 양쪽에 보너스 크레딧이 지급됩니다.'}</span>
            </div>` : ''}
            <div class="field">
              <label for="auth-email">이메일</label>
              <input class="input" id="auth-email" name="email" type="email" required
                autocomplete="email" autocapitalize="none" spellcheck="false" placeholder="name@example.com">
            </div>
            ${passwordField('password', '비밀번호')}
            ${signup ? `${passwordField('confirm', '비밀번호 확인')}
              <label class="checkbox">
                <input type="checkbox" name="terms" required>
                <span><a class="link" href="/terms" target="_blank" rel="noopener">이용약관</a> 및
                <a class="link" href="/privacy" target="_blank" rel="noopener">개인정보처리방침</a>에 동의합니다. (필수)</span>
              </label>` : ''}
            <div id="auth-error" class="form-error" role="alert" hidden></div>
            <button type="submit" class="btn btn-primary btn-block">${action}</button>
          </form>
          <p class="auth-switch">${signup ? '이미 계정이 있나요?' : '계정이 없나요?'}
            <a class="link" href="${signup ? '/login' : '/signup'}${esc(switchQuery)}">${signup ? '로그인' : '회원가입'}</a>
          </p>
          ${signup ? '' : `<div class="callout small" data-demo-box hidden>
            <strong>데모 계정</strong>
            <p>demo@moonbuilder.cloud / MoonBuilder!2026</p>
            <button type="button" class="btn btn-block" data-demo>데모 계정 채우기</button>
          </div>`}
        </div>
      </main>
    </div>`

  const form = root.querySelector('form')
  const field = name => form.elements.namedItem(name)
  const errorBox = form.querySelector('.form-error')
  const submit = form.querySelector('[type="submit"]')
  const controls = root.querySelectorAll('input, button')
  let busy = false

  function clearError() {
    errorBox.hidden = true
    errorBox.textContent = ''
    const invalid = form.querySelector('[aria-invalid]')
    invalid?.removeAttribute('aria-invalid')
    invalid?.removeAttribute('aria-describedby')
  }

  function showError(message, name) {
    errorBox.textContent = message
    errorBox.hidden = false
    if (name) {
      const input = field(name)
      input.setAttribute('aria-invalid', 'true')
      input.setAttribute('aria-describedby', errorBox.id)
      input.focus()
    }
  }

  function setBusy(value) {
    busy = value
    controls.forEach(control => { control.disabled = value })
    form.setAttribute('aria-busy', String(value))
    submit.textContent = value ? (signup ? '가입 중…' : '로그인 중…') : action
  }

  form.addEventListener('input', clearError)
  form.querySelectorAll('[data-toggle]').forEach(button => {
    button.addEventListener('click', () => {
      const input = field(button.dataset.toggle)
      const visible = input.type === 'password'
      input.type = visible ? 'text' : 'password'
      button.setAttribute('aria-pressed', String(visible))
      button.title = input.labels[0].textContent + (visible ? ' 숨기기' : ' 표시')
    })
  })
  // 데모 계정 안내는 시드가 켜진 개발/데모 서버에서만 보여 준다(운영에서 계정 힌트 노출 금지).
  if (!signup) {
    api('/api/public/config').then(cfg => {
      if (cfg && cfg.demo) root.querySelector('[data-demo-box]')?.removeAttribute('hidden')
    }).catch(() => {})
  }
  root.querySelector('[data-demo]')?.addEventListener('click', () => {
    clearError()
    field('email').value = 'demo@moonbuilder.cloud'
    field('password').value = 'MoonBuilder!2026'
    submit.focus()
  })

  // 초대 코드 확인: 가입을 막지 않고 안내만 한다.
  if (signup) {
    const refInput = field('ref')
    const hint = root.querySelector('[data-ref-hint]')
    let timer
    const check = async () => {
      const code = refInput.value.trim().toUpperCase()
      if (!code) {
        hint.textContent = '초대 코드가 있으면 양쪽에 보너스 크레딧이 지급됩니다.'
        return
      }
      if (!refRe.test(code)) {
        hint.textContent = '초대 코드는 영문·숫자 4~16자입니다.'
        return
      }
      try {
        const info = await api(`/api/public/referral?code=${encodeURIComponent(code)}`)
        hint.textContent = info.valid
          ? `${info.name}님의 초대 코드입니다. 가입하면 ${info.bonusCredits}크레딧이 함께 지급됩니다.`
          : '사용할 수 없는 초대 코드입니다. 코드 없이 가입해도 됩니다.'
      } catch {
        hint.textContent = '초대 코드를 확인하지 못했습니다. 가입은 그대로 진행할 수 있습니다.'
      }
    }
    refInput?.addEventListener('input', () => {
      clearTimeout(timer)
      timer = setTimeout(check, 400)
    })
    if (refCode) check()
  }

  form.addEventListener('submit', async event => {
    event.preventDefault()
    if (busy) return
    clearError()
    const email = field('email').value.trim()
    const password = field('password').value
    const name = field('name')?.value.trim()
    if (signup && (!name || [...name].length > 40)) {
      return showError('이름을 1~40자로 입력해 주세요.', 'name')
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || field('email').validity.typeMismatch) {
      return showError('올바른 이메일 주소를 입력해 주세요.', 'email')
    }
    if (!password) return showError('비밀번호를 입력해 주세요.', 'password')
    if (signup) {
      if ([...password].length < 8 || !/\p{L}/u.test(password) || !/\d/.test(password)) {
        return showError('비밀번호는 문자와 숫자를 포함해 8자 이상이어야 합니다.', 'password')
      }
      if (field('confirm').value !== password) {
        return showError('비밀번호가 일치하지 않습니다.', 'confirm')
      }
      if (!field('terms').checked) return showError('이용약관과 개인정보처리방침에 동의해 주세요.', 'terms')
    }

    setBusy(true)
    let result
    try {
      const ref = signup ? field('ref').value.trim().toUpperCase() : ''
      const body = signup ? { name, email, password } : { email, password }
      if (signup && ref) body.ref = ref
      result = await api(signup ? '/api/auth/signup' : '/api/auth/login', { method: 'POST', body })
    } catch (error) {
      setBusy(false)
      if (error.status === 429) return showError('요청이 너무 많습니다. 잠시 기다린 후 다시 시도해 주세요.')
      if (!signup && error.status === 401) return showError('이메일 또는 비밀번호가 올바르지 않습니다.', 'email')
      if (signup && (error.status === 409 || error.code === 'email_taken')) {
        return showError('이미 가입된 이메일입니다. 다른 이메일로 가입하거나 로그인해 주세요.', 'email')
      }
      return showError(`${action}에 실패했습니다. 잠시 후 다시 시도해 주세요.`)
    }

    state.user = result.user
    state.csrf = result.csrf
    if (result.token) state.token = result.token
    state.limits = result.limits
    state.usage = result.usage
    if (result.referral) {
      try { localStorage.removeItem('mb_ref') } catch {}
    }
    let notice = result.referral
      ? `회원가입이 완료되었습니다. 초대 보너스 ${result.referral.bonusCredits}크레딧이 지급됐습니다.`
      : signup ? '회원가입이 완료되었습니다.' : '로그인했습니다.'
    try {
      const me = await api('/api/auth/me', { method: 'GET' })
      state.user = me.user ?? result.user
      state.csrf = me.csrf ?? result.csrf
      state.limits = me.limits ?? result.limits
      state.usage = me.usage ?? result.usage
    } catch {
      notice += ' 사용량을 불러오지 못했습니다. 잠시 후 새로고침해 주세요.'
    }
    toast(notice)
    if (root.contains(form)) navigate(next)
  })

  form.querySelector('input').focus()
}
