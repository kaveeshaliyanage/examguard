import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Divider from '@mui/material/Divider';
import IconButton from '@mui/material/IconButton';
import MenuItem from '@mui/material/MenuItem';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import RefreshIcon from '@mui/icons-material/Refresh';
import { useState } from 'react';
import { Link as RouterLink } from 'react-router-dom';
import { ApiError } from '../../api/client';
import {
  useAddPermission,
  useAddRosterEntry,
  useIssueExamPin,
  usePinDeliveries,
  useRemovePermission,
  useRemoveRosterEntry,
  useRetryPinDelivery,
  useRoster,
  useUpdateStatus,
} from '../../api/staffQueries';
import type {
  ExamDetail,
  ExamPinResult,
  PermissionLevel,
  PinDelivery,
} from '../../api/types';
import { LoadingBlock } from '../../components/LoadingBlock';
import { StatusChip } from '../../components/StatusChip';
import { useToast } from '../../components/ToastProvider';
import { formatDateTime, humanize } from '../../lib/format';
import { ExamSettingsForm } from './ExamSettingsForm';
import { EraseExamCard } from './EraseExamCard';
import { IdentityPhotoPrivacyCard } from './IdentityPhotoPrivacyCard';

const levels: PermissionLevel[] = ['OWNER', 'REVIEWER', 'VIEWER'];

interface SettingsTabProps {
  exam: ExamDetail;
  canManage: boolean;
}

function deliveryMessage(delivery: PinDelivery): string {
  if (delivery.status === 'SENT') {
    return delivery.completedAt
      ? `Accepted by the mail server ${formatDateTime(delivery.completedAt)}.`
      : 'Accepted by the mail server.';
  }
  if (delivery.status === 'FAILED') {
    const error = delivery.errorCode ? ` · ${delivery.errorCode}` : '';
    return delivery.nextAttemptAt
      ? `Automatic retry ${formatDateTime(delivery.nextAttemptAt)}${error}`
      : `Automatic retry pending${error}`;
  }
  if (delivery.status === 'DEAD_LETTER') {
    return delivery.errorCode === 'SUPERSEDED'
      ? 'Superseded by a newer PIN. Issue a new PIN to send another email.'
      : 'Retry budget exhausted. Issue a new PIN to send another email.';
  }
  return delivery.attempts === 0
    ? 'Queued for background delivery.'
    : `Delivery in progress or awaiting recovery · ${delivery.attempts} attempt(s).`;
}

export function SettingsTab({ exam, canManage }: SettingsTabProps) {
  const { showToast } = useToast();
  const statusMutation = useUpdateStatus(exam.id);
  const addPermission = useAddPermission(exam.id);
  const removePermission = useRemovePermission(exam.id);
  const roster = useRoster(exam.id);
  const addRosterEntry = useAddRosterEntry(exam.id);
  const removeRosterEntry = useRemoveRosterEntry(exam.id);
  const issuePin = useIssueExamPin(exam.id);
  const retryPinDelivery = useRetryPinDelivery(exam.id);
  const [email, setEmail] = useState('');
  const [level, setLevel] = useState<PermissionLevel>('REVIEWER');
  const [rosterEmail, setRosterEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [pinResult, setPinResult] = useState<ExamPinResult | null>(null);
  const [pinError, setPinError] = useState<string | null>(null);
  const [deliveryError, setDeliveryError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const pinDeliveries = usePinDeliveries(
    exam.id,
    canManage && (exam.pinConfigured || pinResult !== null),
  );

  const issueAccessPin = () => {
    setPinError(null);
    setDeliveryError(null);
    setCopied(false);
    issuePin.mutate(undefined, {
      onSuccess: (result) => {
        setPinResult(result);
        showToast('A new PIN has been issued and email delivery has been queued.', {
          severity: 'success',
        });
      },
      onError: (caught) =>
        setPinError(caught instanceof ApiError ? caught.message : 'Could not issue the PIN.'),
    });
  };

  const retryDelivery = (eventId: number) => {
    setDeliveryError(null);
    retryPinDelivery.mutate(eventId, {
      onSuccess: () => showToast('Delivery queued for retry.', { severity: 'success' }),
      onError: (caught) =>
        setDeliveryError(
          caught instanceof ApiError ? caught.message : 'Could not retry this delivery.',
        ),
    });
  };

  const copyPin = async () => {
    if (!pinResult) {
      return;
    }
    try {
      await navigator.clipboard.writeText(pinResult.pin);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const changeStatus = (next: 'OPEN' | 'CLOSED') => {
    setError(null);
    statusMutation.mutate(next, {
      onError: (caught) =>
        setError(caught instanceof ApiError ? caught.message : 'Could not change the exam status.'),
    });
  };

  const grant = () => {
    setError(null);
    addPermission.mutate(
      { email: email.trim(), level },
      {
        onSuccess: () => setEmail(''),
        onError: (caught) =>
          setError(caught instanceof ApiError ? caught.message : 'Could not grant permission.'),
      },
    );
  };

  const revoke = (userId: number) => {
    setError(null);
    removePermission.mutate(userId, {
      onError: (caught) =>
        setError(caught instanceof ApiError ? caught.message : 'Could not remove permission.'),
    });
  };

  const enrol = () => {
    setError(null);
    addRosterEntry.mutate(rosterEmail.trim(), {
      onSuccess: () => {
        setRosterEmail('');
        showToast('Student added to the roster.', { severity: 'success' });
      },
      onError: (caught) =>
        setError(caught instanceof ApiError ? caught.message : 'Could not add that email.'),
    });
  };

  const unenrol = (entryId: number) => {
    setError(null);
    removeRosterEntry.mutate(entryId, {
      onSuccess: () => showToast('Student removed from the roster.', { severity: 'success' }),
      onError: (caught) =>
        setError(caught instanceof ApiError ? caught.message : 'Could not remove that email.'),
    });
  };

  const enrolled = roster.data ?? [];
  const pinIssuedAt = exam.pinIssuedAt ?? pinResult?.issuedAt ?? null;
  const pinSentAt = exam.pinSentAt ?? pinResult?.sentAt ?? null;
  const deliverySummary = pinDeliveries.data;

  return (
    <Stack spacing={3}>
      {error ? <Alert severity="error">{error}</Alert> : null}

      <ExamSettingsForm exam={exam} canManage={canManage} />

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Status
        </Typography>
        <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap">
          <StatusChip status={exam.status} />
          {canManage && exam.status === 'DRAFT' ? (
            <Button variant="contained" onClick={() => changeStatus('OPEN')} disabled={statusMutation.isPending}>
              Open exam for candidates
            </Button>
          ) : null}
          {canManage && exam.status === 'OPEN' ? (
            <Button
              variant="outlined"
              color="warning"
              onClick={() => changeStatus('CLOSED')}
              disabled={statusMutation.isPending}
            >
              Close exam
            </Button>
          ) : null}
          {!canManage ? (
            <Typography variant="body2" color="text.secondary">
              Only an exam owner can change its status.
            </Typography>
          ) : null}
        </Stack>
      </Paper>

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Results
        </Typography>
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={3}>
          <Box>
            <Typography variant="h5">{exam.submittedCount}</Typography>
            <Typography variant="body2" color="text.secondary">
              Submitted attempts
            </Typography>
          </Box>
          <Box>
            <Typography variant="h5">{exam.releasedCount}</Typography>
            <Typography variant="body2" color="text.secondary">
              Released to students
            </Typography>
          </Box>
          <Box>
            <Typography variant="h5">{exam.awaitingReleaseCount}</Typography>
            <Typography variant="body2" color="text.secondary">
              Awaiting release
            </Typography>
          </Box>
        </Stack>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
          Students see scores only after results are released for the whole exam.
        </Typography>
        <Button
          component={RouterLink}
          to={`/exams/${exam.id}?tab=grading`}
          variant="outlined"
          sx={{ mt: 1.5 }}
        >
          Open grading
        </Button>
      </Paper>

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Access PIN
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          Candidates sign in with their email and password, then need this six-digit PIN to open a new
          attempt. Issuing a new PIN replaces the previous one and queues encrypted email jobs for the
          roster. Delivery runs in the background and can be retried safely.
        </Typography>
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ mb: 1.5 }}>
          <Chip
            size="small"
            variant="outlined"
            color={exam.requiresPin ? 'success' : 'default'}
            label={exam.requiresPin ? 'PIN required' : 'PIN not required'}
          />
          <Chip
            size="small"
            variant="outlined"
            color={exam.pinConfigured ? 'default' : 'warning'}
            label={exam.pinConfigured ? 'PIN issued' : 'No PIN issued'}
          />
          {exam.requiresPreflight ? (
            <Chip size="small" variant="outlined" label="Pre-exam checks required" />
          ) : null}
          {exam.terminateOnStrikes === false ? (
            <Chip size="small" variant="outlined" label="Focus losses recorded only" />
          ) : null}
        </Stack>
        {pinIssuedAt ? (
          <Typography variant="body2" color="text.secondary">
            Issued {formatDateTime(pinIssuedAt)}
            {pinSentAt
              ? ` · all current deliveries accepted ${formatDateTime(pinSentAt)}`
              : ' · delivery status below'}
          </Typography>
        ) : null}
        {pinError ? <Alert severity="error" sx={{ mt: 1.5 }}>{pinError}</Alert> : null}
        {pinResult ? (
          <Alert severity="success" sx={{ mt: 1.5 }}>
            <Stack spacing={0.5} alignItems="flex-start">
              <Typography variant="body2">
                Give this PIN to candidates now; it is shown only once. The previous PIN no longer
                works.
              </Typography>
              <Typography variant="h4" sx={{ fontFamily: 'monospace', letterSpacing: 6 }}>
                {pinResult.pin}
              </Typography>
              <Button size="small" startIcon={<ContentCopyIcon />} onClick={() => void copyPin()}>
                {copied ? 'Copied' : 'Copy PIN'}
              </Button>
              <Typography variant="caption" color="text.secondary">
                {pinResult.queued > 0
                  ? `Queued ${pinResult.queued} of ${pinResult.recipients} roster email(s) for background delivery.`
                  : !pinResult.mailConfigured
                    ? 'Email is not configured on this server, so share the PIN directly.'
                    : 'No roster email jobs were queued, so share the PIN directly.'}
              </Typography>
            </Stack>
          </Alert>
        ) : null}
        {canManage && (exam.pinConfigured || pinResult) ? (
          <Box sx={{ mt: 2 }}>
            <Typography variant="subtitle2" gutterBottom>
              Email delivery
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Mail-server acceptance does not confirm inbox delivery. Pending and failed jobs retry
              automatically; dead-lettered or superseded jobs require a new PIN.
            </Typography>
            {deliveryError ? (
              <Alert severity="error" sx={{ mt: 1.5 }}>
                {deliveryError}
              </Alert>
            ) : null}
            {pinDeliveries.isLoading ? <LoadingBlock rows={2} /> : null}
            {pinDeliveries.isError ? (
              <Alert severity="error" sx={{ mt: 1.5 }}>
                {pinDeliveries.error.message}
              </Alert>
            ) : null}
            {deliverySummary ? (
              <Stack spacing={1.5} sx={{ mt: 1.5 }}>
                <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                  <Chip size="small" label={`Pending: ${deliverySummary.pending}`} />
                  <Chip size="small" color="success" label={`Sent: ${deliverySummary.sent}`} />
                  <Chip size="small" color="warning" label={`Failed: ${deliverySummary.failed}`} />
                  <Chip size="small" color="error" label={`Dead letter: ${deliverySummary.deadLetter}`} />
                </Stack>
                {deliverySummary.deliveries.length === 0 ? (
                  <Typography variant="body2" color="text.secondary">
                    No email deliveries for the current PIN. Share it directly if email is disabled or
                    the roster is empty.
                  </Typography>
                ) : null}
                {deliverySummary.deliveries.map((delivery) => (
                  <Stack
                    key={delivery.id}
                    spacing={0.5}
                    sx={{ borderTop: 1, borderColor: 'divider', pt: 1 }}
                  >
                    <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                      <Typography variant="body2" sx={{ flexGrow: 1, minWidth: 180 }}>
                        {delivery.recipient}
                      </Typography>
                      <Chip
                        size="small"
                        color={
                          delivery.status === 'SENT'
                            ? 'success'
                            : delivery.status === 'FAILED'
                              ? 'warning'
                              : delivery.status === 'DEAD_LETTER'
                                ? 'error'
                                : 'default'
                        }
                        label={
                          delivery.status === 'PENDING'
                            ? 'Queued / sending'
                            : delivery.status === 'DEAD_LETTER'
                              ? 'Dead letter'
                              : delivery.status === 'FAILED'
                                ? 'Retrying'
                                : 'Sent'
                        }
                      />
                      {delivery.status === 'FAILED' ? (
                        <Button
                          size="small"
                          variant="outlined"
                          startIcon={<RefreshIcon />}
                          aria-label={`Retry email to ${delivery.recipient}`}
                          onClick={() => retryDelivery(delivery.id)}
                          disabled={retryPinDelivery.isPending}
                        >
                          {retryPinDelivery.isPending ? 'Retrying…' : 'Retry'}
                        </Button>
                      ) : null}
                    </Stack>
                    <Typography variant="caption" color="text.secondary">
                      {deliveryMessage(delivery)}
                    </Typography>
                  </Stack>
                ))}
              </Stack>
            ) : null}
          </Box>
        ) : null}
        {canManage ? (
          <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 1.5 }}>
            <Button
              variant="contained"
              onClick={issueAccessPin}
              disabled={issuePin.isPending}
            >
              {issuePin.isPending ? 'Issuing…' : exam.pinConfigured ? 'Issue a new PIN' : 'Issue PIN'}
            </Button>
            {(!roster.data || roster.data.length === 0) ? (
              <Typography variant="caption" color="text.secondary">
                No roster yet: no email will be queued, so share the PIN directly.
              </Typography>
            ) : null}
          </Stack>
        ) : (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
            Only an exam owner can issue a PIN.
          </Typography>
        )}
      </Paper>

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Participant roster
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          {enrolled.length > 0
            ? 'Joins are restricted to these email addresses. Guests and unlisted accounts are refused.'
            : 'No roster yet: anyone with the exam code can join. Add at least one email to restrict joins.'}
        </Typography>
        {roster.isLoading ? <LoadingBlock rows={2} /> : null}
        {roster.isError ? <Alert severity="error">{roster.error.message}</Alert> : null}
        {!roster.isLoading && enrolled.length === 0 ? (
          <Typography color="text.secondary" variant="body2">
            No students enrolled.
          </Typography>
        ) : null}
        <Stack spacing={1}>
          {enrolled.map((entry) => (
            <Stack
              key={entry.id}
              direction="row"
              spacing={2}
              alignItems="center"
              sx={{ py: 0.5 }}
            >
              <Typography sx={{ flexGrow: 1 }}>{entry.email}</Typography>
              <Typography variant="caption" color="text.secondary">
                Added {formatDateTime(entry.createdAt)}
              </Typography>
              {canManage ? (
                <IconButton
                  aria-label={`Remove ${entry.email} from the roster`}
                  onClick={() => unenrol(entry.id)}
                  disabled={removeRosterEntry.isPending}
                >
                  <DeleteOutlineIcon />
                </IconButton>
              ) : null}
            </Stack>
          ))}
        </Stack>
        {canManage ? (
          <>
            <Divider sx={{ my: 2 }} />
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems="flex-start">
              <TextField
                label="Student email"
                type="email"
                value={rosterEmail}
                onChange={(event) => setRosterEmail(event.target.value)}
                fullWidth
                helperText="The address the student signs in with, or registers with."
              />
              <Button
                variant="contained"
                onClick={enrol}
                disabled={!rosterEmail.trim() || addRosterEntry.isPending}
                sx={{ flexShrink: 0, mt: { sm: 0 } }}
              >
                {addRosterEntry.isPending ? 'Adding…' : 'Add to roster'}
              </Button>
            </Stack>
          </>
        ) : null}
      </Paper>

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Staff permissions
        </Typography>
        <Stack spacing={2}>
          {exam.permissions.map((permission) => (
            <Stack key={permission.userId} direction="row" spacing={2} alignItems="center">
              <Typography sx={{ minWidth: 220 }}>{permission.displayName}</Typography>
              <Typography variant="body2" color="text.secondary" sx={{ flexGrow: 1 }}>
                {permission.email}
              </Typography>
              <Typography variant="body2">{humanize(permission.level)}</Typography>
              {canManage ? (
                <IconButton
                  aria-label={`Remove permission for ${permission.displayName}`}
                  onClick={() => revoke(permission.userId)}
                  disabled={removePermission.isPending}
                >
                  <DeleteOutlineIcon />
                </IconButton>
              ) : null}
            </Stack>
          ))}
          {canManage ? (
            <>
              <Divider />
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems="flex-start">
                <TextField
                  label="Staff email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  fullWidth
                />
                <TextField
                  select
                  label="Level"
                  value={level}
                  onChange={(event) => setLevel(event.target.value as PermissionLevel)}
                  sx={{ minWidth: 150 }}
                >
                  {levels.map((value) => (
                    <MenuItem key={value} value={value}>
                      {humanize(value)}
                    </MenuItem>
                  ))}
                </TextField>
                <Button
                  variant="contained"
                  onClick={grant}
                  disabled={!email.trim() || addPermission.isPending}
                >
                  Grant
                </Button>
              </Stack>
            </>
          ) : null}
        </Stack>
      </Paper>

      <IdentityPhotoPrivacyCard examId={exam.id} canManage={canManage} />

      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Audit trail
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
          Every staff mutation, roster change and review decision is recorded.
        </Typography>
        <Button component={RouterLink} to={`/exams/${exam.id}/audit`}>
          Open audit trail
        </Button>
        <Chip size="small" variant="outlined" sx={{ ml: 1 }} label={`${exam.enrollmentCount} enrolled`} />
      </Paper>

      {canManage ? <EraseExamCard exam={exam} /> : null}
    </Stack>
  );
}
