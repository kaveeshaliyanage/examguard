import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { renderRoute } from '../../test/render';
import { server } from '../../test/server';
import { LoginPage } from './LoginPage';

describe('LoginPage', () => {
  it('explains a slow sign-in while the server wakes up', async () => {
    server.use(
      http.post('/api/auth/login', async () => {
        await delay(6000);
        return HttpResponse.json({ message: 'Invalid email or password' }, { status: 401 });
      }),
    );
    renderRoute(<LoginPage />, { path: '/login', initialEntry: '/login' });

    await userEvent.type(screen.getByLabelText(/^Email/), 'lee@example.edu');
    await userEvent.type(screen.getByLabelText(/^Password/), 'long enough password');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByText(/The server is waking up/, {}, { timeout: 5500 })).toBeInTheDocument();
    expect(await screen.findByText('Invalid email or password', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText(/The server is waking up/)).not.toBeInTheDocument();
  });

  it('lets the password be revealed with the eye button', async () => {
    renderRoute(<LoginPage />, { path: '/login', initialEntry: '/login' });
    const password = screen.getByLabelText(/^Password/);
    await userEvent.type(password, 'visible please');
    await userEvent.click(screen.getByRole('button', { name: /show password/i }));
    expect(password).toHaveAttribute('type', 'text');
  });
});
