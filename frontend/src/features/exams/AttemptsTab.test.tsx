import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import type { AttemptSummary } from '../../api/types';
import { writeStaffSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { AttemptsTab } from './AttemptsTab';

const attempt: AttemptSummary = {
  attemptId: 31,
  candidateCode: 'C031',
  status: 'SUBMITTED',
  startedAt: '2026-11-30T09:00:00Z',
  activeStartedAt: '2026-11-30T09:02:00Z',
  submittedAt: '2026-11-30T10:00:00Z',
  lastSeenAt: '2026-11-30T10:00:00Z',
  preflightCompletedAt: '2026-11-30T09:02:00Z',
  autoSubmitted: false,
  hasPhoto: true,
  answerCount: 3,
  eventCount: 4,
  coveragePercent: 100,
  coverageWarning: false,
  lateSubmission: false,
};

function setup(canManage: boolean) {
  writeStaffSession({ token: 't', user: { id: 1, email: 'o@example.edu', displayName: 'Owner', role: 'LECTURER' } });
  server.use(
    http.get('/api/exams/5/attempts', () => HttpResponse.json([attempt])),
    http.get('/api/exams/5/attempts/31/preflight', () =>
      HttpResponse.json({
        completedAt: '2026-11-30T09:02:00Z',
        photoTakenAt: '2026-11-30T09:02:00Z',
        photoDataUrl: 'data:image/jpeg;base64,AAAA',
        photoExpiresAt: '2027-02-28T09:02:00Z',
        checks: { gazeMethod: 'native' },
      }),
    ),
  );
  renderRoute(<AttemptsTab examId={5} canManage={canManage} />, { path: '/exams/5', initialEntry: '/exams/5' });
}

describe('AttemptsTab identity photo', () => {
  it('shows the automatic deletion date and lets the owner delete the photo after confirming', async () => {
    let deleted = false;
    server.use(
      http.delete('/api/exams/5/attempts/31/photo', () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    setup(true);

    await userEvent.click(await screen.findByRole('button', { name: /View photo/ }));
    expect(await screen.findByText(/Deleted automatically on/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete photo' }));
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));

    await waitFor(() => expect(deleted).toBe(true));
  });

  it('does not offer deletion to staff who do not own the exam', async () => {
    setup(false);

    await userEvent.click(await screen.findByRole('button', { name: /View photo/ }));
    expect(await screen.findByText(/Deleted automatically on/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete photo' })).not.toBeInTheDocument();
  });
});
