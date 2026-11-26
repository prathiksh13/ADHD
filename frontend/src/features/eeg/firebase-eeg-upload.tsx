"use client";

import {
  Activity,
  ArrowLeft,
  BrainCircuit,
  FileUp,
  LoaderCircle,
  ShieldCheck,
  UploadCloud,
  X,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ChangeEvent,
  type FormEvent,
  type RefObject,
} from "react";
import { EegAnalysisPlots, readEegVisualizations, type EegVisualization } from "./eeg-analysis-plots";
import { EegSignalPlot, readSignalPreview, type SignalPreview } from "@/features/eeg/eeg-signal-plot";
import { recordEegRun, useEegRuns } from "@/features/activities/run-log";
import { useFirebaseAuth } from "@/features/auth/firebase-auth-provider";
import { useEegBackend } from "@/features/eeg/use-eeg-backend";
import { PageHeader } from "@/components/layout/page-header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FieldError, Label } from "@/components/ui/input";
import { getFrontendConfig } from "@/lib/config/frontend-config";
import { createBackendClient } from "@/lib/backend/client";
import { clamp, formatPercent } from "@/lib/utils";

import { HarmonizationReport, readRecordingReports, type RecordingReport } from "./harmonization-report";
import {
  MatMetadataDialog,
  type MatInspectResponse,
  type MatMetadataOverride,
} from "./mat-metadata-dialog";

const MAX_FILE_BYTES = 50 * 1024 * 1024;
const MAX_FILE_LABEL = "50 MB";

type BiomarkerFormat = "percent" | "decimal" | "ratio";

interface BiomarkerDefinition {
  key: string;
  label: string;
  format: BiomarkerFormat;
  requiresEyesOpen?: boolean;
}

interface BiomarkerGroup {
  title: string;
  features: BiomarkerDefinition[];
}

const BIOMARKER_GROUPS: BiomarkerGroup[] = [
  {
    title: "Frontal relative power",
    features: [
      { key: "frontal_delta_rel", label: "Delta (1-4 Hz)", format: "percent" },
      { key: "frontal_theta_rel", label: "Theta (4-8 Hz)", format: "percent" },
      { key: "frontal_alpha_rel", label: "Alpha (8-13 Hz)", format: "percent" },
      { key: "frontal_beta_rel", label: "Beta (13-30 Hz)", format: "percent" },
      { key: "frontal_gamma_rel", label: "Gamma (30-45 Hz)", format: "percent" },
    ],
  },
  {
    title: "Frontocentral relative power",
    features: [
      { key: "frontocentral_delta_rel", label: "Delta (1-4 Hz)", format: "percent" },
      { key: "frontocentral_theta_rel", label: "Theta (4-8 Hz)", format: "percent" },
      { key: "frontocentral_alpha_rel", label: "Alpha (8-13 Hz)", format: "percent" },
      { key: "frontocentral_beta_rel", label: "Beta (13-30 Hz)", format: "percent" },
      { key: "frontocentral_gamma_rel", label: "Gamma (30-45 Hz)", format: "percent" },
    ],
  },
  {
    title: "Frontal-posterior gradients",
    features: [
      {
        key: "frontal_posterior_delta_gradient",
        label: "Delta gradient",
        format: "decimal",
      },
      {
        key: "frontal_posterior_theta_gradient",
        label: "Theta gradient",
        format: "decimal",
      },
      {
        key: "frontal_posterior_alpha_gradient",
        label: "Alpha gradient",
        format: "decimal",
      },
      {
        key: "frontal_posterior_beta_gradient",
        label: "Beta gradient",
        format: "decimal",
      },
      {
        key: "frontal_posterior_gamma_gradient",
        label: "Gamma gradient",
        format: "decimal",
      },
    ],
  },
  {
    title: "Band ratios",
    features: [
      { key: "theta_beta_ratio", label: "Theta / beta", format: "ratio" },
      { key: "theta_alpha_ratio", label: "Theta / alpha", format: "ratio" },
    ],
  },
  {
    title: "Functional connectivity (PLV)",
    features: [
      {
        key: "plv_theta_frontal_interhemispheric",
        label: "Theta F3-F4",
        format: "decimal",
      },
      {
        key: "plv_alpha_frontal_interhemispheric",
        label: "Alpha F3-F4",
        format: "decimal",
      },
      {
        key: "plv_theta_parietal_interhemispheric",
        label: "Theta P3-P4",
        format: "decimal",
      },
      {
        key: "plv_alpha_frontal_posterior",
        label: "Alpha Fz-Pz",
        format: "decimal",
      },
      { key: "plv_beta_frontal_posterior", label: "Beta Fz-Pz", format: "decimal" },
    ],
  },
  {
    title: "Eyes closed / eyes open reactivity",
    features: [
      {
        key: "ec_eo_frontal_theta_reactivity",
        label: "Frontal theta reactivity",
        format: "percent",
        requiresEyesOpen: true,
      },
      {
        key: "ec_eo_frontal_alpha_reactivity",
        label: "Frontal alpha reactivity",
        format: "percent",
        requiresEyesOpen: true,
      },
    ],
  },
];

const BIOMARKER_DEFINITIONS = BIOMARKER_GROUPS.flatMap((group) => group.features);

export interface EegExplanationPayload {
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
}

interface ScoredPrediction {
  signalPreview: SignalPreview | null;
  analysisId: string | null;
  reportId: string | null;
  reportStatus: string | null;
  reportError: string | null;
  sessionStatus: string | null;
  analysis: Record<string, unknown> | null;
  visualizations: EegVisualization[];
  prediction: "ADHD" | "Control";
  probability: number;
  threshold: number;
  confidenceLevel: string;
  inferenceMode: string;
  windowsAnalyzed: number;
  ecEoUsed: boolean;
  frontalThetaRel: number;
  thetaGradient: number;
  ecEoThetaReactivity: number | null;
  biomarkers: Record<string, number>;
  explanation?: EegExplanationPayload | null;
}

type AnalysisResult =
  | { status: "scored"; prediction: ScoredPrediction }
  | {
      status: "unscored";
      reason: string;
      analysisId?: string;
      reportId?: string | null;
      reportStatus?: string | null;
      reportError?: string | null;
      sessionStatus?: string | null;
      windowsAnalyzed?: number;
      reports?: RecordingReport[];
      plots?: EegVisualization[];
      biomarkers?: Record<string, number>;
      explanation?: EegExplanationPayload | null;
    };

class EegRequestError extends Error {
  readonly requestId?: string;

  constructor(message: string, requestId?: string) {
    super(message);
    this.name = "EegRequestError";
    this.requestId = requestId;
  }
}

function validateFile(file: File): string | undefined {
  if (file.size === 0) {
    return "The selected file is empty.";
  }
  if (file.size > MAX_FILE_BYTES) {
    return `The file must be ${MAX_FILE_LABEL} or smaller.`;
  }
  return undefined;
}

function errorMessage(status: number, code?: string): string {
  switch (code) {
    case "eeg_model_unavailable":
      return "The ADHD model is not available on the analysis server.";
    case "eeg_file_too_large":
      return `The file must be ${MAX_FILE_LABEL} or smaller.`;
    case "missing_eeg_channels":
    case "ambiguous_eeg_channels":
    case "unexpected_channel_count":
      return "The recording cannot be mapped to the model montage with sufficient measured channel coverage.";
    case "recording_too_short":
    case "all_windows_rejected":
    case "no_valid_windows":
      return "The recording is too short or has too many rejected signal windows.";
    case "invalid_eeg_file":
    case "invalid_eeg_recording":
    case "preprocessing_failed":
    case "feature_extraction_failed":
    case "non_finite_features":
    case "eeg_inference_failed":
      return "That file could not be analyzed as an EEG recording.";
    default:
      return status >= 500
        ? "The analysis service is temporarily unavailable."
        : "The file could not be analyzed.";
  }
}

export function readPrediction(payload: unknown): AnalysisResult | null {
  if (typeof payload !== "object" || payload === null) {
    return null;
  }

  const data = payload as Record<string, unknown>;

  if (data.status === "Unscored" || data.prediction === "Unscored") {
    return {
      status: "unscored",
      reports: readRecordingReports(data.analysis),
      plots: readEegVisualizations(data.visualizations),
      biomarkers: Object.fromEntries(Object.entries(data.biomarker_breakdown ?? {}).filter(
        (entry): entry is [string, number] => typeof entry[1] === "number" && Number.isFinite(entry[1])
      )),
      analysisId: typeof data.analysis_id === "string" ? data.analysis_id : undefined,
      reportId: typeof data.report_id === "string" ? data.report_id : null,
      reportStatus: typeof data.report_status === "string" ? data.report_status : null,
      reportError: typeof data.report_error === "string" ? data.report_error : null,
      sessionStatus: typeof data.session_status === "string" ? data.session_status : null,
      windowsAnalyzed:
        typeof data.windows_analyzed === "number" && Number.isFinite(data.windows_analyzed)
          ? data.windows_analyzed
          : undefined,
      explanation:
        typeof data.explanation === "object" && data.explanation !== null
          ? (data.explanation as EegExplanationPayload)
          : null,
      reason:
        typeof data.reason === "string" && data.reason.trim()
          ? data.reason
          : "The recording could not be interpreted as EEG data.",
    };
  }

  const highlights = data.biomarker_highlights;
  const breakdown = data.biomarker_breakdown;

  if (
    (data.prediction !== "ADHD" && data.prediction !== "Control") ||
    typeof data.probability !== "number" ||
    typeof data.threshold !== "number" ||
    typeof data.confidence_level !== "string" ||
    typeof data.windows_analyzed !== "number" ||
    typeof data.ec_eo_recording_used !== "boolean" ||
    typeof highlights !== "object" ||
    highlights === null ||
    typeof breakdown !== "object" ||
    breakdown === null
  ) {
    return null;
  }

  const biomarkers = highlights as Record<string, unknown>;
  const breakdownValues = breakdown as Record<string, unknown>;

  if (
    typeof biomarkers.frontal_theta_rel !== "number" ||
    typeof biomarkers.frontal_posterior_theta_gradient !== "number" ||
    (biomarkers.ec_eo_theta_reactivity !== null &&
      typeof biomarkers.ec_eo_theta_reactivity !== "number")
  ) {
    return null;
  }

  for (const definition of BIOMARKER_DEFINITIONS) {
    if (definition.requiresEyesOpen && !data.ec_eo_recording_used) {
      continue;
    }
    if (typeof breakdownValues[definition.key] !== "number") {
      return null;
    }
  }

  return {
    status: "scored",
    prediction: {
      visualizations: readEegVisualizations(data.visualizations),
      signalPreview: readSignalPreview(data.signal_preview),
      analysisId: typeof data.analysis_id === "string" ? data.analysis_id : null,
      reportId: typeof data.report_id === "string" ? data.report_id : null,
      reportStatus: typeof data.report_status === "string" ? data.report_status : null,
      reportError: typeof data.report_error === "string" ? data.report_error : null,
      sessionStatus: typeof data.session_status === "string" ? data.session_status : null,
      analysis: data.analysis && typeof data.analysis === "object" ? data.analysis as Record<string, unknown> : null,
      explanation:
        typeof data.explanation === "object" && data.explanation !== null
          ? (data.explanation as EegExplanationPayload)
          : null,
      prediction: data.prediction,
      probability: data.probability,
      threshold: data.threshold,
      confidenceLevel: data.confidence_level,
      inferenceMode:
        typeof data.inference_mode === "string"
          ? data.inference_mode
          : data.ec_eo_recording_used
            ? "Combined EC/EO"
            : "Single condition",
      windowsAnalyzed: data.windows_analyzed,
      ecEoUsed: data.ec_eo_recording_used,
      frontalThetaRel: biomarkers.frontal_theta_rel,
      thetaGradient: biomarkers.frontal_posterior_theta_gradient,
      ecEoThetaReactivity: biomarkers.ec_eo_theta_reactivity,
      biomarkers: Object.fromEntries(
        BIOMARKER_DEFINITIONS.map((definition) => [
          definition.key,
          typeof breakdownValues[definition.key] === "number"
            ? (breakdownValues[definition.key] as number)
            : 0,
        ]),
      ),
    },
  };
}

async function inspectMatFile(
  baseUrl: string,
  file: File,
): Promise<MatInspectResponse | null> {
  if (!file.name.toLowerCase().endsWith(".mat")) return null;
  const form = new FormData();
  form.append("file", file, file.name);
  try {
    const response = await fetch(`${baseUrl.replace(/\/$/, "")}/inspect-mat`, {
      method: "POST",
      body: form,
      cache: "no-store",
    });
    if (!response.ok) return null;
    return (await response.json()) as MatInspectResponse;
  } catch {
    return null;
  }
}

async function requestPrediction(
  baseUrl: string,
  ecFile: File | null,
  eoFile: File | null,
  saved?: { subjectId: string; token: string; clientRequestId?: string },
  ecMetadata?: MatMetadataOverride | null,
  eoMetadata?: MatMetadataOverride | null,
): Promise<AnalysisResult> {
  const form = new FormData();
  if (saved?.clientRequestId) {
    form.append("client_request_id", saved.clientRequestId);
  }
  if (ecFile) {
    form.append("restEC_file", ecFile, ecFile.name);
    if (ecMetadata?.confirmed) {
      form.append("ec_metadata", JSON.stringify(ecMetadata));
    }
  }
  if (eoFile) {
    form.append("restEO_file", eoFile, eoFile.name);
    if (eoMetadata?.confirmed) {
      form.append("eo_metadata", JSON.stringify(eoMetadata));
    }
  }

  let response: Response;
  try {
    response = await fetch(`${baseUrl.replace(/\/$/, "")}${saved ? `/api/v1/subjects/${saved.subjectId}/eeg-analyses` : "/predict"}`, {
      headers: saved ? { Authorization: `Bearer ${saved.token}` } : undefined,
      method: "POST",
      body: form,
      cache: "no-store",
    });
  } catch {
    throw new EegRequestError(
      "The analysis service could not be reached. Check that the backend is running.",
    );
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const envelope =
      typeof payload === "object" && payload !== null
        ? (payload as { error?: { code?: unknown; requestId?: unknown } }).error
        : undefined;
    const code = typeof envelope?.code === "string" ? envelope.code : undefined;
    const requestId =
      typeof envelope?.requestId === "string" ? envelope.requestId : undefined;
    throw new EegRequestError(errorMessage(response.status, code), requestId);
  }

  const prediction = readPrediction(payload);
  if (!prediction) {
    throw new EegRequestError("The analysis service returned an unexpected result.");
  }
  return prediction;
}

function formatBiomarkerValue(value: number, format: BiomarkerFormat): string {
  switch (format) {
    case "percent":
      return formatPercent(value, { digits: 1, fromRatio: true });
    case "ratio":
      return value.toFixed(2);
    default:
      return value.toFixed(3);
  }
}

function PredictionResult({ result }: { result: ScoredPrediction }) {
  const isAdhd = result.prediction === "ADHD";
  const biomarkers = [
    {
      label: "Frontal theta",
      value: formatPercent(result.frontalThetaRel, {
        digits: 1,
        fromRatio: true,
      }),
      detail: "Relative frontal theta power",
    },
    {
      label: "Frontal-posterior gradient",
      value: result.thetaGradient.toFixed(3),
      detail: "Theta distribution across the scalp",
    },
    ...(result.ecEoThetaReactivity === null
      ? []
      : [
          {
            label: "Eyes open reactivity",
            value: formatPercent(result.ecEoThetaReactivity, {
              digits: 1,
              fromRatio: true,
            }),
            detail: "Change in frontal theta from eyes closed to eyes open",
          },
        ]),
  ];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Prediction result</CardTitle>
        <CardDescription>Unvalidated research output from the uploaded recording; not a diagnostic probability.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="rounded-xl border border-line bg-slate-50/70 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.12em] text-ink-subtle">
                Model estimate
              </p>
              <p className="mt-1 text-3xl font-semibold tracking-tight text-ink">
                {result.prediction}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Badge tone={isAdhd ? "warning" : "success"} dot>
                {isAdhd ? "ADHD pattern" : "Control pattern"}
              </Badge>
              <Badge tone="outline">
                {result.confidenceLevel === "Borderline"
                  ? "Borderline score"
                  : `${result.confidenceLevel} decision margin`}
              </Badge>
              <Badge tone="brand">{result.inferenceMode}</Badge>
              {result.analysis?.artifact_version ? (
                <Badge tone="outline">
                  Model {String(result.analysis.artifact_version)}
                </Badge>
              ) : null}
            </div>
          </div>

          <div className="mt-5 space-y-2">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-sm text-ink-muted">Model score (ADHD class)</span>
              <span className="font-mono text-2xl font-semibold text-ink">
                {formatPercent(result.probability, {
                  digits: 1,
                  fromRatio: true,
                })}
              </span>
            </div>
            <div className="relative h-3 overflow-hidden rounded-full bg-slate-200">
              <div
                className={isAdhd ? "h-full rounded-full bg-demo" : "h-full rounded-full bg-success"}
                style={{
                  width: `${clamp(result.probability * 100, 0, 100)}%`,
                }}
              />
              <span
                aria-hidden="true"
                className="absolute top-0 h-full w-0.5 bg-ink/70"
                style={{
                  left: `${clamp(result.threshold * 100, 0, 100)}%`,
                }}
              />
            </div>
            <p className="text-xs leading-5 text-ink-subtle">
              Decision threshold:{" "}
              {formatPercent(result.threshold, { digits: 0, fromRatio: true })} ·{" "}
              Control score:{" "}
              {formatPercent(1 - result.probability, { digits: 1, fromRatio: true })}
            </p>
          </div>
        </div>

        <dl className="grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-line p-3">
            <dt className="text-xs text-ink-subtle">Windows analyzed</dt>
            <dd className="mt-1 font-mono text-lg font-semibold text-ink">
              {result.windowsAnalyzed}
            </dd>
          </div>
          <div className="rounded-lg border border-line p-3">
            <dt className="text-xs text-ink-subtle">Model threshold</dt>
            <dd className="mt-1 font-mono text-lg font-semibold text-ink">
              {formatPercent(result.threshold, { digits: 0, fromRatio: true })}
            </dd>
          </div>
        </dl>

        <div>
          <h3 className="text-sm font-semibold text-ink">Biomarker highlights</h3>
          <dl className="mt-2 divide-y divide-line rounded-lg border border-line">
            {biomarkers.map((biomarker) => (
              <div
                key={biomarker.label}
                className="flex items-center justify-between gap-3 px-3 py-2.5"
              >
                <div>
                  <dt className="text-sm text-ink">{biomarker.label}</dt>
                  <dd className="text-xs text-ink-subtle">{biomarker.detail}</dd>
                </div>
                <dd className="shrink-0 font-mono text-sm font-semibold text-ink">
                  {biomarker.value}
                </dd>
              </div>
            ))}
          </dl>
        </div>

        <div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">
              Full biomarker breakdown
            </h3>
            <Badge tone="outline">
              {result.ecEoUsed ? "Eyes closed + eyes open" : "Eyes closed only"}
            </Badge>
          </div>
          <p className="mt-1 text-xs leading-5 text-ink-subtle">
            All 24 model input features. Reactivity values require an optional
            Eyes Open recording.
          </p>
          <div className="mt-3 space-y-3">
            {BIOMARKER_GROUPS.map((group) => (
              <section
                key={group.title}
                className="rounded-lg border border-line p-3"
              >
                <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                  {group.title}
                </h4>
                <dl className="mt-2 grid gap-2 sm:grid-cols-2">
                  {group.features.map((feature) => {
                    const unavailable =
                      feature.requiresEyesOpen && !result.ecEoUsed;
                    return (
                      <div
                        key={feature.key}
                        className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-2.5 py-2"
                      >
                        <dt className="text-xs text-ink-muted">{feature.label}</dt>
                        <dd className="shrink-0 font-mono text-xs font-semibold text-ink">
                          {unavailable
                            ? "EO required"
                            : formatBiomarkerValue(
                                result.biomarkers[feature.key],
                                feature.format,
                              )}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              </section>
            ))}
          </div>
        </div>

        <Alert tone="warning" title="Research estimate, not a diagnosis">
          This model output must not be used to diagnose ADHD or make treatment
          decisions. A qualified clinician must interpret any clinical concern.
        </Alert>
      </CardContent>
    </Card>
  );
}

function UnscoredResult({ result }: { result: Extract<AnalysisResult, { status: "unscored" }> }) {
  const windowsAnalyzed = result.windowsAnalyzed ?? 0;
  const frontalTheta = result.biomarkers?.frontal_theta_rel;
  const thetaGradient = result.biomarkers?.frontal_posterior_theta_gradient;
  const thetaBetaRatio = result.biomarkers?.theta_beta_ratio;

  return (
    <div className="space-y-4">
      {/* 1. Prediction / Status card */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Prediction result</CardTitle>
            <Badge tone="warning" dot>
              Classification withheld (Unscored)
            </Badge>
          </div>
          <CardDescription>
            Descriptive EEG signal analysis only; no ADHD prediction or clinical probability was produced.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <Alert tone="warning" title="Model estimate: Unscored">
            {result.reason}
          </Alert>
          <dl className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-line p-3">
              <dt className="text-xs text-ink-subtle">Windows analyzed</dt>
              <dd className="mt-1 font-mono text-lg font-semibold text-ink">
                {windowsAnalyzed}
              </dd>
            </div>
            <div className="rounded-lg border border-line p-3">
              <dt className="text-xs text-ink-subtle">Frontal theta power</dt>
              <dd className="mt-1 font-mono text-lg font-semibold text-ink">
                {frontalTheta !== undefined
                  ? formatPercent(frontalTheta, { digits: 1, fromRatio: true })
                  : "—"}
              </dd>
            </div>
            <div className="rounded-lg border border-line p-3">
              <dt className="text-xs text-ink-subtle">
                {thetaGradient !== undefined ? "Frontal-posterior gradient" : "Theta/Beta ratio"}
              </dt>
              <dd className="mt-1 font-mono text-lg font-semibold text-ink">
                {thetaGradient !== undefined
                  ? thetaGradient.toFixed(3)
                  : thetaBetaRatio !== undefined
                    ? thetaBetaRatio.toFixed(2)
                    : "—"}
              </dd>
            </div>
          </dl>
          <p className="text-xs text-ink-subtle">
            Research-use disclaimer: Derived EEG measurements are not a medical diagnosis.
          </p>
        </CardContent>
      </Card>

      {/* 2. Simple explanation & 3. Key EEG findings */}
      {result.explanation ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>EEG explanation &amp; key findings</CardTitle>
              <Badge tone="outline">
                {result.explanation.provider === "llama"
                  ? `Llama · ${result.explanation.model ?? "LLM"}`
                  : "Deterministic fallback"}
              </Badge>
            </div>
            <CardDescription>
              {result.explanation.disclaimer ??
                "Plain-language summary of what the EEG analysis found."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {result.explanation.simple ? (
              <p className="leading-6 text-ink">{result.explanation.simple}</p>
            ) : null}
            {result.explanation.key_findings?.length ? (
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                  Key EEG findings
                </p>
                <ul className="mt-1.5 list-disc space-y-1 pl-5 text-ink-muted">
                  {result.explanation.key_findings.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {/* 4-7. Frequency bands, topomaps, PSD, PLV connectivity */}
      {result.plots?.length ? <EegAnalysisPlots values={result.plots} /> : null}

      {/* 8. Biomarker analysis (collapsible) */}
      {result.biomarkers && Object.keys(result.biomarkers).length > 0 ? (
        <Card className="p-4">
          <details>
            <summary className="cursor-pointer text-sm font-semibold text-ink">
              Biomarker analysis (24 neurophysiological features)
            </summary>
            <div className="mt-3 space-y-3">
              {BIOMARKER_GROUPS.map((group) => (
                <dl key={group.title} className="space-y-1 rounded-lg border border-line p-3 text-xs">
                  <dt className="mb-1.5 font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                    {group.title}
                  </dt>
                  {group.features.map((feature) => {
                    const val = result.biomarkers?.[feature.key];
                    return val === undefined ? null : (
                      <div className="flex justify-between gap-2" key={feature.key}>
                        <dt className="text-ink-muted">{feature.label}</dt>
                        <dd className="font-mono font-semibold text-ink">
                          {formatBiomarkerValue(val, feature.format)}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              ))}
            </div>
          </details>
        </Card>
      ) : null}

      {/* 9. Channel harmonization & signal quality */}
      {result.reports?.map((report) => (
        <HarmonizationReport key={report.condition} report={report} />
      ))}

      {/* 10. Technical preprocessing details (collapsible) */}
      {result.explanation?.technical || result.explanation?.limitations?.length ? (
        <Card className="p-4">
          <details>
            <summary className="cursor-pointer text-sm font-semibold text-ink">
              Technical preprocessing &amp; explanation details
            </summary>
            <div className="mt-3 space-y-3 text-sm">
              {result.explanation.technical ? (
                <p className="leading-6 text-ink-muted">{result.explanation.technical}</p>
              ) : null}
              {result.explanation.limitations?.length ? (
                <ul className="list-disc space-y-1 pl-5 text-xs text-ink-subtle">
                  {result.explanation.limitations.map((lim) => (
                    <li key={lim}>{lim}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          </details>
        </Card>
      ) : null}
    </div>
  );
}

interface RecordingPickerProps {
  id: string;
  title: string;
  required: boolean;
  file: File | null;
  error?: string;
  hint: string;
  inputRef: RefObject<HTMLInputElement | null>;
  disabled: boolean;
  onChange: (event: ChangeEvent<HTMLInputElement>) => void;
  onClear: () => void;
}

function RecordingPicker({
  id,
  title,
  required,
  file,
  error,
  hint,
  inputRef,
  disabled,
  onChange,
  onClear,
}: RecordingPickerProps) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{title}</Label>
        <Badge tone={required ? "outline" : "neutral"}>
          {required ? "Required" : "Optional"}
        </Badge>
      </div>
      <div className="rounded-xl border border-dashed border-line-strong bg-slate-50/60 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
              <FileUp aria-hidden="true" className="size-4" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-ink">
                {file ? file.name : "No file selected"}
              </p>
              <p className="text-xs text-ink-subtle">
                {file
                  ? `${(file.size / (1024 * 1024)).toFixed(1)} MB`
                  : `Recording or ZIP, up to ${MAX_FILE_LABEL}`}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {file ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onClear}
                disabled={disabled}
                aria-label={`Remove ${file.name}`}
              >
                <X aria-hidden="true" className="size-4" />
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => inputRef.current?.click()}
              disabled={disabled}
            >
              <UploadCloud aria-hidden="true" className="size-4" />
              Choose file
            </Button>
          </div>
        </div>
        <input
          ref={inputRef}
          id={id}
          type="file"
          className="sr-only"
          onChange={onChange}
          disabled={disabled}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${id}-error` : `${id}-hint`}
        />
      </div>
      {error ? (
        <FieldError id={`${id}-error`}>{error}</FieldError>
      ) : (
        <p id={`${id}-hint`} className="text-xs leading-5 text-ink-subtle">
          {hint}
        </p>
      )}
    </div>
  );
}

export function FirebaseEegUpload() {
  const { user } = useFirebaseAuth();
  const eegBackend = useEegBackend();
  const previousAnalyses = useEegRuns();
  const search = useSyncExternalStore(() => () => {}, () => window.location.search, () => "");
  const restored = previousAnalyses.find((r) => r.id === new URLSearchParams(search).get("analysis"));
  const [hideRestored, setHideRestored] = useState(false);
  const resultRef = useRef<HTMLDivElement>(null);
  const [saveToHistory, setSaveToHistory] = useState(true);
  const [useAiExplanation, setUseAiExplanation] = useState(true);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);
  const [processingStage, setProcessingStage] = useState<string | null>(null);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [retryingPdf, setRetryingPdf] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const config = getFrontendConfig();
  const apiBaseUrl = config.valid ? config.apiBaseUrl : null;
  const [serviceState, setServiceState] = useState<"checking" | "ready" | "unavailable">(apiBaseUrl ? "checking" : "unavailable");
  const [classificationReady, setClassificationReady] = useState<boolean>(false);
  const [modelArtifactVersion, setModelArtifactVersion] = useState<string | null>(null);
  const [healthRetry, setHealthRetry] = useState(0);
  useEffect(() => {
    if (!apiBaseUrl) return;
    const controller = new AbortController();
    fetch(`${apiBaseUrl}/health`, { signal: controller.signal, cache: "no-store" })
      .then(async response => {
        const health = await response.json();
        if (!controller.signal.aborted) {
          setServiceState(response.ok && health.signal_analysis_available === true ? "ready" : "unavailable");
          setClassificationReady(Boolean(health.classification_available));
          setModelArtifactVersion(typeof health.artifact_version === "string" ? health.artifact_version : null);
        }
      })
      .catch(() => { if (!controller.signal.aborted) setServiceState("unavailable"); });
    return () => controller.abort();
  }, [apiBaseUrl, healthRetry]);
  const ecInputRef = useRef<HTMLInputElement>(null);
  const eoInputRef = useRef<HTMLInputElement>(null);

  const [ecFile, setEcFile] = useState<File | null>(null);
  const [eoFile, setEoFile] = useState<File | null>(null);
  const [ecFileError, setEcFileError] = useState<string>();
  const [eoFileError, setEoFileError] = useState<string>();
  const [ecMatInspect, setEcMatInspect] = useState<MatInspectResponse | null>(null);
  const [eoMatInspect, setEoMatInspect] = useState<MatInspectResponse | null>(null);
  const [ecMatMeta, setEcMatMeta] = useState<MatMetadataOverride | null>(null);
  const [eoMatMeta, setEoMatMeta] = useState<MatMetadataOverride | null>(null);
  const [consent, setConsent] = useState(false);
  const [consentError, setConsentError] = useState<string>();
  const [formError, setFormError] = useState<string>();
  const [requestId, setRequestId] = useState<string>();
  const [submitting, setSubmitting] = useState(false);
  const [newResult, setResult] = useState<AnalysisResult | null>(null);
  const result = newResult ?? (!hideRestored ? restored?.result as AnalysisResult | null : null);

  useEffect(() => {
    if (!newResult) return;
    const target = resultRef.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }, [newResult]);

  function resetResult() {
    setHideRestored(true);
    setResult(null);
    setFormError(undefined);
    setRequestId(undefined);
  }

  function initMatMeta(
    inspected: MatInspectResponse,
    condition: "Eyes Closed" | "Eyes Open",
  ): MatMetadataOverride {
    return {
      data_variable: inspected.detected.data_variable ?? inspected.variables[0]?.name ?? "",
      orientation: "auto",
      channels: inspected.detected.labels ?? [],
      sfreq: inspected.detected.sfreq ?? 250,
      units: (inspected.detected.units as MatMetadataOverride["units"]) || "uV",
      condition,
      reference: inspected.detected.reference ?? "",
      confirmed: false,
    };
  }

  function selectEcFile(selected: File | null) {
    resetResult();
    setEcMatInspect(null);
    setEcMatMeta(null);
    if (!selected) {
      setEcFile(null);
      setEcFileError(undefined);
      return;
    }
    const error = validateFile(selected);
    setEcFile(error ? null : selected);
    setEcFileError(error);
    if (!error && apiBaseUrl && selected.name.toLowerCase().endsWith(".mat")) {
      void inspectMatFile(apiBaseUrl, selected).then((inspected) => {
        if (inspected && inspected.missing.length > 0 && inspected.variables.length > 0) {
          setEcMatInspect(inspected);
          setEcMatMeta(initMatMeta(inspected, "Eyes Closed"));
        }
      });
    }
  }

  function selectEoFile(selected: File | null) {
    resetResult();
    setEoMatInspect(null);
    setEoMatMeta(null);
    if (!selected) {
      setEoFile(null);
      setEoFileError(undefined);
      return;
    }
    const error = validateFile(selected);
    setEoFile(error ? null : selected);
    setEoFileError(error);
    if (!error && apiBaseUrl && selected.name.toLowerCase().endsWith(".mat")) {
      void inspectMatFile(apiBaseUrl, selected).then((inspected) => {
        if (inspected && inspected.missing.length > 0 && inspected.variables.length > 0) {
          setEoMatInspect(inspected);
          setEoMatMeta(initMatMeta(inspected, "Eyes Open"));
        }
      });
    }
  }

  function handleEcChange(event: ChangeEvent<HTMLInputElement>) {
    selectEcFile(event.target.files?.item(0) ?? null);
    event.target.value = "";
  }

  function handleEoChange(event: ChangeEvent<HTMLInputElement>) {
    selectEoFile(event.target.files?.item(0) ?? null);
    event.target.value = "";
  }

  function clearEcFile() {
    selectEcFile(null);
    if (ecInputRef.current) ecInputRef.current.value = "";
  }

  function clearEoFile() {
    selectEoFile(null);
    if (eoInputRef.current) eoInputRef.current.value = "";
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const nextEcFileError =
      ecFile || eoFile
        ? undefined
        : "Choose at least one EEG recording (Eyes Closed or Eyes Open) to analyze.";
    const nextConsentError = consent
      ? undefined
      : "Confirm that you may analyze these files.";

    setEcFileError(nextEcFileError);
    setConsentError(nextConsentError);
    setFormError(undefined);
    setRequestId(undefined);

    if (
      !apiBaseUrl ||
      serviceState !== "ready" ||
      nextEcFileError ||
      eoFileError ||
      nextConsentError ||
      (!ecFile && !eoFile)
    ) {
      return;
    }

    if (ecMatInspect && ecMatMeta && !ecMatMeta.confirmed) {
      setFormError("Confirm the Eyes Closed MAT metadata configuration before analyzing.");
      return;
    }
    if (eoMatInspect && eoMatMeta && !eoMatMeta.confirmed) {
      setFormError("Confirm the Eyes Open MAT metadata configuration before analyzing.");
      return;
    }

    setSubmitting(true);
    setResult(null);
    setSaveNotice(null);
    setPdfError(null);

    try {
      const clientRequestId = crypto.randomUUID();
      let saved: { subjectId: string; token: string; clientRequestId?: string } | undefined;
      if (saveToHistory && user) {
        setProcessingStage("Confirming EEG saving & explanation preferences…");
        try {
          const authTarget = await eegBackend.ensureEegConsents({
            saveToHistory,
            useAiExplanation,
          });
          if (authTarget) {
            saved = { ...authTarget, clientRequestId };
          }
        } catch (consentErr) {
          setSaveNotice(
            consentErr instanceof Error
              ? `Cloud saving failed (${consentErr.message}). Running transient analysis only.`
              : "Could not initialize Firestore session saving. Running transient analysis only.",
          );
        }
      } else if (!saveToHistory) {
        setSaveNotice("Cloud saving is disabled for this upload, so this result is not saved in Session History.");
      }

      setProcessingStage(
        saved
          ? "Analyzing EEG, saving session to Firestore, generating AI explanation & PDF report…"
          : "Analyzing EEG recordings…",
      );
      const analyzed = await requestPrediction(
        apiBaseUrl,
        ecFile,
        eoFile,
        saved,
        ecMatMeta,
        eoMatMeta,
      );
      setResult(analyzed);
      recordEegRun({ id: (analyzed.status === "scored" ? analyzed.prediction.analysisId : analyzed.analysisId) || crypto.randomUUID(),
        at: new Date().toISOString(), label: "EEG analysis", result: analyzed, saved: Boolean(saved) }, user?.uid);
    } catch (error) {
      if (error instanceof EegRequestError) {
        setFormError(error.message);
        setRequestId(error.requestId);
      } else {
        setFormError("The files could not be analyzed. Try again.");
      }
    } finally {
      setSubmitting(false);
      setProcessingStage(null);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Participant workspace"
        title="EEG recording analysis"
        description="Review scalp signals, electrode coverage and recording quality. Add separate Eyes Closed and Eyes Open recordings to measure reactivity."
        meta={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={serviceState === "ready" ? "success" : "warning"} dot>
              {serviceState === "ready" ? "Signal analysis ready" : serviceState === "checking" ? "Checking service…" : "Analysis service unavailable"}
            </Badge>
            <Badge tone="outline">Not a diagnosis</Badge>
            <span className="text-xs text-ink-subtle">
              Files are not stored by the analysis service
            </span>
          </div>
        }
        actions={
          <ButtonLink href="/participant" variant="outline">
            <ArrowLeft aria-hidden="true" className="size-4" />
            Back to overview
          </ButtonLink>
        }
      />

      {apiBaseUrl && serviceState === "unavailable" ? <Alert tone="warning" title="Analysis service is not ready"><p>The signal analysis service could not be reached. Your files have not been sent.</p><Button variant="outline" size="sm" onClick={() => { setServiceState("checking"); setHealthRetry(value => value + 1); }}>Retry service connection</Button></Alert> : null}
      {!apiBaseUrl ? (
        <Alert tone="warning" title="Analysis backend not configured">
          Set <span className="font-mono">NEXT_PUBLIC_API_BASE_URL</span> to the
          FastAPI backend URL, then restart the frontend. Example:{" "}
          <span className="font-mono">http://localhost:8000</span>.
        </Alert>
      ) : null}

      <div className={result ? "min-w-0 space-y-6" : "grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]"}>
        <Card>
          <CardHeader>
            <CardTitle>Upload recordings</CardTitle>
            <CardDescription>
              {classificationReady
                ? `RG-AGTL + XGBoost model ready (${modelArtifactVersion ?? "local bundle"}). Paired Eyes Closed and Eyes Open recordings follow the TDBRAIN-aligned protocol; single-condition uploads (EC only or EO only) run the same encoder without EC/EO reactivity.`
                : "Upload an Eyes Closed and/or Eyes Open recording to run montage harmonization, spectral analysis, and quality screening."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} noValidate className="space-y-5">
              {formError ? (
                <Alert tone="danger" title="Analysis failed">
                  <p>{formError}</p>
                  {requestId ? (
                    <p className="mt-1 font-mono text-xs">Request ID: {requestId}</p>
                  ) : null}
                </Alert>
              ) : null}

              <RecordingPicker
                id="restEC-file"
                title="Eyes Closed recording"
                required={false}
                file={ecFile}
                error={ecFileError}
                hint="Optional if uploading Eyes Open only. Supports EDF/EDF+, BDF, GDF, FIF, continuous SET or MAT."
                inputRef={ecInputRef}
                disabled={submitting}
                onChange={handleEcChange}
                onClear={clearEcFile}
              />

              {ecMatInspect && ecMatMeta ? (
                <MatMetadataDialog
                  title="Eyes Closed"
                  defaultCondition="Eyes Closed"
                  inspected={ecMatInspect}
                  value={ecMatMeta}
                  onChange={setEcMatMeta}
                />
              ) : null}

              <RecordingPicker
                id="restEO-file"
                title="Eyes Open recording"
                required={false}
                file={eoFile}
                error={eoFileError}
                hint="Choose a distinct Eyes Open recording from the same participant and session for paired analysis."
                inputRef={eoInputRef}
                disabled={submitting}
                onChange={handleEoChange}
                onClear={clearEoFile}
              />

              {eoMatInspect && eoMatMeta ? (
                <MatMetadataDialog
                  title="Eyes Open"
                  defaultCondition="Eyes Open"
                  inspected={eoMatInspect}
                  value={eoMatMeta}
                  onChange={setEoMatMeta}
                />
              ) : null}

              <div className="space-y-1.5">
                <label className="flex items-start gap-2.5 text-sm leading-6 text-ink-muted">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(event) => {
                      setConsent(event.target.checked);
                      setConsentError(undefined);
                    }}
                    disabled={submitting}
                    aria-invalid={Boolean(consentError)}
                    aria-describedby={consentError ? "eeg-consent-error" : undefined}
                    className="mt-1 size-4 shrink-0 rounded border-line-strong accent-brand-700"
                  />
                  <span>
                    I confirm I have permission to analyze these files and
                    confirm the recording conditions selected above.
                  </span>
                </label>
                {consentError ? (
                  <FieldError id="eeg-consent-error">{consentError}</FieldError>
                ) : null}
              </div>

              <div className="space-y-3 border-t border-line pt-5">
                {user ? (
                  <div className="space-y-2 rounded-lg border border-line bg-slate-50/70 p-3 text-sm text-ink-muted">
                    <label className="flex items-start gap-2.5">
                      <input
                        type="checkbox"
                        checked={saveToHistory}
                        onChange={(e) => setSaveToHistory(e.target.checked)}
                        disabled={submitting}
                        className="mt-1 size-4 shrink-0 rounded border-line-strong accent-brand-700"
                      />
                      <span>
                        Save this EEG analysis, explanation, and PDF report to Session History (Firestore).
                        Raw EEG files and signal arrays are never stored.
                      </span>
                    </label>
                    <label className="flex items-start gap-2.5">
                      <input
                        type="checkbox"
                        checked={saveToHistory && useAiExplanation}
                        onChange={(e) => setUseAiExplanation(e.target.checked)}
                        disabled={submitting || !saveToHistory}
                        className="mt-1 size-4 shrink-0 rounded border-line-strong accent-brand-700"
                      />
                      <span>
                        Generate AI explanation via Llama (sends only derived aggregate metrics, never raw EEG or personal identifiers).
                      </span>
                    </label>
                  </div>
                ) : null}

                {processingStage ? (
                  <Alert tone="info" title="Processing EEG workflow">
                    {processingStage}
                  </Alert>
                ) : null}

                <div className="flex flex-wrap items-center gap-2.5">
                  <Button type="submit" disabled={submitting || !apiBaseUrl || serviceState !== "ready"}>
                    {submitting ? (
                      <LoaderCircle aria-hidden="true" className="size-4 animate-spin" />
                    ) : (
                      <BrainCircuit aria-hidden="true" className="size-4" />
                    )}
                    {submitting ? "Analyzing recordings..." : "Analyze recordings"}
                  </Button>
                  <ButtonLink href="/participant" variant="outline">
                    Cancel
                  </ButtonLink>
                </div>
              </div>
              <p aria-live="polite" className="sr-only">
                {submitting ? "Analyzing the uploaded recordings." : ""}
              </p>
            </form>
          </CardContent>
        </Card>

        <div ref={resultRef} tabIndex={-1} role="region" aria-label="EEG analysis results" className="min-w-0 space-y-4 scroll-mt-20">
          {result ? (() => {
            const activeAnalysisId =
              result.status === "unscored" ? result.analysisId : result.prediction.analysisId;
            const activeReportStatus =
              result.status === "unscored" ? result.reportStatus : result.prediction.reportStatus;
            const activeExplanation =
              result.status === "unscored" ? result.explanation : result.prediction.explanation;
            const canDownloadSaved = Boolean(activeAnalysisId && eegBackend.subjectId && apiBaseUrl && user);

            const handleDownloadReport = () => {
              if (!activeAnalysisId || !eegBackend.subjectId || !apiBaseUrl || !user) return;
              setDownloadingPdf(true);
              setPdfError(null);
              const client = createBackendClient({
                baseUrl: apiBaseUrl,
                getIdToken: (force) => user.getIdToken(force),
              });
              void client
                .downloadEegReportPdf(eegBackend.subjectId, activeAnalysisId)
                .then((blob) => {
                  const url = URL.createObjectURL(blob);
                  const link = document.createElement("a");
                  link.href = url;
                  link.download = `attune-eeg-${activeAnalysisId.slice(0, 8)}.pdf`;
                  document.body.append(link);
                  link.click();
                  link.remove();
                  URL.revokeObjectURL(url);
                })
                .catch((err) =>
                  setPdfError(
                    err instanceof Error
                      ? err.message
                      : "Could not download PDF report. You can retry without re-uploading.",
                  ),
                )
                .finally(() => setDownloadingPdf(false));
            };

            const handleRetryReport = () => {
              if (!activeAnalysisId || !eegBackend.subjectId || !apiBaseUrl || !user) return;
              setRetryingPdf(true);
              setPdfError(null);
              const client = createBackendClient({
                baseUrl: apiBaseUrl,
                getIdToken: (force) => user.getIdToken(force),
              });
              void client
                .regenerateEegReport(eegBackend.subjectId, activeAnalysisId)
                .then((res) => {
                  setResult((prev) => {
                    if (!prev) return prev;
                    if (prev.status === "unscored") {
                      return {
                        ...prev,
                        reportId: res.report_id ?? prev.reportId,
                        reportStatus: res.report_status ?? "ready",
                        reportError: null,
                      };
                    }
                    return {
                      ...prev,
                      prediction: {
                        ...prev.prediction,
                        reportId: res.report_id ?? prev.prediction.reportId,
                        reportStatus: res.report_status ?? "ready",
                        reportError: null,
                      },
                    };
                  });
                })
                .catch((err) =>
                  setPdfError(
                    err instanceof Error ? err.message : "Could not regenerate the PDF report.",
                  ),
                )
                .finally(() => setRetryingPdf(false));
            };

            const reportBanner = canDownloadSaved ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand-200 bg-brand-50/40 p-4">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge tone="success">Analysis completed</Badge>
                    <Badge tone="outline">
                      {activeExplanation?.provider === "llama"
                        ? "Llama explanation ready"
                        : "Deterministic explanation ready"}
                    </Badge>
                    <Badge
                      tone={
                        activeReportStatus === "failed"
                          ? "warning"
                          : activeReportStatus === "pending"
                            ? "outline"
                            : "brand"
                      }
                    >
                      {activeReportStatus === "failed"
                        ? "Report failed"
                        : activeReportStatus === "pending"
                          ? "Generating report…"
                          : "Report ready"}
                    </Badge>
                    <Badge tone="neutral">Saved to Session History</Badge>
                  </div>
                  <p className="font-mono text-xs text-ink-subtle">
                    Session ID: {activeAnalysisId}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {activeReportStatus === "failed" ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={retryingPdf}
                      onClick={handleRetryReport}
                    >
                      {retryingPdf ? "Retrying report…" : "Retry Report Generation"}
                    </Button>
                  ) : null}
                  <Button
                    size="sm"
                    disabled={downloadingPdf || retryingPdf}
                    onClick={handleDownloadReport}
                  >
                    {downloadingPdf ? "Preparing PDF…" : "Download Full Report"}
                  </Button>
                  <ButtonLink href="/participant/sessions" variant="outline" size="sm">
                    Open Session History
                  </ButtonLink>
                </div>
                {pdfError ? (
                  <Alert tone="danger" title="PDF report action failed" className="w-full">
                    {pdfError}
                  </Alert>
                ) : null}
              </div>
            ) : null;

            return (
              <>
                {saveNotice ? (
                  <Alert tone="warning" title="Session not saved to Firestore">
                    {saveNotice}
                  </Alert>
                ) : null}
                {result.status === "unscored" ? (
                  <>
                    <UnscoredResult result={result} />
                    {reportBanner}
                  </>
                ) : (
                  <div className="min-w-0 space-y-4">
                    {/* 1. ADHD or Control prediction + 4. Biomarker highlights */}
                    <PredictionResult result={result.prediction} />

                    {/* Top Download Full Report & Backend Status */}
                    {reportBanner}

                    {/* 2. Simple explanation & 3. Key findings */}
                    {result.prediction.explanation ? (
                      <Card>
                        <CardHeader>
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <CardTitle>AI Explanation &amp; Key Findings</CardTitle>
                            <Badge tone={result.prediction.explanation.provider === "llama" ? "brand" : "outline"}>
                              {result.prediction.explanation.provider === "llama"
                                ? `Llama · ${result.prediction.explanation.model ?? "LLM"}`
                                : `Deterministic fallback${
                                    result.prediction.explanation.provider_detail
                                      ? ` (${result.prediction.explanation.provider_detail})`
                                      : ""
                                  }`}
                            </Badge>
                          </div>
                          <CardDescription>
                            {result.prediction.explanation.disclaimer ??
                              "Research description of recorded brain-signal features; not a diagnosis."}
                          </CardDescription>
                        </CardHeader>
                        <CardContent className="space-y-3 text-sm">
                          {result.prediction.explanation.simple ? (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                                Simple explanation
                              </p>
                              <p className="mt-1 leading-6 text-ink">{result.prediction.explanation.simple}</p>
                            </div>
                          ) : null}
                          {result.prediction.explanation.what_eeg_showed ? (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                                What the EEG showed
                              </p>
                              <p className="mt-1 leading-6 text-ink-muted">
                                {result.prediction.explanation.what_eeg_showed}
                              </p>
                            </div>
                          ) : null}
                          {result.prediction.explanation.understanding_prediction ? (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                                Understanding the prediction
                              </p>
                              <p className="mt-1 leading-6 text-ink-muted">
                                {result.prediction.explanation.understanding_prediction}
                              </p>
                            </div>
                          ) : null}
                          {result.prediction.explanation.key_findings?.length ? (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                                Key findings
                              </p>
                              <ul className="mt-1 list-disc space-y-1 pl-5 text-ink-muted">
                                {result.prediction.explanation.key_findings.map((item) => (
                                  <li key={item}>{item}</li>
                                ))}
                              </ul>
                            </div>
                          ) : null}
                        </CardContent>
                      </Card>
                    ) : null}

                    {/* 5 & 6. EEG visualizations, frequency & connectivity analysis */}
                    {result.prediction.visualizations.length ? (
                      <EegAnalysisPlots values={result.prediction.visualizations} />
                    ) : result.prediction.signalPreview ? (
                      <EegSignalPlot preview={result.prediction.signalPreview} />
                    ) : (
                      <p className="text-sm text-ink-muted">
                        Signal samples are not stored with saved summaries. Analyze the recording again to generate a waveform preview.
                      </p>
                    )}

                    {/* 7. Technical interpretation & limitations */}
                    {result.prediction.explanation?.technical || result.prediction.explanation?.limitations?.length ? (
                      <Card>
                        <CardHeader>
                          <CardTitle>Technical Interpretation &amp; Limitations</CardTitle>
                        </CardHeader>
                        <CardContent className="space-y-3 text-sm leading-6 text-ink-muted">
                          {result.prediction.explanation?.technical ? (
                            <p>{result.prediction.explanation.technical}</p>
                          ) : null}
                          {result.prediction.explanation?.limitations?.length ? (
                            <ul className="list-disc space-y-1 pl-5 text-xs text-ink-subtle">
                              {result.prediction.explanation.limitations.map((lim) => (
                                <li key={lim}>{lim}</li>
                              ))}
                            </ul>
                          ) : null}
                        </CardContent>
                      </Card>
                    ) : null}

                    {/* 8. Channel harmonization & preprocessing details (collapsible) */}
                    {readRecordingReports(result.prediction.analysis).length > 0 ? (
                      <Card className="p-4">
                        <details>
                          <summary className="cursor-pointer text-sm font-semibold text-ink">
                            Channel harmonization &amp; preprocessing details
                          </summary>
                          <div className="mt-3 space-y-3">
                            {readRecordingReports(result.prediction.analysis).map((report) => (
                              <HarmonizationReport key={report.condition} report={report} />
                            ))}
                          </div>
                        </details>
                      </Card>
                    ) : null}

                    {/* 9. Bottom Report Download Section */}
                    {reportBanner}
                  </div>
                )}
              </>
            );
          })() : (
            <Card>
              <CardHeader>
                <CardTitle>What the result includes</CardTitle>
                <CardDescription>
                  Each usable recording includes a channel report and signal plots.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                {[
                  {
                    icon: BrainCircuit,
                    title: "Electrode coverage",
                    detail:
                      "Review measured and reconstructed electrodes, sampling rate and rejected windows.",
                  },
                  {
                    icon: Activity,
                    title: "Full biomarker breakdown",
                    detail:
                      "Band power, gradients, ratios and connectivity. Paired recordings also include theta and alpha reactivity.",
                  },
                  {
                    icon: ShieldCheck,
                    title: "Transient processing",
                    detail:
                      "Recordings are processed transiently and are not retained or saved to your account.",
                  },
                ].map((item) => (
                  <div key={item.title} className="flex gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                      <item.icon aria-hidden="true" className="size-4" />
                    </span>
                    <div>
                      <p className="text-sm font-medium text-ink">{item.title}</p>
                      <p className="mt-0.5 text-xs leading-5 text-ink-subtle">
                        {item.detail}
                      </p>
                    </div>
                  </div>
                ))}
                <Alert tone="info" title="Before you upload">
                  Upload a required Eyes Closed recording and, if available, an
                  Eyes Open recording with named 10-20 channels. Files that
                  cannot be mapped to EEG return an Unscored reason instead of a
                  prediction.
                </Alert>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
