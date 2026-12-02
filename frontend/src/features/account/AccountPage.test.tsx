import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { readStaffSession, readStudentSession, writeStaffSession, writeStudentSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { AccountPage } from './AccountPage';

const STRONG = 'a much longer passphrase';

function signInStaff() {
  writeStaffSession({
    token: 'staff-token',
    user: { id: 7, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER' },
  });
}

describe('AccountPage', () => {
  it('changes the password and then signs out locally, because the server revoked the session', async () => {
    signInStaff();
    let auth: string | null = null;
    let body: unknown = null;
    server.use(
      http.post('/api/auth/change-password', async ({ request }) => {
        auth = request.headers.get('Authorization');
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderRoute(<AccountPage area="staff" />, { path: '/account', initialEntry: '/account' });

    expect(screen.getByText(/lee@example.edu/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Current password/), 'old password!');
    await userEvent.type(screen.getByLabelText(/^New password/), STRONG);
    await userEvent.type(screen.getByLabelText(/^Confirm new password/), STRONG);
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));

    await waitFor(() => expect(readStaffSession()).toBeNull());
    expect(auth).toBe('Bearer staff-token');
    expect(body).toEqual({ currentPassword: 'old password!', newPassword: STRONG });
  });

  it('keeps the session and shows the error when the current password is wrong', async () => {
    signInStaff();
    server.use(
      http.post('/api/auth/change-password', () =>
        HttpResponse.json({ message: 'Current password is incorrect' }, { status: 400 }),
      ),
    );
    renderRoute(<AccountPage area="staff" />, { path: '/account', initialEntry: '/account' });

    await userEvent.type(screen.getByLabelText(/^Current password/), 'wrong');
    await userEvent.type(screen.getByLabelText(/^New password/), STRONG);
    await userEvent.type(screen.getByLabelText(/^Confirm new password/), STRONG);
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));

    expect(await screen.findByText('Current password is incorrect')).toBeInTheDocument();
    expect(readStaffSession()).not.toBeNull();
  });

  it('signs a student out of every device after confirmation', async () => {
    writeStudentSession({
      token: 'student-token',
      user: { id: 9, email: 'sam@example.edu', displayName: 'Sam Student' },
    });
    let called = false;
    server.use(
      http.post('/api/auth/logout-all', () => {
        called = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderRoute(<AccountPage area="student" />, { path: '/student/account', initialEntry: '/student/account' });

    await userEvent.click(screen.getByRole('button', { name: 'Sign out of all devices' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out everywhere' }));

    await waitFor(() => expect(readStudentSession()).toBeNull());
    expect(called).toBe(true);
  });
});
