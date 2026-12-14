export default async function render(root, ctx) {
  const { api, esc, icon, shell, bindShell, navigate, modal, closeModal } = ctx;
  const e = value => esc(String(value ?? ''));
  const count = value => Number(value).toLocaleString('ko-KR');
  root.innerHTML = shell('/app/templates', `<section class="page" data-catalog aria-busy="true">
    <div class="panel"><div class="empty" role="status">템플릿을 불러오는 중…</div></div></section>`);
  bindShell(root);
  const page = root.querySelector('[data-catalog]');
  let active = true;
  const current = () => active && root.contains(page);

  function thumbnail(kind) {
    const bar = (width, height = 8) => `<div class="rowmini bar" style="width:${width}%;height:${height}px"></div>`;
    const row = content => `<div class="row">${content}</div>`;
    const boxes = (n, height) => `<div class="boxrow row">${bar(100 / n, height).repeat(n)}</div>`;
    let content;
    switch (kind) {
      case 'dashboard':
        content = bar(38) + bar(76) + boxes(3, 36);
        break;
      case 'list':
        content = [82, 62, 75, 55].map(width => row(bar(7, 11) + bar(width))).join('');
        break;
      case 'kanban':
        content = row([28, 18, 34].map(height =>
          `<div class="grow">${bar(68)}${bar(100, height)}${bar(100, 48 - height)}</div>`).join(''));
        break;
      case 'landing':
        content = row(`<div class="grow">${bar(85, 13)}${bar(100, 6)}${bar(48, 16)}</div>${bar(37, 57)}`);
        break;
      case 'form':
        content = (bar(28, 5) + bar(100, 14)).repeat(2) + bar(40, 12);
        break;
      case 'chat':
        content = bar(58, 16) + row(`<span class="grow"></span>${bar(65, 16)}`) + bar(44, 16);
        break;
      case 'calendar':
        content = bar(35) + boxes(7, 10).repeat(4);
        break;
      default:
        content = bar(48, 12) + bar(92) + bar(72) + bar(80);
    }
    return `<div class="tpl-thumb" aria-hidden="true"><div style="width:100%">${content}</div></div>`;
  }

  function dialog(title, body, wide = false) {
    const host = modal(`<div class="modal-head"><h2>${e(title)}</h2>
      <button class="icon-btn" type="button" data-dismiss-template aria-label="닫기">${icon('x', 18)}</button></div>
      <div data-template-dialog>${body}</div>`, { wide });
    const box = host?.querySelector ? host : document;
    const content = box.querySelector('[data-template-dialog]');
    box.querySelector('[data-dismiss-template]').addEventListener('click', () => closeModal());
    return content;
  }

  function billing(upgrade) {
    closeModal();
    const title = upgrade ? '요금제 업그레이드' : '크레딧 충전';
    const box = dialog(title, `<div class="modal-body"><p>${upgrade
      ? '현재 요금제의 앱 생성 한도에 도달했습니다. 업그레이드하면 더 많은 앱을 만들 수 있습니다.'
      : '앱을 만들 크레딧이 부족합니다. 크레딧을 충전한 뒤 다시 시도해 주세요.'}</p></div>
      <div class="modal-actions"><button class="btn btn-primary" data-billing>${title}</button></div>`);
    box.querySelector('[data-billing]').addEventListener('click', () => {
      closeModal();
      navigate('/app/billing');
    });
  }

  function start(template) {
    const box = dialog(template.title, `<form class="prompt-modal" novalidate>
      <div class="modal-body stack">
        <p class="muted">${e(template.desc)}</p>
        <label class="field">앱 설명<textarea name="prompt" rows="6" required>${e(template.prompt || template.desc)}</textarea></label>
        <label class="field">앱 이름 (선택)<input name="name" placeholder="${e(template.title)}"></label>
        <div class="small danger" role="alert" hidden></div>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-quiet" data-cancel>취소</button>
        <button type="submit" class="btn btn-primary">이 템플릿으로 시작</button>
      </div>
    </form>`, true);
    const form = box.querySelector('form');
    const prompt = form.elements.prompt;
    const submit = form.querySelector('[type="submit"]');
    const alert = form.querySelector('[role="alert"]');
    form.querySelector('[data-cancel]').addEventListener('click', () => closeModal());
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const body = { prompt: prompt.value.trim(), name: form.elements.name.value.trim(), templateId: template.id };
      if (!body.prompt) {
        alert.textContent = '앱 설명을 입력해 주세요.';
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
        navigate(`/app/projects/${encodeURIComponent(project.id)}?job=${encodeURIComponent(jobId)}`);
      } catch (error) {
        if (!current() || !form.isConnected) return;
        if (error.status === 402) return billing(false);
        if (error.status === 403 && error.code === 'plan_limit') return billing(true);
        alert.textContent = error.message || '앱을 만들지 못했습니다. 다시 시도해 주세요.';
        alert.hidden = false;
      } finally {
        submit.disabled = false;
        submit.textContent = '이 템플릿으로 시작';
      }
    });
    prompt.focus();
  }

  function show({ templates, categories = [] }) {
    const categoryId = template => String(template.category?.id ?? template.category ?? '');
    const labels = new Map(categories.map(category => [String(category.id), category.label]));
    for (const template of templates) {
      const id = categoryId(template);
      if (id && !labels.has(id)) labels.set(id, template.category?.label || id);
    }
    const filters = [['', '전체'], ...labels];
    let selected = '';
    page.innerHTML = `<div class="page-head">
      <div><h1>템플릿 ${count(templates.length)}개</h1>
        <p class="muted">필요한 화면을 고르면 프롬프트가 채워집니다. 그대로 만들거나 고쳐서 시작하세요.</p></div>
      <label class="searchbox">${icon('search', 17)}<input type="search" placeholder="템플릿 검색" aria-label="템플릿 검색"></label>
    </div>
    <div class="chips" role="group" aria-label="카테고리">${filters.map(([, label], i) =>
      `<button type="button" class="chip" data-filter="${i}">${e(label)} <span></span></button>`).join('')}</div>
    <div class="card-grid"></div>
    <div class="panel" data-empty hidden><div class="empty" role="status"><h2>일치하는 템플릿이 없습니다</h2>
      <p class="muted">다른 검색어나 카테고리를 선택해 보세요.</p>
      <button class="btn btn-quiet" data-reset>필터 초기화</button></div></div>`;
    const input = page.querySelector('input');
    const chips = page.querySelectorAll('[data-filter]');
    const grid = page.querySelector('.card-grid');
    const empty = page.querySelector('[data-empty]');
    const entries = templates.map((template, i) => {
      const { title, desc, prompt, collections, icon: glyph, kind } = template;
      const id = categoryId(template);
      const symbol = /^[a-z][\w-]*$/i.test(glyph || '') ? icon(glyph, 18) : e(glyph || '◇');
      const html = `<button type="button" class="tpl-card" data-index="${i}">
        ${thumbnail(kind)}<div class="tpl-body">
          <div class="row"><span class="tpl-icon">${symbol}</span><h3>${e(title)}</h3></div>
          <p class="muted">${e(desc)}</p>
          <div class="tpl-meta"><span class="badge">${e(labels.get(id) || '기타')}</span>
            <span>컬렉션 ${count(collections?.length ?? 0)}개</span></div>
        </div></button>`;
      return { id, html, search: [title, desc, prompt].join(' ').toLowerCase() };
    });

    function update() {
      const query = input.value.trim().toLowerCase();
      const matches = entries.filter(entry => entry.search.includes(query));
      chips.forEach((button, i) => {
        const [id] = filters[i];
        button.setAttribute('aria-pressed', String(id === selected));
        button.classList.toggle('btn-primary', id === selected);
        button.querySelector('span').textContent = count(id ? matches.filter(entry => entry.id === id).length : matches.length);
      });
      const visible = matches.filter(entry => !selected || entry.id === selected);
      page.querySelector('h1').textContent = `템플릿 ${count(visible.length)}개`;
      grid.innerHTML = visible.map(entry => entry.html).join('');
      empty.hidden = visible.length !== 0;
    }
    chips.forEach((button, i) => button.addEventListener('click', () => {
      selected = filters[i][0];
      update();
    }));
    input.addEventListener('input', update);
    grid.addEventListener('click', event => {
      const card = event.target.closest('[data-index]');
      if (card) start(templates[card.dataset.index]);
    });
    page.querySelector('[data-reset]').addEventListener('click', () => {
      input.value = selected = '';
      update();
      input.focus();
    });
    update();
  }

  async function load() {
    page.setAttribute('aria-busy', 'true');
    try {
      const data = await api('/api/templates');
      if (current()) show(data);
    } catch (error) {
      if (!current()) return;
      page.innerHTML = `<div class="panel"><div class="empty" role="alert">
        <h2>템플릿을 불러오지 못했습니다</h2><p>${e(error.message)}</p>
        <button class="btn btn-quiet" data-retry>다시 시도</button></div></div>`;
      page.querySelector('[data-retry]').addEventListener('click', load, { once: true });
    } finally {
      page.setAttribute('aria-busy', 'false');
    }
  }
  await load();
  return () => { active = false; };
}
