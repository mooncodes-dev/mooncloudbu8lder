export default async function render(root, ctx) {
  const { params, api, esc, toast, navigate, confirmDialog, shell: appShell, bindShell } = ctx;
  const base = `/api/projects/${encodeURIComponent(params.id ?? params.projectId)}`;
  const h = value => esc(String(value ?? '')).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const post = (path, body) => api(path, { method: 'POST', body });
  const count = n => Number(n || 0).toLocaleString('ko-KR');
  const size = n => n >= 1048576 ? `${(n / 1048576).toFixed(1)}메가바이트` :
    n >= 1024 ? `${(n / 1024).toFixed(1)}킬로바이트` : `${count(n)}바이트`;
  const time = t => {
    const ms = typeof t === 'number' ? t : Date.parse(t);
    return ms && Number.isFinite(ms) ? new Date(ms).toLocaleString('ko-KR', {
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
    }) : '';
  };
  function url(value) {
    if (!value) return '';
    try {
      const u = new URL(value, location.href);
      return ['http:', 'https:'].includes(u.protocol) ? u.href : '';
    } catch { return ''; }
  }
  const glyph = path => `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;
  const control = (action, label, path) => `<button type="button" class="icon-btn" data-act="${action}" aria-label="${label}" title="${label}">${glyph(path)}</button>`;
  const tabs = { preview: '미리보기', code: '코드', db: '데이터', versions: '버전', settings: '설정' };
  const stages = { queued: '순서 대기', thinking: '구조 설계', tools: '자료 확인', parsing: '코드 정리',
    validating: '검사', compiling: '빌드', fixing: '오류 수정', done: '완료' };
  const prompts = ['할 일을 추가하고 완료할 수 있는 체크리스트를 만들어 줘.',
    '카테고리별 지출과 월별 합계를 보여 주는 가계부를 만들어 줘.', '사진과 소개, 문의 양식이 있는 포트폴리오를 만들어 줘.'];
  let data;
  try { data = await api(base); }
  catch (err) {
    root.innerHTML = `<div class="empty"><p>${h(err.message || '프로젝트를 불러오지 못했습니다.')}</p><a class="btn" href="/app">프로젝트 목록으로</a></div>`;
    return;
  }
  const engineData = await api('/api/engines').catch(() => null);
  if (engineData?.engines?.length) ctx.state.engines = engineData.engines;
  const engineChoices = engineData?.engines || ctx.state.engines || [];
  const engineWorkers = engineData?.workers || null;
  const engineOption = e => `<option value="${h(e.id)}">${h(e.label || e.id)}${e.online != null ? ` · ${h(e.status || (e.online ? `온라인 ${e.online}명` : '오프라인'))}` : ''}${e.credits ? ` · ${e.credits}크레딧` : ''}</option>`;
  const engineOptions = (engineChoices.length ? engineChoices : [{ id: 'auto', label: '자동 (기본 체인)' }]).map(engineOption).join('');
  const engineNote = engine => engineChoices.find(e => e.id === engine)?.description || '';
  const workerSummary = engineWorkers
    ? `워커 상태 · Muse ${engineWorkers.museOnline ?? 0}명 온라인 · Codex ${engineWorkers.codexOnline ?? 0}명 온라인` : '';
  let project, files, versions, selectedFile, selectedCollection = '';
  let tab = 'preview', mobile = false, disposed = false, sending = false, changing = false;
  let job = null, dialog = null, dbRequest = 0;
  function assign(payload) {
    project = payload.project;
    const rank = path => path === 'src/App.tsx' ? 0 : /(^|\/)components\//.test(path) ? 1 :
      /\.css$/i.test(path) ? 2 : /(^|\/)lib\//.test(path) ? 3 : 4;
    files = [...(payload.files || [])].sort((a, b) => rank(a.path) - rank(b.path) || a.path.localeCompare(b.path));
    if (!files.some(f => f.path === selectedFile)) selectedFile = files[0]?.path;
    versions = [...(payload.versions || [])].sort((a, b) => b.versionNo - a.versionNo);
  }
  assign(data);
  root.innerHTML = appShell(params.id ? `/app/projects/${params.id}` : '/app', `<div class="editor" style="min-width:0;overflow:hidden">
    <aside class="chat" style="min-height:0;min-width:0">
      <div class="chat-head">
        <a class="icon-btn" aria-label="프로젝트 목록으로" title="프로젝트 목록으로" href="/app">${glyph('M20 12H4m7-7-7 7 7 7')}</a>
        <div class="grow" style="min-width:0"><strong data-name style="display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"></strong>
          <div class="row small"><span class="badge" data-status></span><span class="muted" data-current></span></div>
        </div>
      </div>
      <div class="chat-log" role="log" aria-label="대화 기록" style="min-height:0;overflow-y:auto;overflow-wrap:anywhere"></div>
      <form class="chat-input">
        <div class="row" style="align-items:flex-end">
          <textarea class="grow" style="min-width:0;resize:vertical" rows="3" aria-label="만들거나 수정할 내용" placeholder="어떤 앱을 만들어 볼까요?"></textarea>
          <button class="btn btn-primary" type="submit" aria-label="보내기" title="보내기" disabled>${glyph('M22 2 2 10l8 4 4 8 8-20ZM10 14 22 2')}</button>
        </div>
        <div class="chat-meta">
          <label class="row small" style="gap:6px;align-items:center;min-width:0">수정 엔진
            <select name="engine" aria-label="코드수정 엔진" style="max-width:230px">${engineOptions}</select>
          </label>
          <span class="muted small" data-engine-hint>${h([engineNote('auto'), workerSummary].filter(Boolean).join(' · '))}</span>
          <span data-credit-hint>기본 크레딧 + 토큰 초과분 (4,000토큰 초과 40,000토큰마다 +1)</span><span>엔터로 전송 · 시프트+엔터로 줄바꿈</span>
        </div>
      </form>
    </aside>
    <main class="editor-main" style="min-width:0;min-height:0">
      <div class="editor-bar" style="flex-wrap:wrap;height:auto">
        <div class="tabs" style="max-width:100%;overflow-x:auto">${Object.entries(tabs).map(([key, label]) =>
          `<button class="tab" data-act="tab" data-key="${key}">${label}</button>`).join('')}</div>
        <div class="right" style="flex-wrap:wrap">
          ${control('desktop', '데스크톱 보기', 'M3 4h18v13H3zM8 21h8m-4-4v4')}
          ${control('mobile', '모바일 보기', 'M6 2h12v20H6zM11 19h2')}
          ${control('reload', '미리보기 새로고침', 'M20 11a8 8 0 1 0-2 6M20 4v7h-7')}
          <a class="icon-btn" data-open target="_blank" rel="noopener noreferrer" title="새 창에서 열기" aria-label="새 창에서 열기">${glyph('M14 3h7v7m0-7L10 14M10 5H4v15h15v-6')}</a>
          <a class="btn btn-quiet btn-sm" data-act="export" download
            aria-label="내보내기(ZIP)" title="소스 ZIP 내려받기">${glyph('M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M12 3v12M8 7l4-4 4 4')} 내보내기</a>
          <button class="btn btn-primary btn-sm" data-act="publish">퍼블리시</button>
        </div>
      </div>
      <div class="editor-body" style="min-width:0;min-height:0"><div class="preview-shell"></div><div data-pane style="min-width:0;max-width:100%"></div></div>
    </main>
  </div>`, { full: true });
  const unbindShell = bindShell(root);
  const host = root.firstElementChild;
  const $ = selector => host.querySelector(selector);
  const log = $('.chat-log'), form = $('.chat-input'), input = $('textarea'), submit = $('button[type="submit"]');
  const pane = $('[data-pane]'), shell = $('.preview-shell');
  const creditHint = $('[data-credit-hint]');
  const engineBox = form.elements.engine;
  const engineHint = $('[data-engine-hint]');
  const refreshEngineHint = () => {
    if (!engineHint) return;
    engineHint.textContent = [engineNote(engineBox?.value || 'auto'), workerSummary].filter(Boolean).join(' · ');
  };
  engineBox?.addEventListener('change', refreshEngineHint);
  if (creditHint) creditHint.textContent = '기본 크레딧 + 토큰 초과분 (4,000토큰 초과 40,000토큰마다 +1)';
  const current = v => Number(v.versionNo) === Number(project.currentVersion);
  const completion = v => `v${v.versionNo} 생성 완료 · ${v.note || v.title || '앱을 만들었습니다.'}${time(v.createdAt) ? ' · ' + time(v.createdAt) : ''}`;
  function message(role, text) {
    log.querySelector('.chat-empty')?.remove();
    const node = document.createElement('div');
    node.className = `msg ${role}`;
    node.innerHTML = `<div class="who">${{ user: '나', ai: 'Moon Builder', system: '알림' }[role]}</div><div class="bubble" style="white-space:pre-wrap;overflow-wrap:anywhere">${h(text)}</div>`;
    log.append(node);
    log.scrollTop = log.scrollHeight;
  }
  for (const v of [...versions].reverse()) {
    if (v.prompt) message('user', v.prompt);
    message('ai', completion(v));
  }
  if (!versions.length && !data.activeJob) {
    log.innerHTML = `<div class="chat-empty"><strong>어떤 앱을 만들고 싶으세요?</strong><p>원하는 기능을 적거나 아래 예시로 시작해 보세요.</p>
      <div class="chat-suggestions">${prompts.map(p => `<button class="chat-suggestion" data-act="suggest">${h(p)}</button>`).join('')}</div></div>`;
  }
  function sync() {
    const busy = !!job || sending;
    const status = { draft: '초안', idle: '대기 중', ready: '준비 완료', published: '게시 중', building: '빌드 중',
      generating: '생성 중', failed: '생성 실패', error: '오류', queued: '순서 대기', active: '사용 중' };
    $('[data-name]').textContent = project.name || project.title;
    const badge = $('[data-status]');
    badge.textContent = busy ? '생성 중' : status[project.status] || (project.url ? '게시 중' : '준비 완료');
    badge.className = `badge ${busy ? 'warn' : ['failed', 'error'].includes(project.status) ? 'bad' : 'ok'}`;
    $('[data-current]').textContent = project.currentVersion ? `v${project.currentVersion}` : '버전 없음';
    submit.disabled = busy || changing || !input.value.trim();
    host.querySelectorAll('[data-act="publish"],[data-act="restore"],[data-act="delete"]').forEach(b => b.disabled = busy || changing);
    const open = $('[data-open]'), link = url(project.previewUrl);
    if (link) open.href = link; else open.removeAttribute('href');
    const exportLink = $('[data-act="export"]');
    if (exportLink) exportLink.href = `${base}/export`;
    open.setAttribute('aria-disabled', String(!link));
  }
  function preview() {
    const link = url(project.previewUrl);
    if (!link) { shell.innerHTML = '<div class="empty">앱을 만들면 여기에 미리보기가 표시됩니다.</div>'; return; }
    const src = new URL(link);
    src.searchParams.set('v', Date.now());
    shell.innerHTML = `<iframe class="preview-frame" style="max-width:100%" title="앱 미리보기" sandbox="allow-scripts allow-forms allow-popups allow-modals" src="${h(src.href)}"></iframe>`;
  }
  function showTab(next) {
    tab = next;
    dbRequest++;
    host.querySelectorAll('.tab').forEach(b => {
      b.classList.toggle('is-active', b.dataset.key === tab);
      b.setAttribute('aria-pressed', String(b.dataset.key === tab));
    });
    shell.classList.toggle('mobile', mobile);
    for (const mode of ['desktop', 'mobile']) {
      const b = $(`[data-act="${mode}"]`), on = mobile === (mode === 'mobile');
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', String(on));
    }
    shell.style.display = tab === 'preview' ? '' : 'none';
    pane.style.display = tab === 'preview' ? 'none' : '';
    pane.className = { code: 'code-view', db: 'db-view', versions: 'versions', settings: 'settings-view' }[tab] || '';
    pane.replaceChildren();
    if (tab === 'code') showCode();
    if (tab === 'db') showData();
    if (tab === 'versions') showVersions();
    if (tab === 'settings') showSettings();
    sync();
  }
  async function refresh() {
    const latest = await api(base);
    if (disposed) return;
    assign(latest);
    preview();
    showTab(tab);
  }
  function showCode() {
    const f = files.find(item => item.path === selectedFile);
    if (!f) { pane.innerHTML = '<div class="empty">생성된 파일이 없습니다.</div>'; return; }
    pane.innerHTML = `<nav class="file-tree" style="min-width:0;overflow:auto" aria-label="파일 목록">${files.map((item, i) =>
      `<button data-act="file" data-index="${i}" class="${item === f ? 'is-active' : ''}" style="overflow-wrap:anywhere" title="${h(item.path)}">${h(item.path)}</button>`).join('')}</nav>
      <div class="code-pane" style="min-width:0;overflow:auto"><div class="row-between">
        <span class="mono small" style="overflow-wrap:anywhere">${h(f.path)}</span><button class="btn btn-sm" data-act="copy-code">복사</button></div>
        <pre style="max-width:100%;overflow:auto"><code>${h(f.content)}</code></pre></div>`;
  }
  function cell(value) {
    const text = typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? '');
    return h(text.length > 100 ? text.slice(0, 99) + '…' : text);
  }
  async function showData() {
    const request = ++dbRequest;
    const stale = () => disposed || request !== dbRequest || tab !== 'db';
    pane.innerHTML = '<div class="empty">데이터를 불러오는 중입니다.</div>';
    try {
      const db = await api(`${base}/db`);
      if (stale()) return;
      const list = db.collections || [];
      if (!list.some(c => c.name === selectedCollection)) selectedCollection = list[0]?.name || '';
      pane.innerHTML = `<div class="row-between"><strong>전체 ${count(db.total)}건 · ${size(db.bytes)}</strong>
        <button class="btn btn-sm" data-act="refresh-db">새로고침</button></div>
        <div class="chips">${list.map(c => `<button class="chip ${selectedCollection === c.name ? 'is-active' : ''}" data-act="collection" data-name-key="${h(c.name)}" style="max-width:100%;overflow-wrap:anywhere">${h(c.name)} (${count(c.count)})</button>`).join('')}</div>
        <div data-records class="panel"><div class="empty">${selectedCollection ? '항목을 불러오는 중입니다.' : '아직 컬렉션이 없습니다. 앱에서 데이터를 저장하면 여기에 표시됩니다.'}</div></div>`;
      if (!selectedCollection) return;
      const result = await api(`${base}/db/${encodeURIComponent(selectedCollection)}?limit=100`);
      if (stale()) return;
      const items = result.items.slice(0, 100);
      const keys = [...new Set(items.flatMap(item => Object.keys(item)))].slice(0, 6);
      $('[data-records]').innerHTML = `<div class="panel-head" style="flex-wrap:wrap"><span>총 ${count(result.total)}건 중 ${count(items.length)}건 표시</span>
        <button class="btn btn-danger btn-sm" data-act="reset" ${items.length ? '' : 'disabled'}>컬렉션 비우기</button></div>
        ${items.length ? `<div class="table-wrap" style="max-width:100%;overflow-x:auto"><table class="table"><thead><tr>${keys.map(k => `<th>${h(k)}</th>`).join('')}</tr></thead>
        <tbody>${items.map(item => `<tr>${keys.map(k => `<td>${Object.hasOwn(item, k) ? cell(item[k]) : ''}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` :
          '<div class="empty">이 컬렉션에 저장된 항목이 없습니다.</div>'}`;
    } catch (err) {
      if (!stale()) pane.innerHTML = `<div class="empty">${h(err.message)} <button class="btn btn-sm" data-act="refresh-db">다시 시도</button></div>`;
    }
  }
  function showVersions() {
    pane.innerHTML = versions.map(v => `<div class="version" style="flex-wrap:wrap">
      <span class="vno">v${h(v.versionNo)}</span><div class="grow" style="min-width:0;overflow-wrap:anywhere">
      <strong>${h(v.title || v.note || '앱 버전')}</strong>${v.title && v.note ? `<div>${h(v.note)}</div>` : ''}
      <div class="muted small">${size(v.sizeBytes)} · ${h(time(v.createdAt))}</div></div>
      <span class="badge ${v.buildOk ? 'ok' : 'bad'}">${v.buildOk ? '빌드 성공' : '빌드 실패'}</span>
      ${current(v) ? '<span class="badge ok">현재 버전</span>' : `<button class="btn btn-sm" data-act="restore" data-no="${h(v.versionNo)}">복원</button>`}</div>`).join('') ||
      '<div class="empty">아직 저장된 버전이 없습니다.</div>';
  }
  const linkRow = link => `<div class="copy-row" style="min-width:0"><input class="mono grow" style="min-width:0" aria-label="게시 주소" value="${h(link)}" readonly><button class="btn btn-sm" data-act="copy-url">복사</button></div>`;
  function showSettings() {
    const link = url(project.url);
    const suggestion = (project.name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'my-app';
    pane.innerHTML = `<form class="panel stack" data-form="name"><label class="field">프로젝트 이름
      <input name="name" required value="${h(project.name)}"></label><div><button class="btn btn-primary btn-sm">저장</button></div></form>
      <section class="panel stack"><strong>퍼블리시</strong>${link ? `${linkRow(link)}
        <div class="row-between"><span class="muted small">조회 ${count(project.views)}회</span><button class="btn btn-quiet btn-sm" data-act="unpublish">게시 중단</button></div>` :
        `<form class="stack" data-form="publish"><label class="field">주소 이름 (선택)<input name="slug" placeholder="${h(suggestion)}" autocapitalize="none"></label>
          <span class="muted small">Pro 이상은 원하는 주소, Free는 자동 주소</span>
          <div><button class="btn btn-primary" data-act="publish">퍼블리시</button></div></form>`}</section>
      <section class="panel stack"><strong>위험 구역</strong><span class="muted small">프로젝트와 모든 버전, 데이터를 영구적으로 삭제합니다.</span>
        <div><button class="btn btn-danger" data-act="delete">프로젝트 삭제</button></div></section>`;
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast('복사했습니다.'); }
    catch { toast('복사하지 못했습니다. 클립보드 권한을 확인해 주세요.', 'error'); }
  }
  function popup(title, body, link = '') {
    dialog?.remove();
    const el = document.createElement('dialog');
    dialog = el;
    el.className = 'panel';
    el.style.cssText = 'width:min(440px,92vw);max-height:90vh;margin:auto;padding:24px;overflow:auto;overflow-wrap:anywhere;color:inherit';
    el.setAttribute('aria-label', title);
    el.innerHTML = `<div class="stack"><div class="row-between"><strong>${h(title)}</strong><button class="btn btn-quiet btn-sm" data-close>닫기</button></div>${body}</div>`;
    el.querySelector('[data-close]').addEventListener('click', () => el.close());
    el.querySelector('[data-act="copy-url"]')?.addEventListener('click', () => copy(link));
    el.addEventListener('close', () => { el.remove(); if (el === dialog) dialog = null; });
    document.body.append(el);
    el.showModal();
  }
  function billing(credits) {
    popup(credits ? '크레딧이 부족합니다' : '원하는 주소로 게시하려면 업그레이드하세요',
      `<p>${credits ? '앱을 생성하려면 1크레딧이 필요합니다.' : 'Pro 이상에서 원하는 주소를 사용할 수 있습니다. 자동 주소를 사용하려면 주소 이름을 비워 두세요.'}</p>
       <a class="btn btn-primary" href="/app/billing">${credits ? '크레딧 충전하기' : '요금제 업그레이드'}</a>`);
  }
  function confirm(title, message, label, danger = true) {
    return confirmDialog.length >= 2 ? confirmDialog(title, message, label, danger) :
      confirmDialog({ title, message, body: message, confirmText: label, danger });
  }
  async function change(action, target) {
    if (changing || disposed) return;
    changing = true;
    sync();
    try {
      if (action === 'name') {
        const name = target.elements.name.value.trim();
        if (!name) { toast('프로젝트 이름을 입력해 주세요.', 'error'); return; }
        await api(base, { method: 'PATCH', body: { name } });
        if (disposed) return;
        project.name = name;
        toast('이름을 저장했습니다.');
        showSettingsIfOpen();
      } else if (action === 'publish') {
        const slug = $('[name="slug"]')?.value.trim();
        const published = await post(`${base}/publish`, slug ? { slug } : {});
        if (disposed) return;
        Object.assign(project, published);
        showSettingsIfOpen();
        const link = url(published.url);
        popup('앱을 게시했습니다', `${linkRow(link)}<a class="btn btn-primary" href="${h(link)}" target="_blank" rel="noopener noreferrer">게시된 앱 열기</a>
          <p class="muted small">공유 미리보기(OG)는 서비스별 캐시로 인해 반영까지 시간이 걸릴 수 있습니다.</p>`, link);
      } else if (action === 'unpublish') {
        if (!await confirm('게시 중단', '공개 주소로 앱에 접속할 수 없게 됩니다.', '게시 중단') || disposed) return;
        await api(`${base}/publish`, { method: 'DELETE' });
        if (disposed) return;
        Object.assign(project, { url: null, slug: null, publishedAt: null });
        showSettingsIfOpen();
        toast('게시를 중단했습니다.');
      } else if (action === 'reset') {
        const collection = selectedCollection;
        if (!await confirm('컬렉션 비우기', `${collection} 컬렉션의 모든 항목을 삭제합니다. 되돌릴 수 없습니다.`, '비우기') || disposed) return;
        await post(`${base}/db/_reset`, { collection });
        if (!disposed && tab === 'db') await showData();
      } else if (action === 'restore') {
        const no = target.dataset.no;
        if (!await confirm('버전 복원', `v${no} 버전으로 복원하시겠어요?`, '복원', false) || disposed) return;
        await post(`${base}/versions/${encodeURIComponent(no)}/restore`);
        await refresh();
        if (!disposed) { message('system', `v${no} 버전으로 복원했습니다.`); toast('복원했습니다.'); }
      } else if (action === 'delete') {
        if (!await confirm('프로젝트 삭제', '모든 버전과 데이터가 삭제됩니다. 되돌릴 수 없습니다.', '삭제') || disposed) return;
        await api(base, { method: 'DELETE' });
        if (!disposed) navigate('/app');
      }
    } catch (err) {
      if (disposed) return;
      if (err.status === 403 && err.code === 'plan_limit') billing(false);
      else toast(err.message || '요청을 처리하지 못했습니다.', 'error');
    } finally { changing = false; if (!disposed) sync(); }
  }
  function showSettingsIfOpen() { if (tab === 'settings') showSettings(); }
  function stop() {
    if (!job) return;
    job.stream?.close();
    clearInterval(job.timer);
    job.box.remove();
    job = null;
  }
  async function finish(state, ok) {
    stop();
    if (!ok) {
      const canceled = ['canceled', 'cancelled'].includes(state.status);
      const reason = state.error?.message || state.error || state.detail || '생성에 실패했습니다.';
      const hint = state.error?.hint || state.hint || '기존 버전은 유지됩니다. 요청을 더 작게 나누어 다시 시도해 주세요.';
      message('system', canceled ? '생성을 취소했습니다. 기존 버전은 유지됩니다.' : `${reason}\n${hint}`);
      sync();
      return;
    }
    sending = true;
    toast('앱 생성이 완료되었습니다.');
    try {
      await refresh();
      if (disposed) return;
      const version = versions.find(current) || versions[0];
      message('ai', version ? completion(version) : '앱을 만들었습니다. 미리보기에서 확인해 주세요.');
      const notes = Array.isArray(state.result?.warnings) ? state.result.warnings.filter(Boolean) : [];
      if (notes.length) message('system', '참고: ' + notes.slice(0, 3).join(' / '));
    } catch {
      if (!disposed) message('system', '생성은 완료되었지만 새 버전을 불러오지 못했습니다. 페이지를 새로고침해 주세요.');
    } finally { sending = false; if (!disposed) sync(); }
  }
  function track(initial) {
    stop();
    log.querySelector('.chat-empty')?.remove();
    const box = document.createElement('div');
    box.className = 'progress-box';
    box.innerHTML = `<div class="progress-top"><strong data-detail></strong><span data-elapsed></span></div>
      <div class="progress" role="progressbar" aria-label="생성 진행률" aria-valuemin="0" aria-valuemax="100"><i style="display:block;height:100%;background:currentColor"></i></div>
      <div class="stage-list">${Object.values(stages).map(label => `<div class="stage"><span class="stage-dot"></span>${label}</div>`).join('')}</div>
      <button class="btn btn-quiet btn-sm" data-act="cancel">생성 취소</button>`;
    log.append(box);
    const path = `/api/jobs/${encodeURIComponent(initial.id)}`;
    const task = job = { box, path, started: Date.now(), last: Date.now(), stream: null, polling: false };
    const elapsed = () => { box.querySelector('[data-elapsed]').textContent = `${Math.floor((Date.now() - task.started) / 1000)}초`; };
    function update(state) {
      if (job !== task || disposed) return;
      task.last = Date.now();
      if (['failed', 'error', 'canceled', 'cancelled'].includes(state.status)) return finish(state, false);
      if (['done', 'completed', 'succeeded'].includes(state.status) || state.stage === 'done') return finish(state, true);
      if (Number.isFinite(state.elapsed)) task.started = Date.now() - Math.max(0, state.elapsed) * 1000;
      elapsed();
      const step = Object.keys(stages).indexOf(state.stage || 'queued');
      const pct = Math.min(100, Math.max(0, Number(state.progress) || 0));
      box.querySelector('[data-detail]').textContent = state.detail || stages[state.stage] || stages.queued;
      box.querySelector('.progress').setAttribute('aria-valuenow', pct);
      box.querySelector('.progress i').style.width = `${pct}%`;
      box.querySelectorAll('.stage').forEach((node, i) => {
        node.classList.toggle('is-on', i === step);
        node.classList.toggle('is-done', i < step);
      });
    }
    async function poll() {
      if (job !== task || task.polling) return;
      task.polling = true;
      try { update(await api(path)); }
      catch (err) {
        if (job !== task) return;
        if ([401, 403, 404].includes(err.status)) finish({ error: err.message }, false);
        else box.querySelector('[data-detail]').textContent = '다시 연결하는 중입니다.';
      } finally { task.polling = false; }
    }
    task.poll = poll;
    task.update = update;
    update(initial);
    if (job !== task) return;
    sync();
    log.scrollTop = log.scrollHeight;
    function fallback() {
      if (job !== task) return;
      task.stream?.close();
      task.stream = null;
      poll();
    }
    try {
      task.stream = new EventSource(`${path}/events`);
      task.stream.addEventListener('progress', event => {
        try { update(JSON.parse(event.data)); } catch { fallback(); }
      });
      task.stream.onerror = fallback;
    } catch { fallback(); }
    task.timer = setInterval(() => {
      elapsed();
      if (!task.stream || Date.now() - task.last > 4000) poll();
    }, 1200);
  }
  async function send() {
    const prompt = input.value.trim();
    if (!prompt || job || sending || changing) return;
    sending = true;
    sync();
    try {
      const result = await post(`${base}/generate`, { prompt, engine: form.elements.engine?.value || 'auto' });
      if (disposed) return;
      message('user', prompt);
      if (input.value.trim() === prompt) input.value = '';
      track({ id: result.jobId, stage: 'queued' });
      Promise.resolve(ctx.refreshSession?.()).catch(() => {});
    } catch (err) {
      if (disposed) return;
      if (err.status === 402) billing(true);
      else if (err.status === 409) {
        message('system', '이미 진행 중인 작업이 있습니다. 완료 후 다시 보내 주세요.');
        try { const latest = await api(base); if (!disposed && latest.activeJob) track(latest.activeJob); } catch {}
      } else message('system', err.status === 429 ? '현재 요청이 많습니다. 잠시 후 다시 시도해 주세요.' :
        `${err.message || '요청을 보내지 못했습니다.'}\n연결 상태를 확인하고 다시 시도해 주세요.`);
    } finally { sending = false; if (!disposed) sync(); }
  }
  input.addEventListener('input', sync);
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      send();
    }
  });
  host.addEventListener('submit', event => {
    event.preventDefault();
    if (event.target === form) send();
    else change(event.target.dataset.form, event.target);
  });
  host.addEventListener('click', async event => {
    const b = event.target.closest('[data-act]');
    if (!b || b.disabled || disposed) return;
    const action = b.dataset.act;
    if (action === 'suggest') { input.value = b.textContent; sync(); input.focus(); }
    else if (action === 'tab') showTab(b.dataset.key);
    else if (action === 'desktop' || action === 'mobile') { mobile = action === 'mobile'; showTab('preview'); }
    else if (action === 'reload') { showTab('preview'); preview(); }
    else if (action === 'file') { selectedFile = files[Number(b.dataset.index)].path; showCode(); }
    else if (action === 'copy-code') copy(files.find(f => f.path === selectedFile).content);
    else if (action === 'copy-url') copy(url(project.url));
    else if (action === 'refresh-db') showData();
    else if (action === 'collection') { selectedCollection = b.dataset.nameKey; showData(); }
    else if (action === 'cancel' && job) {
      const task = job;
      b.disabled = true;
      try {
        const result = await post(`${task.path}/cancel`);
        if (job === task) { if (result?.status) task.update(result); task.poll(); }
      } catch (err) { if (job === task) { b.disabled = false; toast(err.message || '취소하지 못했습니다.', 'error'); } }
    } else if (!b.closest('form') && b.tagName !== 'A') change(action, b);
  });
  preview();
  showTab('preview');
  if (data.activeJob) {
    if (data.activeJob.prompt) message('user', data.activeJob.prompt);
    track(data.activeJob);
  }
  return () => {
    disposed = true;
    dbRequest++;
    stop();
    dialog?.remove();
    unbindShell?.();
    host.remove();
  };
}
