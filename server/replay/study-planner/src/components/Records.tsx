import { useMemo, useState } from 'react';
import type { Session, Subject } from '../types';

interface Props {
  sessions: Session[];
  subjects: Subject[];
  saving: boolean;
  onAdd: () => void;
  onEdit: (row: Session) => void;
  onDelete: (row: Session) => Promise<void>;
}

function hhmm(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}시간 ${m}분` : `${m}분`;
}

export default function Records({ sessions, subjects, saving, onAdd, onEdit, onDelete }: Props) {
  const [query, setQuery] = useState('');
  const [subject, setSubject] = useState('전체');
  const [sort, setSort] = useState<'date' | 'minutes'>('date');
  const [pending, setPending] = useState<Session | null>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sessions
      .filter((s) => (subject === '전체' ? true : s.subject === subject))
      .filter((s) => (!q ? true : `${s.note} ${s.subject}`.toLowerCase().includes(q)))
      .sort((a, b) => (sort === 'minutes' ? Number(b.minutes) - Number(a.minutes) : b.date.localeCompare(a.date)));
  }, [sessions, query, subject, sort]);

  const total = filtered.reduce((sum, s) => sum + (Number(s.minutes) || 0), 0);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">학습 기록</p>
          <h1>{filtered.length}건 · {hhmm(total)}</h1>
        </div>
        <button className="btn btn-primary" onClick={onAdd}>기록 추가</button>
      </header>

      <div className="filters">
        <input
          className="search"
          type="search"
          value={query}
          placeholder="메모나 과목으로 검색"
          onChange={(e) => setQuery(e.target.value)}
          aria-label="기록 검색"
        />
        <div className="chips" role="group" aria-label="과목 필터">
          {['전체', ...subjects.map((s) => s.name)].map((name) => (
            <button key={name} className={subject === name ? 'chip is-on' : 'chip'} onClick={() => setSubject(name)}>
              {name}
            </button>
          ))}
        </div>
        <select value={sort} onChange={(e) => setSort(e.target.value as 'date' | 'minutes')} aria-label="정렬">
          <option value="date">최근 날짜순</option>
          <option value="minutes">학습 시간순</option>
        </select>
      </div>

      <section className="panel">
        {filtered.length === 0 ? (
          <div className="empty">
            <strong>조건에 맞는 기록이 없습니다</strong>
            <p>검색어를 지우거나 새 기록을 추가해 보세요.</p>
            <button className="btn" onClick={onAdd}>기록 추가</button>
          </div>
        ) : (
          <ul className="record-list">
            {filtered.map((s) => (
              <li key={s.id}>
                <span className="dot" style={{ background: subjects.find((x) => x.name === s.subject)?.color || '#1F5C48' }} />
                <div className="record-main">
                  <strong>{s.note || s.subject}</strong>
                  <small>{s.date} · {s.subject} · 집중도 {s.focus}/5</small>
                </div>
                <b>{hhmm(Number(s.minutes) || 0)}</b>
                <div className="row-actions">
                  <button className="btn btn-quiet" onClick={() => onEdit(s)} disabled={saving}>수정</button>
                  <button className="btn btn-quiet danger" onClick={() => setPending(s)} disabled={saving}>삭제</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {pending && (
        <div className="modal-back" role="dialog" aria-modal="true" aria-label="기록 삭제 확인">
          <div className="modal small">
            <h2>이 기록을 삭제할까요?</h2>
            <p className="muted">{pending.date} · {pending.note || pending.subject} · {hhmm(Number(pending.minutes) || 0)}</p>
            <div className="modal-actions">
              <button className="btn" onClick={() => setPending(null)}>취소</button>
              <button
                className="btn btn-danger"
                onClick={async () => {
                  await onDelete(pending);
                  setPending(null);
                }}
              >
                삭제
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
