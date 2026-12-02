import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import IconButton from '@mui/material/IconButton';
import Menu from '@mui/material/Menu';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import MoreVertIcon from '@mui/icons-material/MoreVert';
import PersonAddAltOutlinedIcon from '@mui/icons-material/PersonAddAltOutlined';
import { useMemo, useState } from 'react';
import { useAuth } from '../../AuthProvider';
import {
  useAdminUsers,
  useChangeUserRole,
  useForcePasswordReset,
  useRevokeUserSessions,
  useSetUserEnabled,
} from '../../api/accountApi';
import { ApiError } from '../../api/client';
import type { AccountRole, AdminUser } from '../../api/types';
import { AppShell } from '../../components/AppShell';
import { DataTable } from '../../components/DataTable';
import type { DataTableColumn } from '../../components/DataTable';
import { useToast } from '../../components/ToastProvider';
import { formatDateTime, humanize } from '../../lib/format';
import { ACCOUNT_ROLES, CreateUserDialog } from './CreateUserDialog';

type PendingAction =
  | { kind: 'role'; user: AdminUser }
  | { kind: 'disable' | 'enable' | 'reset' | 'revoke'; user: AdminUser };

const confirmCopy: Record<'disable' | 'enable' | 'reset' | 'revoke', { title: string; body: string; cta: string }> = {
  disable: {
    title: 'Disable this account?',
    body: 'The user is signed out everywhere and cannot sign in until re-enabled. Their exams, grades and audit history are kept.',
    cta: 'Disable account',
  },
  enable: { title: 'Enable this account?', body: 'The user can sign in again with their existing password.', cta: 'Enable account' },
  reset: {
    title: 'Force a password reset?',
    body: 'Current sessions end and a single-use reset link is emailed to the user. Their old password keeps working only until they set a new one.',
    cta: 'Send reset link',
  },
  revoke: { title: 'Sign this user out everywhere?', body: 'Every active session for this account ends immediately.', cta: 'Sign out everywhere' },
};

export function UsersPage() {
  const { session } = useAuth();
  const { showToast } = useToast();
  const users = useAdminUsers();
  const changeRole = useChangeUserRole();
  const setEnabled = useSetUserEnabled();
  const forceReset = useForcePasswordReset();
  const revoke = useRevokeUserSessions();
  const [createOpen, setCreateOpen] = useState(false);
  const [menu, setMenu] = useState<{ anchor: HTMLElement; user: AdminUser } | null>(null);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const [nextRole, setNextRole] = useState<AccountRole>('LECTURER');
  const busy = changeRole.isPending || setEnabled.isPending || forceReset.isPending || revoke.isPending;
  const selfId = session?.user.id;

  const open = (action: PendingAction) => {
    setMenu(null);
    if (action.kind === 'role') {
      setNextRole(action.user.role);
    }
    setPending(action);
  };

  const confirm = async () => {
    if (!pending) {
      return;
    }
    const { user } = pending;
    try {
      if (pending.kind === 'role') {
        await changeRole.mutateAsync({ id: user.id, role: nextRole });
        showToast(`${user.email} is now ${humanize(nextRole).toLowerCase()}.`, { severity: 'success' });
      } else if (pending.kind === 'disable' || pending.kind === 'enable') {
        await setEnabled.mutateAsync({ id: user.id, enabled: pending.kind === 'enable' });
        showToast(`${user.email} ${pending.kind === 'enable' ? 'enabled' : 'disabled'}.`, { severity: 'success' });
      } else if (pending.kind === 'reset') {
        await forceReset.mutateAsync(user.id);
        showToast(`Reset link queued for ${user.email}.`, { severity: 'success' });
      } else {
        await revoke.mutateAsync(user.id);
        showToast(`${user.email} was signed out everywhere.`, { severity: 'success' });
      }
      setPending(null);
    } catch (caught) {
      showToast(caught instanceof ApiError ? caught.message : 'The change failed. Please retry.', {
        severity: 'error',
      });
    }
  };

  const columns = useMemo<DataTableColumn<AdminUser>[]>(
    () => [
      {
        id: 'user',
        header: 'User',
        accessorFn: (row) => `${row.displayName} ${row.email}`,
        cell: (row) => (
          <Stack>
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              {row.displayName}
              {row.id === selfId ? ' (you)' : ''}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {row.email}
            </Typography>
          </Stack>
        ),
      },
      { id: 'role', header: 'Role', accessorFn: (row) => row.role, cell: (row) => humanize(row.role) },
      {
        id: 'status',
        header: 'Status',
        accessorFn: (row) => (row.enabled ? 'Active' : 'Disabled'),
        cell: (row) => (
          <Chip size="small" label={row.enabled ? 'Active' : 'Disabled'} color={row.enabled ? 'success' : 'default'} variant="outlined" />
        ),
      },
      {
        id: 'lastLogin',
        header: 'Last sign-in',
        accessorFn: (row) => row.lastLoginAt ?? '',
        cell: (row) => (row.lastLoginAt ? formatDateTime(row.lastLoginAt) : 'Never'),
      },
      {
        id: 'created',
        header: 'Created',
        accessorFn: (row) => row.createdAt,
        cell: (row) => formatDateTime(row.createdAt),
        hideable: true,
      },
      {
        id: 'actions',
        header: 'Actions',
        accessorFn: () => '',
        sortable: false,
        align: 'right',
        cell: (row) => (
          <IconButton
            aria-label={`Actions for ${row.email}`}
            onClick={(event) => {
              event.stopPropagation();
              setMenu({ anchor: event.currentTarget, user: row });
            }}
            size="small"
          >
            <MoreVertIcon fontSize="small" />
          </IconButton>
        ),
      },
    ],
    [selfId],
  );

  const menuUser = menu?.user;
  const isSelf = menuUser?.id === selfId;

  return (
    <AppShell
      breadcrumb={<Typography variant="body2">Users</Typography>}
      actions={
        <Button variant="contained" startIcon={<PersonAddAltOutlinedIcon />} onClick={() => setCreateOpen(true)}>
          Create account
        </Button>
      }
    >
      <Stack spacing={3}>
        <div>
          <Typography variant="h4" component="h1">
            Users
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Create staff accounts, change roles, disable access and end sessions. Every change is audited.
          </Typography>
        </div>
        {users.isError ? (
          <Alert severity="error">{users.error instanceof ApiError ? users.error.message : 'Users could not be loaded.'}</Alert>
        ) : null}
        <DataTable
          data={users.data ?? []}
          columns={columns}
          ariaLabel="User accounts"
          isLoading={users.isLoading}
          getRowId={(row) => String(row.id)}
          searchPlaceholder="Search name or email…"
          emptyTitle="No accounts"
          initialState={{ sorting: [{ id: 'user', desc: false }] }}
        />
      </Stack>

      <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}>
        {menuUser && !isSelf ? <MenuItem onClick={() => open({ kind: 'role', user: menuUser })}>Change role…</MenuItem> : null}
        {menuUser && !isSelf && menuUser.enabled ? (
          <MenuItem onClick={() => open({ kind: 'disable', user: menuUser })}>Disable account</MenuItem>
        ) : null}
        {menuUser && !menuUser.enabled ? (
          <MenuItem onClick={() => open({ kind: 'enable', user: menuUser })}>Enable account</MenuItem>
        ) : null}
        {menuUser && menuUser.enabled ? (
          <MenuItem onClick={() => open({ kind: 'reset', user: menuUser })}>Force password reset</MenuItem>
        ) : null}
        {menuUser ? <MenuItem onClick={() => open({ kind: 'revoke', user: menuUser })}>Sign out everywhere</MenuItem> : null}
      </Menu>

      <Dialog open={Boolean(pending)} onClose={() => setPending(null)} aria-labelledby="user-action-title" maxWidth="xs" fullWidth>
        {pending ? (
          <>
            <DialogTitle id="user-action-title">
              {pending.kind === 'role' ? 'Change role' : confirmCopy[pending.kind].title}
            </DialogTitle>
            <DialogContent>
              <DialogContentText sx={{ mb: pending.kind === 'role' ? 2 : 0 }}>
                {pending.kind === 'role'
                  ? `Changing ${pending.user.email}'s role signs them out everywhere.`
                  : `${pending.user.email}: ${confirmCopy[pending.kind].body}`}
              </DialogContentText>
              {pending.kind === 'role' ? (
                <TextField select label="New role" value={nextRole} onChange={(event) => setNextRole(event.target.value as AccountRole)} fullWidth>
                  {ACCOUNT_ROLES.map((option) => (
                    <MenuItem key={option.value} value={option.value}>
                      {option.label}
                    </MenuItem>
                  ))}
                </TextField>
              ) : null}
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setPending(null)}>Cancel</Button>
              <Button
                variant="contained"
                color={pending.kind === 'disable' || pending.kind === 'revoke' ? 'warning' : 'primary'}
                onClick={confirm}
                disabled={busy || (pending.kind === 'role' && nextRole === pending.user.role)}
              >
                {pending.kind === 'role' ? 'Change role' : confirmCopy[pending.kind].cta}
              </Button>
            </DialogActions>
          </>
        ) : null}
      </Dialog>

      <CreateUserDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(email) => {
          setCreateOpen(false);
          showToast(`Account created for ${email}.`, { severity: 'success' });
        }}
      />
    </AppShell>
  );
}
