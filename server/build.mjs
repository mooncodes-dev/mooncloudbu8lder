#!/usr/bin/env node
/**
 * Moon Builder Cloud — React/TSX 번들러 (esbuild)
 *   node build.mjs <projectDir> <outDir>
 * 런타임 모듈은 MB_RUNTIME(기본 ./runtime)의 node_modules에서 찾는다.
 * 성공하면 stdout에 JSON 한 줄, 실패하면 {ok:false, errors:[...]}와 exit 1.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const RUNTIME = process.env.MB_RUNTIME || process.env.MOON_RUNTIME || path.resolve('runtime');
const runtimeRequire = createRequire(path.join(RUNTIME, 'package.json'));
const { build: buildImpl } = runtimeRequire('esbuild');
const projectDir = path.resolve(process.argv[2] || '');
const outDir = path.resolve(process.argv[3] || '');

function fail(errors) {
  process.stdout.write(JSON.stringify({ ok: false, errors }) + '\n');
  process.exit(1);
}


// ── lucide-react 자동 보충 ────────────────────────────────────────────────
// 모델이 shim에 없는 아이콘 이름을 import해도 첫 빌드가 깨지지 않도록,
// 프로젝트 소스의 import를 스캔해 없는 이름을 일반 선 아이콘으로 생성한다.
function collectIconImports(dir) {
  const names = new Set();
  const walk = (current) => {
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(tsx?|jsx?)$/.test(entry.name)) {
        const text = fs.readFileSync(full, 'utf8');
        for (const match of text.matchAll(/import\s*\{([^}]+)\}\s*from\s*['"]lucide-react['"]/g)) {
          for (const part of match[1].split(',')) {
            const name = part.trim().split(/\s+as\s+/)[0].trim();
            if (/^[A-Za-z_$][\w$]*$/.test(name)) names.add(name);
          }
        }
      }
    }
  };
  if (fs.existsSync(dir)) walk(dir);
  return [...names];
}

function lucideFallbackPlugin() {
  const shimPath = path.join(RUNTIME, 'node_modules', 'lucide-react', 'index.js');
  if (!fs.existsSync(shimPath)) return null;
  const shim = fs.readFileSync(shimPath, 'utf8');
  const known = new Set([...shim.matchAll(/export const (\w+)/g)].map((m) => m[1]));
  const wanted = collectIconImports(path.join(projectDir, 'src'));
  const missing = wanted.filter((name) => !known.has(name));
  if (!missing.length) return null;
  const lines = [
    `export * from ${JSON.stringify(shimPath)};`,
    `import React from 'react';`,
    `const h = React.createElement;`,
    `const generic = 'M4 4h16v16H4z';`,
  ];
  for (const name of missing) {
    lines.push(`export const ${name} = (props) => h('svg', { xmlns: 'http://www.w3.org/2000/svg', viewBox: '0 0 24 24', width: props && props.size ? props.size : 20, height: props && props.size ? props.size : 20, fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round', className: props && props.className ? props.className : undefined, 'aria-hidden': 'true' }, [h('path', { key: 'p', d: generic })]);`);
  }
  const content = lines.join('\n');
  return {
    name: 'mb-lucide-fallback',
    setup(build) {
      build.onResolve({ filter: /^lucide-react$/ }, () => ({ path: 'mb-lucide-fallback', namespace: 'mb' }));
      build.onLoad({ filter: /.*/, namespace: 'mb' }, () => ({ contents: content, loader: 'js', resolveDir: projectDir }));
    },
  };
}

const lucidePlugin = lucideFallbackPlugin();

try {
  const entry = path.join(projectDir, 'src', 'main.tsx');
  if (!fs.existsSync(entry)) fail([{ text: 'src/main.tsx 가 없습니다.' }]);
  fs.mkdirSync(outDir, { recursive: true });

  const result = await buildImpl({
    entryPoints: [entry],
    outdir: outDir,
    bundle: true,
    write: true,
    format: 'iife',
    platform: 'browser',
    target: ['es2019'],
    jsx: 'automatic',
    loader: { '.tsx': 'tsx', '.ts': 'ts', '.jsx': 'jsx', '.js': 'js', '.css': 'css', '.svg': 'dataurl' },
    entryNames: 'app',
    assetNames: 'assets/[name]-[hash]',
    minify: true,
    sourcemap: false,
    legalComments: 'none',
    nodePaths: [path.join(RUNTIME, 'node_modules')],
    define: { 'process.env.NODE_ENV': '"production"' },
    logLevel: 'silent',
    metafile: true,
    plugins: lucidePlugin ? [lucidePlugin] : [],
  });

  const files = Object.keys(result.metafile.outputs || {});
  const css = files.some((f) => f.endsWith('app.css'));
  process.stdout.write(JSON.stringify({ ok: true, js: true, css, outputs: files.map((f) => path.basename(f)) }) + '\n');
} catch (e) {
  const errors = Array.isArray(e?.errors) && e.errors.length
    ? e.errors.slice(0, 12).map((x) => ({
        text: x.text || String(x),
        file: x.location?.file ? path.relative(projectDir, x.location.file) : undefined,
        line: x.location?.line,
        column: x.location?.column,
      }))
    : [{ text: e?.message || String(e) }];
  fail(errors);
}
