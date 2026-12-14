import { useEffect, useState } from 'react';
import type { RowInput } from '../lib/db';
import type { Session, Subject } from '../types';

interface Props {
  initial: Session | null;
  subjects: Subject[];
  onSave: (input: RowInput, id?: string) => Promise<void>;
  onClose: () => void;
}

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export default function SessionForm({ initial, subjects, onSave, onClose }: Props) {
  const [subject, setSubject] = useState(initial?.subject || subjects[0]?.name || '세법');
  const [date, setDate] = useState(initial?.date || today());
  const [minutes, setMinutes] = useState(String(initial?.minutes ?? 60));
  const [note, setNote] = useState(initial?.note || '');
  const [focus, setFocus] = useState(initial?.focus ?? 3);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const amount = Number(minutes);
    if (!Number.isFinite(amount) || amount <= 0 || amount > 1440) {
      setError('학습 시간은 1분에서 1,440분 사이로 입력해 주세요.');
      return;
    }
    if (!date) {
      setError('날짜를 선택해 주세요.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      await onSave({ subject, date, minutes: Math.round(amount), note: note.trim(), focus }, initial?.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '저장하지 못했습니다.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-back" role="dialog" aria-modal="true" aria-label={initial ? '기록 수정' : '기록 추가'}>
      <form className="modal" onSubmit={submit}>
        <div className="modal-head">
          <h2>{initial ? '기록 수정' : '학습 기록 추가'}</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="닫기">×</button>
        </div>

        <div className="field-row">
          <label>
            과목
            <select value={subject} onChange={(e) => setSubject(e.target.value)}>
              {subjects.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
            </select>
          </label>
          <label>
            날짜
            <input type="date" value={date} max={today()} onChange={(e) => setDate(e.target.value)} required />
          </label>
        </div>

        <label>
          학습 시간(분)
          <input type="number" min="1" max="1440" step="5" value={minutes} onChange={(e) => setMinutes(e.target.value)} required />
        </label>

        <label>
          메모
          <textarea rows={3} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="예: 부가가치세 세율 정리, 기출 20제" />
        </label>

        <fieldset className="focus">
          <legend>집중도</legend>
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" className={focus === n ? 'is-on' : ''} onClick={() => setFocus(n)}
              aria-pressed={focus === n}>{n}</button>
          ))}
          <span className="muted">{['', '집중이 어려웠음', '조금 흔들림', '보통', '좋았음', '완전 몰입'][focus]}</span>
        </fieldset>

        {error && <p className="form-error" role="alert">{error}</p>}

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>취소</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? '저장 중…' : '저장'}</button>
        </div>
      </form>
    </div>
  );
}
