import { useState } from 'react';
import { db, errorText, type RowInput } from '../lib/db';
import type { Subject } from '../types';

export default function Settings({ subjects, onReset }: { subjects: Subject[]; onReset: () => Promise<void> }) {
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState('');
  const [goal, setGoal] = useState('300');

  const reset = async () => {
    try {
      await db.reset('sessions');
      await db.reset('subjects');
      await onReset();
      setMessage('모든 기록을 지웠습니다. 다음 화면에서 예시 데이터가 다시 채워집니다.');
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setConfirming(false);
    }
  };

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <p className="eyebrow">설정</p>
          <h1>기록 방식</h1>
        </div>
      </header>

      <section className="panel">
        <h2>하루 목표</h2>
        <p className="muted">대시보드의 달성률은 이 값을 기준으로 계산합니다.</p>
        <div className="inline-form">
          <input type="number" min="30" max="900" step="10" value={goal} onChange={(e) => setGoal(e.target.value)} aria-label="하루 목표(분)" />
          <span>분</span>
          <button className="btn" onClick={() => setMessage(`하루 목표를 ${goal}분으로 두었습니다. (화면 표시용)`)}>저장</button>
        </div>
      </section>

      <section className="panel">
        <h2>과목</h2>
        <ul className="subject-list">
          {subjects.map((s) => (
            <li key={s.id || s.name}>
              <span className="dot" style={{ background: s.color }} />
              <strong>{s.name}</strong>
              <span className="muted">주간 {Math.round((s.goalMinutes || 0) / 60)}시간 목표</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel danger-zone">
        <h2>데이터</h2>
        <p className="muted">기록은 서버에 저장됩니다. 초기화하면 되돌릴 수 없습니다.</p>
        <button className="btn btn-danger" onClick={() => setConfirming(true)}>모든 기록 초기화</button>
        {message && <p className="form-ok" role="status">{message}</p>}
      </section>

      {confirming && (
        <div className="modal-back" role="dialog" aria-modal="true" aria-label="초기화 확인">
          <div className="modal small">
            <h2>모든 기록을 지울까요?</h2>
            <p className="muted">학습 기록과 과목 설정이 삭제되고 예시 데이터로 다시 시작합니다.</p>
            <div className="modal-actions">
              <button className="btn" onClick={() => setConfirming(false)}>취소</button>
              <button className="btn btn-danger" onClick={reset}>초기화</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
