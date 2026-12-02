import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { API_BASE, ApiError, isArrayOf, isExamList, isFindingDetail, isRecord, request } from './client';
import type {
  AnalysisRun,
  AttemptPreflight,
  AuditEntry,
  CreateExamInput,
  CreateQuestionInput,
  DecisionOutcome,
  DecisionView,
  ExamDetail,
  ExamPinResult,
  ExamQuestion,
  ExamStatus,
  ExamSummary,
  FindingDetail,
  FindingOverviewRow,
  FindingStatus,
  FindingSummary,
  FindingType,
  AttemptSummary,
  PermissionLevel,
  PermissionView,
  PinDeliverySummary,
  PriorityBand,
  RosterEntry,
  UpdateExamInput,
} from './types';
import { readStaffSession } from '../auth/storage';

function staffToken(): string | null {
  return readStaffSession()?.token ?? null;
}

function staffRequest<T>(path: string, options: Parameters<typeof request>[1] = {}): Promise<T> {
  return request<T>(path, { ...options, token: staffToken(), scope: 'staff' });
}

function isPinDeliverySummary(value: unknown): value is PinDeliverySummary {
  return (
    isRecord(value) &&
    typeof value.pending === 'number' &&
    typeof value.sent === 'number' &&
    typeof value.failed === 'number' &&
    typeof value.deadLetter === 'number' &&
    isArrayOf(value.deliveries, (item) =>
      isRecord(item) &&
      typeof item.id === 'number' &&
      typeof item.recipient === 'string' &&
      typeof item.status === 'string' &&
      typeof item.attempts === 'number' &&
      typeof item.createdAt === 'string',
    )
  );
}

export function useExams() {
  return useQuery({
    queryKey: ['exams'],
    queryFn: () => staffRequest<ExamSummary[]>('/exams', { validate: isExamList }),
  });
}

export function useExam(examId: number | undefined) {
  return useQuery({
    queryKey: ['exam', examId],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<ExamDetail>(`/exams/${examId}`, {
        validate: (value) => isRecord(value) && typeof value.id === 'number',
      }),
  });
}

export function useExamAttempts(examId: number | undefined) {
  return useQuery({
    queryKey: ['exam', examId, 'attempts'],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<AttemptSummary[]>(`/exams/${examId}/attempts`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.attemptId === 'number'),
      }),
    // Attempts change while the exam runs; keep the roster view reasonably fresh.
    refetchInterval: 30_000,
  });
}

export function useAttemptPreflight(examId: number, attemptId: number | null) {
  return useQuery({
    queryKey: ['exam', examId, 'attempt', attemptId, 'preflight'],
    enabled: attemptId !== null,
    queryFn: () =>
      staffRequest<AttemptPreflight>(`/exams/${examId}/attempts/${attemptId}/preflight`, {
        validate: (value) => isRecord(value) && typeof value.completedAt === 'string',
      }),
  });
}

export function useIssueExamPin(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      staffRequest<ExamPinResult>(`/exams/${examId}/pin`, {
        method: 'POST',
        validate: (value) =>
          isRecord(value) && typeof value.pin === 'string' && typeof value.queued === 'number',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'pin-deliveries'] });
    },
  });
}

export function usePinDeliveries(examId: number, enabled: boolean) {
  return useQuery({
    queryKey: ['exam', examId, 'pin-deliveries'],
    enabled,
    queryFn: () =>
      staffRequest<PinDeliverySummary>(`/exams/${examId}/pin/deliveries`, {
        validate: isPinDeliverySummary,
      }),
    refetchInterval: (query) =>
      query.state.data && (query.state.data.pending > 0 || query.state.data.failed > 0)
        ? 5_000
        : false,
  });
}

export function useRetryPinDelivery(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (eventId: number) =>
      staffRequest<PinDeliverySummary>(
        `/exams/${examId}/pin/deliveries/${eventId}/retry`,
        { method: 'POST', validate: isPinDeliverySummary },
      ),
    onSuccess: (summary) => {
      queryClient.setQueryData(['exam', examId, 'pin-deliveries'], summary);
      void queryClient.invalidateQueries({ queryKey: ['exam', examId], exact: true });
    },
  });
}

export function useExamFindings(
  examId: number | undefined,
  filters: { type?: string; status?: string },
) {
  const params = new URLSearchParams();
  if (filters.type) {
    params.set('type', filters.type);
  }
  if (filters.status) {
    params.set('status', filters.status);
  }
  const suffix = params.size > 0 ? `?${params.toString()}` : '';
  return useQuery({
    queryKey: ['findings', examId, filters.type ?? 'ALL', filters.status ?? 'ALL'],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<FindingSummary[]>(`/exams/${examId}/findings${suffix}`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.id === 'number'),
      }),
  });
}

/** Cross-exam review queue: admins see everything, lecturers only exams they can view. */
export function useOverviewFindings(filters: {
  examId?: number;
  type?: FindingType;
  status?: FindingStatus;
  band?: PriorityBand;
}) {
  const params = new URLSearchParams();
  if (filters.examId) {
    params.set('examId', String(filters.examId));
  }
  if (filters.type) {
    params.set('type', filters.type);
  }
  if (filters.status) {
    params.set('status', filters.status);
  }
  if (filters.band) {
    params.set('band', filters.band);
  }
  const suffix = params.size > 0 ? `?${params.toString()}` : '';
  return useQuery({
    queryKey: [
      'findings',
      'overview',
      filters.examId ?? 'ALL',
      filters.type ?? 'ALL',
      filters.status ?? 'ALL',
      filters.band ?? 'ALL',
    ],
    queryFn: () =>
      staffRequest<FindingOverviewRow[]>(`/findings${suffix}`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.id === 'number'),
      }),
  });
}

export type ExamReportFormat = 'pdf' | 'csv';

async function fetchReport(path: string, label: string): Promise<Blob> {
  const token = staffToken();
  if (!token) {
    throw new ApiError(401, 'Sign in again to download the report.', path);
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  } catch {
    throw new ApiError(0, 'Network unavailable. The report could not be downloaded.', path, 'network');
  }
  if (!response.ok) {
    throw new ApiError(response.status, `${label} could not be downloaded.`, path);
  }
  return response.blob();
}

export function downloadExamReport(examId: number, format: ExamReportFormat): Promise<Blob> {
  return fetchReport(`/reports/exams/${examId}/${format}`, 'The exam report');
}

export function downloadAdminOverviewPdf(): Promise<Blob> {
  return fetchReport('/reports/admin/overview/pdf', 'The administration report');
}

export function useFinding(findingId: number | undefined) {
  return useQuery({
    queryKey: ['finding', findingId],
    enabled: Number.isFinite(findingId),
    queryFn: () =>
      staffRequest<FindingDetail>(`/findings/${findingId}`, { validate: isFindingDetail }),
  });
}

export function useAnalysisRuns(examId: number | undefined) {
  return useQuery({
    queryKey: ['exam', examId, 'runs'],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<AnalysisRun[]>(`/exams/${examId}/analysis-runs`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.id === 'number'),
      }),
  });
}

export function useAudit(examId: number | undefined) {
  return useQuery({
    queryKey: ['exam', examId, 'audit'],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<AuditEntry[]>(`/exams/${examId}/audit`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.id === 'number'),
      }),
  });
}

export function useCreateExam() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateExamInput) =>
      staffRequest<ExamDetail>('/exams', {
        method: 'POST',
        body: input,
        validate: (value) => isRecord(value) && typeof value.id === 'number',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exams'] });
    },
  });
}

export function useUpdateStatus(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (status: ExamStatus) =>
      staffRequest<ExamDetail>(`/exams/${examId}/status`, {
        method: 'PATCH',
        body: { status },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
      void queryClient.invalidateQueries({ queryKey: ['exams'] });
    },
  });
}

export function useUpdateExam(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: UpdateExamInput) =>
      staffRequest<ExamDetail>(`/exams/${examId}`, {
        method: 'PATCH',
        body: input,
        validate: (value) => isRecord(value) && typeof value.id === 'number',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
      void queryClient.invalidateQueries({ queryKey: ['exams'] });
    },
  });
}

export function useRoster(examId: number | undefined) {
  return useQuery({
    queryKey: ['exam', examId, 'roster'],
    enabled: Number.isFinite(examId),
    queryFn: () =>
      staffRequest<RosterEntry[]>(`/exams/${examId}/roster`, {
        validate: (value) => isArrayOf(value, (item) => isRecord(item) && typeof item.id === 'number'),
      }),
  });
}

export function useAddRosterEntry(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (email: string) =>
      staffRequest<RosterEntry>(`/exams/${examId}/roster`, {
        method: 'POST',
        body: { email },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'roster'] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useRemoveRosterEntry(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (entryId: number) =>
      staffRequest<void>(`/exams/${examId}/roster/${entryId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'roster'] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useEraseExam(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (confirmCode: string) =>
      staffRequest<{ examCode: string; deleted: Record<string, number> }>(`/exams/${examId}/erase`, {
        method: 'POST',
        body: { confirmCode },
        validate: (value) => isRecord(value) && typeof value.examCode === 'string',
      }),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ['exam', examId] });
      void queryClient.invalidateQueries({ queryKey: ['exams'] });
    },
  });
}

export function useDeleteAttemptPhoto(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (attemptId: number) =>
      staffRequest<void>(`/exams/${examId}/attempts/${attemptId}/photo`, { method: 'DELETE' }),
    onSuccess: (_, attemptId) => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'attempts'] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'attempt', attemptId, 'preflight'] });
    },
  });
}

export function useDeleteExamPhotos(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      staffRequest<{ deleted: number }>(`/exams/${examId}/photos`, {
        method: 'DELETE',
        validate: (value) => isRecord(value) && typeof value.deleted === 'number',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'attempts'] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'attempt'] });
    },
  });
}

export function useAddPermission(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { email: string; level: PermissionLevel }) =>
      staffRequest<PermissionView>(`/exams/${examId}/permissions`, {
        method: 'POST',
        body: input,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useRemovePermission(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (userId: number) =>
      staffRequest<void>(`/exams/${examId}/permissions/${userId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useRunAnalysis(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      staffRequest<AnalysisRun>(`/exams/${examId}/analysis-runs`, { method: 'POST' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
      void queryClient.invalidateQueries({ queryKey: ['exam', examId, 'runs'] });
      void queryClient.invalidateQueries({ queryKey: ['findings'] });
      void queryClient.invalidateQueries({ queryKey: ['exams'] });
    },
  });
}

export function useDecide(findingId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { outcome: DecisionOutcome; rationale: string }) =>
      staffRequest<DecisionView>(`/findings/${findingId}/decisions`, {
        method: 'POST',
        body: input,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['finding', findingId] });
      void queryClient.invalidateQueries({ queryKey: ['findings'] });
      void queryClient.invalidateQueries({ queryKey: ['audit'] });
    },
  });
}

export function useCreateQuestion(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateQuestionInput) =>
      staffRequest<ExamQuestion>(`/exams/${examId}/questions`, {
        method: 'POST',
        body: input,
        validate: (value) => isRecord(value) && typeof value.id === 'number',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useUpdateQuestion(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { questionId: number; payload: CreateQuestionInput }) =>
      staffRequest<ExamQuestion>(`/exams/${examId}/questions/${input.questionId}`, {
        method: 'PUT',
        body: input.payload,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useDeleteQuestion(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (questionId: number) =>
      staffRequest<void>(`/exams/${examId}/questions/${questionId}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}

export function useReorderQuestions(examId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (questionIds: number[]) =>
      staffRequest<ExamQuestion[]>(`/exams/${examId}/questions/reorder`, {
        method: 'PUT',
        body: { questionIds },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['exam', examId] });
    },
  });
}
