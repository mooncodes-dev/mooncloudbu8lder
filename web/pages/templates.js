import { previewMarkup, infoMarkup, wirePreview, thumbMarkup, KIND_LABEL } from './template-preview.js';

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

  const livePath = template => (/^\/p\/[a-z0-9-]+\/$/i.test(String(template?.liveUrl || '')) ? template.liveUrl : '');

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

  /* 템플릿 예시 — 라이브 예시는 실제 앱, 나머지는 예시 데이터로 그린 화면 */
  function preview(template) {
    const live = livePath(template);
    const host = modal(`<div class="modal-head pv-head">
      <div class="grow"><h2>${e(template.title)}</h2>
        <p class="small muted">${e(template.desc)}</p></div>
      <button class="icon-btn" type="button" data-dismiss-template aria-label="닫기">${icon('x', 18)}</button></div>
      <div class="modal-body pv-modal">
        <div class="pv-switch" role="tablist" aria-label="템플릿 보기">
          <button class="pv-tab is-on" type="button" role="tab" aria-selected="true" data-pane="preview">
            ${live ? '라이브 예시' : '예시 화면'}</button>
          <button class="pv-tab" type="button" role="tab" aria-selected="false" data-pane="info">템플릿 정보</button>
        </div>
        <div data-panel="preview">${previewMarkup(template)}</div>
        <div data-panel="info" hidden>${infoMarkup(template)}</div>
      </div>
      <div class="modal-actions pv-actions">
        <span class="small muted grow">${live
          ? '실제로 만든 앱입니다. 스크롤과 버튼이 그대로 동작합니다.'
          : '예시 데이터로 그린 화면입니다. 시작하면 같은 구조로 만들어집니다.'}</span>
        ${live ? `<a class="btn btn-quiet" href="${e(live)}" target="_blank" rel="noopener noreferrer">새 창으로 열기</a>` : ''}
        <button class="btn btn-primary" type="button" data-start-template>이 템플릿으로 시작</button>
      </div>`, { wide: true });
    const box = host?.querySelector ? host : document;
    box.querySelector('.modal')?.classList.add('modal-xl');
    box.querySelector('[data-dismiss-template]').addEventListener('click', () => closeModal());
    box.querySelector('[data-start-template]').addEventListener('click', () => {
      closeModal();
      start(template);
    });
    box.querySelectorAll('[data-pane]').forEach(tab => tab.addEventListener('click', () => {
      const name = tab.dataset.pane;
      box.querySelectorAll('[data-pane]').forEach(other => {
        const on = other === tab;
        other.classList.toggle('is-on', on);
        other.setAttribute('aria-selected', String(on));
      });
      box.querySelectorAll('[data-panel]').forEach(panel => { panel.hidden = panel.dataset.panel !== name; });
    }));
    wirePreview(box.querySelector('[data-panel="preview"]'));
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

  function symbolOf(template, size = 22) {
    const glyph = String(template.icon || '');
    return /^[a-z][\w-]*$/i.test(glyph) ? icon(glyph, size) : e(glyph || '◇');
  }

  function card(template, i, label) {
    const live = livePath(template);
    return `<article class="tp-card" data-index="${i}">
      <button class="tp-open" type="button" data-preview="${i}" aria-label="${e(template.title)} 예시 보기">
        ${thumbMarkup(template, label)}
      </button>
      <div class="tp-body">
        <div class="tp-title">
          <span class="tpl-icon" aria-hidden="true">${symbolOf(template)}</span>
          <div class="grow">
            <h3>${e(template.title)}</h3>
            <p class="muted">${e(template.desc)}</p>
          </div>
        </div>
        <div class="tp-meta">
          <span class="badge">${e(label || '기타')}</span>
          <span>${e(KIND_LABEL[template.kind] || '앱')}</span>
          ${template.badge ? `<span class="badge warn">${e(template.badge)}</span>` : ''}
          ${live ? '<span class="badge ok">라이브 예시</span>' : ''}
        </div>
        <div class="tp-actions">
          <button class="btn btn-quiet" type="button" data-preview="${i}">${icon('eye', 16)} 예시 보기</button>
          <button class="btn btn-primary" type="button" data-start="${i}">이 템플릿으로 시작</button>
        </div>
      </div>
    </article>`;
  }

  function liveBand(templates, indexes, labels) {
    if (!indexes.length) return '';
    return `<section class="tp-band">
      <div class="row-between wrap">
        <div><h2 class="tp-band-title">실제로 만든 예시 ${indexes.length}개</h2>
          <p class="muted small">눌러서 라이브 앱을 그대로 확인해 보세요. 마음에 들면 같은 구조로 바로 만들 수 있습니다.</p></div>
        <a class="btn btn-quiet btn-sm" href="/explore" data-link>퍼블리시된 앱 더 보기</a>
      </div>
      <div class="tp-bandgrid">${indexes.map(i => `
        <article class="tp-livecard">
          <button class="tp-liveopen" type="button" data-preview="${i}">
            <span class="tp-livelogo">${symbolOf(templates[i])}</span>
            <span class="tp-liveinfo"><strong>${e(templates[i].title)}</strong>
              <span>${e(labels.get(String(templates[i].category?.id ?? templates[i].category ?? '')) || '업종')} · 라이브</span></span>
          </button>
          <a class="tp-livelink" href="${e(livePath(templates[i]))}" target="_blank" rel="noopener noreferrer"
            aria-label="${e(templates[i].title)} 새 창으로 열기">${icon('external', 15)}</a>
        </article>`).join('')}</div>
    </section>`;
  }

  function show({ templates, categories = [] }) {
    const categoryId = template => String(template.category?.id ?? template.category ?? '');
    const labels = new Map(categories.map(category => [String(category.id), category.label]));
    for (const template of templates) {
      const id = categoryId(template);
      if (id && !labels.has(id)) labels.set(id, template.category?.label || id);
    }
    const filters = [['', '전체'], ...labels];
    const liveIndexes = templates.map((template, i) => (livePath(template) ? i : -1)).filter(i => i >= 0);
    let selected = '';
    page.innerHTML = `<div class="page-head">
      <div><h1>템플릿 ${count(templates.length)}개</h1>
        <p class="muted">예시를 먼저 눌러 보세요. 화면이 마음에 들면 그대로 시작하거나 고쳐서 시작하면 됩니다.</p></div>
      <label class="searchbox">${icon('search', 17)}<input type="search" placeholder="템플릿 검색" aria-label="템플릿 검색"></label>
    </div>
    ${liveBand(templates, liveIndexes, labels)}
    <div class="chips" role="group" aria-label="카테고리">${filters.map(([, fLabel], i) =>
      `<button type="button" class="chip" data-filter="${i}">${e(fLabel)} <span></span></button>`).join('')}</div>
    <div class="tp-grid"></div>
    <div class="panel" data-empty hidden><div class="empty" role="status"><h2>일치하는 템플릿이 없습니다</h2>
      <p class="muted">다른 검색어나 카테고리를 선택해 보세요.</p>
      <button class="btn btn-quiet" data-reset>필터 초기화</button></div></div>`;
    const input = page.querySelector('input');
    const chips = page.querySelectorAll('[data-filter]');
    const grid = page.querySelector('.tp-grid');
    const empty = page.querySelector('[data-empty]');
    const entries = templates.map((template, i) => {
      const { title, desc, prompt } = template;
      const id = categoryId(template);
      return {
        id, html: card(template, i, labels.get(id) || '기타'),
        search: [title, desc, prompt, template.kind].join(' ').toLowerCase(),
      };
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
    const onPick = event => {
      const look = event.target.closest('[data-preview]');
      if (look) {
        const template = templates[Number(look.dataset.preview)];
        if (template) preview(template);
        return;
      }
      const go = event.target.closest('[data-start]');
      if (go) {
        const template = templates[Number(go.dataset.start)];
        if (template) start(template);
      }
    };
    for (const host of [page.querySelector('.tp-band'), grid]) host?.addEventListener('click', onPick);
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
