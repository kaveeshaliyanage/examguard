import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link as RouterLink, useLocation, useNavigate } from 'react-router-dom';
import { resetPassword } from '../../api/accountApi';
import { ApiError } from '../../api/client';
import { NewPasswordFields, newPasswordError } from '../account/NewPasswordFields';
import { AuthCard } from './AuthCard';

export function ResetPasswordPage() {
  const location = useLocation();
  const navigate = useNavigate();
  // Read the one-time token once, then drop it from the address bar so it is not kept in history
  // or sent onward as a referrer.
  const [token] = useState(() => new URLSearchParams(location.search).get('token')?.trim() ?? '');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [showErrors, setShowErrors] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (location.search) {
      navigate(location.pathname, { replace: true });
    }
  }, [location.pathname, location.search, navigate]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setShowErrors(true);
    const problem = newPasswordError(password, confirm);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await resetPassword(token, password);
      setDone(true);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The reset failed. Please retry.');
    } finally {
      setBusy(false);
    }
  };

  let body;
  if (!token) {
    body = (
      <Alert severity="error">
        This reset link is incomplete. Open the newest link from your email, or{' '}
        <Link component={RouterLink} to="/forgot-password">
          request a new one
        </Link>
        .
      </Alert>
    );
  } else if (done) {
    body = (
      <Alert severity="success" role="status">
        Your password has been changed and every existing session was signed out. Sign in again with
        the new password.
      </Alert>
    );
  } else {
    body = (
      <Stack spacing={2} component="form" onSubmit={submit} noValidate>
        {error ? <Alert severity="error">{error}</Alert> : null}
        <NewPasswordFields
          password={password}
          confirm={confirm}
          onPasswordChange={setPassword}
          onConfirmChange={setConfirm}
          showErrors={showErrors}
        />
        <Button type="submit" variant="contained" size="large" disabled={busy}>
          {busy ? 'Saving…' : 'Set new password'}
        </Button>
      </Stack>
    );
  }

  return (
    <AuthCard subtitle="Choose a new password">
      {body}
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
