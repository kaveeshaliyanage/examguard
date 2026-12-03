import { PASSWORD_MIN_LENGTH, passwordProblem } from '../../api/accountApi';
import { PasswordField } from '../../components/PasswordField';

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
      <PasswordField
        label="New password"
        value={password}
        onChange={(event) => onPasswordChange(event.target.value)}
        autoComplete="new-password"
        error={Boolean(policyProblem)}
        helperText={policyProblem ?? `At least ${PASSWORD_MIN_LENGTH} characters. A passphrase works well.`}
        required
        fullWidth
      />
      <PasswordField
        label="Confirm new password"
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
