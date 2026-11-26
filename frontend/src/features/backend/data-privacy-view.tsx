"use client";

import { ArrowLeft, Download, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useState } from "react";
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
import { Input, Label } from "@/components/ui/input";
import { useBackendSync, useOptionalBackendSync } from "@/features/backend/backend-sync-provider";
import { useFirebaseAuth } from "@/features/auth/firebase-auth-provider";
import { CloudSyncSettings } from "@/features/firebase/cloud-sync-settings";
import { ResearchConsentCard } from "@/features/backend/research-consent-card";
import { ACCOUNT_DELETION_CONFIRMATION_PHRASE, ERASURE_CONFIRMATION_PHRASE, type AccessLogEntry } from "@/lib/backend/audit";
import type { DataErasureResult } from "@/lib/backend/types";
import { formatDateTime } from "@/lib/utils";

function triggerDownload(filename: string, json: string) {
  const url = URL.createObjectURL(new Blob([json], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function ExportCard() {
  const { exportData, subjectId, status } = useBackendSync();
  const [busyScope, setBusyScope] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function handleExport(scope: "all" | "activities" | "eeg" | "reports") {
    setBusyScope(scope);
    setError(null);
    setDone(null);

    try {
      const { filename, json } = await exportData(scope);
      triggerDownload(filename, json);
      setDone(filename);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The export could not be created.");
    } finally {
      setBusyScope(null);
    }
  }

  const disabled = busyScope !== null || !subjectId || status !== "ready";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Download my data</CardTitle>
        <CardDescription>
          Export all personal research records or download a specific category (EEG analyses,
          cognitive activities, or reports). Raw EEG files and webcam video are never retained.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            onClick={() => void handleExport("all")}
            disabled={disabled}
          >
            <Download aria-hidden="true" className="size-4" />
            {busyScope === "all" ? "Preparing…" : "All personal data (JSON)"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleExport("eeg")}
            disabled={disabled}
          >
            {busyScope === "eeg" ? "Preparing…" : "EEG history"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleExport("activities")}
            disabled={disabled}
          >
            {busyScope === "activities" ? "Preparing…" : "Activity history"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleExport("reports")}
            disabled={disabled}
          >
            {busyScope === "reports" ? "Preparing…" : "Reports"}
          </Button>
        </div>
        {!subjectId && status === "ready" ? (
          <p className="text-xs text-ink-subtle">
            Nothing is stored for you yet. A record is created only when you first grant research
            consent.
          </p>
        ) : null}
        {done ? (
          <p role="status" className="text-xs text-ink-subtle">
            Downloaded {done}. The export itself is recorded in your access log.
          </p>
        ) : null}
        {error ? (
          <Alert tone="danger" title="Export failed">
            {error}
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

function AccessLogCard() {
  const { loadAccessLog, subjectId, status } = useBackendSync();
  const [entries, setEntries] = useState<AccessLogEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      setEntries(await loadAccessLog());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The access log could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [loadAccessLog]);

  useEffect(() => {
    if (status === "ready" && subjectId) {
      // Fetching remote data when the page opens is the purpose of this effect.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      void load();
    }
  }, [load, status, subjectId]);

  const foreign = entries?.filter((entry) => entry.attention) ?? [];

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Access log</CardTitle>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void load()}
            disabled={loading || !subjectId}
          >
            <RefreshCw aria-hidden="true" className="size-3.5" />
            Refresh
          </Button>
        </div>
        <CardDescription>
          Recorded actions about your data: consent changes, views, exports and erasure. Other
          accounts are shown only as &ldquo;another account&rdquo;.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {!subjectId && status === "ready" ? (
          <p className="text-sm text-ink-muted">No activity is recorded until you grant consent.</p>
        ) : null}
        {loading && !entries ? (
          <p role="status" className="text-xs text-ink-subtle">
            Loading the access log…
          </p>
        ) : null}
        {error ? (
          <Alert tone="danger" title="Access log unavailable">
            {error}
          </Alert>
        ) : null}
        {foreign.length > 0 ? (
          <Alert tone="warning" title="Another account tried to reach this record">
            {foreign.length} recorded event{foreign.length === 1 ? "" : "s"} below{" "}
            {foreign.length === 1 ? "was" : "were"} not made by your account. These attempts were
            refused unless the entry says otherwise.
          </Alert>
        ) : null}
        <ul className="space-y-1.5">
          {entries?.map((entry) => (
            <li
              key={entry.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-xs text-ink-muted"
            >
              <span className="font-medium text-ink">{entry.label}</span>
              <span className="flex items-center gap-2">
                <Badge tone={entry.byYou ? "outline" : "warning"}>
                  {entry.byYou ? "You" : "Another account"}
                </Badge>
                <span className="font-mono text-ink-subtle">
                  {entry.at ? `${formatDateTime(entry.at)} UTC` : "—"}
                </span>
              </span>
            </li>
          ))}
        </ul>
        {entries && entries.length === 0 ? (
          <p className="text-sm text-ink-muted">No events recorded.</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ErasureCard() {
  const { eraseData, subjectId, status } = useBackendSync();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<DataErasureResult | null>(null);
  const inputId = useId();
  const confirmed = typed === ERASURE_CONFIRMATION_PHRASE;

  async function handleErase() {
    if (!confirmed) return;

    setBusy(true);
    setError(null);

    try {
      setResult(await eraseData());
      setTyped("");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The data could not be erased.");
    } finally {
      setBusy(false);
    }
  }

  const deletedTotal = result
    ? Object.values(result.deletedDocumentCounts).reduce((total, count) => total + count, 0)
    : 0;

  return (
    <Card className="border-danger/40">
      <CardHeader>
        <CardTitle>Erase my research data</CardTitle>
        <CardDescription>
          Permanently deletes the sessions, trial events, check-ins, summaries, Digital Twin versions
          and reports the research backend holds for you, and withdraws your research consent first so
          nothing new is saved. This cannot be undone — download your data first if you want a copy.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-ink-muted">
          <li>
            <span className="font-medium text-ink">Kept:</span> your account, a record that consent was
            given and withdrawn, and the access log (no content).
          </li>
          <li>
            <span className="font-medium text-ink">Not affected:</span> older summaries saved directly
            to your Firebase account, and runs shown in this browser tab until you reload.
          </li>
          <li>You can grant consent again later and start fresh.</li>
        </ul>

        <div className="space-y-2">
          <Label htmlFor={inputId}>
            Type <span className="font-mono">{ERASURE_CONFIRMATION_PHRASE}</span> to confirm
          </Label>
          <Input
            id={inputId}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
            spellCheck={false}
            disabled={busy || !subjectId}
            aria-invalid={typed.length > 0 && !confirmed}
          />
        </div>

        <Button
          variant="danger"
          onClick={() => void handleErase()}
          disabled={!confirmed || busy || !subjectId || status !== "ready"}
        >
          <Trash2 aria-hidden="true" className="size-4" />
          {busy ? "Erasing…" : "Permanently erase my research data"}
        </Button>

        {!subjectId && status === "ready" ? (
          <p className="text-xs text-ink-subtle">Nothing is stored for you yet, so there is nothing to erase.</p>
        ) : null}

        {error ? (
          <Alert tone="danger" title="Erasure did not complete">
            {error} It is safe to try again; nothing is repeated twice.
          </Alert>
        ) : null}

        {result ? (
          <Alert tone="success" title="Your research data was erased">
            {deletedTotal} stored record{deletedTotal === 1 ? "" : "s"} deleted
            {result.withdrawnConsentCount > 0 ? " and your research consent was withdrawn" : ""} on{" "}
            {formatDateTime(result.erasedAt)} UTC. The access log shows this action.
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

function AccountDeletionCard() {
  const { deleteAccount, subjectId, status } = useBackendSync();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const inputId = useId();
  const confirmed = typed === ACCOUNT_DELETION_CONFIRMATION_PHRASE;

  async function handleDelete() {
    if (!confirmed) return;
    setBusy(true);
    setError(null);
    try {
      await deleteAccount();
      setDone(true);
      setTyped("");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Account deletion could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="border-danger/40">
      <CardHeader>
        <CardTitle>Delete account &amp; associated data</CardTitle>
        <CardDescription>
          Permanently erases all research data, removes your participant subject record, revokes
          caregiver sharing links, and deletes your Firebase login.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor={inputId}>
            Type <span className="font-mono">{ACCOUNT_DELETION_CONFIRMATION_PHRASE}</span> to confirm
          </Label>
          <Input
            id={inputId}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
            spellCheck={false}
            disabled={busy || !subjectId}
            aria-invalid={typed.length > 0 && !confirmed}
          />
        </div>
        <Button
          variant="danger"
          onClick={() => void handleDelete()}
          disabled={!confirmed || busy || !subjectId || status !== "ready"}
        >
          <Trash2 aria-hidden="true" className="size-4" />
          {busy ? "Deleting account…" : "Delete my account"}
        </Button>
        {error ? (
          <Alert tone="danger" title="Account deletion failed">
            {error}
          </Alert>
        ) : null}
        {done ? (
          <Alert tone="success" title="Account deleted">
            Your research records and account have been deleted.
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

export function DataPrivacyView() {
  const sync = useOptionalBackendSync();
  if (!sync) return <DirectDataPrivacyView />;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Participant workspace"
        title="Data & privacy"
        description="See, download or erase what the research backend stores about you, and control research consent. These controls apply to data saved with your consent; they do not cover other accounts' data."
        meta={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="brand" dot>
              Research backend
            </Badge>
            <Badge tone={sync.consent.status === "granted" ? "success" : "outline"}>
              {sync.consent.status === "granted" ? "Consent granted" : "No active consent"}
            </Badge>
          </div>
        }
        actions={
          <ButtonLink href="/participant" variant="outline">
            <ArrowLeft aria-hidden="true" className="size-4" />
            Account overview
          </ButtonLink>
        }
      />

      {sync.status === "error" ? (
        <Alert tone="danger" title="The research backend could not be reached">
          {sync.loadError}{" "}
          <button
            type="button"
            onClick={() => void sync.refresh()}
            className="font-medium underline underline-offset-2"
          >
            Try again
          </button>
        </Alert>
      ) : null}

      <ResearchConsentCard />

      <Card>
        <CardHeader>
          <CardTitle>What Attune collects &amp; retention</CardTitle>
          <CardDescription>
            Summary of stored categories, consent boundaries, and what never leaves your browser.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div className="rounded-lg border border-line p-3">
              <dt className="font-medium text-ink">Cognitive activities</dt>
              <dd className="mt-1 text-xs text-ink-muted">
                Trial responses, reaction times, and derived metrics saved with research consent.
              </dd>
            </div>
            <div className="rounded-lg border border-line p-3">
              <dt className="font-medium text-ink">EEG analyses &amp; PDF reports</dt>
              <dd className="mt-1 text-xs text-ink-muted">
                Derived band power, channel coverage, explanations, and PDFs. Raw EEG files are never retained.
              </dd>
            </div>
            <div className="rounded-lg border border-line p-3">
              <dt className="font-medium text-ink">Webcam focus tracking</dt>
              <dd className="mt-1 text-xs text-ink-muted">
                Processed locally in your browser. Raw video and audio are never recorded or uploaded.
              </dd>
            </div>
            <div className="rounded-lg border border-line p-3">
              <dt className="font-medium text-ink">External AI explanations</dt>
              <dd className="mt-1 text-xs text-ink-muted">
                Only aggregate EEG metrics (never names, emails, or raw samples) are sent if AI consent is granted.
              </dd>
            </div>
          </dl>
        </CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <ExportCard />
        <AccessLogCard />
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <ErasureCard />
        <AccountDeletionCard />
      </div>
    </div>
  );
}

/** Select controls from the mounted provider, rather than an API URL setting. */
function DirectDataPrivacyView() {
  const { account, user } = useFirebaseAuth();
  const firebase = Boolean(user && account);
  return <div className="space-y-6">
    <PageHeader eyebrow="Participant workspace" title="Data & privacy"
      description={firebase ? "Manage saving to your own Firebase account and understand what is stored." : "Sign in to review your data settings."}
      actions={<ButtonLink href="/participant" variant="outline">Account overview</ButtonLink>} />
    <Card><CardHeader><CardTitle>{firebase ? "Your Firebase account data" : "Account required"}</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm leading-6 text-ink-muted">{firebase
          ? "With cloud saving enabled, trial and scored activity summaries save directly to your signed-in Firebase account. Activity history and progress read those results. Optional focus-monitor summaries and timestamps are included when monitoring was enabled. Raw webcam frames and raw trial events are not uploaded through this saving path."
          : "Sign in with your own account to view saved records and manage your saving preferences."}</p>
        <Alert tone="info" title="Research data controls are unavailable in this mode">
          Research consent, research export, erasure and access logs require a configured research backend.
          {firebase ? " Those controls do not manage activity summaries saved directly to Firebase. Turning cloud saving off stops future writes; it does not erase previously saved records." : " No research backend data is loaded or changed here."}
        </Alert>
      </CardContent>
    </Card>
    {firebase ? <CloudSyncSettings /> : null}
  </div>;
}
