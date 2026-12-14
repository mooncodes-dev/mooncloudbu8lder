import type { Session, Subject } from '../types';
import Chart from './Chart';

interface Props {
  sessions: Session[];
  subjects: Subject[];
  todayMinutes: number;
  onAdd: () => void;
  onOpenRecord: (row: Session) => void;
}

function weekday(date: string): string {
  const names = ['일', '월', '화', '수', '목', '금', '토'];
  return names[new Date(date + 'T00:00:00').getDay()] || '';
}

function hhmm(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}시간 ${m}분` : `${m}분`;
}

export default function Dashboard({ sessions, subjects, todayMinutes, onAdd, onOpenRecord }: Props) {
  const goal = 300;
  const week = Array.from({ length: 7 }, (_, i) => {
    const d = new Date();
    d.setDate(d.getDate() - (6 - i));
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    const minutes = sessions.filter((s) => s.date === key).reduce((sum, s) => sum + (Number(s.minutes) || 0), 0);
    return { key, label: i === 6 ? '오늘' : weekday(key), minutes };
  });
  const weekTotal = week.reduce((sum, d) => sum + d.minutes, 0);
  const weekAverage = Math.round(weekTotal / 7);
  const streak = (() => {
    let count = 0;
    for (let i = 0; i < 30; i += 1) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      if (sessions.some((s) => s.date === key)) count += 1;
      else break;
    }
    return count;
  })();

  const bySubject = subjects.map((subject) => {
    const total = sessions
      .filter((s) => s.subject === subject.name)
      .reduce((sum, s) => sum + (Number(s.minutes) || 0), 0);
    return { ...subject, total };
  });
  const subjectMax = Math.max(1, ...bySubject.map((s) => s.total));
  const recent = [...sessions].sort((a, b) => b.createdAt - a.createdAt).slice(0, 4);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">오늘의 기록</p>
          <h1>{hhmm(todayMinutes)} 공부했습니다</h1>
          <p className="sub">목표 {hhmm(goal)}까지 {Math.max(0, goal - todayMinutes) ? `${hhmm(Math.max(0, goal - todayMinutes))} 남았습니다` : '달성했습니다'}.</p>
        </div>
        <button className="btn btn-primary" onClick={onAdd}>기록 추가</button>
      </header>

      <section className="stats" aria-label="요약">
        <div className="stat">
          <span>오늘</span>
          <strong>{hhmm(todayMinutes)}</strong>
          <em>{Math.min(100, Math.round((todayMinutes / goal) * 100))}% 달성</em>
        </div>
        <div className="stat">
          <span>이번 주 합계</span>
          <strong>{hhmm(weekTotal)}</strong>
          <em>하루 평균 {hhmm(weekAverage)}</em>
        </div>
        <div className="stat">
          <span>연속 기록</span>
          <strong>{streak}일</strong>
          <em>하루 1건 이상</em>
        </div>
      </section>

      <div className="split">
        <section className="panel">
          <div className="panel-head">
            <h2>최근 7일</h2>
            <span className="muted">분 단위</span>
          </div>
          <Chart data={week} goal={goal} />
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>과목별 비중</h2>
            <span className="muted">전체 {hhmm(sessions.reduce((s, r) => s + (Number(r.minutes) || 0), 0))}</span>
          </div>
          <ul className="bars">
            {bySubject.map((s) => (
              <li key={s.id || s.name}>
                <div className="bar-label">
                  <span><i style={{ background: s.color }} />{s.name}</span>
                  <b>{hhmm(s.total)}</b>
                </div>
                <div className="bar-track">
                  <span style={{ width: `${Math.round((s.total / subjectMax) * 100)}%`, background: s.color }} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="panel">
        <div className="panel-head">
          <h2>방금 기록</h2>
          <span className="muted">누르면 수정</span>
        </div>
        <ul className="recent">
          {recent.map((r) => (
            <li key={r.id}>
              <button onClick={() => onOpenRecord(r)}>
                <span className="dot" style={{ background: subjects.find((s) => s.name === r.subject)?.color || '#1F5C48' }} />
                <span className="recent-main">
                  <strong>{r.note || r.subject}</strong>
                  <small>{r.date} · {r.subject} · 집중도 {r.focus}/5</small>
                </span>
                <b>{hhmm(Number(r.minutes) || 0)}</b>
              </button>
            </li>
          ))}
          {!recent.length && <li className="empty-row">아직 기록이 없습니다. 첫 기록을 추가해 보세요.</li>}
        </ul>
      </section>
    </div>
  );
}
