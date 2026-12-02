import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import type { AdminUser } from '../../api/types';
import { writeStaffSession } from '../../auth/storage';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { UsersPage } from './UsersPage';

const base = {
  createdAt: '2026-11-01T09:00:00Z',
  lastLoginAt: null,
  passwordChangedAt: '2026-11-01T09:00:00Z',
  disabledAt: null,
  emailVerifiedAt: null,
};

const admin: AdminUser = { ...base, id: 1, email: 'ada@example.edu', displayName: 'Ada Admin', role: 'ADMIN', enabled: true };
const lecturer: AdminUser = { ...base, id: 2, email: 'lee@example.edu', displayName: 'Lee Lecturer', role: 'LECTURER', enabled: true };

function setup(users: AdminUser[]) {
  writeStaffSession({ token: 'admin-token', user: { id: 1, email: admin.email, displayName: admin.displayName, role: 'ADMIN' } });
  server.use(http.get('/api/admin/users', () => HttpResponse.json(users)));
  renderRoute(<UsersPage />, { path: '/admin/users', initialEntry: '/admin/users' });
}

describe('UsersPage', () => {
  it('lists accounts and hides self-demotion and self-disable for the signed-in admin', async () => {
    setup([admin, lecturer]);

    expect(await screen.findByText('lee@example.edu')).toBeInTheDocument();
    expect(screen.getByText('Ada Admin (you)')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Actions for ada@example.edu' }));
    const menu = await screen.findByRole('menu');
    expect(within(menu).queryByText('Change role…')).not.toBeInTheDocument();
    expect(within(menu).queryByText('Disable account')).not.toBeInTheDocument();
    expect(within(menu).getByText('Sign out everywhere')).toBeInTheDocument();
  });

  it('disables another account after confirmation', async () => {
    setup([admin, lecturer]);
    let disabled = false;
    server.use(
      http.post('/api/admin/users/2/disable', () => {
        disabled = true;
        return HttpResponse.json({ ...lecturer, enabled: false, disabledAt: '2026-12-01T10:00:00Z' });
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Actions for lee@example.edu' }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Disable account' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Disable account' }));

    await waitFor(() => expect(disabled).toBe(true));
  });

  it('creates an account with the chosen role', async () => {
    setup([admin]);
    let body: unknown = null;
    server.use(
      http.post('/api/admin/users', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...lecturer, id: 3, email: 'rae@example.edu', role: 'REVIEWER' }, { status: 201 });
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Create account' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByLabelText(/^Email/), 'rae@example.edu');
    await userEvent.type(within(dialog).getByLabelText(/^Display name/), 'Rae Reviewer');
    await userEvent.click(within(dialog).getByLabelText('Role'));
    await userEvent.click(await screen.findByRole('option', { name: 'Reviewer' }));
    await userEvent.type(within(dialog).getByLabelText(/^New password/), 'reviewer passphrase');
    await userEvent.type(within(dialog).getByLabelText(/^Confirm new password/), 'reviewer passphrase');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create account' }));

    await waitFor(() =>
      expect(body).toEqual({
        email: 'rae@example.edu',
        displayName: 'Rae Reviewer',
        password: 'reviewer passphrase',
        role: 'REVIEWER',
      }),
    );
  });
});
