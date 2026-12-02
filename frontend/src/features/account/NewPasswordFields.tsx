import TextField from '@mui/material/TextField';
import { PASSWORD_MIN_LENGTH, passwordProblem } from '../../api/accountApi';

interface NewPasswordFieldsProps {
  password: string;
  confirm: string;
  onPasswordChange: (value: string) => void;
  onConfirmChange: (value: string) => void;
  showErrors: boolean;
}

/** Returns the first problem with a new password pair, or null when it can be submitted. */
export function newPasswordError(password: string, confirm: string): string | null {
  return passwordProblem(password) ?? (password === confirm ? null : 'The passwords do not match.');
}

export function NewPasswordFields({
  password,
  confirm,
  onPasswordChange,
  onConfirmChange,
  showErrors,
}: NewPasswordFieldsProps) {
  const policyProblem = showErrors ? passwordProblem(password) : null;
  const mismatch = showErrors && confirm.length > 0 && password !== confirm;
  return (
    <>
      <TextField
        label="New password"
        type="password"
        value={password}
        onChange={(event) => onPasswordChange(event.target.value)}
        autoComplete="new-password"
        error={Boolean(policyProblem)}
        helperText={policyProblem ?? `At least ${PASSWORD_MIN_LENGTH} characters. A passphrase works well.`}
        required
        fullWidth
      />
      <TextField
        label="Confirm new password"
        type="password"
        value={confirm}
        onChange={(event) => onConfirmChange(event.target.value)}
        autoComplete="new-password"
        error={mismatch}
        helperText={mismatch ? 'The passwords do not match.' : ' '}
        required
        fullWidth
      />
    </>
  );
}
