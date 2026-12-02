import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { isArrayOf, isRecord, request } from './client';
import type { TokenScope } from './client';
import type { AccountRole, AdminUser, CreateUserInput } from './types';
import { readStaffSession } from '../auth/storage';

/** Minimum length enforced by the backend `PasswordPolicy` (12–100 characters, at most 72 UTF-8 bytes). */
export const PASSWORD_MIN_LENGTH = 12;
export const PASSWORD_MAX_LENGTH = 100;

/** Returns a user-facing problem with the password, or null when it satisfies the server policy. */
export function passwordProblem(password: string): string | null {
  if (password.length < PASSWORD_MIN_LENGTH) {
    return `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    return `Use at most ${PASSWORD_MAX_LENGTH} characters.`;
  }
  if (new TextEncoder().encode(password).length > 72) {
    return 'This password is too long once encoded; use fewer non-ASCII characters.';
  }
  return null;
}

/** Revokes the current session server-side. Failures are ignored: the local session is cleared anyway. */
export async function revokeSession(token: string, scope: TokenScope): Promise<void> {
  try {
    await request<null>('/auth/logout', { method: 'POST', token, scope });
  } catch {
    // An expired or already revoked token cannot be revoked again; signing out locally is enough.
  }
}

export function revokeAllSessions(token: string, scope: TokenScope): Promise<null> {
  return request<null>('/auth/logout-all', { method: 'POST', token, scope });
}

export function changePassword(
  token: string,
  scope: TokenScope,
  currentPassword: string,
  newPassword: string,
): Promise<null> {
  return request<null>('/auth/change-password', {
    method: 'POST',
    token,
    scope,
    body: { currentPassword, newPassword },
  });
}

export function requestPasswordReset(email: string): Promise<null> {
  return request<null>('/auth/forgot-password', { method: 'POST', body: { email } });
}

export function resetPassword(token: string, newPassword: string): Promise<null> {
  return request<null>('/auth/reset-password', { method: 'POST', body: { token, newPassword } });
}

function isAdminUser(value: unknown): value is AdminUser {
  return (
    isRecord(value) &&
    typeof value.id === 'number' &&
    typeof value.email === 'string' &&
    typeof value.displayName === 'string' &&
    typeof value.role === 'string' &&
    typeof value.enabled === 'boolean' &&
    typeof value.createdAt === 'string'
  );
}

function adminRequest<T>(path: string, options: Parameters<typeof request>[1] = {}): Promise<T> {
  return request<T>(path, { ...options, token: readStaffSession()?.token ?? null, scope: 'staff' });
}

const USERS_KEY = ['admin', 'users'] as const;

export function useAdminUsers() {
  return useQuery({
    queryKey: USERS_KEY,
    queryFn: () =>
      adminRequest<AdminUser[]>('/admin/users', {
        validate: (value) => isArrayOf(value, isAdminUser),
      }),
  });
}

function useUserMutation<TInput, TResult>(fn: (input: TInput) => Promise<TResult>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => client.invalidateQueries({ queryKey: USERS_KEY }),
  });
}

export function useCreateUser() {
  return useUserMutation((input: CreateUserInput) =>
    adminRequest<AdminUser>('/admin/users', { method: 'POST', body: input, validate: isAdminUser }),
  );
}

export function useChangeUserRole() {
  return useUserMutation((input: { id: number; role: AccountRole }) =>
    adminRequest<AdminUser>(`/admin/users/${input.id}/role`, {
      method: 'PATCH',
      body: { role: input.role },
      validate: isAdminUser,
    }),
  );
}

export function useSetUserEnabled() {
  return useUserMutation((input: { id: number; enabled: boolean }) =>
    adminRequest<AdminUser>(`/admin/users/${input.id}/${input.enabled ? 'enable' : 'disable'}`, {
      method: 'POST',
      validate: isAdminUser,
    }),
  );
}

export function useForcePasswordReset() {
  return useUserMutation((id: number) =>
    adminRequest<null>(`/admin/users/${id}/force-password-reset`, { method: 'POST' }),
  );
}

export function useRevokeUserSessions() {
  return useUserMutation((id: number) =>
    adminRequest<null>(`/admin/users/${id}/revoke-sessions`, { method: 'POST' }),
  );
}
