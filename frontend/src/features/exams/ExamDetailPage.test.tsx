import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { writeStaffSession } from '../../auth/storage';
import type { ExamDetail, GradingRow } from '../../api/types';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { ExamDetailPage } from './ExamDetailPage';

const exam: ExamDetail = {
  id: 11,
  code: 'NET-101',
  title: 'Networking Midterm',
  description: 'Midterm covering congestion control.',
  status: 'OPEN',
  durationMinutes: 60,
  allowExtension: true,
  maxStrikes: 3,
  instructions: 'No calculators.',
  opensAt: null,
  closesAt: null,
  createdAt: '2026-11-01T09:00:00Z',
  attemptCount: 2,
  submittedCount: 1,
  findingCount: 1,
  openFindingCount: 1,
  lastAnalysisAt: null,
  enrollmentCount: 1,
  releasedCount: 0,
  awaitingReleaseCount: 1,
  requiresPin: false,
  pinConfigured: false,
  pinIssuedAt: null,
  pinSentAt: null,
  requiresPreflight: false,
  questions: [],
  resourceRules: [],
  permissions: [
    { userId: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', level: 'OWNER' },
  ],
};

const gradingRow: GradingRow = {
  attemptId: 31,
  candidateCode: 'C-0042',
  questionId: 101,
  prompt: 'Explain slow start.',
  type: 'ESSAY',
  points: 10,
  text: 'Slow start doubles the congestion window each round trip.',
  selectedOptions: [],
  revisionNo: 1,
  savedAt: '2026-11-06T09:50:00Z',
  answerKey: { modelAnswer: 'Exponential growth until the threshold.' },
  explanation: null,
  awardedPoints: null,
  comment: null,
};

const codeGradingRow: GradingRow = {
  ...gradingRow,
  attemptId: 32,
  candidateCode: 'C-0043',
  questionId: 102,
  prompt: 'Return the sum of two integers.',
  type: 'CODE',
  text: 'print(sum(map(int, input().split())))',
  answerKey: { tests: [{ name: 'Basic', input: '1 2', expectedOutput: '3', hidden: false }] },
  awardedPoints: 10,
};

describe('ExamDetailPage grading permissions', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('disables grading for a view-only lecturer', async () => {
    writeStaffSession({
      token: 'staff-token',
      user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
    });
    server.use(
      http.get('/api/exams/11', () =>
        HttpResponse.json({
          ...exam,
          permissions: [{ userId: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', level: 'VIEWER' }],
        }),
      ),
      http.get('/api/exams/11/analysis-runs', () => HttpResponse.json([])),
      http.get('/api/exams/11/grading', () => HttpResponse.json([gradingRow])),
    );

    renderRoute(<ExamDetailPage />, { path: '/exams/:examId', initialEntry: '/exams/11?tab=grading' });

    expect(await screen.findByLabelText('Score for question 101')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Release results' })).not.toBeInTheDocument();
  });

  it('lets an exam-level reviewer grade without owner-only actions', async () => {
    writeStaffSession({
      token: 'staff-token',
      user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
    });
    server.use(
      http.get('/api/exams/11', () =>
        HttpResponse.json({
          ...exam,
          permissions: [{ userId: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', level: 'REVIEWER' }],
        }),
      ),
      http.get('/api/exams/11/analysis-runs', () => HttpResponse.json([])),
      http.get('/api/exams/11/grading', () => HttpResponse.json([gradingRow, codeGradingRow])),
    );

    renderRoute(<ExamDetailPage />, { path: '/exams/:examId', initialEntry: '/exams/11?tab=grading' });

    expect(await screen.findByLabelText('Score for question 101')).toBeEnabled();
    screen.getAllByRole('button', { name: 'Save score' }).forEach((button) => expect(button).toBeEnabled());
    expect(screen.queryByRole('button', { name: 'Release results' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Re-run code judging' })).not.toBeInTheDocument();
  });

  it('allows an exam owner to release results and re-run code judging', async () => {
    writeStaffSession({
      token: 'staff-token',
      user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
    });
    server.use(
      http.get('/api/exams/11', () => HttpResponse.json(exam)),
      http.get('/api/exams/11/analysis-runs', () => HttpResponse.json([])),
      http.get('/api/exams/11/grading', () => HttpResponse.json([gradingRow, codeGradingRow])),
    );

    renderRoute(<ExamDetailPage />, { path: '/exams/:examId', initialEntry: '/exams/11?tab=grading' });

    expect(await screen.findByLabelText('Score for question 101')).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Release results' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Re-run code judging' })).toBeEnabled();
  });
});

describe('ExamDetailPage exports', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('downloads the exam CSV with its code in the filename', async () => {
    writeStaffSession({
      token: 'staff-token',
      user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
    });
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(() => 'blob:report'),
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: vi.fn(),
    });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    let authorization: string | null = null;
    server.use(
      http.get('/api/exams/11', () => HttpResponse.json(exam)),
      http.get('/api/exams/11/analysis-runs', () => HttpResponse.json([])),
      http.get('/api/reports/exams/11/csv', ({ request }) => {
        authorization = request.headers.get('Authorization');
        return new HttpResponse('candidate,score\nC001,14\n', {
          headers: { 'Content-Type': 'text/csv' },
        });
      }),
    );

    const user = userEvent.setup();
    renderRoute(<ExamDetailPage />, { path: '/exams/:examId', initialEntry: '/exams/11' });

    expect(await screen.findByRole('heading', { name: 'Networking Midterm' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Export' }));
    await user.click(await screen.findByRole('menuitem', { name: 'CSV spreadsheet' }));

    expect(await screen.findByText('CSV report downloaded.')).toBeInTheDocument();
    expect(authorization).toBe('Bearer staff-token');
    const anchor = click.mock.instances[0] as unknown as HTMLAnchorElement;
    expect(anchor.download).toBe('NET-101-report.csv');
  });
});
