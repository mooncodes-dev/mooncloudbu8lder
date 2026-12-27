#!/usr/bin/env node
/**
 * Moon Builder Cloud — 결정론적 JSX/TSX 문법 검사
 *   node jsx_check.mjs  (stdin: JSON [{path, content}, ...])
 * 각 .tsx/.ts/.jsx/.js 파일을 esbuild transform 으로 파싱해 문법 오류를 찾는다.
 * import 그래프에서 빠진(번들에 안 들어가는) 파일의 깨진 JSX 도 잡기 위함이다.
 * stdout 마지막 줄에 {ok, errors:[{file, line, column, text}]} JSON 을 출력한다.
 */
import path from 'node:path';
import { createRequire } from 'node:module';

const RUNTIME = process.env.MB_RUNTIME || process.env.MOON_RUNTIME || path.resolve('runtime');
const runtimeRequire = createRequire(path.join(RUNTIME, 'package.json'));
const esbuild = runtimeRequire('esbuild');

function emit(payload) {
  process.stdout.write(JSON.stringify(payload) + '\n');
}

let raw = '';
for await (const chunk of process.stdin) raw += chunk;

let files = [];
try {
  files = JSON.parse(raw || '[]');
} catch (e) {
  emit({ ok: false, errors: [{ file: '', line: null, column: null, text: '입력 JSON 을 해석하지 못했습니다.' }] });
  process.exit(1);
}

function loaderFor(filePath) {
  const ext = path.extname(String(filePath || '')).toLowerCase();
  if (ext === '.tsx') return 'tsx';
  if (ext === '.ts') return 'ts';
  if (ext === '.jsx') return 'jsx';
  if (ext === '.js') return 'js';
  return null;
}

const errors = [];
for (const item of Array.isArray(files) ? files : []) {
  if (!item || typeof item !== 'object') continue;
  const filePath = String(item.path || '');
  const loader = loaderFor(filePath);
  if (!loader) continue;
  const content = typeof item.content === 'string' ? item.content : '';
  if (!content.trim()) {
    errors.push({ file: filePath, line: 1, column: 1, text: '파일 내용이 비어 있습니다.' });
    continue;
  }
  try {
    await esbuild.transform(content, {
      loader,
      jsx: 'automatic',
      format: 'esm',
      sourcefile: filePath,
      logLevel: 'silent',
    });
  } catch (e) {
    const items = Array.isArray(e?.errors) && e.errors.length ? e.errors : [{ text: e?.message || String(e) }];
    for (const err of items.slice(0, 8)) {
      errors.push({
        file: filePath,
        line: err.location?.line ?? null,
        column: err.location?.column ?? null,
        text: err.text || String(err),
      });
    }
  }
}

emit({ ok: errors.length === 0, errors: errors.slice(0, 40) });
process.exit(errors.length === 0 ? 0 : 1);
