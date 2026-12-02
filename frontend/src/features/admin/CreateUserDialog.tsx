import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { useCreateUser } from '../../api/accountApi';
import { ApiError } from '../../api/client';
import type { AccountRole } from '../../api/types';
import { NewPasswordFields, newPasswordError } from '../account/NewPasswordFields';

export const ACCOUNT_ROLES: { value: AccountRole; label: string }[] = [
  { value: 'LECTURER', label: 'Lecturer' },
  { value: 'REVIEWER', label: 'Reviewer' },
  { value: 'ADMIN', label: 'Administrator' },
  { value: 'STUDENT', label: 'Student' },
];

interface CreateUserDialogProps {
  open: boolean;
  onClose: () => void;
  onCreated: (email: string) => void;
}

export function CreateUserDialog({ open, onClose, onCreated }: CreateUserDialogProps) {
  const create = useCreateUser();
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [role, setRole] = useState<AccountRole>('LECTURER');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [showErrors, setShowErrors] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reset = () => {
    setEmail('');
    setDisplayName('');
    setRole('LECTURER');
    setPassword('');
    setConfirm('');
    setShowErrors(false);
    setError(null);
  };

  const close = () => {
    reset();
    onClose();
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setShowErrors(true);
    const problem =
      email.trim() === '' || displayName.trim() === ''
        ? 'Email and display name are required.'
        : newPasswordError(password, confirm);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    try {
      const created = await create.mutateAsync({
        email: email.trim(),
        displayName: displayName.trim(),
        password,
        role,
      });
      reset();
      onCreated(created.email);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The account could not be created.');
    }
  };

  return (
    <Dialog open={open} onClose={close} aria-labelledby="create-user-title" fullWidth maxWidth="xs">
      <form onSubmit={submit} noValidate>
        <DialogTitle id="create-user-title">Create account</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            {error ? <Alert severity="error">{error}</Alert> : null}
            <TextField
              label="Email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="off"
              required
              fullWidth
              autoFocus
            />
            <TextField
              label="Display name"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              required
              fullWidth
            />
            <TextField
              select
              label="Role"
              value={role}
              onChange={(event) => setRole(event.target.value as AccountRole)}
              fullWidth
            >
              {ACCOUNT_ROLES.map((option) => (
                <MenuItem key={option.value} value={option.value}>
                  {option.label}
                </MenuItem>
              ))}
            </TextField>
            <NewPasswordFields
              password={password}
              confirm={confirm}
              onPasswordChange={setPassword}
              onConfirmChange={setConfirm}
              showErrors={showErrors}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {create.isPending ? 'Creating…' : 'Create account'}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
