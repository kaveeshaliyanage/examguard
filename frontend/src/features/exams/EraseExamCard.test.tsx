import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import type { ExamDetail } from '../../api/types';
import { writeStaffSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { EraseExamCard } from './EraseExamCard';

const exam = {
  id: 11,
  code: 'NET-101',
  title: 'Networking Midterm',
  status: 'CLOSED',
} as ExamDetail;

describe('EraseExamCard', () => {
  it('erases only after the exact exam code is typed', async () => {
    writeStaffSession({ token: 't', user: { id: 2, email: 'lee@example.edu', displayName: 'Lee', role: 'LECTURER' } });
    let body: unknown = null;
    server.use(
      http.post('/api/exams/11/erase', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ examCode: 'NET-101', deleted: { exam: 1, attempts: 2 } });
      }),
    );
    renderRoute(<EraseExamCard exam={exam} />, { path: '/exams/11', initialEntry: '/exams/11' });

    await userEvent.click(screen.getByRole('button', { name: 'Erase exam and all data' }));
    const confirm = await screen.findByRole('button', { name: 'Erase permanently' });
    await userEvent.type(screen.getByLabelText('Exam code'), 'NET-10');
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Exam code'), '1');
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);

    await waitFor(() => expect(body).toEqual({ confirmCode: 'NET-101' }));
  });

  it('is unavailable while the exam is open', () => {
    renderRoute(<EraseExamCard exam={{ ...exam, status: 'OPEN' }} />, { path: '/exams/11', initialEntry: '/exams/11' });
    expect(screen.getByText('Close the exam before erasing it.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Erase exam and all data' })).toBeDisabled();
  });
});
