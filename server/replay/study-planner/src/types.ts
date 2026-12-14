export interface Row {
  id: string;
  createdAt: number;
  updatedAt: number;
  [key: string]: unknown;
}

export interface Session extends Row {
  subject: string;
  minutes: number;
  date: string;
  note: string;
  focus: number;
}

export interface Subject extends Row {
  name: string;
  color: string;
  goalMinutes: number;
}

export type Tab = 'dashboard' | 'records' | 'settings';
