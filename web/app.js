/**
 * Moon Builder Cloud — SPA 코어
 * 라우터, API 클라이언트, 앱 셸, 공용 UI(토스트·모달·아이콘·포맷터)만 담당한다.
 * 화면은 /pages/*.js 가 `export default async function render(root, ctx)` 로 구현한다.
 */

export const state = { user: null, limits: null, usage: null, csrf: null, templates: null, config: null };

/* ── API ─────────────────────────────────────────────────────────────── */

function cookie(name) {
  return document.cookie.split('; ').find((row) => row.startsWith(name + '='))?.split('=')[1] || '';
}

export class ApiError extends Error {
  constructor(message, status, code, detail) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export async function api(path, { method = 'GET', body, headers = {} } = {}) {
  const options = { method, credentials: 'same-origin', headers: { Accept: 'application/json', ...headers } };
  if (body !== undefined) {
    if (typeof FormData !== 'undefined' && body instanceof FormData) {
      options.body = body; // 브라우저가 multipart 경계를 붙인다
    } else {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
  }
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    const csrf = cookie('mb_csrf') || state.csrf;
    if (csrf) options.headers['X-CSRF-Token'] = csrf;
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError('서버에 연결하지 못했습니다. 네트워크를 확인해 주세요.', 0, 'network');
  }
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail = data?.error || {};
    if (response.status === 401 && !path.startsWith('/api/auth/')) {
      state.user = null;
      navigate(`/login?next=${encodeURIComponent(location.pathname)}`, { replace: true });
    }
    throw new ApiError(detail.message || `요청을 처리하지 못했습니다 (${response.status})`, response.status, detail.code, detail);
  }
  return data;
}

/* ── 포맷 ────────────────────────────────────────────────────────────── */

export const fmt = {
  money(cents, currency = 'USD') {
    if (currency === 'KRW') return `₩${Number(cents).toLocaleString('ko-KR')}`;
    return `$${(Number(cents) / 100).toFixed(2).replace('.00', '')}`;
  },
  number(value) {
    return Number(value || 0).toLocaleString('ko-KR');
  },
  minutes(minutes) {
    const m = Number(minutes) || 0;
    const h = Math.floor(m / 60);
    return h ? `${h}시간 ${m % 60}분` : `${m}분`;
  },
  date(ms, withTime = false) {
    if (!ms) return '—';
    const d = new Date(Number(ms));
    const base = `${d.getFullYear()}. ${String(d.getMonth() + 1).padStart(2, '0')}. ${String(d.getDate()).padStart(2, '0')}.`;
    return withTime ? `${base} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : base;
  },
  ago(ms) {
    if (!ms) return '—';
    const diff = Date.now() - Number(ms);
    const min = Math.floor(diff / 60000);
    if (min < 1) return '방금';
    if (min < 60) return `${min}분 전`;
    const hour = Math.floor(min / 60);
    if (hour < 24) return `${hour}시간 전`;
    const day = Math.floor(hour / 24);
    if (day < 30) return `${day}일 전`;
    return fmt.date(ms);
  },
  bytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return `${n}B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)}KB`;
    return `${(n / 1024 / 1024).toFixed(1)}MB`;
  },
  plan(plan) {
    return { free: 'Free', pro: 'Pro', studio: 'Studio' }[plan] || plan;
  },
};

export const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

/* ── 아이콘 (1.5px 선, 이모지 대신) ─────────────────────────────────── */

const PATHS = {
  plus: 'M12 5v14M5 12h14',
  check: 'M20 6 9 17l-5-5',
  x: 'M18 6 6 18M6 6l12 12',
  arrow: 'M5 12h14M12 5l7 7-7 7',
  arrowLeft: 'M19 12H5M12 19l-7-7 7-7',
  chevron: 'm9 18 6-6-6-6',
  chevronDown: 'm6 9 6 6 6-6',
  search: 'M21 21l-4.35-4.35M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0z',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
  layers: 'm12 2 9 5-9 5-9-5 9-5zM3 12l9 5 9-5M3 17l9 5 9-5',
  credit: 'M3 6h18v12H3zM3 10h18M7 15h4',
  chart: 'M3 3v18h18M8 17V9M13 17V5M18 17v-3',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z',
  logout: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9',
  external: 'M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14 21 3',
  copy: 'M20 9h-9a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2zM5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1',
  trash: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14',
  edit: 'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z',
  eye: 'M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  clock: 'M12 6v6l4 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z',
  spark: 'M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18',
  code: 'm16 18 6-6-6-6M8 6l-6 6 6 6',
  database: 'M12 8c4.4 0 8-1.3 8-3s-3.6-3-8-3-8 1.3-8 3 3.6 3 8 3zM4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  history: 'M3 3v6h6M3.5 9a9 9 0 1 0 2.1-3.4L3 9M12 7v5l3 2',
  rocket: 'M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2M9 15l-3-3c1-6 7-9 12-9 0 5-3 11-9 12zM14 7h.01',
  lock: 'M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2zM7 11V7a5 5 0 0 1 10 0v4',
  user: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  menu: 'M3 12h18M3 6h18M3 18h18',
  refresh: 'M23 4v6h-6M1 20v-6h6M3.5 9a9 9 0 0 1 14.9-3.4L23 10M1 14l4.6 4.4A9 9 0 0 0 20.5 15',
  wand: 'm15 4 5 5M13.5 6.5 4 16v4h4l9.5-9.5M6 3v3M4.5 4.5h3M18 15v3M16.5 16.5h3',
  send: 'm22 2-7 20-4-9-9-4z',
  share: 'M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M12 3v12M8 7l4-4 4 4',
  shield: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 16v-4M12 8h.01',
};

export function icon(name, size = 18, className = '') {
  const path = PATHS[name] || PATHS.info;
  return `<svg class="ic ${className}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
}

export const logo = (size = 28) => `
  <svg width="${size}" height="${size}" viewBox="0 0 32 32" fill="none" aria-hidden="true">
    <rect x="1.5" y="1.5" width="29" height="29" rx="7" stroke="#1F5C48" stroke-width="2"/>
    <path d="M9 22V11l7 6 7-6v11" stroke="#1F5C48" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;

/* ── 토스트·모달 ────────────────────────────────────────────────────── */

let toastTimer = null;
export function toast(message, tone = 'default') {
  document.querySelector('.toast')?.remove();
  const el = document.createElement('div');
  el.className = `toast toast-${tone}`;
  el.setAttribute('role', 'status');
  el.textContent = message;
  document.body.appendChild(el);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), 3200);
}

export function modal(config, rawBody, rawWide) {
  const isString = typeof config === 'string';
  const spec = isString ? {} : (config || {});
  const title = spec.title || '';
  const body = isString ? config : (spec.body || '');
  const actions = isString ? [] : (spec.actions || []);
  const wide = isString ? Boolean(rawBody) : Boolean(spec.wide);
  closeModal();
  const back = document.createElement('div');
  back.className = 'modal-back';
  const inner = isString
    ? body
    : `<div class="modal-head"><h2>${esc(title)}</h2>
        <button class="icon-btn" data-close aria-label="닫기">${icon('x', 20)}</button></div>
      <div class="modal-body">${body}</div>
      ${actions.length ? `<div class="modal-actions">${actions.map((a, i) => `<button class="btn ${a.className || ''}" data-action="${i}">${esc(a.label)}</button>`).join('')}</div>` : ''}`;
  back.innerHTML = `<div class="modal ${wide ? 'modal-wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title || '대화상자')}">${inner}</div>`;
  document.body.appendChild(back);
  document.body.style.overflow = 'hidden';
  const previous = document.activeElement;
  const focusTarget = back.querySelector('input:not([type="hidden"]), textarea, select, button:not([disabled]), a[href]');
  focusTarget?.focus();
  back.addEventListener('click', (e) => {
    if (e.target === back) { closeModal(); return; }
    if (e.target.closest('[data-close]')) { closeModal(); return; }
    const action = e.target.closest('[data-action]');
    if (action) {
      const chosen = actions[Number(action.dataset.action)];
      if (chosen) {
        if (chosen.onClick) chosen.onClick(back);
        else if (chosen.close !== false) closeModal();
      }
    }
  });
  const onKey = (e) => {
    if (e.key === 'Escape') closeModal();
    if (e.key !== 'Tab') return;
    const list = [...back.querySelectorAll('button, input, select, textarea, a[href]')].filter((node) => !node.disabled);
    if (!list.length) return;
    const first = list[0];
    const last = list[list.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  document.addEventListener('keydown', onKey);
  back._cleanup = () => {
    document.removeEventListener('keydown', onKey);
    document.body.style.overflow = '';
    previous?.focus?.();
  };
  spec.onOpen?.(back);
  return back;
}

export function closeModal() {
  const back = document.querySelector('.modal-back');
  if (back) { back._cleanup?.(); back.remove(); }
}

export function confirmDialog(first, message, label, danger) {
  const legacy = typeof first === 'string';
  const spec = legacy ? { title: first, message, confirmText: label, danger } : (first || {});
  return new Promise((resolve) => {
    modal({
      title: spec.title || '확인',
      body: spec.body && String(spec.body).includes('<')
        ? spec.body
        : `<p class="muted">${esc(spec.message || '')}</p>`,
      actions: [
        { label: spec.cancelText || '취소', onClick: () => { closeModal(); resolve(false); } },
        {
          label: spec.confirmText || spec.confirmLabel || '확인',
          className: spec.danger === false ? 'btn-primary' : (spec.danger ? 'btn-danger' : 'btn-primary'),
          onClick: async () => {
            try { await spec.onConfirm?.(); } finally { closeModal(); resolve(true); }
          },
        },
      ],
    });
  });
}

/* ── 앱 셸 ───────────────────────────────────────────────────────────── */

const NAV = [
  { href: '/app', label: '내 앱', icon: 'grid', match: (p) => p === '/app' || p.startsWith('/app/projects') },
  { href: '/app/templates', label: '템플릿', icon: 'layers' },
  { href: '/app/partner', label: '파트너', icon: 'share' },
  { href: '/app/billing', label: '요금·크레딧', icon: 'credit' },
];

const BROWSE = [
  { href: '/explore', label: '공개 갤러리', icon: 'eye' },
  { href: '/', label: '소개 화면', icon: 'info' },
];

export function shell(active, content, options = {}) {
  const user = state.user || {};
  const credits = user.credits ?? 0;
  const link = (item) => `<a href="${item.href}" data-link class="${active === item.href || item.match?.(active) ? 'is-active' : ''}">${icon(item.icon)}<span>${item.label}</span></a>`;
  return `
  <div class="app-shell${options.full ? ' is-full' : ''}">
    <aside class="sidebar" aria-label="사이드바">
      <a class="side-brand" href="/app" data-link>${logo(26)}<span>Moon Builder <em>Cloud</em></span></a>
      <a class="side-new" href="/app?new=1" data-link>${icon('plus', 17)}<span>새 앱 만들기</span></a>
      <nav class="side-nav" aria-label="워크스페이스 메뉴">
        <span class="side-label">워크스페이스</span>
        ${NAV.map(link).join('')}
        ${user.role === 'admin' ? `<a href="/admin" data-link class="${active === '/admin' ? 'is-active' : ''}">${icon('shield')}<span>관리자</span></a>` : ''}
      </nav>
      <nav class="side-nav side-nav-quiet" aria-label="둘러보기 메뉴">
        <span class="side-label">둘러보기</span>
        ${BROWSE.map(link).join('')}
      </nav>
      <div class="side-foot">
        <div class="side-credit">
          <div class="side-credit-head"><span>크레딧</span><b data-credit-balance>${fmt.number(credits)}</b></div>
          <div class="meter"><span style="width:${Math.min(100, Math.round((credits / Math.max(1, state.limits?.monthlyCredits || 5)) * 100))}%"></span></div>
          <a href="/app/billing" data-link class="side-credit-link">${fmt.plan(user.plan)} · 충전하기</a>
        </div>
        <div class="side-user">
          <div class="avatar">${esc((user.name || 'M').slice(0, 1))}</div>
          <div class="side-user-text"><strong>${esc(user.name || '')}</strong><span>${esc(user.email || '')}</span></div>
          <button class="icon-btn" data-logout aria-label="로그아웃">${icon('logout', 18)}</button>
        </div>
      </div>
    </aside>
    <div class="drawer-back" data-drawer-close hidden></div>
    <div class="mobile-bar">
      <button class="icon-btn" data-drawer aria-label="메뉴 열기" aria-expanded="false">${icon('menu', 22)}</button>
      <a href="/app" data-link class="side-brand">${logo(24)}<span>Moon Builder</span></a>
      <a href="/app?new=1" data-link class="icon-btn" aria-label="새 앱 만들기" title="새 앱 만들기">${icon('plus', 20)}</a>
    </div>
    <main class="app-main${options.full ? ' app-main-full' : ''}" id="main">${content}</main>
  </div>`;
}

export function bindShell(root) {
  const sidebar = root.querySelector('.sidebar');
  const back = root.querySelector('[data-drawer-close]');
  const toggleDrawer = (open) => {
    if (!sidebar) return;
    sidebar.classList.toggle('is-open', open);
    document.body.classList.toggle('drawer-open', open);
    root.querySelector('[data-drawer]')?.setAttribute('aria-expanded', String(open));
    if (back) back.hidden = !open;
  };
  root.querySelector('[data-logout]')?.addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch {}
    state.user = null;
    navigate('/');
  });
  root.querySelector('[data-drawer]')?.addEventListener('click', () => toggleDrawer(!sidebar?.classList.contains('is-open')));
  back?.addEventListener('click', () => toggleDrawer(false));
  sidebar?.querySelectorAll('a[data-link]').forEach((a) => a.addEventListener('click', () => toggleDrawer(false)));
  const onKey = (e) => { if (e.key === 'Escape') toggleDrawer(false); };
  document.addEventListener('keydown', onKey);
  return () => document.removeEventListener('keydown', onKey);
}

/* ── 라우터 ──────────────────────────────────────────────────────────── */

const routes = [
  ['/', 'landing'],
  ['/login', 'auth', { mode: 'login' }],
  ['/signup', 'auth', { mode: 'signup' }],
  ['/pricing', 'landing', { anchor: 'pricing' }],
  ['/terms', 'legal', { doc: 'terms' }],
  ['/privacy', 'legal', { doc: 'privacy' }],
  ['/explore', 'explore'],
  ['/app', 'dashboard', { protected: true }],
  ['/app/templates', 'templates', { protected: true }],
  ['/app/partner', 'partner', { protected: true }],
  ['/app/billing', 'billing', { protected: true }],
  ['/app/projects/:id', 'editor', { protected: true }],
  ['/admin', 'admin', { protected: true, admin: true }],
  ['/checkout/:id', 'checkout', { protected: true }],
];

const loaded = new Map();

async function pageModule(name) {
  if (!loaded.has(name)) loaded.set(name, await import(`/pages/${name}.js`));
  return loaded.get(name);
}

function matchRoute(path) {
  for (const [pattern, page, options = {}] of routes) {
    const keys = [];
    const regex = new RegExp('^' + pattern.replace(/:[^/]+/g, (m) => { keys.push(m.slice(1)); return '([^/]+)'; }) + '/?$');
    const found = path.match(regex);
    if (found) {
      const params = {};
      keys.forEach((key, i) => { params[key] = decodeURIComponent(found[i + 1]); });
      return { page, options, params };
    }
  }
  return null;
}

let currentCleanup = null;

export async function navigate(path, { replace = false, pop = false } = {}) {
  if (!pop && path !== location.pathname + location.search) history.pushState({}, '', path);
  await render();
}

function setActive() {
  const path = location.pathname.replace(/\/$/, '') || '/';
  document.querySelectorAll('[data-link]').forEach((link) => {
    const href = link.getAttribute('href')?.replace(/\/$/, '') || '';
    if (!href) return;
    // '/app' 처럼 허브 링크가 하위 화면(/app/partner)까지 활성으로 잡히지 않게 항목별 규칙을 쓴다.
    const item = NAV.find((entry) => entry.href === href);
    const on = item?.match
      ? item.match(path)
      : path === href || (href !== '/' && path.startsWith(href + '/'));
    link.classList.toggle('is-active', on);
  });
}

async function ensureSession() {
  if (state.user) return true;
  try {
    const me = await api('/api/auth/me');
    state.user = me.user;
    state.limits = me.limits;
    state.usage = me.usage;
    state.csrf = me.csrf;
    return true;
  } catch {
    state.user = null;
    return false;
  }
}

export async function refreshSession() {
  const me = await api('/api/auth/me');
  state.user = me.user;
  state.limits = me.limits;
  state.usage = me.usage;
  state.csrf = me.csrf;
  return me;
}

async function render() {
  const root = document.getElementById('app');
  currentCleanup?.();
  currentCleanup = null;
  const path = location.pathname.replace(/\/$/, '') || '/';
  const route = matchRoute(path);
  if (!route) {
    root.innerHTML = `<div class="center-page"><div><h1>404</h1><p class="muted">페이지를 찾을 수 없습니다.</p><a class="btn btn-primary" href="/" data-link>홈으로</a></div></div>`;
    bindLinks();
    return;
  }
  if (route.options.protected) {
    const ok = await ensureSession();
    if (!ok) {
      navigate(`/login?next=${encodeURIComponent(path + location.search)}`, { replace: true });
      return;
    }
  }
  if (route.options.admin && state.user?.role !== 'admin') {
    root.innerHTML = `<div class="center-page"><div><h1>권한이 없습니다</h1><p class="muted">관리자 계정으로 로그인해 주세요.</p><a class="btn" href="/app" data-link>대시보드로</a></div></div>`;
    bindLinks();
    return;
  }
  try {
    const mod = await pageModule(route.page);
    root.innerHTML = '';
    currentCleanup = await mod.default(root, {
      params: route.params,
      options: route.options,
      query: new URLSearchParams(location.search),
      api, state, fmt, esc, icon, logo, toast, modal, closeModal, confirmDialog, shell, bindShell, navigate, refreshSession, setBadge: updateCredits,
    }) || null;
    if (route.page === 'landing' && route.options.anchor) {
      requestAnimationFrame(() => document.getElementById(route.options.anchor)?.scrollIntoView({ behavior: 'smooth' }));
    }
    setActive();
    bindLinks();
    const hash = decodeURIComponent(location.hash.slice(1));
    if (hash && document.getElementById(hash)) {
      requestAnimationFrame(() => document.getElementById(hash)?.scrollIntoView({ block: 'start' }));
    } else {
      window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
    }
  } catch (error) {
    console.error(error);
    root.innerHTML = `<div class="center-page"><div><h1>화면을 열지 못했습니다</h1><p class="muted">${esc(error.message || '잠시 뒤 다시 시도해 주세요.')}</p><button class="btn" data-reload>새로고침</button></div></div>`;
    root.querySelector('[data-reload]')?.addEventListener('click', () => location.reload());
  }
}

export function updateCredits(balance) {
  if (state.user) state.user.credits = balance;
  document.querySelectorAll('[data-credit-balance]').forEach((el) => { el.textContent = fmt.number(balance); });
  document.querySelectorAll('[data-credit-chip]').forEach((el) => { el.textContent = `${fmt.number(balance)} 크레딧`; });
}

function bindLinks() {
  document.querySelectorAll('a[data-link]').forEach((link) => {
    if (link.dataset.bound) return;
    link.dataset.bound = '1';
    link.addEventListener('click', (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const url = new URL(link.href, location.origin);
      if (url.origin !== location.origin) return;
      const samePath = url.pathname.replace(/\/$/, '') === location.pathname.replace(/\/$/, '');
      // 같은 화면 안의 #섹션 링크는 페이지를 다시 그리지 않고 그 자리로 스크롤한다.
      if (url.hash && samePath) {
        event.preventDefault();
        const target = document.getElementById(decodeURIComponent(url.hash.slice(1)));
        if (target) {
          history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
          setActive();
        }
        return;
      }
      if (samePath && !url.search && location.pathname.replace(/\/$/, '') === url.pathname.replace(/\/$/, '')) {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      navigate(url.pathname + url.search + url.hash);
    });
  });
}

window.addEventListener('popstate', () => { render(); });

/* ── 부트스트랩 ──────────────────────────────────────────────────────── */

const REF_RE = /^[A-Za-z0-9]{4,16}$/;

function captureReferral() {
  // ?ref=CODE 로 들어온 방문자의 코드를 저장해 두고, 나중에 가입할 때 사용한다.
  let code = new URLSearchParams(location.search).get('ref') || '';
  code = code.trim().toUpperCase();
  if (!code) {
    try { return localStorage.getItem('mb_ref') || ''; } catch { return ''; }
  }
  if (!REF_RE.test(code)) return '';
  try { localStorage.setItem('mb_ref', code); } catch { /* 저장할 수 없으면 이번 방문만 */ }
  return code;
}

export const referralCode = captureReferral();

(async function boot() {
  try { state.config = await api('/api/public/config').catch(() => null); } catch {}
  // 로그인 상태면 첫 화면부터 사용자 메뉴가 나오도록 세션을 먼저 확인한다(비로그인도 200).
  try {
    const current = await api('/api/auth/session');
    if (current?.user) {
      state.user = current.user;
      state.limits = current.limits;
      state.usage = current.usage;
      state.csrf = current.csrf;
      // 개인 전용 모델(codex-k12 등)은 소유자 계정 세션에만 내려온다 — 모델 선택기에 합친다.
      if (state.config && Array.isArray(current.personalModels) && current.personalModels.length) {
        const known = new Set((state.config.models || []).map(m => m.id));
        state.config.models = [...(state.config.models || []),
          ...current.personalModels.filter(m => !known.has(m.id))];
      }
    }
  } catch {}
  // 생성·코드수정 엔진 선택기 목록(개인 전용 codex 는 소유자 세션에만 내려온다) + 온라인 워커 수
  try {
    const eng = await api('/api/engines').catch(() => null);
    if (eng?.engines) { state.engines = eng.engines; state.engineWorkers = eng.workers || null; }
  } catch {}
  await render();
})();
