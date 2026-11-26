"use client";

import { useSyncExternalStore } from "react";

export type AlertSoundPreset = "chime" | "pulse" | "bell";
export type ThemePreference = "light" | "warm";

export interface UserPreferences {
  theme: ThemePreference;
  reducedMotion: boolean;
  highContrast: boolean;
  defaultActivityMode: "practice" | "scored";
  showLiveFeedback: boolean;
  alertVolume: number;
  alertSound: AlertSoundPreset;
  alertMuted: boolean;
  alertCooldownSeconds: number;
  sustainedDistractionSeconds: number;
  selectedCameraId: string;
  notificationsEnabled: boolean;
  breakReminderMinutes: number;
}

export const DEFAULT_USER_PREFERENCES: UserPreferences = {
  theme: "light",
  reducedMotion: false,
  highContrast: false,
  defaultActivityMode: "scored",
  showLiveFeedback: true,
  alertVolume: 0.7,
  alertSound: "chime",
  alertMuted: false,
  alertCooldownSeconds: 10,
  sustainedDistractionSeconds: 4.5,
  selectedCameraId: "",
  notificationsEnabled: true,
  breakReminderMinutes: 25,
};

const STORAGE_KEY = "attune:user-preferences:v1";
const listeners = new Set<() => void>();
let cached: UserPreferences = DEFAULT_USER_PREFERENCES;
let hydrated = false;

function clamp(value: number, min: number, max: number, fallback: number): number {
  return Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback;
}

function sanitize(raw: unknown): UserPreferences {
  if (!raw || typeof raw !== "object") return DEFAULT_USER_PREFERENCES;
  const r = raw as Record<string, unknown>;
  return {
    theme: r.theme === "warm" ? "warm" : "light",
    reducedMotion: Boolean(r.reducedMotion),
    highContrast: Boolean(r.highContrast),
    defaultActivityMode: r.defaultActivityMode === "practice" ? "practice" : "scored",
    showLiveFeedback: r.showLiveFeedback === undefined ? true : Boolean(r.showLiveFeedback),
    alertVolume: clamp(Number(r.alertVolume), 0, 1, DEFAULT_USER_PREFERENCES.alertVolume),
    alertSound:
      r.alertSound === "pulse" || r.alertSound === "bell" ? r.alertSound : "chime",
    alertMuted: Boolean(r.alertMuted),
    alertCooldownSeconds: clamp(
      Number(r.alertCooldownSeconds),
      3,
      60,
      DEFAULT_USER_PREFERENCES.alertCooldownSeconds,
    ),
    sustainedDistractionSeconds: clamp(
      Number(r.sustainedDistractionSeconds),
      2,
      15,
      DEFAULT_USER_PREFERENCES.sustainedDistractionSeconds,
    ),
    selectedCameraId: typeof r.selectedCameraId === "string" ? r.selectedCameraId : "",
    notificationsEnabled:
      r.notificationsEnabled === undefined ? true : Boolean(r.notificationsEnabled),
    breakReminderMinutes: clamp(
      Number(r.breakReminderMinutes),
      0,
      120,
      DEFAULT_USER_PREFERENCES.breakReminderMinutes,
    ),
  };
}

function applyDocumentAttributes(prefs: UserPreferences) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = prefs.theme;
  root.dataset.reducedMotion = prefs.reducedMotion ? "true" : "false";
  root.dataset.highContrast = prefs.highContrast ? "true" : "false";
}

function hydrateOnce() {
  if (hydrated || typeof window === "undefined") return;
  hydrated = true;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      cached = sanitize(JSON.parse(raw));
    }
  } catch {
    cached = DEFAULT_USER_PREFERENCES;
  }
  applyDocumentAttributes(cached);
}

export function getUserPreferences(): UserPreferences {
  hydrateOnce();
  return cached;
}

export function updateUserPreferences(
  patch: Partial<UserPreferences>,
): UserPreferences {
  hydrateOnce();
  cached = sanitize({ ...cached, ...patch });
  applyDocumentAttributes(cached);
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(cached));
    }
  } catch {
    // Storage unavailable; keep in-memory preference for this session.
  }
  listeners.forEach((listener) => listener());
  return cached;
}

export function resetUserPreferences(): UserPreferences {
  return updateUserPreferences(DEFAULT_USER_PREFERENCES);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useUserPreferences(): UserPreferences {
  return useSyncExternalStore(
    subscribe,
    getUserPreferences,
    () => DEFAULT_USER_PREFERENCES,
  );
}
