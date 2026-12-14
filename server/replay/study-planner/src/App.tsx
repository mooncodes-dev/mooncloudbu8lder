import { useMemo, useState } from 'react';
import { useCollection, errorText, type RowInput } from './lib/db';
import type { Session, Subject, Tab } from './types';
import Dashboard from './components/Dashboard';
import Records from './components/Records';
import SessionForm from './components/SessionForm';
import Settings from './components/Settings';

const SUBJECTS = [
  { name: '세법', color: '#1F5C48', goalMinutes: 420 },
  { name: '회계', color: '#B4762A', goalMinutes: 300 },
  { name: '공인중개사', color: '#5B6B8C', goalMinutes: 180 },
];

function dayOffset(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

function seedSessions(): RowInput[] {
  const rows: RowInput[] = [
    { subject: '세법', minutes: 95, date: dayOffset(0), note: '부가가치세 과세표준·세율 정리', focus: 4 },
    { subject: '회계', minutes: 60, date: dayOffset(0), note: '재무상태표 계정과목 문제 20제', focus: 3 },
    { subject: '세법', minutes: 120, date: dayOffset(1), note: '소득세법 기출 24회 독', focus: 4 },
    { subject: '공인중개사', minutes: 45, date: dayOffset(1), note: '민법 물권 파트 요약', focus: 3 },
    { subject: '회계', minutes: 80, date: dayOffset(2), note: '원가관리회계 배부 계산', focus: 4 },
    { subject: '세법', minutes: 70, date: dayOffset(3), note: '법인세 손금불산입 항목', focus: 3 },
    { subject: '회계', minutes: 110, date: dayOffset(3), note: '연결재무제표 기본문제', focus: 4 },
    { subject: '세법', minutes: 55, date: dayOffset(4), note: '국세기본법 납부기한', focus: 2 },
    { subject: '공인중개사', minutes: 65, date: dayOffset(4), note: '부동산학개론 계산문제', focus: 3 },
    { subject: '회계', minutes: 90, date: dayOffset(5), note: '재무회계 자산 파트 복습', focus: 4 },
    { subject: '세법', minutes: 100, date: dayOffset(6), note: '상속세·증여세 사례풀이', focus: 3 },
    { subject: '회계', minutes: 40, date: dayOffset(6), note: '오답노트 다시 읽기', focus: 2 },
  ];
  return rows;
}

export default function App() {
  const sessions = useCollection<Session>('sessions', {
    sort: 'date',
    order: 'desc',
    limit: 400,
    seed: seedSessions,
  });
  const subjects = useCollection<Subject>('subjects', {
    sort: 'createdAt',
    order: 'asc',
    seed: SUBJECTS,
  });
  const [tab, setTab] = useState<Tab>('dashboard');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Session | null>(null);
  const [toast, setToast] = useState('');

  const subjectList = subjects.rows.length ? subjects.rows : (SUBJECTS as unknown as Subject[]);

  const flash = (message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(''), 2600);
  };

  const openNew = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (row: Session) => {
    setEditing(row);
    setFormOpen(true);
  };

  const save = async (input: RowInput, id?: string) => {
    try {
      if (id) {
        await sessions.update(id, input);
        flash('수정했습니다.');
      } else {
        await sessions.create(input);
        flash('기록을 저장했습니다.');
      }
      setFormOpen(false);
      setEditing(null);
    } catch (e) {
      flash(errorText(e));
    }
  };

  const remove = async (row: Session) => {
    try {
      await sessions.remove(row.id);
      flash('삭제했습니다.');
    } catch (e) {
      flash(errorText(e));
    }
  };

  const todayMinutes = useMemo(() => {
    const today = dayOffset(0);
    return sessions.rows.filter((r) => r.date === today).reduce((sum, r) => sum + (Number(r.minutes) || 0), 0);
  }, [sessions.rows]);

  if (sessions.loading) {
    return (
      <div className="shell">
        <div className="loading">
          <span className="spinner" />
          기록을 불러오는 중입니다
        </div>
      </div>
    );
  }

  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <div>
            <strong>집중 기록</strong>
            <span>2026 세법·회계 수험</span>
          </div>
        </div>
        <nav className="rail-nav" aria-label="주요 화면">
          <button className={tab === 'dashboard' ? 'is-active' : ''} onClick={() => setTab('dashboard')}>
            대시보드
          </button>
          <button className={tab === 'records' ? 'is-active' : ''} onClick={() => setTab('records')}>
            학습 기록 <span className="count">{sessions.rows.length}</span>
          </button>
          <button className={tab === 'settings' ? 'is-active' : ''} onClick={() => setTab('settings')}>
            설정
          </button>
        </nav>
        <div className="rail-today">
          <span>오늘</span>
          <strong>{Math.floor(todayMinutes / 60)}시간 {todayMinutes % 60}분</strong>
          <button className="btn btn-ghost" onClick={openNew}>+ 기록 추가</button>
        </div>
        <p className="rail-foot">서버에 자동 저장됩니다</p>
      </aside>

      <main className="main">
        {sessions.error && (
          <div className="alert" role="alert">
            {sessions.error}
            <button onClick={() => sessions.refresh()}>다시 시도</button>
          </div>
        )}

        {tab === 'dashboard' && (
          <Dashboard
            sessions={sessions.rows}
            subjects={subjectList}
            todayMinutes={todayMinutes}
            onAdd={openNew}
            onOpenRecord={openEdit}
          />
        )}
        {tab === 'records' && (
          <Records
            sessions={sessions.rows}
            subjects={subjectList}
            onAdd={openNew}
            onEdit={openEdit}
            onDelete={remove}
            saving={sessions.saving}
          />
        )}
        {tab === 'settings' && (
          <Settings
            subjects={subjects.rows}
            onReset={async () => {
              await sessions.reload();
              flash('데이터를 초기화했습니다.');
            }}
          />
        )}
      </main>

      <nav className="mobile-tabs" aria-label="주요 화면">
        <button className={tab === 'dashboard' ? 'is-active' : ''} onClick={() => setTab('dashboard')}>대시보드</button>
        <button className={tab === 'records' ? 'is-active' : ''} onClick={() => setTab('records')}>기록</button>
        <button className={tab === 'settings' ? 'is-active' : ''} onClick={() => setTab('settings')}>설정</button>
      </nav>

      {formOpen && (
        <SessionForm
          initial={editing}
          subjects={subjectList}
          onSave={save}
          onClose={() => {
            setFormOpen(false);
            setEditing(null);
          }}
        />
      )}

      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}
