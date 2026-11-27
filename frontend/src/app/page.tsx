import {
  Activity,
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  FileText,
  Lock,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  UploadCloud,
} from "lucide-react";
import { SiteFooter } from "@/components/layout/site-footer";
import { SiteHeader } from "@/components/layout/site-header";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const capabilities = [
  {
    icon: UploadCloud,
    title: "Resting-state EEG analysis",
    description:
      "Upload Eyes Closed and optional Eyes Open recordings in EDF, BDF, GDF, FIF, SET, or MAT format with automatic 26-electrode 10-20 harmonization.",
  },
  {
    icon: BrainCircuit,
    title: "11 cognitive assessments",
    description:
      "Complete standardized attention, inhibition, working memory, planning, and timing tasks with trial-level scoring and longitudinal progress views.",
  },
  {
    icon: FileText,
    title: "AI explanations & PDF reports",
    description:
      "Review consent-gated Llama plain-language and technical summaries alongside downloadable blue-and-white PDF reports with PSD, topomap, and PLV charts.",
  },
  {
    icon: TrendingUp,
    title: "Session history & comparison",
    description:
      "Access saved EEG sessions across devices via Firebase Authentication and Firestore, compare spectral profiles, and retry or export reports anytime.",
  },
];

const pipelineSteps = [
  {
    step: "01",
    title: "Upload & harmonize",
    detail:
      "Recordings are validated, bandpass-filtered (1-45 Hz), resampled to 250 Hz, and aligned by channel name to the 26-electrode TDBRAIN montage.",
  },
  {
    step: "02",
    title: "Extract & classify",
    detail:
      "4-second quality-checked windows produce spectral band power, PLV connectivity, and 24 neurophysiological biomarkers for RG-AGTL + XGBoost inference.",
  },
  {
    step: "03",
    title: "Explain & generate PDF",
    detail:
      "With your consent, Llama summarizes the derived metrics into everyday language and technical notes, then compiles a multi-page PDF report.",
  },
  {
    step: "04",
    title: "Persist & control data",
    detail:
      "Compact summaries are saved to your private Session History while raw EEG files are discarded immediately after processing.",
  },
];

const cognitiveTasks = [
  "Continuous Performance (CPT)",
  "Go / No-Go",
  "N-Back Working Memory",
  "Stop-Signal",
  "Stroop Color-Word",
  "Task Switching",
  "Visual Search",
  "Planning Puzzle",
  "Visual Sequence",
  "Time Perception",
  "Multiple Object Tracking",
];

const eegFeatures = [
  "Relative power across Delta, Theta, Alpha, Beta & Gamma bands",
  "Frontal Theta/Beta & Theta/Alpha ratios",
  "Frontal-posterior spectral gradients",
  "Inter-hemispheric & frontal-posterior PLV connectivity",
  "Eyes-Closed vs. Eyes-Open alpha & theta reactivity",
  "Scalp topographic maps & Welch PSD curves",
];

export default function HomePage() {
  return (
    <>
      <SiteHeader />
      <main className="mx-auto max-w-7xl px-6 py-14 sm:py-20">
        {/* Hero */}
        <section
          id="platform"
          className="grid items-center gap-10 lg:grid-cols-[1.15fr_0.85fr]"
        >
          <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="brand" dot>
                ADHD Research &amp; Neurocognitive Platform
              </Badge>
              <Badge tone="outline">Non-diagnostic research prototype</Badge>
            </div>

            <h1 className="text-4xl font-semibold leading-[1.12] tracking-tight text-ink sm:text-5xl lg:text-[3.25rem]">
              Resting-state EEG analysis &amp; cognitive tracking in one private workspace.
            </h1>

            <p className="max-w-2xl text-lg leading-8 text-ink-muted">
              Attune brings together 26-channel harmonized EEG spectral and connectivity
              modeling, eleven interactive executive-function tasks, AI-assisted plain-language
              explanations, and structured PDF research reports.
            </p>

            <div className="flex flex-wrap items-center gap-3">
              <ButtonLink href="/login">
                Sign in to workspace
                <ArrowRight aria-hidden="true" className="size-4" />
              </ButtonLink>
              <ButtonLink href="/register" variant="outline">
                Create research account
              </ButtonLink>
              <a
                href="#workflow"
                className="px-3 py-2 text-sm font-medium text-brand-700 hover:underline"
              >
                How Attune works
              </a>
            </div>

            <dl className="grid grid-cols-3 gap-4 border-t border-line pt-6">
              <div>
                <dt className="text-xs text-ink-subtle">Montage target</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-ink">26-ch 10-20</dd>
              </div>
              <div>
                <dt className="text-xs text-ink-subtle">Cognitive battery</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-ink">11 tasks</dd>
              </div>
              <div>
                <dt className="text-xs text-ink-subtle">Raw EEG retention</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-brand-700">Zero</dd>
              </div>
            </dl>
          </div>

          {/* Architecture summary card */}
          <Card className="border-brand-200 bg-gradient-to-b from-brand-50/60 to-surface shadow-sm">
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-base">Attune Analysis Pipeline</CardTitle>
                <Badge tone="brand">RG-AGTL + XGBoost</Badge>
              </div>
              <CardDescription>
                End-to-end processing from raw EEG upload to saved session history and PDF report.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {[
                {
                  icon: UploadCloud,
                  label: "1. Channel Harmonization",
                  meta: "EDF / BDF / FIF / SET / MAT → 26 electrodes",
                },
                {
                  icon: Activity,
                  label: "2. Spectral & PLV Extraction",
                  meta: "5 frequency bands, 24 biomarkers & topomaps",
                },
                {
                  icon: Sparkles,
                  label: "3. Llama AI Explanation",
                  meta: "Consent-gated plain-language & researcher notes",
                },
                {
                  icon: FileText,
                  label: "4. Automated PDF & History",
                  meta: "Stored in private Firestore & downloadable anytime",
                },
              ].map((row) => (
                <div
                  key={row.label}
                  className="flex items-start gap-3 rounded-xl border border-line bg-surface p-3.5"
                >
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                    <row.icon aria-hidden="true" className="size-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-ink">{row.label}</p>
                    <p className="mt-0.5 text-xs text-ink-muted">{row.meta}</p>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </section>

        {/* Core Capabilities */}
        <section className="mt-20 space-y-6">
          <div className="max-w-2xl space-y-2">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-brand-700">
              Platform Capabilities
            </p>
            <h2 className="text-2xl font-semibold text-ink sm:text-3xl">
              Built for transparent EEG &amp; behavioral research
            </h2>
            <p className="text-sm leading-6 text-ink-muted">
              Every score, chart, and explanation traces directly back to measured signal windows
              and completed cognitive trials.
            </p>
          </div>

          <div className="grid gap-5 sm:grid-cols-2">
            {capabilities.map(({ icon: Icon, title, description }) => (
              <Card key={title} className="transition-colors hover:border-brand-300">
                <CardHeader>
                  <span className="flex size-10 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                    <Icon aria-hidden="true" className="size-5" />
                  </span>
                  <CardTitle className="pt-2 text-lg">{title}</CardTitle>
                </CardHeader>
                <CardContent>
                  <p className="text-sm leading-6 text-ink-muted">{description}</p>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>

        {/* Workflow */}
        <section id="workflow" className="mt-20 space-y-6">
          <div className="max-w-2xl space-y-2">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-brand-700">
              Workflow
            </p>
            <h2 className="text-2xl font-semibold text-ink sm:text-3xl">
              From recording upload to downloadable report
            </h2>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {pipelineSteps.map((item) => (
              <div
                key={item.step}
                className="rounded-xl border border-line bg-surface p-5 space-y-2"
              >
                <span className="font-mono text-xs font-semibold text-brand-700">
                  STEP {item.step}
                </span>
                <h3 className="text-base font-semibold text-ink">{item.title}</h3>
                <p className="text-xs leading-5 text-ink-muted">{item.detail}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Biomarkers & Cognitive Tasks */}
        <section id="architecture" className="mt-20 grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>EEG Biomarkers &amp; Signal Metrics</CardTitle>
              <CardDescription>
                Computed across quality-screened 4-second windows after 10-20 montage harmonization.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="space-y-2.5 text-sm text-ink-muted">
                {eegFeatures.map((item) => (
                  <li key={item} className="flex items-start gap-2.5">
                    <CheckCircle2
                      aria-hidden="true"
                      className="mt-0.5 size-4 shrink-0 text-brand-700"
                    />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>11 Interactive Cognitive Tasks</CardTitle>
              <CardDescription>
                Measure attention, inhibitory control, working memory, and cognitive flexibility.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-2">
                {cognitiveTasks.map((task) => (
                  <Badge key={task} tone="outline">
                    {task}
                  </Badge>
                ))}
              </div>
              <p className="mt-4 text-xs leading-5 text-ink-subtle">
                Optional on-device webcam attention monitoring runs locally in your browser; raw
                video frames never leave your device.
              </p>
            </CardContent>
          </Card>
        </section>

        {/* Privacy & Research Transparency */}
        <section
          id="research-transparency"
          className="mt-20 rounded-2xl border border-brand-200 bg-brand-50/40 p-6 sm:p-8"
        >
          <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
            <div className="max-w-3xl space-y-3">
              <div className="flex items-center gap-2 text-brand-800">
                <ShieldCheck aria-hidden="true" className="size-5" />
                <h2 className="text-xl font-semibold">
                  Privacy-first architecture &amp; clinical boundaries
                </h2>
              </div>
              <p className="text-sm leading-6 text-ink-muted">
                Attune stores only your explicit, consent-gated aggregate summaries, derived EEG
                metrics, and PDF reports. Raw EEG files and webcam frames are processed transiently
                and never retained, and you can export or erase your data at any time.
              </p>
              <p className="flex items-center gap-2 text-xs font-medium text-ink">
                <Lock aria-hidden="true" className="size-3.5 text-brand-700" />
                Research outputs and classifier scores are not a medical diagnosis and must not
                replace evaluation by a qualified clinician.
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-3">
              <ButtonLink href="/login">Open workspace</ButtonLink>
              <ButtonLink href="/register" variant="outline">
                Create account
              </ButtonLink>
            </div>
          </div>
        </section>
      </main>
      <SiteFooter />
    </>
  );
}
