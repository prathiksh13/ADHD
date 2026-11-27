import { ApiClientError, createApiClient } from "@/lib/api-client";
import type { TwinJournal, TwinJournalEntry } from "@/lib/backend/twin-journal";
import type {
  BackendActivitySummary,
  BackendActivitySummaryPage,
  BackendAuditEvent,
  BackendCaregiverRelationship,
  BackendSharedSubject,
  BackendCapabilities,
  BackendConsent,
  BackendCptEvent,
  BackendStopSignalEvent,
  BackendStroopEvent,
  BackendTaskSwitchingEvent,
  BackendVisualSearchEvent,
  BackendPlanningPuzzleEvent,
  BackendVisualSequenceEvent,
  BackendTimePerceptionEvent,
  BackendObjectTrackingEvent,
  BackendDigitalTwin,
  BackendDigitalTwinHistoryItem,
  BackendProgress,
  BackendReport,
  BackendSession,
  BackendSessionPage,
  BackendSubject,
  BackendUser,
  ConsentCreateRequest,
  DataErasureResult,
  EventBatchResponse,
  ReportCreateRequest,
  SessionCreateRequest,
} from "@/lib/backend/types";

/** Thrown by a token provider when no signed-in user can supply an ID token. */
export class AuthTokenUnavailableError extends Error {
  constructor(message = "No signed-in user is available to authorize the request.") {
    super(message);
    this.name = "AuthTokenUnavailableError";
  }
}

export interface BackendClientOptions {
  /** Backend origin, e.g. `https://api.example.test` (no `/api/v1`). */
  baseUrl: string;
  /**
   * Returns a Firebase ID token. `forceRefresh` is true on the single retry
   * after a 401, so an expired token is replaced rather than resent.
   */
  getIdToken: (forceRefresh: boolean) => Promise<string>;
  fetcher?: typeof fetch;
}

const API_PREFIX = "api/v1";

export function withBearerToken(
  fetcher: typeof fetch,
  getIdToken: BackendClientOptions["getIdToken"],
): typeof fetch {
  return async (input, init) => {
    const send = async (forceRefresh: boolean) => {
      const token = await getIdToken(forceRefresh);
      if (!token.trim()) throw new AuthTokenUnavailableError();
      const headers = new Headers(init?.headers);
      headers.set("Authorization", `Bearer ${token}`);
      return fetcher(input, { ...init, headers });
    };

    const first = await send(false);
    // Request bodies are JSON strings, so a single retry with a fresh token is safe.
    return first.status === 401 ? send(true) : first;
  };
}

export function createBackendClient({
  baseUrl,
  getIdToken,
  fetcher = globalThis.fetch,
}: BackendClientOptions) {
  const http = createApiClient({
    baseUrl,
    fetcher: withBearerToken(fetcher, getIdToken),
  });

  async function request<Payload>(
    path: string,
    options?: Parameters<typeof http.requestJson>[1],
  ): Promise<Payload> {
    try {
      return await http.requestJson<Payload>(`${API_PREFIX}/${path}`, options);
    } catch (error) {
      if (error instanceof ApiClientError && error.cause instanceof AuthTokenUnavailableError) {
        throw new ApiClientError("Sign in to continue.", {
          kind: "configuration",
          code: "auth-token-unavailable",
          cause: error.cause,
        });
      }
      throw error;
    }
  }

  const authorizedFetch = withBearerToken(fetcher, getIdToken);

  /** Downloads a binary file (the response is not JSON, so the JSON client cannot be used). */
  async function download(path: string): Promise<Blob> {
    const url = `${baseUrl.replace(/\/$/, "")}/${API_PREFIX}/${path}`;
    let response: Response;
    try {
      response = await authorizedFetch(url);
    } catch (error) {
      throw new ApiClientError("The file could not be downloaded.", {
        kind: "network",
        code: "download-failed",
        cause: error,
      });
    }
    if (!response.ok) {
      throw new ApiClientError("The file could not be downloaded.", {
        kind: "http",
        code: "download-failed",
        status: response.status,
      });
    }
    return response.blob();
  }

  const post = <Payload>(path: string, body?: unknown) =>
    request<Payload>(path, { method: "POST", body: body ?? undefined });

  return {
    getCapabilities: () => request<BackendCapabilities>("capabilities"),
    getMe: () => request<BackendUser>("users/me"),
    listEegAnalyses: (subjectId: string) =>
      request<{
        items: Array<{
          id: string;
          createdAt: string;
          updatedAt?: string;
          recordingNames?: string[];
          status: string;
          prediction: string;
          probability: number | null;
          threshold?: number | null;
          confidenceLevel?: string | null;
          inferenceMode?: string | null;
          modelVersion?: string | null;
          signalQuality?: string | null;
          reason?: string | null;
          conditionCount?: number;
          conditions?: string[];
          windowsAnalyzed?: number | null;
          ecEoRecordingUsed?: boolean;
          modelCompatibility?: string | null;
          harmonizationVersion?: string | null;
          reportId?: string | null;
          reportStatus?: string | null;
          reportStorageRef?: string | null;
          sessionStatus?: string | null;
          hasReport?: boolean;
          hasExplanation?: boolean;
          provider?: string | null;
          explanationSource?: string | null;
          result?: Record<string, unknown>;
        }>;
      }>(`subjects/${subjectId}/eeg-analyses`),
    getEegAnalysis: (subjectId: string, analysisId: string) =>
      request<{
        analysis_id: string;
        createdAt: string;
        status: string;
        prediction: string;
        probability: number | null;
        threshold?: number | null;
        confidence_level?: string | null;
        inference_mode?: string | null;
        model_version?: string | null;
        signal_quality?: string | null;
        recording_metadata?: {
          filenames?: string[];
        } | null;
        reason?: string | null;
        report_id?: string | null;
        report_status?: string | null;
        report_error?: string | null;
        session_status?: string | null;
        result: Record<string, unknown>;
        explanation?: {
          simple?: string;
          technical?: string;
          key_findings?: string[];
          limitations?: string[];
          provider?: string;
          model?: string;
          disclaimer?: string;
        } | null;
      }>(`subjects/${subjectId}/eeg-analyses/${encodeURIComponent(analysisId)}`),
    deleteEegAnalysis: (subjectId: string, analysisId: string) =>
      request<{ analysis_id: string; report_id?: string | null; report_deleted?: boolean }>(
        `subjects/${subjectId}/eeg-analyses/${encodeURIComponent(analysisId)}`,
        { method: "DELETE" },
      ),
    regenerateEegReport: (subjectId: string, analysisId: string) =>
      post<{
        analysis_id: string;
        report_id?: string | null;
        report_status?: string | null;
        filename?: string;
        report_size?: number;
      }>(`subjects/${subjectId}/eeg-analyses/${encodeURIComponent(analysisId)}/report`, {}),
    downloadEegReportPdf: (subjectId: string, analysisId: string) =>
      download(`subjects/${subjectId}/eeg-analyses/${encodeURIComponent(analysisId)}/report.pdf`),
    getTwinJournal: (subjectId: string) => request<TwinJournal>(`subjects/${subjectId}/twin-journal`),
    updateTwinJournal: (subjectId: string, body: { goal?: string | null; entry?: Omit<TwinJournalEntry, "goal"> }) =>
      request<TwinJournal>(`subjects/${subjectId}/twin-journal`, { method: "PATCH", body }),
    deleteTwinJournal: (subjectId: string) =>
      request<void>(`subjects/${subjectId}/twin-journal`, { method: "DELETE" }),

    listSubjects: () => request<{ items: BackendSubject[] }>("subjects"),
    createSubject: (displayLabel?: string) =>
      post<BackendSubject>("subjects", displayLabel ? { displayLabel } : {}),

    listConsents: (subjectId: string) =>
      request<{ items: BackendConsent[] }>(`subjects/${subjectId}/consents`),
    createConsent: (subjectId: string, body: ConsentCreateRequest) =>
      post<BackendConsent>(`subjects/${subjectId}/consents`, body),
    withdrawConsent: (subjectId: string, consentId: string) =>
      post<BackendConsent>(`subjects/${subjectId}/consents/${consentId}/withdraw`),

    createSession: (body: SessionCreateRequest) => post<BackendSession>("sessions", body),
    getSession: (sessionId: string) => request<BackendSession>(`sessions/${sessionId}`),
    listSessions: (subjectId: string, page: { limit?: number; cursor?: string } = {}) => {
      const query = new URLSearchParams({ subjectId });
      if (page.limit) query.set("limit", String(page.limit));
      if (page.cursor) query.set("cursor", page.cursor);
      return request<BackendSessionPage>(`sessions?${query.toString()}`);
    },
    startSession: (sessionId: string) => post<BackendSession>(`sessions/${sessionId}/start`),
    startActivity: (sessionId: string, assignmentId: string) =>
      post<BackendSession>(`sessions/${sessionId}/activities/${assignmentId}/start`),
    ingestEvents: (
      sessionId: string,
      assignmentId: string,
      events:
        | BackendCptEvent[]
        | BackendStopSignalEvent[]
        | BackendStroopEvent[]
        | BackendTaskSwitchingEvent[]
        | BackendVisualSearchEvent[]
        | BackendPlanningPuzzleEvent[]
        | BackendVisualSequenceEvent[]
        | BackendTimePerceptionEvent[]
        | BackendObjectTrackingEvent[],
    ) =>
      post<EventBatchResponse>(`sessions/${sessionId}/activities/${assignmentId}/events:batch`, {
        events,
      }),
    completeActivity: (sessionId: string, assignmentId: string, attentionTelemetry?: import("@/features/attention/attention-types").SessionTelemetrySummary | null) =>
      post<BackendSession>(`sessions/${sessionId}/activities/${assignmentId}/complete`, attentionTelemetry ? { attentionTelemetry } : undefined),
    getSessionSummaries: (sessionId: string) =>
      request<BackendActivitySummary[]>(`sessions/${sessionId}/summary`),

    getProgress: (subjectId: string) =>
      request<BackendProgress>(`subjects/${subjectId}/progress`),
    listActivitySummaries: (subjectId: string, page: { limit?: number; cursor?: string } = {}) => {
      const query = new URLSearchParams();
      if (page.limit) query.set("limit", String(page.limit));
      if (page.cursor) query.set("cursor", page.cursor);
      const suffix = query.size > 0 ? `?${query.toString()}` : "";
      return request<BackendActivitySummaryPage>(
        `subjects/${subjectId}/activity-summaries${suffix}`,
      );
    },
    getDigitalTwin: (subjectId: string) =>
      request<BackendDigitalTwin>(`subjects/${subjectId}/digital-twin`),
    listDigitalTwinHistory: (subjectId: string) =>
      request<{ items: BackendDigitalTwinHistoryItem[] }>(
        `subjects/${subjectId}/digital-twin/history`,
      ),

    // Caregiver sharing. The owner manages shares; a caregiver lists and can leave them.
    listCaregivers: (subjectId: string) =>
      request<{ items: BackendCaregiverRelationship[] }>(`subjects/${subjectId}/caregivers`),
    grantCaregiver: (subjectId: string, caregiverFirebaseUid: string) =>
      post<BackendCaregiverRelationship>(`subjects/${subjectId}/caregivers`, { caregiverFirebaseUid }),
    revokeCaregiver: (subjectId: string, relationshipId: string) =>
      request<BackendCaregiverRelationship>(`subjects/${subjectId}/caregivers/${relationshipId}`, {
        method: "DELETE",
      }),
    listSharedSubjects: () => request<{ items: BackendSharedSubject[] }>("caregiver/subjects"),

    // Data rights (owner only).
    exportSubjectData: (
      subjectId: string,
      scope: "all" | "activities" | "eeg" | "reports" = "all",
    ) =>
      request<Record<string, unknown>>(
        scope === "all"
          ? `subjects/${subjectId}/export`
          : `subjects/${subjectId}/export?scope=${encodeURIComponent(scope)}`,
      ),
    listAuditEvents: (subjectId: string, page: { limit?: number } = {}) => {
      const suffix = page.limit ? `?limit=${page.limit}` : "";
      return request<{ items: BackendAuditEvent[] }>(`subjects/${subjectId}/audit-events${suffix}`);
    },
    eraseSubjectData: (subjectId: string) =>
      post<DataErasureResult>(`subjects/${subjectId}/data-erasure`, {
        confirmation: "ERASE MY DATA",
      }),
    deleteActivitySummary: (subjectId: string, summaryId: string) =>
      request<{ summary_id: string }>(`subjects/${subjectId}/activity-summaries/${encodeURIComponent(summaryId)}`, {
        method: "DELETE",
      }),
    deleteSubjectAccount: (subjectId: string) =>
      post<Record<string, unknown>>(`subjects/${subjectId}/account-deletion`, {
        confirmation: "DELETE MY ACCOUNT",
      }),

    listReports: (subjectId: string) =>
      request<{ items: BackendReport[] }>(`subjects/${subjectId}/reports`),
    downloadReportPdf: (subjectId: string, reportId: string) =>
      download(`subjects/${subjectId}/reports/${encodeURIComponent(reportId)}/pdf`),
    createReport: (subjectId: string, body: ReportCreateRequest) =>
      post<BackendReport>(`subjects/${subjectId}/reports`, body),
  };
}

export type BackendClient = ReturnType<typeof createBackendClient>;
