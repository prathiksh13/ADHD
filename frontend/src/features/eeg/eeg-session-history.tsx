"use client";

import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeftRight,
  Download,
  FileText,
  History,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { PageHeader } from "@/components/layout/page-header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { EegAnalysisPlots, readEegVisualizations } from "@/features/eeg/eeg-analysis-plots";
import { HarmonizationReport, readRecordingReports } from "@/features/eeg/harmonization-report";
import { useEegBackend } from "@/features/eeg/use-eeg-backend";
import { formatDateTime } from "@/lib/utils";

interface SavedEegListItem {
  subjectId?: string;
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
  validationStatus?: string | null;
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
}

interface SavedEegDetail {
  plot_error?: string;
  analysis_id: string;
  createdAt: string;
  status: string;
  prediction: string;
  probability: number | null;
  threshold?: number | null;
  confidence_level?: string | null;
  inference_mode?: string | null;
  validation_status?: string | null;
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
    what_eeg_showed?: string;
    understanding_prediction?: string;
    technical?: string;
    key_findings?: string[];
    limitations?: string[];
    provider?: string;
    provider_detail?: string;
    model?: string;
    disclaimer?: string;
  } | null;
}

function triggerPdfDownload(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function EegSessionHistory({ initialAnalysisId }: { initialAnalysisId?: string } = {}) {
  const { client, subjectId, subjectIds, loading: backendLoading, error: backendError } = useEegBackend();

  const [items, setItems] = useState<SavedEegListItem[]>([]);
  const [loadedForSubject, setLoadedForSubject] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [predictionFilter, setPredictionFilter] = useState<"all" | "adhd" | "control" | "unscored">("all");
  const [modeFilter, setModeFilter] = useState<"all" | "paired" | "ec" | "eo">("all");
  const [reportFilter, setReportFilter] = useState<"all" | "ready" | "failed" | "pending">("all");
  const [dateFilter, setDateFilter] = useState<"all" | "7d" | "30d">("all");
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [sortOrder, setSortOrder] = useState<"newest" | "oldest">("newest");

  const [selectedId, setSelectedId] = useState<string | null>(initialAnalysisId ?? null);
  const [detailCache, setDetailCache] = useState<Record<string, SavedEegDetail>>({});
  const [detailError, setDetailError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);

  const loading = backendLoading || Boolean(client && subjectId && loadedForSubject !== subjectId && !error);
  const missingSession = Boolean(initialAnalysisId && loadedForSubject === subjectId && !error && !backendError && !items.some(item => item.id === initialAnalysisId));
  const detailLoading = Boolean(client && subjectId && selectedId && !detailCache[selectedId] && !detailError && !missingSession);

  useEffect(() => {
    if (!client || !subjectId) return;
    let active = true;
    Promise.all([...new Set([subjectId, ...subjectIds])].map(async sid => {
      const result = await client.listEegAnalyses(sid);
      return result.items.map(item => ({ ...item, subjectId: sid }));
    }))
      .then((res) => {
        if (!active) return;
        const savedItems = res.flat().sort((a, b) => b.createdAt.localeCompare(a.createdAt));
        setError(null);
        setItems(savedItems);
        if (savedItems.length > 0) {
          setSelectedId((prev) => prev ?? savedItems[0].id);
        }
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error
            ? err.message
            : "Could not load saved EEG sessions from Firestore.",
        );
      })
      .finally(() => {
        if (active) setLoadedForSubject(subjectId);
      });
    return () => {
      active = false;
    };
  }, [client, subjectId, subjectIds]);

  useEffect(() => {
    if (!client || !subjectId || loadedForSubject !== subjectId) return;
    const idsToFetch = [
      ...(selectedId ? [selectedId] : []),
      ...compareIds,
    ].filter((id, idx, arr) => arr.indexOf(id) === idx && !detailCache[id]);
    if (idsToFetch.length === 0) return;

    let active = true;
    Promise.all(
      idsToFetch.map((id) =>
        client.getEegAnalysis(items.find(item => item.id === id)?.subjectId ?? subjectId, id).then((record) => [id, record] as const),
      ),
    )
      .then((entries) => {
        if (!active) return;
        setDetailError(null);
        setDetailCache((prev) => {
          const next = { ...prev };
          for (const [id, record] of entries) next[id] = record;
          return next;
        });
      })
      .catch((err) => {
        if (!active) return;
        setDetailError(
          err instanceof Error ? err.message : "Could not load EEG session detail.",
        );
      });
    return () => {
      active = false;
    };
  }, [client, subjectId, selectedId, compareIds, detailCache, items, loadedForSubject]);

  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    const cutoffMs =
      dateFilter === "7d"
        ? nowMs - 7 * 86_400_000
        : dateFilter === "30d"
          ? nowMs - 30 * 86_400_000
          : null;
    const list = items.filter((item) => {
      if (predictionFilter === "adhd" && item.prediction !== "ADHD") return false;
      if (predictionFilter === "control" && item.prediction !== "Control") return false;
      if (predictionFilter === "unscored" && item.status.toLowerCase() !== "unscored") return false;

      const mode = (item.inferenceMode ?? "").toLowerCase();
      if (modeFilter === "paired" && !item.ecEoRecordingUsed) return false;
      if (modeFilter === "ec" && !mode.includes("closed")) return false;
      if (modeFilter === "eo" && !mode.includes("open")) return false;

      const repStatus = item.reportStatus ?? (item.hasReport ? "ready" : "pending");
      if (reportFilter !== "all" && repStatus !== reportFilter) return false;

      if (cutoffMs !== null) {
        const ts = Date.parse(item.createdAt);
        if (Number.isFinite(ts) && ts < cutoffMs) return false;
      }
      if (!q) return true;
      return (
        item.id.toLowerCase().includes(q) ||
        (item.recordingNames ?? []).some((n) => n.toLowerCase().includes(q)) ||
        (item.inferenceMode ?? "").toLowerCase().includes(q) ||
        (item.reason ?? "").toLowerCase().includes(q) ||
        (item.conditions ?? []).some((c) => c.toLowerCase().includes(q)) ||
        item.prediction.toLowerCase().includes(q)
      );
    });
    return [...list].sort((a, b) =>
      sortOrder === "newest"
        ? b.createdAt.localeCompare(a.createdAt)
        : a.createdAt.localeCompare(b.createdAt),
    );
  }, [items, predictionFilter, modeFilter, reportFilter, dateFilter, nowMs, query, sortOrder]);

  const completedReportsCount = useMemo(
    () => items.filter((i) => i.reportStatus === "ready" || i.hasReport).length,
    [items],
  );
  const latestDate = items[0]?.createdAt ? `${formatDateTime(items[0].createdAt)} UTC` : "—";
  const selectedDetail = selectedId ? detailCache[selectedId] ?? null : null;

  async function handleDownloadPdf(analysisId: string) {
    if (!client || !subjectId) return;
    setBusyId(`pdf:${analysisId}`);
    setDetailError(null);
    try {
      const blob = await client.downloadEegReportPdf(items.find(item => item.id === analysisId)?.subjectId ?? subjectId, analysisId);
      triggerPdfDownload(`attune-eeg-${analysisId.slice(0, 8)}.pdf`, blob);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "Could not download the PDF report.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleRetryReport(analysisId: string) {
    if (!client || !subjectId) return;
    setBusyId(`retry:${analysisId}`);
    setDetailError(null);
    try {
      const res = await client.regenerateEegReport(items.find(item => item.id === analysisId)?.subjectId ?? subjectId, analysisId);
      setItems((prev) =>
        prev.map((item) =>
          item.id === analysisId
            ? {
                ...item,
                reportId: res.report_id ?? item.reportId,
                reportStatus: res.report_status ?? "ready",
                hasReport: true,
              }
            : item,
        ),
      );
      setDetailCache((prev) => {
        const existing = prev[analysisId];
        if (!existing) return prev;
        return {
          ...prev,
          [analysisId]: {
            ...existing,
            report_id: res.report_id ?? existing.report_id,
            report_status: res.report_status ?? "ready",
            report_error: null,
          },
        };
      });
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "Could not regenerate the PDF report.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(analysisId: string) {
    if (!client || !subjectId) return;
    setBusyId(`del:${analysisId}`);
    setDetailError(null);
    try {
      await client.deleteEegAnalysis(items.find(item => item.id === analysisId)?.subjectId ?? subjectId, analysisId);
      setItems((prev) => prev.filter((item) => item.id !== analysisId));
      setCompareIds((prev) => prev.filter((id) => id !== analysisId));
      if (selectedId === analysisId) setSelectedId(null);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "Could not delete the EEG session.");
    } finally {
      setBusyId(null);
    }
  }

  function toggleCompare(analysisId: string) {
    setCompareIds((prev) => {
      if (prev.includes(analysisId)) return prev.filter((id) => id !== analysisId);
      if (prev.length >= 2) return [prev[1], analysisId];
      return [...prev, analysisId];
    });
  }

  const compareRecords = compareIds
    .map((id) => detailCache[id])
    .filter((rec): rec is SavedEegDetail => Boolean(rec));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="EEG Records Dashboard"
        title={initialAnalysisId ? "EEG session results" : "Session History"}
        description="Saved Firestore EEG analyses, AI explanations, and downloadable PDF reports."
        actions={
          <ButtonLink href="/participant/upload">
            <UploadCloud aria-hidden="true" className="size-4" />
            New EEG Analysis
          </ButtonLink>
        }
      />

      {backendError || error ? (
        <Alert tone="danger" title="Could not load EEG sessions">
          {backendError ?? error}
        </Alert>
      ) : null}

      {!initialAnalysisId && <>
      {/* Top KPI summary */}
      <dl className="grid gap-4 sm:grid-cols-3">
        <Card className="p-4">
          <dt className="text-xs font-medium uppercase tracking-[0.08em] text-ink-subtle">
            Total EEG Sessions
          </dt>
          <dd className="mt-1 font-mono text-2xl font-semibold text-ink">{items.length}</dd>
        </Card>
        <Card className="p-4">
          <dt className="text-xs font-medium uppercase tracking-[0.08em] text-ink-subtle">
            Completed Reports
          </dt>
          <dd className="mt-1 font-mono text-2xl font-semibold text-brand-700">
            {completedReportsCount}
          </dd>
        </Card>
        <Card className="p-4">
          <dt className="text-xs font-medium uppercase tracking-[0.08em] text-ink-subtle">
            Latest Analysis Date
          </dt>
          <dd className="mt-1 text-sm font-semibold text-ink">{latestDate}</dd>
        </Card>
      </dl>

      {/* Filter & Search Toolbar */}
      <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[220px] flex-1">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-subtle"
            />
            <Input
              aria-label="Search EEG sessions"
              placeholder="Search by session ID, recording name, prediction…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              className="pl-9"
            />
          </div>

          <select
            aria-label="Filter by prediction"
            value={predictionFilter}
            onChange={(event) =>
              setPredictionFilter(event.target.value as "all" | "adhd" | "control" | "unscored")
            }
            className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
          >
            <option value="all">All predictions</option>
            <option value="adhd">ADHD</option>
            <option value="control">Control</option>
            <option value="unscored">Unscored</option>
          </select>

          <select
            aria-label="Filter by inference mode"
            value={modeFilter}
            onChange={(event) =>
              setModeFilter(event.target.value as "all" | "paired" | "ec" | "eo")
            }
            className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
          >
            <option value="all">All inference modes</option>
            <option value="paired">Combined EC/EO</option>
            <option value="ec">Eyes Closed only</option>
            <option value="eo">Eyes Open only</option>
          </select>

          <select
            aria-label="Filter by report status"
            value={reportFilter}
            onChange={(event) =>
              setReportFilter(event.target.value as "all" | "ready" | "failed" | "pending")
            }
            className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
          >
            <option value="all">All report statuses</option>
            <option value="ready">Report ready</option>
            <option value="failed">Report failed</option>
            <option value="pending">Pending</option>
          </select>

          <select
            aria-label="Filter by date"
            value={dateFilter}
            onChange={(event) => {
              setNowMs(Date.now());
              setDateFilter(event.target.value as "all" | "7d" | "30d");
            }}
            className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
          >
            <option value="all">All dates</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
          </select>

          <select
            aria-label="Sort EEG sessions"
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value as "newest" | "oldest")}
            className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink"
          >
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </select>
        </div>
      </div>

      {/* Saved EEG Sessions Table */}
      <Card>
        <CardHeader>
          <CardTitle>Saved EEG Sessions</CardTitle>
          <CardDescription>
            Select any row to inspect the original saved prediction, AI explanation, and visualizations, or compare two sessions.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loading && items.length === 0 ? (
            <p role="status" className="text-sm text-ink-muted">
              Loading saved EEG sessions…
            </p>
          ) : filteredItems.length === 0 ? (
            <EmptyState
              icon={History}
              title="No saved EEG sessions"
              description="Upload an Eyes Closed and/or Eyes Open EEG recording. Completed analyses and their reports appear here after your saving confirmation."
              action={
                <ButtonLink href="/participant/upload" size="sm">
                  New EEG Analysis
                </ButtonLink>
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-line text-xs uppercase tracking-[0.06em] text-ink-subtle">
                    <th className="py-2.5 pr-3 font-medium">Session ID</th>
                    <th className="py-2.5 pr-3 font-medium">Recording</th>
                    <th className="py-2.5 pr-3 font-medium">Date &amp; Time</th>
                    <th className="py-2.5 pr-3 font-medium">Prediction</th>
                    <th className="py-2.5 pr-3 font-medium">Score</th>
                    <th className="py-2.5 pr-3 font-medium">Inference Mode</th>
                    <th className="py-2.5 pr-3 font-medium">Signal Quality</th>
                    <th className="py-2.5 pr-3 font-medium">Report Status</th>
                    <th className="py-2.5 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {filteredItems.map((item) => {
                    const isSelected = selectedId === item.id;
                    const isComparing = compareIds.includes(item.id);
                    const recNames = item.recordingNames?.length
                      ? item.recordingNames.join(", ")
                      : item.conditions?.join(", ") || "EEG recording";
                    const repStatus = item.reportStatus ?? (item.hasReport ? "ready" : "pending");
                    return (
                      <tr
                        key={item.id}
                        className={isSelected ? "bg-brand-50/50" : "hover:bg-surface-muted/40"}
                      >
                        <td className="py-3 pr-3 font-mono text-xs text-ink-subtle">
                          <button
                            type="button"
                            onClick={() => setSelectedId(item.id)}
                            className="font-semibold text-brand-700 hover:underline"
                          >
                            {item.id.slice(0, 8)}
                          </button>
                        </td>
                        <td className="max-w-[180px] truncate py-3 pr-3 font-medium text-ink">
                          {recNames}
                        </td>
                        <td className="whitespace-nowrap py-3 pr-3 text-xs text-ink-muted">
                          {formatDateTime(item.createdAt)} UTC
                        </td>
                        <td className="py-3 pr-3">
                          <Badge tone={item.status === "Unscored" ? "outline" : "brand"}>
                            {item.prediction || item.status}
                          </Badge>
                        </td>
                        <td className="py-3 pr-3 font-mono text-xs text-ink">
                          {item.probability !== null && item.status !== "Unscored"
                            ? `${(item.probability * 100).toFixed(1)}%`
                            : "—"}
                        </td>
                        <td className="py-3 pr-3 text-xs text-ink-muted">
                          {item.inferenceMode ?? "—"}
                        </td>
                        <td className="py-3 pr-3 text-xs text-ink-muted">
                          {item.signalQuality ?? "Reported"}
                        </td>
                        <td className="py-3 pr-3">
                          <Badge
                            tone={
                              repStatus === "failed"
                                ? "warning"
                                : repStatus === "ready"
                                  ? "success"
                                  : "outline"
                            }
                          >
                            {repStatus === "failed"
                              ? "Failed"
                              : repStatus === "ready"
                                ? "Ready"
                                : "Pending"}
                          </Badge>
                        </td>
                        <td className="py-3 text-right">
                          <div className="inline-flex items-center gap-1">
                            <ButtonLink
                              variant="ghost"
                              size="sm"
                              href={"/participant/sessions/" + item.id}
                              title="View full analysis & explanation"
                            >
                              View
                            </ButtonLink>
                            {repStatus === "failed" ? (
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={busyId === `retry:${item.id}`}
                                onClick={() => void handleRetryReport(item.id)}
                                title="Retry PDF report"
                              >
                                <RefreshCw aria-hidden="true" className="size-3.5 text-brand-700" />
                              </Button>
                            ) : (
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={busyId === `pdf:${item.id}`}
                                onClick={() => void handleDownloadPdf(item.id)}
                                title="Download PDF report"
                              >
                                <Download aria-hidden="true" className="size-3.5 text-brand-700" />
                              </Button>
                            )}
                            <Button
                              variant={isComparing ? "primary" : "ghost"}
                              size="sm"
                              onClick={() => toggleCompare(item.id)}
                              title="Compare session"
                            >
                              <ArrowLeftRight aria-hidden="true" className="size-3.5" />
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={busyId === `del:${item.id}`}
                              onClick={() => void handleDelete(item.id)}
                              title="Delete session & report"
                            >
                              <Trash2 aria-hidden="true" className="size-3.5 text-danger" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Session Comparison panel */}
      {compareIds.length === 2 ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ArrowLeftRight aria-hidden="true" className="size-4 text-brand-700" />
                <CardTitle>Session Comparison</CardTitle>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setCompareIds([])}>
                Clear comparison
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            {compareRecords.length < 2 ? (
              <p className="text-sm text-ink-muted">Loading selected sessions for comparison…</p>
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                {compareRecords.map((rec) => {
                  const plots = readEegVisualizations(rec.result.visualizations);
                  const ecPlot = plots[0];
                  return (
                    <div key={rec.analysis_id} className="space-y-2 rounded-xl border border-line p-4">
                      <p className="font-mono text-xs text-ink-subtle">
                        {rec.analysis_id.slice(0, 8)} · {formatDateTime(rec.createdAt)} UTC
                      </p>
                      <p className="text-sm font-semibold text-ink">
                        {rec.prediction}
                        {rec.probability !== null ? ` (${(rec.probability * 100).toFixed(1)}%)` : ""} ·{" "}
                        {rec.inference_mode ?? "EEG"} · {String(rec.result.windows_analyzed ?? "—")} windows
                      </p>
                      {ecPlot ? (
                        <dl className="grid grid-cols-5 gap-2 pt-2 text-center">
                          {ecPlot.bands.map((band, idx) => (
                            <div key={band} className="rounded-md bg-surface-muted p-2">
                              <dt className="text-[11px] capitalize text-ink-subtle">{band}</dt>
                              <dd className="font-mono text-xs font-semibold text-ink">
                                {ecPlot.relative_band_power_percent[idx]?.toFixed(1) ?? "—"}%
                              </dd>
                            </div>
                          ))}
                        </dl>
                      ) : (
                        <p className="text-xs text-ink-muted">No band-power profile stored.</p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}

      </>}
      {initialAnalysisId && <ButtonLink href="/participant/sessions" variant="outline">Back to Session History</ButtonLink>}
      {/* Selected Historical Session Detail */}
      {detailError ? (
        <Alert tone="danger" title="Error">
          {detailError}
        </Alert>
      ) : null}

      {missingSession && <EmptyState icon={History} title="Session not found" description="This account has no saved EEG prediction with that identifier."/>}
      {detailLoading && !selectedDetail ? (
        <Card className="p-6">
          <p role="status" className="text-sm text-ink-muted">
            Loading saved EEG session details…
          </p>
        </Card>
      ) : selectedDetail ? (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <CardTitle>Saved EEG Session Detail</CardTitle>
                  <CardDescription className="font-mono text-xs">
                    Session ID: {selectedDetail.analysis_id} · {formatDateTime(selectedDetail.createdAt)} UTC
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {selectedDetail.report_status === "failed" ? (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busyId === `retry:${selectedDetail.analysis_id}`}
                      onClick={() => void handleRetryReport(selectedDetail.analysis_id)}
                    >
                      <RefreshCw aria-hidden="true" className="size-4" />
                      {busyId === `retry:${selectedDetail.analysis_id}`
                        ? "Retrying…"
                        : "Retry Report Generation"}
                    </Button>
                  ) : null}
                  <Button
                    size="sm"
                    disabled={busyId === `pdf:${selectedDetail.analysis_id}`}
                    onClick={() => void handleDownloadPdf(selectedDetail.analysis_id)}
                  >
                    <Download aria-hidden="true" className="size-4" />
                    {busyId === `pdf:${selectedDetail.analysis_id}`
                      ? "Preparing PDF…"
                      : "Download Full Report"}
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap gap-2">
                <Badge tone={selectedDetail.status === "Unscored" ? "outline" : "brand"}>
                  Prediction: {selectedDetail.prediction}
                  {selectedDetail.probability !== null
                    ? ` (${(selectedDetail.probability * 100).toFixed(1)}%)`
                    : ""}
                </Badge>
                {selectedDetail.inference_mode ? (
                  <Badge tone="neutral">{selectedDetail.inference_mode}</Badge>
                ) : null}
                <Badge tone="outline">
                  Windows: {String(selectedDetail.result.windows_analyzed ?? 0)}
                </Badge>
                {selectedDetail.validation_status ? (
                  <Badge tone="outline">{selectedDetail.validation_status}</Badge>
                ) : null}
              </div>
              {selectedDetail.recording_metadata?.filenames?.length ? (
                <p className="text-xs text-ink-muted">
                  Recordings: {selectedDetail.recording_metadata.filenames.join(", ")}
                </p>
              ) : null}
              {selectedDetail.reason ? (
                <Alert tone="info" title="Analysis note &amp; limitations">
                  {selectedDetail.reason}
                </Alert>
              ) : null}
              {selectedDetail.plot_error && <Alert tone="warning" title="Some saved plots are unavailable">{selectedDetail.plot_error}</Alert>}
            </CardContent>
          </Card>

          {selectedDetail.result.biomarker_breakdown && typeof selectedDetail.result.biomarker_breakdown === "object" ? (
            <Card><CardHeader><CardTitle>Measured biomarkers</CardTitle></CardHeader><CardContent>
              <dl className="grid gap-3 sm:grid-cols-2">
                {Object.entries(selectedDetail.result.biomarker_breakdown).filter(([, value]) => typeof value === "number" && Number.isFinite(value)).map(([name, value]) =>
                  <div key={name}><dt className="text-xs text-ink-muted">{name.replaceAll("_", " ")}</dt><dd className="font-mono text-sm">{(value as number).toFixed(4)}</dd></div>
                )}
              </dl>
            </CardContent></Card>
          ) : null}

          {selectedDetail.explanation ? (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <FileText aria-hidden="true" className="size-4 text-brand-700" />
                    <CardTitle>Saved AI Explanation</CardTitle>
                  </div>
                  <Badge tone={selectedDetail.explanation.provider === "llama" ? "brand" : "outline"}>
                    {selectedDetail.explanation.provider === "llama"
                      ? `Llama · ${selectedDetail.explanation.model ?? "LLM"}`
                      : `Deterministic fallback${
                          selectedDetail.explanation.provider_detail
                            ? ` (${selectedDetail.explanation.provider_detail})`
                            : ""
                        }`}
                  </Badge>
                </div>
                <CardDescription>
                  {selectedDetail.explanation.disclaimer ??
                    "Research description only; not a diagnosis."}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                {selectedDetail.explanation.simple ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      Simple explanation
                    </p>
                    <p className="mt-1 leading-6 text-ink">{selectedDetail.explanation.simple}</p>
                  </div>
                ) : null}
                {selectedDetail.explanation.what_eeg_showed ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      What the EEG showed
                    </p>
                    <p className="mt-1 leading-6 text-ink-muted">
                      {selectedDetail.explanation.what_eeg_showed}
                    </p>
                  </div>
                ) : null}
                {selectedDetail.explanation.understanding_prediction ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      Understanding the prediction
                    </p>
                    <p className="mt-1 leading-6 text-ink-muted">
                      {selectedDetail.explanation.understanding_prediction}
                    </p>
                  </div>
                ) : null}
                {selectedDetail.explanation.key_findings?.length ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      Key findings
                    </p>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-ink-muted">
                      {selectedDetail.explanation.key_findings.map((f) => (
                        <li key={f}>{f}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {selectedDetail.explanation.technical ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      Technical interpretation
                    </p>
                    <p className="mt-1 leading-6 text-ink-muted">
                      {selectedDetail.explanation.technical}
                    </p>
                  </div>
                ) : null}
                {selectedDetail.explanation.limitations?.length ? (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                      Important limitations
                    </p>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-ink-subtle">
                      {selectedDetail.explanation.limitations.map((lim) => (
                        <li key={lim}>{lim}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {readEegVisualizations(selectedDetail.result.visualizations).length > 0 ? (
            <EegAnalysisPlots
              values={readEegVisualizations(selectedDetail.result.visualizations)}
            />
          ) : null}

          {readRecordingReports(selectedDetail.result.analysis).length > 0 ? (
            <Card className="p-4">
              <details>
                <summary className="cursor-pointer text-sm font-semibold text-ink">
                  Channel harmonization &amp; preprocessing details
                </summary>
                <div className="mt-3 space-y-3">
                  {readRecordingReports(selectedDetail.result.analysis).map((report) => (
                    <HarmonizationReport key={report.condition} report={report} />
                  ))}
                </div>
              </details>
            </Card>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
