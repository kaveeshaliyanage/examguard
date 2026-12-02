import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '../../AuthProvider';
import { changePassword, revokeAllSessions } from '../../api/accountApi';
import { ApiError } from '../../api/client';
import type { TokenScope } from '../../api/client';
import { AppShell } from '../../components/AppShell';
import { useToast } from '../../components/ToastProvider';
import { humanize } from '../../lib/format';
import { useStudentAuth } from '../student/StudentAuthProvider';
import { NewPasswordFields, newPasswordError } from './NewPasswordFields';

interface AccountPageProps {
  area: 'staff' | 'student';
}

export function AccountPage({ area }: AccountPageProps) {
  const staff = useAuth();
  const student = useStudentAuth();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const session = area === 'staff' ? staff.session : student.session;
  const scope: TokenScope = area === 'staff' ? 'staff' : 'student';
  const signInPath = area === 'staff' ? '/login' : '/student';
  const endLocalSession = area === 'staff' ? staff.endLocalSession : student.endLocalSession;

  const [current, setCurrent] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [showErrors, setShowErrors] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false);

  if (!session) {
    return <Navigate to={signInPath} replace />;
  }

  // Both actions revoke the session this page is using, so finish by signing out locally.
  const finish = (message: string) => {
    endLocalSession();
    showToast(message, { severity: 'success', duration: 8000 });
    navigate(signInPath, { replace: true });
  };

  const submitPassword = async (event: FormEvent) => {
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
      await changePassword(session.token, scope, current, password);
      finish('Password changed. Every session was signed out; sign in with the new password.');
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The change failed. Please retry.');
      setBusy(false);
    }
  };

  const logoutEverywhere = async () => {
    setBusy(true);
    try {
      await revokeAllSessions(session.token, scope);
      finish('Signed out on every device.');
    } catch (caught) {
      setConfirmLogoutAll(false);
      setBusy(false);
      showToast(caught instanceof ApiError ? caught.message : 'Sign-out failed. Please retry.', {
        severity: 'error',
      });
    }
  };

  const role = 'role' in session.user ? humanize(String(session.user.role)) : 'Student';

  return (
    <AppShell area={area} maxWidth="md" breadcrumb={<Typography variant="body2">Account</Typography>}>
      <Stack spacing={3}>
        <Typography variant="h4" component="h1">
          Account
        </Typography>

        <Paper variant="outlined" sx={{ p: 3 }}>
          <Typography variant="h6" component="h2" gutterBottom>
            Profile
          </Typography>
          <Typography variant="body1">{session.user.displayName}</Typography>
          <Typography variant="body2" color="text.secondary">
            {session.user.email} · {role}
          </Typography>
        </Paper>

        <Paper variant="outlined" sx={{ p: 3 }}>
          <Typography variant="h6" component="h2" gutterBottom>
            Change password
          </Typography>
          <Stack spacing={2} component="form" onSubmit={submitPassword} noValidate sx={{ maxWidth: 420 }}>
            {error ? <Alert severity="error">{error}</Alert> : null}
            <TextField
              label="Current password"
              type="password"
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
              autoComplete="current-password"
              required
              fullWidth
            />
            <NewPasswordFields
              password={password}
              confirm={confirm}
              onPasswordChange={setPassword}
              onConfirmChange={setConfirm}
              showErrors={showErrors}
            />
            <Typography variant="body2" color="text.secondary">
              Changing your password signs you out everywhere, including this browser.
            </Typography>
            <div>
              <Button type="submit" variant="contained" disabled={busy || current.length === 0}>
                {busy ? 'Saving…' : 'Change password'}
              </Button>
            </div>
          </Stack>
        </Paper>

        <Paper variant="outlined" sx={{ p: 3 }}>
          <Typography variant="h6" component="h2" gutterBottom>
            Sessions
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Signed in on a shared or lost device? End every session for this account at once.
          </Typography>
          <Button variant="outlined" color="warning" onClick={() => setConfirmLogoutAll(true)} disabled={busy}>
            Sign out of all devices
          </Button>
        </Paper>
      </Stack>

      <Dialog open={confirmLogoutAll} onClose={() => setConfirmLogoutAll(false)} aria-labelledby="logout-all-title">
        <DialogTitle id="logout-all-title">Sign out of all devices?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Every browser signed in to this account, including this one, will need to sign in again.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmLogoutAll(false)}>Cancel</Button>
          <Button color="warning" variant="contained" onClick={logoutEverywhere} disabled={busy}>
            Sign out everywhere
          </Button>
        </DialogActions>
      </Dialog>
    </AppShell>
  );
}
