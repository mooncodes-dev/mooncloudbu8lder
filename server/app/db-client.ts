/**
 * Moon Builder Cloud — 앱 데이터 클라이언트
 *
 * 생성된 앱은 이 파일로 데이터를 저장합니다. (빌드할 때마다 서버가 이 내용으로 다시 넣습니다.
 * 직접 고치지 말고 그대로 import 해서 쓰세요.)
 *
 * · 저장 위치: 오라클 Moon Builder 서버의 앱 전용 DB — `/builder/api/app-db/{appId}/{collection}`
 * · 앱마다 DB 가 따로 있어서 다른 앱의 데이터와 섞이지 않습니다.
 * · localStorage 를 쓰지 않으므로 새로고침·다른 브라우저·다른 기기에서도 같은 데이터가 보입니다.
 *
 * 사용 예)
 *   import { db, useCollection, type Row } from './lib/db';
 *
 *   interface Todo extends Row { title: string; done: boolean }
 *   const SEED = [{ title: '기획서 정리', done: false }, { title: '장보기', done: true }];
 *
 *   function App() {
 *     const { rows, loading, error, create, update, remove } = useCollection<Todo>('todos', { seed: SEED });
 *     // rows: Todo[] (서버에서 읽은 실제 데이터)
 *   }
 */
import { useCallback, useEffect, useRef, useState } from 'react';

/** 모든 레코드가 갖는 공통 필드. 나머지 필드는 자유롭게 추가하세요. */
export interface Row {
  id: string;
  createdAt: number;
  updatedAt: number;
  [key: string]: unknown;
}

/** 새로 저장할 때 넘기는 값 (id·createdAt·updatedAt 은 서버가 붙입니다). */
export type RowInput = Record<string, unknown>;

export interface AppDbCollection {
  name: string;
  count: number;
  updatedAt: number;
}

export interface ListOptions {
  /** 정렬 기준 필드 (기본 'createdAt') */
  sort?: string;
  order?: 'asc' | 'desc';
  /** 최대 몇 건 (기본 200, 최대 2000) */
  limit?: number;
  offset?: number;
  /** 모든 문자열 필드에서 검색 */
  q?: string;
  /** 필드 = 값 (같은 값만) */
  filter?: Record<string, string | number | boolean | null>;
}

export interface UseCollectionOptions<T extends Row> extends ListOptions {
  /** DB 가 비어 있을 때 딱 한 번 넣을 샘플 데이터 (8~14개 권장) */
  seed?: RowInput[] | (() => RowInput[]);
  /** 몇 ms 마다 자동 새로고침 (선택, 예: 15000) */
  pollMs?: number;
}

const g = (typeof window !== 'undefined' ? window : {}) as unknown as {
  __MB_APP_ID__?: string;
  __MB_DB_BASE__?: string;
};

/** 이 앱의 DB 키 (미리보기·퍼블리시 HTML 에 서버가 자동으로 넣습니다). */
export const APP_ID: string = g.__MB_APP_ID__ || 'local-dev';
const BASE: string = (g.__MB_DB_BASE__ || '/api/public/apps').replace(/\/+$/, '');

export class DbError extends Error {
  code: string;
  status: number;
  constructor(message: string, code = 'db_error', status = 0) {
    super(message);
    this.name = 'DbError';
    this.code = code;
    this.status = status;
  }
}

export function errorText(e: unknown): string {
  if (e instanceof DbError) return e.message;
  if (e instanceof Error && e.message) return e.message;
  return '알 수 없는 오류가 났습니다.';
}

function url(path: string): string {
  return `${BASE}/${encodeURIComponent(APP_ID)}${path}`;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url(path), {
      ...init,
      headers: { 'Content-Type': 'application/json', ...((init.headers as Record<string, string>) || {}) },
      cache: 'no-store',
    });
  } catch {
    throw new DbError('서버에 연결하지 못했습니다. 네트워크를 확인해 주세요.', 'network');
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const box = (body || {}) as { error?: { message?: string; code?: string }; detail?: { message?: string; code?: string } };
    const e = box.error || box.detail || {};
    throw new DbError(e.message || `저장소 오류 (${res.status})`, e.code || `http_${res.status}`, res.status);
  }
  return body as T;
}

function query(options: ListOptions = {}): string {
  const p = new URLSearchParams();
  if (options.sort) p.set('sort', options.sort);
  if (options.order) p.set('order', options.order);
  if (options.limit) p.set('limit', String(options.limit));
  if (options.offset) p.set('offset', String(options.offset));
  if (options.q) p.set('q', options.q);
  if (options.filter && Object.keys(options.filter).length) p.set('filter', JSON.stringify(options.filter));
  const s = p.toString();
  return s ? `?${s}` : '';
}

export const db = {
  appId: APP_ID,
  base: BASE,

  /** 목록 (최신순 기본). */
  list<T extends Row = Row>(collection: string, options: ListOptions = {}): Promise<T[]> {
    return call<{ items: T[] }>(`/${encodeURIComponent(collection)}${query(options)}`, { method: 'GET' }).then(
      (r) => (r && Array.isArray(r.items) ? r.items : [])
    );
  },

  /** 건수 + 실제 목록 (필터와 무관한 전체 건수 total 포함). */
  page<T extends Row = Row>(collection: string, options: ListOptions = {}): Promise<{ items: T[]; total: number }> {
    return call<{ items: T[]; total: number }>(`/${encodeURIComponent(collection)}${query(options)}`, { method: 'GET' }).then(
      (r) => ({ items: r && Array.isArray(r.items) ? r.items : [], total: r && typeof r.total === 'number' ? r.total : 0 })
    );
  },

  /** 한 건 (없으면 null). */
  async get<T extends Row = Row>(collection: string, id: string): Promise<T | null> {
    try {
      const r = await call<{ item: T }>(`/${encodeURIComponent(collection)}/${encodeURIComponent(id)}`, { method: 'GET' });
      return (r && r.item) || null;
    } catch (e) {
      if (e instanceof DbError && e.status === 404) return null;
      throw e;
    }
  },

  /** 새 항목. id·createdAt·updatedAt 은 서버가 붙입니다. */
  create<T extends Row = Row>(collection: string, data: RowInput): Promise<T> {
    return call<{ item: T }>(`/${encodeURIComponent(collection)}`, { method: 'POST', body: JSON.stringify(data) }).then((r) => r.item);
  },

  /** 여러 항목 한 번에 (시드·가져오기용). */
  createMany<T extends Row = Row>(collection: string, items: RowInput[]): Promise<T[]> {
    return call<{ items: T[] }>(`/${encodeURIComponent(collection)}`, { method: 'POST', body: JSON.stringify(items) }).then(
      (r) => (r && Array.isArray(r.items) ? r.items : [])
    );
  },

  /** 일부 필드만 수정 (넘긴 필드만 바뀝니다). */
  update<T extends Row = Row>(collection: string, id: string, patch: RowInput): Promise<T> {
    return call<{ item: T }>(`/${encodeURIComponent(collection)}/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }).then((r) => r.item);
  },

  /** 항목 전체를 주어진 값으로 교체 (id·createdAt 유지). */
  replace<T extends Row = Row>(collection: string, id: string, data: RowInput): Promise<T> {
    return call<{ item: T }>(`/${encodeURIComponent(collection)}/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    }).then((r) => r.item);
  },

  /** 삭제. */
  remove(collection: string, id: string): Promise<{ removed: boolean }> {
    return call<{ removed: boolean }>(`/${encodeURIComponent(collection)}/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  /** 컬렉션 전체 비우기. */
  clear(collection: string): Promise<{ removed: number }> {
    return call<{ removed: number }>(`/${encodeURIComponent(collection)}`, { method: 'DELETE' });
  },

  /** 이 앱의 컬렉션 목록과 건수. */
  collections(): Promise<AppDbCollection[]> {
    return call<{ collections: AppDbCollection[] }>('', { method: 'GET' }).then((r) => (r && Array.isArray(r.collections) ? r.collections : []));
  },

  /**
   * 컬렉션이 비어 있을 때만 시드합니다. (앱을 다시 열어도, 사용자가 다 지워도 한 번만)
   * 반환된 items 가 지금 화면에 보여 줄 목록입니다.
   */
  seedIfEmpty<T extends Row = Row>(collection: string, items: RowInput[]): Promise<{ seeded: boolean; items: T[] }> {
    return call<{ seeded: boolean; items: T[] }>(`/${encodeURIComponent(collection)}/_seed`, {
      method: 'POST',
      body: JSON.stringify({ items }),
    }).then((r) => ({ seeded: Boolean(r && r.seeded), items: r && Array.isArray(r.items) ? r.items : [] }));
  },

  /** 설정의 '데이터 초기화'용: 컬렉션(없으면 앱 전체)을 비웁니다. 다음 로드에서 시드가 다시 들어갑니다. */
  reset(collection?: string): Promise<{ removed: number }> {
    return call<{ removed: number }>('/_reset', { method: 'POST', body: JSON.stringify(collection ? { collection } : {}) });
  },

  /** DB 전체(모든 컬렉션) 비우기 — reset 과 같습니다. */
  resetAll(): Promise<{ removed: number }> {
    return call<{ removed: number }>('/_reset', { method: 'POST', body: JSON.stringify({}) });
  },
};

/**
 * 컬렉션 하나를 읽고/쓰는 React 훅.
 * 처음 열 때 DB 가 비어 있으면 seed 를 딱 한 번 넣고, 그 뒤로는 서버에 저장된 값을 보여 줍니다.
 */
export function useCollection<T extends Row = Row>(collection: string, options: UseCollectionOptions<T> = {}) {
  const { seed, sort = 'createdAt', order = 'desc', limit = 500, q, filter, pollMs } = options;
  const [rows, setRows] = useState<T[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const seedRef = useRef(seed);
  seedRef.current = seed;
  const filterKey = JSON.stringify(filter || null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const fetchList = useCallback(async (): Promise<T[]> => {
    return db.list<T>(collection, { sort, order, limit, q, filter });
  }, [collection, sort, order, limit, q, filterKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        let list = await fetchList();
        if (list.length === 0 && seedRef.current) {
          const maker = seedRef.current;
          const items = typeof maker === 'function' ? maker() : maker;
          const res = await db.seedIfEmpty<T>(collection, items);
          list = res.seeded ? await fetchList() : res.items;
        }
        if (!alive.current) return;
        setRows(list);
        setError(null);
      } catch (e) {
        if (!alive.current) return;
        setError(errorText(e));
      } finally {
        if (alive.current) setLoading(false);
      }
    },
    [collection, fetchList]
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!pollMs) return;
    const t = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(true);
    }, Math.max(4000, pollMs));
    return () => window.clearInterval(t);
  }, [pollMs, load]);

  const refresh = useCallback(() => load(true), [load]);

  const create = useCallback(
    async (data: RowInput): Promise<T> => {
      setSaving(true);
      try {
        const item = await db.create<T>(collection, data);
        setRows((cur) => [item, ...cur]);
        void load(true);
        return item;
      } finally {
        setSaving(false);
      }
    },
    [collection, load]
  );

  const update = useCallback(
    async (id: string, patch: RowInput): Promise<T> => {
      setSaving(true);
      try {
        const item = await db.update<T>(collection, id, patch);
        setRows((cur) => cur.map((r) => (r.id === id ? item : r)));
        return item;
      } finally {
        setSaving(false);
      }
    },
    [collection]
  );

  const remove = useCallback(
    async (id: string): Promise<void> => {
      setSaving(true);
      try {
        await db.remove(collection, id);
        setRows((cur) => cur.filter((r) => r.id !== id));
      } finally {
        setSaving(false);
      }
    },
    [collection]
  );

  return { rows, items: rows, loading, saving, error, refresh, create, update, remove, reload: load };
}

export default db;
