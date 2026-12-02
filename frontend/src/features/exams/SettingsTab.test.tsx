import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import type {
  ExamDetail,
  ExamPinResult,
  PinDelivery,
  PinDeliverySummary,
  RosterEntry,
} from '../../api/types';
import { writeStaffSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { SettingsTab } from './SettingsTab';

const exam = {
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
  attemptCount: 4,
  submittedCount: 3,
  findingCount: 1,
  openFindingCount: 1,
  lastAnalysisAt: null,
  enrollmentCount: 1,
  releasedCount: 1,
  awaitingReleaseCount: 2,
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
} satisfies ExamDetail;

function signIn() {
  writeStaffSession({
    token: 'staff-token',
    user: { id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
  });
}

const issuedPin: ExamPinResult = {
  pin: '246810',
  recipients: 1,
  emailed: 0,
  failedRecipients: [],
  issuedAt: '2026-11-28T09:00:00Z',
  sentAt: null,
  requiresPin: true,
  mailConfigured: true,
  queued: 1,
};

function delivery(overrides: Partial<PinDelivery> = {}): PinDelivery {
  return {
    id: 4,
    recipient: 'sam@example.edu',
    status: 'PENDING',
    attempts: 0,
    nextAttemptAt: '2026-11-28T09:00:00Z',
    lastAttemptAt: null,
    completedAt: null,
    errorCode: null,
    createdAt: '2026-11-28T09:00:00Z',
    ...overrides,
  };
}

function deliverySummary(deliveries: PinDelivery[]): PinDeliverySummary {
  return {
    pending: deliveries.filter((item) => item.status === 'PENDING').length,
    sent: deliveries.filter((item) => item.status === 'SENT').length,
    failed: deliveries.filter((item) => item.status === 'FAILED').length,
    deadLetter: deliveries.filter((item) => item.status === 'DEAD_LETTER').length,
    deliveries,
  };
}

describe('SettingsTab', () => {
  it('saves editable exam settings and shows the results counts', async () => {
    const user = userEvent.setup();
    const patches: unknown[] = [];
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () => HttpResponse.json<RosterEntry[]>([])),
      http.patch('/api/exams/11', async ({ request }) => {
        patches.push(await request.json());
        return HttpResponse.json({ ...exam, title: 'Networking Midterm (revised)' });
      }),
    );

    renderRoute(<SettingsTab exam={exam} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    expect(await screen.findByRole('heading', { name: 'Exam settings' })).toBeInTheDocument();
    expect(screen.getByText('Awaiting release')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open grading' })).toHaveAttribute(
      'href',
      '/exams/11?tab=grading',
    );

    const title = screen.getByRole('textbox', { name: 'Title' });
    await user.clear(title);
    await user.type(title, 'Networking Midterm (revised)');
    await user.click(screen.getByRole('button', { name: 'Save settings' }));

    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toMatchObject({
      title: 'Networking Midterm (revised)',
      durationMinutes: 60,
      maxStrikes: 3,
      instructions: 'No calculators.',
    });
  });

  it('surfaces a validation error without sending the update', async () => {
    const user = userEvent.setup();
    let patched = false;
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () => HttpResponse.json<RosterEntry[]>([])),
      http.patch('/api/exams/11', () => {
        patched = true;
        return HttpResponse.json(exam);
      }),
    );

    renderRoute(<SettingsTab exam={exam} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    const duration = await screen.findByRole('spinbutton', { name: 'Duration (minutes)' });
    await user.clear(duration);
    await user.type(duration, '3');
    await user.click(screen.getByRole('button', { name: 'Save settings' }));

    expect(screen.getByText('Duration must be between 5 and 600 minutes.')).toBeInTheDocument();
    expect(patched).toBe(false);
  });

  it('adds and removes roster entries', async () => {
    const user = userEvent.setup();
    let roster: RosterEntry[] = [
      { id: 1, email: 'sam@example.edu', createdAt: '2026-11-02T09:00:00Z' },
    ];
    const posts: unknown[] = [];
    const deletes: string[] = [];
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () => HttpResponse.json(roster)),
      http.post('/api/exams/11/roster', async ({ request }) => {
        posts.push(await request.json());
        const entry = { id: 2, email: 'ada@example.edu', createdAt: '2026-11-07T09:00:00Z' };
        roster = [...roster, entry];
        return HttpResponse.json(entry, { status: 201 });
      }),
      http.delete('/api/exams/11/roster/:entryId', ({ params }) => {
        deletes.push(String(params.entryId));
        roster = roster.filter((entry) => String(entry.id) !== String(params.entryId));
        return new HttpResponse(null, { status: 204 });
      }),
    );

    renderRoute(<SettingsTab exam={exam} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    expect(await screen.findByText('sam@example.edu')).toBeInTheDocument();
    expect(screen.getByText(/Joins are restricted to these email addresses/)).toBeInTheDocument();

    await user.type(screen.getByRole('textbox', { name: 'Student email' }), 'ada@example.edu');
    await user.click(screen.getByRole('button', { name: 'Add to roster' }));

    expect(await screen.findByText('ada@example.edu')).toBeInTheDocument();
    expect(posts[0]).toEqual({ email: 'ada@example.edu' });

    await user.click(
      screen.getByRole('button', { name: 'Remove ada@example.edu from the roster' }),
    );
    await waitFor(() => expect(deletes).toEqual(['2']));
    await waitFor(() => expect(screen.queryByText('ada@example.edu')).not.toBeInTheDocument());
    expect(screen.getByText('sam@example.edu')).toBeInTheDocument();
  });

  it('queues PIN email and polls pending deliveries until they are sent', async () => {
    const user = userEvent.setup();
    let deliveryReads = 0;
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () =>
        HttpResponse.json<RosterEntry[]>([
          { id: 1, email: 'sam@example.edu', createdAt: '2026-11-02T09:00:00Z' },
        ]),
      ),
      http.post('/api/exams/11/pin', () => HttpResponse.json(issuedPin)),
      http.get('/api/exams/11/pin/deliveries', () => {
        deliveryReads += 1;
        return HttpResponse.json(
          deliverySummary([
            delivery(
              deliveryReads === 1
                ? {}
                : {
                    status: 'SENT',
                    attempts: 1,
                    lastAttemptAt: '2026-11-28T09:00:01Z',
                    completedAt: '2026-11-28T09:00:01Z',
                  },
            ),
          ]),
        );
      }),
    );

    renderRoute(<SettingsTab exam={exam} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    await user.click(await screen.findByRole('button', { name: 'Issue PIN' }));

    expect(
      await screen.findByText('Queued 1 of 1 roster email(s) for background delivery.'),
    ).toBeInTheDocument();
    expect(await screen.findAllByText('sam@example.edu')).toHaveLength(2);
    expect(screen.getByText('Pending: 1')).toBeInTheDocument();
    expect(deliveryReads).toBe(1);

    expect(await screen.findByText('Sent: 1', undefined, { timeout: 7_000 })).toBeInTheDocument();
    expect(deliveryReads).toBeGreaterThanOrEqual(2);
  });

  it('retries only failed deliveries and shows the queued retry', async () => {
    const user = userEvent.setup();
    const retried: string[] = [];
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () => HttpResponse.json<RosterEntry[]>([])),
      http.get('/api/exams/11/pin/deliveries', () =>
        HttpResponse.json(
          deliverySummary([
            delivery({
              status: 'FAILED',
              attempts: 1,
              lastAttemptAt: '2026-11-28T09:00:01Z',
              nextAttemptAt: '2026-11-28T09:01:01Z',
              errorCode: 'SMTP_ERROR',
            }),
          ]),
        ),
      ),
      http.post('/api/exams/11/pin/deliveries/:eventId/retry', ({ params }) => {
        retried.push(String(params.eventId));
        return HttpResponse.json(deliverySummary([delivery()]));
      }),
    );

    renderRoute(<SettingsTab exam={{ ...exam, pinConfigured: true }} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    await user.click(
      await screen.findByRole('button', { name: 'Retry email to sam@example.edu' }),
    );

    expect(await screen.findByText('Pending: 1')).toBeInTheDocument();
    expect(retried).toEqual(['4']);
    expect(screen.queryByRole('button', { name: 'Retry email to sam@example.edu' })).toBeNull();
  });

  it('explains dead-letter and supersession recovery without offering retry', async () => {
    signIn();
    server.use(
      http.get('/api/exams/11/roster', () => HttpResponse.json<RosterEntry[]>([])),
      http.get('/api/exams/11/pin/deliveries', () =>
        HttpResponse.json(
          deliverySummary([
            delivery({ id: 4, status: 'DEAD_LETTER', attempts: 5, errorCode: 'SMTP_ERROR' }),
            delivery({
              id: 5,
              recipient: 'ada@example.edu',
              status: 'DEAD_LETTER',
              attempts: 1,
              errorCode: 'SUPERSEDED',
            }),
          ]),
        ),
      ),
    );

    renderRoute(<SettingsTab exam={{ ...exam, pinConfigured: true }} canManage />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    expect(await screen.findByText('Dead letter: 2')).toBeInTheDocument();
    expect(
      screen.getByText('Retry budget exhausted. Issue a new PIN to send another email.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Superseded by a newer PIN. Issue a new PIN to send another email.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Retry email to/ })).toBeNull();
  });

  it('does not request owner-only delivery status for viewers', async () => {
    signIn();
    server.use(http.get('/api/exams/11/roster', () => HttpResponse.json<RosterEntry[]>([])));

    renderRoute(<SettingsTab exam={{ ...exam, pinConfigured: true }} canManage={false} />, {
      path: '/exams/:examId',
      initialEntry: '/exams/11',
    });

    expect(await screen.findByText('Only an exam owner can issue a PIN.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Email delivery' })).toBeNull();
  });
});
