import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { ForgotPasswordPage } from './ForgotPasswordPage';
import { ResetPasswordPage } from './ResetPasswordPage';

const STRONG = 'correct horse battery';

describe('ForgotPasswordPage', () => {
  it('sends the email and shows the same confirmation whether or not the account exists', async () => {
    let body: unknown = null;
    server.use(
      http.post('/api/auth/forgot-password', async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderRoute(<ForgotPasswordPage />, { path: '/forgot-password', initialEntry: '/forgot-password' });

    await userEvent.type(screen.getByLabelText(/Email/), ' ada@example.edu ');
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }));

    expect(await screen.findByText(/If an active account uses that address/)).toBeInTheDocument();
    expect(body).toEqual({ email: 'ada@example.edu' });
  });

  it('shows the throttle message from the server', async () => {
    server.use(
      http.post('/api/auth/forgot-password', () =>
        HttpResponse.json({ message: 'Too many requests; try again later' }, { status: 429 }),
      ),
    );
    renderRoute(<ForgotPasswordPage />, { path: '/forgot-password', initialEntry: '/forgot-password' });

    await userEvent.type(screen.getByLabelText(/Email/), 'ada@example.edu');
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }));

    expect(await screen.findByText('Too many requests; try again later')).toBeInTheDocument();
  });
});

describe('ResetPasswordPage', () => {
  it('submits the token from the link with the new password', async () => {
    let body: unknown = null;
    server.use(
      http.post('/api/auth/reset-password', async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderRoute(<ResetPasswordPage />, { path: '/reset-password', initialEntry: '/reset-password?token=abc123' });

    await userEvent.type(screen.getByLabelText(/^New password/), STRONG);
    await userEvent.type(screen.getByLabelText(/^Confirm new password/), STRONG);
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));

    expect(await screen.findByText(/Your password has been changed/)).toBeInTheDocument();
    expect(body).toEqual({ token: 'abc123', newPassword: STRONG });
  });

  it('refuses short or mismatched passwords before calling the server', async () => {
    renderRoute(<ResetPasswordPage />, { path: '/reset-password', initialEntry: '/reset-password?token=abc123' });

    await userEvent.type(screen.getByLabelText(/^New password/), 'short');
    await userEvent.type(screen.getByLabelText(/^Confirm new password/), 'short');
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findAllByText('Use at least 12 characters.')).not.toHaveLength(0);

    await userEvent.clear(screen.getByLabelText(/^New password/));
    await userEvent.type(screen.getByLabelText(/^New password/), STRONG);
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findAllByText('The passwords do not match.')).not.toHaveLength(0);
  });

  it('shows the server message for an expired link', async () => {
    server.use(
      http.post('/api/auth/reset-password', () =>
        HttpResponse.json({ message: 'Reset link is invalid or has expired' }, { status: 400 }),
      ),
    );
    renderRoute(<ResetPasswordPage />, { path: '/reset-password', initialEntry: '/reset-password?token=old' });

    await userEvent.type(screen.getByLabelText(/^New password/), STRONG);
    await userEvent.type(screen.getByLabelText(/^Confirm new password/), STRONG);
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));

    expect(await screen.findByText('Reset link is invalid or has expired')).toBeInTheDocument();
  });

  it('explains a link without a token', () => {
    renderRoute(<ResetPasswordPage />, { path: '/reset-password', initialEntry: '/reset-password' });
    expect(screen.getByText(/This reset link is incomplete/)).toBeInTheDocument();
  });
});
