import { previewMarkup, wirePreview, KIND_LABEL } from './template-preview.js';

export default async function render(root, ctx) {
  const { api, esc, fmt, icon, shell, bindShell, navigate, toast, modal, closeModal, confirmDialog, state } = ctx;
  const e = value => esc(String(value ?? ''));
  const num = value => Number(value ?? 0).toLocaleString('ko-KR');
  const projectPath = id => `/app/projects/${encodeURIComponent(id)}`;
  const thumb = `<div class="app-thumb" aria-hidden="true">
    <div class="bar" style="width:42%"></div><div class="bar" style="width:86%"></div>
    <div class="bar" style="width:64%"></div><div class="boxrow"><div style="width:50%;height:36px"></div><div style="width:50%;height:36px"></div></div>
  </div>`;
  const skeleton = `<div class="apps-grid" role="status" aria-label="앱 불러오는 중">
    ${`<div class="app-card" aria-hidden="true">${thumb}<div class="bar" style="width:54%"></div></div>`.repeat(3)}
  </div>`;
  root.innerHTML = shell('/app', `<section class="page" data-dashboard aria-busy="true">${skeleton}</section>`);
  bindShell(root);
  const page = root.querySelector('[data-dashboard]');
  let items = [], templates = [], active = true;
  const current = () => active && root.contains(page);

  function visitLink(url) {
    if (!url) return '';
    try {
      const target = new URL(url, document.baseURI);
      if (['http:', 'https:'].includes(target.protocol)) {
        return `<a class="btn btn-quiet btn-sm" href="${e(target.href)}" target="_blank" rel="noopener noreferrer">방문</a>`;
      }
    } catch { return ''; }
    return '';
  }

  const statuses = new Map([
    ['ready', ['ok', '준비됨']], ['building', ['warn', '생성 중']], ['error', ['bad', '오류']]
  ]);

  function card(project, index) {
    const { name, title, url, status, currentVersion, updatedAt, views, publishedAt } = project;
    const label = e(name || title || '이름 없는 앱');
    const [tone, text] = statuses.get(status) || ['', '초안'];
    return `<article class="app-card" data-index="${index}">
      ${thumb}
      <div class="app-card-top"><h3>${label}</h3><span class="badge ${tone}">${text}</span></div>
      <div class="app-url">${publishedAt ? e(url) : '초안 · 아직 퍼블리시하지 않음'}</div>
      <div class="small muted">v${e(currentVersion ?? 0)} · ${e(fmt.ago(updatedAt))}${publishedAt ? ` · 조회 ${num(views)}회` : ''}</div>
      <div class="app-actions">
        <button class="btn btn-ink btn-sm" data-action="open">열기</button>
        ${publishedAt ? visitLink(url) : ''}
        <a class="btn btn-quiet btn-sm" href="/api/projects/${encodeURIComponent(project.id)}/export" download
          aria-label="${label} 내보내기(ZIP)" title="내보내기(ZIP)">${icon('share', 15)} 내보내기</a>
        <button class="icon-btn danger" data-action="delete" aria-label="${label} 삭제" title="앱 삭제">${icon('trash', 16)}</button>
      </div>
    </article>`;
  }

  function draw({ user, usage, limits }) {
    const max = Number(limits.apps);
    const limit = limits.apps == null || !Number.isFinite(max) || max < 0 ? '무제한' : num(max);
    const create = `<div class="row" style="gap:8px;flex-wrap:wrap">
      <button class="btn" data-action="import">${icon('share', 17)} 가져오기</button>
      <button class="btn btn-primary" data-action="new">${icon('plus', 17)} 새 앱 만들기</button>
      <input type="file" accept=".zip,application/zip" data-import-file hidden>
    </div>`;
    const stats = [
      ['크레딧 잔액', num(user.credits)], ['앱', `${num(usage.projects)} / ${limit}`],
      ['이번 달 생성', num(usage.generations)], ['퍼블리시', num(usage.published)]
    ];
    page.innerHTML = `<div class="page-head">
      <div><div class="small muted">내 앱</div><h1>${num(items.length)}개의 앱</h1>
        <p class="muted">크레딧 ${num(user.credits)}개 · ${e(({ free: 'Free', pro: 'Pro', studio: 'Studio' })[user.plan] || 'Free')} 요금제</p></div>
      ${create}
    </div>
    <div class="kpis">${stats.map(([label, value]) =>
      `<div class="kpi"><div class="small muted">${label}</div><strong>${value}</strong></div>`).join('')}
    </div>
    ${items.length ? `<div class="apps-grid">${items.map(card).join('')}
      <button class="new-app-card" data-action="new"><span class="plus-circle">${icon('plus', 24)}</span>새 앱 만들기</button>
    </div>` : `<div class="panel"><div class="empty"><h2>첫 앱을 만들어 보세요</h2>
      <p class="muted">만들고 싶은 앱을 한 문장으로 설명해 주세요.</p>${create}</div></div>`}`;
  }

  async function load() {
    page.setAttribute('aria-busy', 'true');
    page.innerHTML = skeleton;
    try {
      const [projects, account, catalog] = await Promise.all([
        api('/api/projects'), api('/api/auth/me'), api('/api/templates')
      ]);
      if (!current()) return;
      items = projects.items;
      const catalogTemplates = catalog.templates || [];
      const examples = catalogTemplates.filter(t => t.category === 'industry').slice(0, 2);
      templates = [...examples, ...catalogTemplates.filter(t => t.category !== 'industry').slice(0, 6)];
      draw(account);
    } catch (error) {
      if (current()) page.innerHTML = `<div class="panel"><div class="empty" role="alert">
        <h2>앱을 불러오지 못했습니다</h2><p>${e(error.message)}</p>
        <button class="btn btn-quiet" data-action="retry">다시 시도</button></div></div>`;
    } finally {
      page.setAttribute('aria-busy', 'false');
    }
  }

  function dialog(title, body, wide = false) {
    const host = modal(`<div class="modal-head"><h2>${e(title)}</h2>
      <button class="icon-btn" type="button" data-dismiss-app aria-label="닫기">${icon('x', 18)}</button></div>
      <div data-app-dialog>${body}</div>`, { wide });
    const box = host?.querySelector ? host : document;
    const content = box.querySelector('[data-app-dialog]');
    box.querySelector('[data-dismiss-app]').addEventListener('click', () => closeModal());
    return content;
  }

  function billing(upgrade) {
    closeModal();
    const title = upgrade ? '앱 생성 한도에 도달했습니다' : '크레딧이 부족합니다';
    const action = upgrade ? '요금제 업그레이드' : '크레딧 충전';
    const box = dialog(title, `<div class="modal-body">
      <p>${upgrade ? '더 많은 앱을 만들려면 요금제를 업그레이드하세요.' : '크레딧을 충전한 뒤 새 앱을 만들 수 있습니다.'}</p></div>
      <div class="modal-actions"><button class="btn btn-primary" data-billing>${action}</button></div>`);
    box.querySelector('[data-billing]').addEventListener('click', () => {
      closeModal();
      navigate('/app/billing');
    });
  }

  // 랜딩에서 고른 프롬프트·모델을 들고 들어오면 그대로 채워 준다.
  function takePreset(key) {
    try { const value = sessionStorage.getItem(key) || ''; sessionStorage.removeItem(key); return value; } catch { return ''; }
  }

  function modelSelect(choices, selected) {
    if (!choices.length) return '<select name="model" disabled><option>기본 모델</option></select>';
    return `<select name="model">${choices.map(choice =>
      `<option value="${e(choice.id)}"${choice.id === selected ? ' selected' : ''}>${e(choice.label || choice.id)}${choice.credits ? ` · ${choice.credits}크레딧` : ''}</option>`).join('')}</select>`;
  }

  function engineSelect(engines, selected) {
    if (!engines.length) return '<select name="engine" disabled><option value="auto">자동 (기본 체인)</option></select>';
    return `<select name="engine">${engines.map(en =>
      `<option value="${e(en.id)}"${en.id === selected ? ' selected' : ''}>${e(en.label || en.id)}${en.online != null ? ` · ${e(en.status || (en.online ? `온라인 ${en.online}명` : '오프라인'))}` : ''}${en.credits ? ` · ${en.credits}크레딧` : ''}</option>`).join('')}</select>`;
  }

  function newApp() {
    const choices = state.config?.models || [];
    const engines = state.engines || [];
    const presetPrompt = takePreset('mb_prompt');
    const presetModelRaw = takePreset('mb_model');
    const presetModel = presetModelRaw || state.config?.model || choices[0]?.id || '';
    const presetEngine = presetModelRaw === 'muse-spark' ? 'muse-spark'
      : presetModelRaw === 'codex-k12' ? 'codex-astra' : 'auto';
    const samples = [
      ['프로젝트 보드', '팀원이 담당자와 마감일을 지정하고 할 일을 단계별로 옮길 수 있는 프로젝트 보드를 만들어 주세요.'],
      ['예약 관리', '고객이 날짜와 시간을 선택해 예약하고 관리자가 일정을 달력에서 확인하는 앱을 만들어 주세요.'],
      ['매출 대시보드', '월별 매출과 주문 수를 차트로 보여 주고 인기 상품을 순위별로 정리하는 대시보드를 만들어 주세요.']
    ];
    const box = dialog('새 앱 만들기', `<form class="prompt-modal" novalidate>
      <div class="modal-body stack">
        <label class="field">어떤 앱을 만들까요?
          <textarea name="prompt" rows="5" required minlength="10" placeholder="필요한 화면과 기능을 10자 이상 입력하세요.">${e(presetPrompt)}</textarea>
        </label>
        <div class="prompt-samples">${samples.map(([title], i) =>
          `<button type="button" class="prompt-sample" data-sample="${i}">${e(title)}</button>`).join('')}</div>
        <div class="row-between gap">
          <label class="field grow">앱 이름 (선택)<input name="name" placeholder="앱 이름을 입력하세요"></label>
          <label class="field">엔진 ${engines.length ? engineSelect(engines, presetEngine) : modelSelect(choices, presetModel)}</label>
        </div>
        <div class="small muted" data-engine-hint>${e(engines.find(en => en.id === presetEngine)?.description || '')}</div>
        <div class="row-between"><strong>템플릿 (선택)</strong>
          <a class="small" href="/app/templates" data-templates>템플릿 전체 보기</a></div>
        <div class="tpl-picker">${templates.map((t, i) => `<button class="tpl-pick" type="button" data-template="${i}" aria-pressed="false">
          <span class="tpl-icon">${/^[a-z][\w-]*$/i.test(t.icon || '') ? icon(t.icon, 22) : e(t.icon)}</span>
          <span class="tpl-pick-text"><b>${e(t.title)}</b><i>${e(KIND_LABEL[t.kind] || '앱')}</i></span>
        </button>`).join('')}</div>
        <div class="tpl-example" data-example hidden></div>
        <div class="small danger" role="alert" hidden></div>
      </div>
      <div class="modal-actions"><button class="btn btn-quiet" type="button" data-cancel>취소</button>
        <button class="btn btn-primary" type="submit">새 앱 만들기</button></div>
    </form>`, true);
    const form = box.querySelector('form');
    const prompt = form.elements.prompt;
    const submit = form.querySelector('[type="submit"]');
    const alert = form.querySelector('[role="alert"]');
    const picks = form.querySelectorAll('[data-template]');
    let templateId = null;
    const modelBox = form.elements.model;
    const engineBox = form.elements.engine;
    const engineHint = form.querySelector('[data-engine-hint]');
    const submitLabel = () => {
      const picked = engines.length ? engines.find(en => en.id === engineBox?.value)
        : choices.find(c => c.id === modelBox?.value);
      const cost = picked?.credits || 1;
      if (engineHint) engineHint.textContent = picked?.description || '';
      submit.textContent = submit.disabled ? submit.textContent : `새 앱 만들기 · ${cost}크레딧`;
    };
    modelBox?.addEventListener('change', submitLabel);
    engineBox?.addEventListener('change', submitLabel);
    submitLabel();
    form.querySelector('[data-cancel]').addEventListener('click', () => closeModal());
    form.querySelector('[data-templates]').addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      closeModal();
      navigate('/app/templates');
    });
    form.querySelectorAll('[data-sample]').forEach(button => button.addEventListener('click', () => {
      prompt.value = samples[button.dataset.sample][1];
      alert.hidden = true;
      prompt.focus();
    }));
    picks.forEach(button => button.addEventListener('click', () => {
      const id = templates[button.dataset.template].id;
      templateId = templateId === id ? null : id;
      picks.forEach((pick, i) => {
        const selected = templates[i].id === templateId;
        pick.setAttribute('aria-pressed', String(selected));
        pick.classList.toggle('is-on', selected);
      });
      const example = form.querySelector('[data-example]');
      if (!example) return;
      if (!templateId) { example.hidden = true; example.innerHTML = ''; return; }
      const picked = templates[button.dataset.template];
      example.innerHTML = `<div class="tpl-example-head"><strong>예시 화면</strong>
        <span class="small muted">${e(picked.title)}</span>
        <a class="small" href="/app/templates" data-templates>템플릿 전체 보기</a></div>
        <div class="tpl-example-body">${previewMarkup(picked)}</div>`;
      example.hidden = false;
      example.scrollIntoView({ block: 'nearest' });
      example.querySelector('[data-templates]')?.addEventListener('click', event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        closeModal();
        navigate('/app/templates');
      });
      wirePreview(example);
    }));
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const body = { prompt: prompt.value.trim(), name: form.elements.name.value.trim(), templateId,
        ...(engines.length ? { engine: form.elements.engine?.value || 'auto' } : { model: form.elements.model?.value || '' }) };
      if (body.prompt.length < 10) {
        alert.textContent = '앱 설명을 10자 이상 입력해 주세요.';
        alert.hidden = false;
        prompt.focus();
        return;
      }
      alert.hidden = true;
      submit.disabled = true;
      submit.textContent = '생성 중…';
      try {
        const { project, jobId } = await api('/api/projects', { method: 'POST', body });
        if (!current() || !form.isConnected) return;
        closeModal();
        navigate(`${projectPath(project.id)}?job=${encodeURIComponent(jobId)}`);
      } catch (error) {
        if (!current() || !form.isConnected) return;
        if (error.status === 402) return billing(false);
        if (error.status === 403 && error.code === 'plan_limit') return billing(true);
        alert.textContent = error.status === 429 ? '요청이 많습니다. 잠시 후 다시 시도해 주세요.'
          : error.status === 409 ? (error.message || '이미 생성 중인 앱이 있습니다.')
          : (error.message || '앱을 만들지 못했습니다. 다시 시도해 주세요.');
        alert.hidden = false;
      } finally {
        submit.disabled = false;
        submit.textContent = '새 앱 만들기';
      }
    });
    prompt.focus();
  }

  function pickImport() {
    const input = page.querySelector('[data-import-file]');
    if (!input) return;
    input.value = '';
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      if (file.size > 6 * 1024 * 1024) return toast('ZIP 파일은 6MB 까지 올릴 수 있습니다.', 'error');
      toast('압축을 풀고 프로젝트를 만드는 중…');
      try {
        const form = new FormData();
        form.append('file', file);
        const result = await api('/api/projects/import', { method: 'POST', body: form });
        if (!current()) return;
        toast(result.buildOk === false ? '가져왔지만 빌드에 문제가 있습니다.' : '프로젝트를 가져왔습니다.');
        navigate(projectPath(result.project.id));
      } catch (error) {
        if (current()) toast(error.message || '가져오지 못했습니다.', 'error');
      }
    };
    input.click();
  }

  async function remove(project, button) {
    button.disabled = true;
    try {
      const approved = await confirmDialog({
        title: '앱 삭제', message: `‘${e(project.name || project.title || '이름 없는 앱')}’ 앱을 삭제할까요? 삭제하면 복구할 수 없습니다.`,
        confirmText: '삭제', danger: true
      });
      if (!approved || !current()) return;
      await api(`/api/projects/${encodeURIComponent(project.id)}`, { method: 'DELETE' });
      if (!current()) return;
      toast('앱을 삭제했습니다.');
      await load();
    } catch (error) {
      if (current()) toast(e(error.message || '앱을 삭제하지 못했습니다.'), 'error');
    } finally {
      button.disabled = false;
    }
  }

  function onClick(event) {
    const button = event.target.closest('button[data-action]');
    if (!button || button.disabled) return;
    const action = button.dataset.action;
    if (action === 'new') return newApp();
    if (action === 'import') return pickImport();
    if (action === 'retry') return load();
    const project = items[button.closest('[data-index]').dataset.index];
    if (action === 'open') navigate(projectPath(project.id));
    if (action === 'delete') remove(project, button);
  }

  page.addEventListener('click', onClick);
  await load();
  // 사이드바의 [새 앱 만들기] 는 /app?new=1 로 들어온다.
  const hasPreset = (() => { try { return Boolean(sessionStorage.getItem('mb_prompt')); } catch { return false; } })();
  if ((ctx.query?.get('new') || hasPreset) && current() && !root.querySelector('.modal-back')) newApp();
  return () => {
    active = false;
    page.removeEventListener('click', onClick);
  };
}
