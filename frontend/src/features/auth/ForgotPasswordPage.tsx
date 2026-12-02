import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import { requestPasswordReset } from '../../api/accountApi';
import { ApiError } from '../../api/client';
import { AuthCard } from './AuthCard';

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await requestPasswordReset(email.trim());
      setSent(true);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The request failed. Please retry.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthCard subtitle="Reset your password">
      {sent ? (
        <Alert severity="success" role="status">
          If an active account uses that address, a reset link is on its way. The link works once and
          expires soon, so use the newest email if you asked more than once.
        </Alert>
      ) : (
        <Stack spacing={2} component="form" onSubmit={submit}>
          {error ? <Alert severity="error">{error}</Alert> : null}
          <TextField
            label="Email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            autoComplete="username"
            helperText="Staff and student accounts both use this form."
            required
            fullWidth
          />
          <Button type="submit" variant="contained" size="large" disabled={busy}>
            {busy ? 'Sending…' : 'Send reset link'}
          </Button>
        </Stack>
      )}
      <Stack direction="row" spacing={2} justifyContent="center">
        <Link component={RouterLink} to="/login" variant="body2">
          Staff sign-in
        </Link>
        <Link component={RouterLink} to="/student" variant="body2">
          Student portal
        </Link>
      </Stack>
    </AuthCard>
  );
}
