#!/usr/bin/env node
/**
 * Moon Builder Cloud — 결정론적 렌더/런타임 스모크 검사
 *   node render_check.mjs <projectWorkDir>
 * <projectWorkDir>/src/App.tsx 를 Node 용 CJS 로 번들해 ReactDOMServer.renderToString 으로
 * 한 번 렌더한다. 미정의 컴포넌트, 잘못된 훅 호출, 렌더 중 예외 같은 치명적 런타임 오류를
 * 브라우저 없이 결정론적으로 잡는다. stdout 마지막 줄에 {ok, error?, htmlLength?, ms} JSON.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import Module, { createRequire } from 'node:module';

const RUNTIME = process.env.MB_RUNTIME || process.env.MOON_RUNTIME || path.resolve('runtime');
const runtimeModules = path.join(RUNTIME, 'node_modules');
// 번들 파일은 /tmp 에 만들어지므로, 그 안의 require('react') 도 런타임 모듈을 찾게 한다.
process.env.NODE_PATH = runtimeModules + (process.env.NODE_PATH ? path.delimiter + process.env.NODE_PATH : '');
try { Module._initPaths?.(); } catch { /* ignore */ }

const runtimeRequire = createRequire(path.join(RUNTIME, 'package.json'));
const esbuild = runtimeRequire('esbuild');
const React = runtimeRequire('react');
const ReactDOMServer = runtimeRequire('react-dom/server');

function emit(payload) {
  process.stdout.write(JSON.stringify(payload) + '\n');
}

const started = Date.now();
const workDir = path.resolve(process.argv[2] || '');
const appPath = path.join(workDir, 'src', 'App.tsx');

if (!workDir || !fs.existsSync(appPath)) {
  emit({ ok: false, error: 'src/App.tsx 가 없어 렌더 검사를 할 수 없습니다.', ms: Date.now() - started });
  process.exit(1);
}

// 생성 앱이 렌더 시점에 브라우저 API 를 건드려도 우리 측 스텁 때문에 실패하지 않게 최소 전역을 채운다.
function makeStorage() {
  const data = new Map();
  const api = {
    getItem(key) { const k = String(key); return data.has(k) ? data.get(k) : null; },
    setItem(key, value) { data.set(String(key), String(value)); },
    removeItem(key) { data.delete(String(key)); },
    clear() { data.clear(); },
    key(index) { return [...data.keys()][index] ?? null; },
    get length() { return data.size; },
  };
  return api;
}

function makeStubElement(tag = 'div') {
  return {
    tagName: String(tag || 'div').toUpperCase(),
    style: {},
    dataset: {},
    innerHTML: '',
    textContent: '',
    value: '',
    checked: false,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    appendChild() {}, removeChild() {}, insertBefore() {}, replaceChild() {},
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; },
    addEventListener() {}, removeEventListener() {}, focus() {}, blur() {}, click() {},
    querySelector() { return null; }, querySelectorAll() { return []; },
    getBoundingClientRect() { return { width: 1280, height: 800, top: 0, left: 0, right: 1280, bottom: 800 }; },
  };
}

const win = {
  __MB_APP_ID__: 'smoke-check',
  __MB_DB_BASE__: '/api/public/apps/smoke-check',
  innerWidth: 1280,
  innerHeight: 800,
  devicePixelRatio: 1,
  location: { href: 'http://localhost/', origin: 'http://localhost', pathname: '/', search: '', hash: '' },
  history: { pushState() {}, replaceState() {}, back() {}, forward() {} },
  navigator: { userAgent: 'MoonBuilderRenderCheck/1.0', language: 'ko-KR', languages: ['ko-KR'] },
  localStorage: makeStorage(),
  sessionStorage: makeStorage(),
  setTimeout, clearTimeout, setInterval, clearInterval,
  requestAnimationFrame(cb) { return setTimeout(() => cb(Date.now()), 0); },
  cancelAnimationFrame(id) { clearTimeout(id); },
  addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; },
  matchMedia() {
    return { matches: false, media: '', addEventListener() {}, removeEventListener() {},
             addListener() {}, removeListener() {} };
  },
  scrollTo() {}, alert() {}, confirm() { return true; }, prompt() { return ''; },
  getComputedStyle() { return { getPropertyValue() { return ''; } }; },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({ ok: true, items: [], rows: [], total: 0 }), text: async () => '{}' }),
};
win.window = win;
win.self = win;
win.globalThis = win;

const documentStub = {
  documentElement: { style: {}, clientWidth: 1280, clientHeight: 800, classList: makeStubElement().classList },
  body: makeStubElement('body'),
  head: makeStubElement('head'),
  addEventListener() {}, removeEventListener() {},
  getElementById() { return makeStubElement(); },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  createElement(tag) { return makeStubElement(tag); },
  createTextNode(text) { return { textContent: String(text) }; },
};
win.document = documentStub;

function setGlobal(name, value) {
  try {
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  } catch {
    try { globalThis[name] = value; } catch { /* ignore read-only global */ }
  }
}
setGlobal('window', win);
setGlobal('self', win);
setGlobal('document', documentStub);
setGlobal('navigator', win.navigator);
setGlobal('localStorage', win.localStorage);
setGlobal('sessionStorage', win.sessionStorage);
setGlobal('matchMedia', win.matchMedia);
setGlobal('requestAnimationFrame', win.requestAnimationFrame);
setGlobal('cancelAnimationFrame', win.cancelAnimationFrame);
setGlobal('fetch', win.fetch);
setGlobal('HTMLElement', class HTMLElement {});
setGlobal('Node', class Node {});
setGlobal('Event', class Event { constructor(type) { this.type = type; } });
setGlobal('CustomEvent', class CustomEvent extends globalThis.Event {
  constructor(type, init) { super(type); this.detail = init && init.detail; }
});
if (typeof globalThis.ResizeObserver === 'undefined') {
  setGlobal('ResizeObserver', class ResizeObserver { observe() {} unobserve() {} disconnect() {} });
}
if (typeof globalThis.IntersectionObserver === 'undefined') {
  setGlobal('IntersectionObserver', class IntersectionObserver { observe() {} unobserve() {} disconnect() {} });
}

const tmpFile = path.join(os.tmpdir(), `mb-render-${process.pid}-${Date.now()}.cjs`);
try {
  await esbuild.build({
    entryPoints: [appPath],
    bundle: true,
    platform: 'node',
    format: 'cjs',
    outfile: tmpFile,
    jsx: 'automatic',
    loader: { '.css': 'empty', '.svg': 'dataurl', '.json': 'json' },
    external: ['react', 'react-dom', 'react-dom/client', 'react-dom/server', 'react/jsx-runtime', 'react/jsx-dev-runtime'],
    nodePaths: [runtimeModules],
    logLevel: 'silent',
    define: { 'process.env.NODE_ENV': '"production"' },
  });
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const mod = runtimeRequire(tmpFile);
  const App = mod && (mod.default || mod.App);
  if (typeof App !== 'function') {
    emit({ ok: false, error: 'src/App.tsx 에 default React 컴포넌트 export 가 없습니다.', ms: Date.now() - started });
    process.exit(1);
  }
  const html = ReactDOMServer.renderToString(React.createElement(App));
  if (typeof html !== 'string') {
    emit({ ok: false, error: '렌더 결과가 문자열이 아닙니다.', ms: Date.now() - started });
    process.exit(1);
  }
  if (!html.trim()) {
    emit({ ok: false, error: '렌더 결과가 비어 있습니다(화면이 그려지지 않음).', ms: Date.now() - started });
    process.exit(1);
  }
  emit({ ok: true, htmlLength: html.length, sample: html.slice(0, 120), ms: Date.now() - started });
  process.exit(0);
} catch (e) {
  const message = String(e && (e.message || e) || e).slice(0, 600);
  const stack = String(e && e.stack || '').split('\n').slice(0, 5).join('\n').slice(0, 900);
  emit({ ok: false, error: message, stack, ms: Date.now() - started });
  process.exit(1);
} finally {
  try { fs.unlinkSync(tmpFile); } catch { /* ignore */ }
}
