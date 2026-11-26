"use client";

import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import {
  Bell,
  Camera,
  Eye,
  KeyRound,
  RotateCcw,
  Sliders,
  Sparkles,
  User,
  Volume2,
} from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldHint, Input, Label } from "@/components/ui/input";
import { useFirebaseAuth } from "@/features/auth/firebase-auth-provider";
import { useAttentionMonitor } from "@/features/attention/attention-monitor-provider";
import { CAMERA_CONSTRAINTS, getCameraConstraints } from "@/features/attention/attention-runtime";
import {
  DAY_LABELS,
  isValidTime,
  parseReminder,
  REMINDER_STORAGE_KEY,
  serializeReminder,
  type ReminderPreference,
} from "@/lib/preferences/reminders";
import {
  resetUserPreferences,
  updateUserPreferences,
  useUserPreferences,
  type AlertSoundPreset,
  type ThemePreference,
} from "@/lib/preferences/user-preferences";

const listeners = new Set<() => void>();

function readRaw(): string | null {
  try {
    return window.localStorage.getItem(REMINDER_STORAGE_KEY);
  } catch {
    return null;
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function ProfileAndSecurityCard() {
  const { providerMode, user, account, updateDisplayName, resetPassword } = useFirebaseAuth();
  const [name, setName] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const [resetNotice, setResetNotice] = useState<{ tone: "success" | "danger"; text: string } | null>(
    null,
  );
  const inputId = useId();

  const current = account?.profile.displayName ?? "";
  const value = name ?? current;

  if (providerMode !== "firebase" || !account) {
    return (
      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <User aria-hidden="true" className="size-4 text-brand-700" />
            <CardTitle>Account &amp; profile</CardTitle>
          </div>
          <CardDescription>Sign in to your account to edit your profile and security settings.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const trimmed = value.trim();
  const invalid = trimmed.length < 1 || trimmed.length > 120;

  async function save() {
    setBusy(true);
    setMessage(null);
    try {
      await updateDisplayName(trimmed);
      setName(null);
      setMessage({ tone: "success", text: "Your display name was updated." });
    } catch (caught) {
      setMessage({
        tone: "danger",
        text: caught instanceof Error ? caught.message : "Your name could not be updated.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function sendReset() {
    if (!user?.email) return;
    setResetBusy(true);
    setResetNotice(null);
    try {
      await resetPassword(user.email);
      setResetNotice({
        tone: "success",
        text: `Password reset instructions were sent to ${user.email}.`,
      });
    } catch (caught) {
      setResetNotice({
        tone: "danger",
        text: caught instanceof Error ? caught.message : "Could not send password reset email.",
      });
    } finally {
      setResetBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <User aria-hidden="true" className="size-4 text-brand-700" />
          <CardTitle>Account &amp; security</CardTitle>
        </div>
        <CardDescription>
          Manage your participant display name and account password recovery.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor={inputId}>Display name</Label>
            <Input
              id={inputId}
              value={value}
              maxLength={120}
              onChange={(event) => setName(event.target.value)}
              aria-invalid={invalid}
              disabled={busy}
              autoComplete="name"
            />
            <FieldHint>1 to 120 characters.</FieldHint>
          </div>
          <div className="space-y-2">
            <p className="text-sm font-medium text-ink">Account email</p>
            <p className="rounded-lg border border-line bg-surface-muted px-3 py-2 font-mono text-xs text-ink-muted">
              {user?.email ?? "No email on record"}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="outline">Role: {account.profile.role}</Badge>
              <Badge tone={user?.emailVerified ? "success" : "outline"}>
                {user?.emailVerified ? "Email verified" : "Unverified email"}
              </Badge>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={() => void save()} disabled={busy || invalid || trimmed === current}>
            {busy ? "Saving…" : "Save name"}
          </Button>
          {user?.email ? (
            <Button variant="outline" onClick={() => void sendReset()} disabled={resetBusy}>
              <KeyRound aria-hidden="true" className="size-4" />
              {resetBusy ? "Sending reset email…" : "Send password reset email"}
            </Button>
          ) : null}
        </div>

        {message ? (
          <Alert tone={message.tone} title={message.tone === "success" ? "Saved" : "Not saved"}>
            {message.text}
          </Alert>
        ) : null}
        {resetNotice ? (
          <Alert
            tone={resetNotice.tone}
            title={resetNotice.tone === "success" ? "Reset email sent" : "Reset failed"}
          >
            {resetNotice.text}
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

function AppearanceAndAccessibilityCard() {
  const prefs = useUserPreferences();

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sparkles aria-hidden="true" className="size-4 text-brand-700" />
            <CardTitle>Appearance &amp; accessibility</CardTitle>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => resetUserPreferences()}
            title="Restore default settings"
          >
            <RotateCcw aria-hidden="true" className="size-3.5" />
            Reset defaults
          </Button>
        </div>
        <CardDescription>
          Calm surface options and motion/contrast preferences saved on this device.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <p className="text-sm font-medium text-ink">Theme surface</p>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["light", "Calm Daylight"],
                ["warm", "Warm Paper"],
              ] as const satisfies readonly [ThemePreference, string][]
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={prefs.theme === id}
                onClick={() => updateUserPreferences({ theme: id })}
                className={`rounded-lg border px-3.5 py-2 text-sm transition-colors ${
                  prefs.theme === id
                    ? "border-brand-600 bg-brand-50 font-medium text-brand-800"
                    : "border-line text-ink-muted hover:bg-surface-muted"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-line p-3 text-sm">
            <input
              type="checkbox"
              checked={prefs.reducedMotion}
              onChange={(event) => updateUserPreferences({ reducedMotion: event.target.checked })}
              className="mt-0.5 size-4 accent-brand-700"
            />
            <span>
              <span className="block font-medium text-ink">Reduced motion</span>
              <span className="text-xs text-ink-subtle">
                Minimize transitions and visual alert pulse animations.
              </span>
            </span>
          </label>
          <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-line p-3 text-sm">
            <input
              type="checkbox"
              checked={prefs.highContrast}
              onChange={(event) => updateUserPreferences({ highContrast: event.target.checked })}
              className="mt-0.5 size-4 accent-brand-700"
            />
            <span>
              <span className="block font-medium text-ink">Higher border contrast</span>
              <span className="text-xs text-ink-subtle">
                Strengthen card borders and focus outlines across pages.
              </span>
            </span>
          </label>
        </div>
      </CardContent>
    </Card>
  );
}

function ActivityPreferencesCard() {
  const prefs = useUserPreferences();

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Sliders aria-hidden="true" className="size-4 text-brand-700" />
          <CardTitle>Activity &amp; break preferences</CardTitle>
        </div>
        <CardDescription>
          Default task mode, live feedback cues, and break intervals during cognitive sessions.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <p className="text-sm font-medium text-ink">Default run mode</p>
            <div className="flex gap-2">
              {(["scored", "practice"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={prefs.defaultActivityMode === mode}
                  onClick={() => updateUserPreferences({ defaultActivityMode: mode })}
                  className={`rounded-lg border px-3 py-1.5 text-sm capitalize transition-colors ${
                    prefs.defaultActivityMode === mode
                      ? "border-brand-600 bg-brand-50 font-medium text-brand-800"
                      : "border-line text-ink-muted hover:bg-surface-muted"
                  }`}
                >
                  {mode}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor="break-interval-select">Break reminder interval</Label>
            <select
              id="break-interval-select"
              value={prefs.breakReminderMinutes}
              onChange={(event) =>
                updateUserPreferences({ breakReminderMinutes: Number(event.target.value) })
              }
              className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
            >
              <option value={0}>Off</option>
              <option value={15}>Every 15 minutes</option>
              <option value={25}>Every 25 minutes</option>
              <option value={45}>Every 45 minutes</option>
            </select>
          </div>
        </div>

        <label className="flex cursor-pointer items-center gap-3 text-sm font-medium text-ink">
          <input
            type="checkbox"
            checked={prefs.showLiveFeedback}
            onChange={(event) => updateUserPreferences({ showLiveFeedback: event.target.checked })}
            className="size-4 accent-brand-700"
          />
          Show immediate trial feedback cues when supported by an activity
        </label>
      </CardContent>
    </Card>
  );
}

function DistractionAudioAndCameraCard() {
  const monitor = useAttentionMonitor();
  const prefs = useUserPreferences();
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [previewOn, setPreviewOn] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const permission = monitor.status.running
    ? "granted"
    : monitor.status.error
      ? monitor.status.permission
      : monitor.permission;

  useEffect(() => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) return;
    let active = true;
    const refreshDevices = async () => {
      try {
        const list = await navigator.mediaDevices.enumerateDevices();
        if (active) setDevices(list.filter((d) => d.kind === "videoinput"));
      } catch {
        // Ignore device enumeration errors before permission is granted.
      }
    };
    void refreshDevices();
    return () => {
      active = false;
    };
  }, [permission]);

  useEffect(() => {
    return () => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, []);

  async function togglePreview() {
    if (previewOn) {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      if (videoRef.current) videoRef.current.srcObject = null;
      setPreviewOn(false);
      setPreviewError(null);
      return;
    }
    setPreviewError(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setPreviewError("Camera preview is unavailable in this browser.");
      return;
    }
    try {
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia(
          getCameraConstraints(prefs.selectedCameraId),
        );
      } catch {
        stream = await navigator.mediaDevices.getUserMedia(CAMERA_CONSTRAINTS);
      }
      streamRef.current = stream;
      setPreviewOn(true);
      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play().catch(() => {});
        }
      });
    } catch (err) {
      setPreviewError(
        err instanceof Error ? err.message : "Could not open camera preview.",
      );
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Camera aria-hidden="true" className="size-4 text-brand-700" />
          <CardTitle>Focus tracking, camera &amp; distraction alerts</CardTitle>
        </div>
        <CardDescription>
          Configure optional on-device webcam focus tracking, camera selection, and gentle audio cues.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <label className="flex cursor-pointer items-center gap-3 text-sm font-medium text-ink">
          <input
            type="checkbox"
            className="size-4 accent-brand-700"
            checked={monitor.enabled || monitor.permission === "requesting"}
            onChange={(event) => void monitor.setEnabled(event.target.checked)}
          />
          Enable Real-Time Focus &amp; Eye-Blink Tracking
        </label>

        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
          <Badge tone={permission === "granted" ? "success" : permission === "denied" ? "danger" : "outline"}>
            Camera permission: {permission}
          </Badge>
          {permission === "denied" || permission === "no-camera" ? (
            <Button variant="outline" size="sm" onClick={() => void monitor.setEnabled(true)}>
              Retry camera permission
            </Button>
          ) : null}
        </div>

        <p className="text-xs leading-5 text-ink-muted">
          Frames stay strictly in your browser and are never recorded or uploaded. A 2.5-second
          neutral-face calibration runs when an activity begins.
        </p>

        {/* Camera selection & preview */}
        <div className="space-y-3 rounded-xl border border-line bg-surface-muted/40 p-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-[220px] flex-1 space-y-1.5">
              <Label htmlFor="camera-device-select">Camera device</Label>
              <select
                id="camera-device-select"
                value={prefs.selectedCameraId}
                onChange={(event) =>
                  updateUserPreferences({ selectedCameraId: event.target.value })
                }
                className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
              >
                <option value="">System default camera</option>
                {devices.map((device, idx) => (
                  <option key={device.deviceId} value={device.deviceId}>
                    {device.label || `Camera ${idx + 1}`}
                  </option>
                ))}
              </select>
            </div>
            <Button variant="outline" size="sm" onClick={() => void togglePreview()}>
              <Eye aria-hidden="true" className="size-4" />
              {previewOn ? "Stop preview" : "Preview camera"}
            </Button>
          </div>
          {previewOn ? (
            <div className="overflow-hidden rounded-lg border border-line bg-ink/5">
              <video
                ref={videoRef}
                muted
                playsInline
                className="max-h-48 w-full object-cover"
              />
            </div>
          ) : null}
          {previewError ? (
            <Alert tone="warning" title="Preview unavailable">
              {previewError}
            </Alert>
          ) : null}
        </div>

        {/* Distraction audio alert settings */}
        <div className="space-y-4 border-t border-line/70 pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Volume2 aria-hidden="true" className="size-4 text-brand-700" />
              <p className="text-sm font-medium text-ink">Distraction alert sound</p>
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-muted">
              <input
                type="checkbox"
                checked={prefs.alertMuted}
                onChange={(event) => updateUserPreferences({ alertMuted: event.target.checked })}
                className="size-4 accent-brand-700"
              />
              Mute alert audio
            </label>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1.5">
              <Label htmlFor="alert-sound-preset">Alert tone</Label>
              <select
                id="alert-sound-preset"
                value={prefs.alertSound}
                onChange={(event) =>
                  updateUserPreferences({ alertSound: event.target.value as AlertSoundPreset })
                }
                className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
              >
                <option value="chime">Gentle chime (two-tone)</option>
                <option value="pulse">Soft pulse</option>
                <option value="bell">Warm bell</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="alert-volume-range">
                Volume ({Math.round(prefs.alertVolume * 100)}%)
              </Label>
              <input
                id="alert-volume-range"
                type="range"
                min={0}
                max={100}
                step={5}
                value={Math.round(prefs.alertVolume * 100)}
                onChange={(event) =>
                  updateUserPreferences({ alertVolume: Number(event.target.value) / 100 })
                }
                className="mt-2 w-full accent-brand-700"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sustained-distraction-select">Trigger after</Label>
              <select
                id="sustained-distraction-select"
                value={prefs.sustainedDistractionSeconds}
                onChange={(event) =>
                  updateUserPreferences({
                    sustainedDistractionSeconds: Number(event.target.value),
                  })
                }
                className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
              >
                <option value={3}>3 seconds</option>
                <option value={4.5}>4.5 seconds (default)</option>
                <option value={6}>6 seconds</option>
                <option value={10}>10 seconds</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="alert-cooldown-select">Cooldown</Label>
              <select
                id="alert-cooldown-select"
                value={prefs.alertCooldownSeconds}
                onChange={(event) =>
                  updateUserPreferences({ alertCooldownSeconds: Number(event.target.value) })
                }
                className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
              >
                <option value={5}>5 seconds</option>
                <option value={10}>10 seconds (default)</option>
                <option value={20}>20 seconds</option>
                <option value={30}>30 seconds</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" size="sm" onClick={() => void monitor.testSound()}>
              <Volume2 aria-hidden="true" className="size-4" />
              Test alert sound
            </Button>
            {monitor.soundMessage ? (
              <p role="status" className="text-xs text-ink-muted">
                {monitor.soundMessage}
              </p>
            ) : null}
          </div>
        </div>

        {monitor.message || monitor.status.error ? (
          <Alert tone="warning" title="Camera status">
            {monitor.message ?? monitor.status.error}
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}

function RemindersAndNotificationsCard() {
  const raw = useSyncExternalStore(subscribe, readRaw, () => null);
  const preference = parseReminder(raw);
  const prefs = useUserPreferences();
  const timeId = useId();
  const [notice, setNotice] = useState<string | null>(null);
  const notificationsSupported = typeof Notification !== "undefined";
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(() =>
    typeof Notification === "undefined" ? "unsupported" : Notification.permission,
  );

  function update(next: ReminderPreference) {
    try {
      window.localStorage.setItem(REMINDER_STORAGE_KEY, serializeReminder(next));
      setNotice(null);
    } catch {
      setNotice("Your browser is blocking storage, so this reminder could not be saved on this device.");
    }
    listeners.forEach((listener) => listener());
  }

  function toggleDay(day: number) {
    const days = preference.days.includes(day)
      ? preference.days.filter((item) => item !== day)
      : [...preference.days, day].sort((a, b) => a - b);
    update({ ...preference, days });
  }

  async function allowNotifications() {
    if (!notificationsSupported) return;
    setPermission(await Notification.requestPermission());
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Bell aria-hidden="true" className="size-4 text-brand-700" />
          <CardTitle>Notifications &amp; practice reminders</CardTitle>
        </div>
        <CardDescription>
          Scheduled overview banners and optional browser notifications. Saved on this device only.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <label className="flex cursor-pointer items-center gap-3 text-sm font-medium text-ink">
          <input
            type="checkbox"
            checked={prefs.notificationsEnabled}
            onChange={(event) => updateUserPreferences({ notificationsEnabled: event.target.checked })}
            className="size-4 accent-brand-700"
          />
          Show in-app reminders and completion notices
        </label>

        <label className="flex cursor-pointer items-center gap-3 text-sm font-medium text-ink">
          <input
            type="checkbox"
            checked={preference.enabled}
            onChange={(event) => update({ ...preference, enabled: event.target.checked })}
            className="size-4 accent-brand-700"
          />
          Remind me to practise on selected days
        </label>

        <fieldset className="space-y-2" disabled={!preference.enabled}>
          <legend className="text-sm font-medium text-ink">Days</legend>
          <div className="flex flex-wrap gap-2">
            {DAY_LABELS.map((label, day) => (
              <label
                key={label}
                className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm has-[:checked]:border-brand-600 has-[:checked]:bg-brand-50 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-400"
              >
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={preference.days.includes(day)}
                  onChange={() => toggleDay(day)}
                />
                <span>{label}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="space-y-2">
          <Label htmlFor={timeId}>Time</Label>
          <Input
            id={timeId}
            type="time"
            value={preference.time}
            disabled={!preference.enabled}
            onChange={(event) => {
              if (isValidTime(event.target.value)) update({ ...preference, time: event.target.value });
            }}
            className="w-40"
          />
        </div>

        <div className="space-y-2 border-t border-line/70 pt-4">
          <p className="text-sm font-medium text-ink">Browser notifications (optional)</p>
          {permission === "unsupported" ? (
            <p className="text-sm text-ink-muted">This browser does not support notifications.</p>
          ) : permission === "granted" ? (
            <p className="text-sm text-ink-muted">
              Allowed. You will receive a notification when a reminder is due while the app is open.
            </p>
          ) : permission === "denied" ? (
            <p className="text-sm text-ink-muted">
              Blocked in this browser. The in-app banner still works; update site permissions if you want browser alerts.
            </p>
          ) : (
            <Button variant="outline" size="sm" onClick={() => void allowNotifications()}>
              Allow notifications
            </Button>
          )}
        </div>

        {notice ? <Alert tone="warning" title="Not saved">{notice}</Alert> : null}
      </CardContent>
    </Card>
  );
}

export function SettingsView() {
  return (
    <div className="space-y-6">
      <ProfileAndSecurityCard />
      <AppearanceAndAccessibilityCard />
      <ActivityPreferencesCard />
      <DistractionAudioAndCameraCard />
      <RemindersAndNotificationsCard />
    </div>
  );
}
