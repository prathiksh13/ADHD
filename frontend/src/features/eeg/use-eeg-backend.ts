"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useFirebaseAuth } from "@/features/auth/firebase-auth-provider";
import { useOptionalBackendSync } from "@/features/backend/backend-sync-provider";
import { createBackendClient, type BackendClient } from "@/lib/backend/client";
import { newConsentIdempotencyKey } from "@/lib/backend/consent";
import { getFrontendConfig } from "@/lib/config/frontend-config";

export interface EegBackendState {
  client: BackendClient | null;
  apiBaseUrl: string | null;
  subjectId: string | null;
  subjectIds: string[];
  loading: boolean;
  error: string | null;
  researchConsentGranted: boolean;
  aiConsentGranted: boolean;
  ensureEegConsents: (options: {
    saveToHistory: boolean;
    useAiExplanation: boolean;
  }) => Promise<{ subjectId: string; token: string } | null>;
  refresh: () => Promise<void>;
}

export function useEegBackend(): EegBackendState {
  const { user } = useFirebaseAuth();
  const sync = useOptionalBackendSync();
  const config = getFrontendConfig();
  const apiBaseUrl = config.valid ? config.apiBaseUrl : null;

  const client = useMemo(
    () =>
      user && apiBaseUrl
        ? createBackendClient({
            baseUrl: apiBaseUrl,
            getIdToken: (force) => user.getIdToken(force),
          })
        : null,
    [apiBaseUrl, user],
  );

  const [resolvedSubjectId, setResolvedSubjectId] = useState<string | null>(null);
  const [subjectIds, setSubjectIds] = useState<string[]>([]);
  const [researchConsentGranted, setResearchConsentGranted] = useState(false);
  const [aiConsentGranted, setAiConsentGranted] = useState(false);
  const [loadedUid, setLoadedUid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const syncSubjectId = sync?.subjectId ?? null;
  const syncConsentGranted = sync?.consent.status === "granted";
  const subjectId = syncSubjectId ?? resolvedSubjectId;

  const refresh = useCallback(async () => {
    if (!client || !user) return;
    try {
      let sid = syncSubjectId;
      const subjects = await client.listSubjects();
      setSubjectIds(subjects.items.map(item => item.id));
      sid ??= subjects.items[0]?.id ?? null;
      setResolvedSubjectId(sid);
      if (sid) {
        const consents = await client.listConsents(sid);
        const activeScopes = new Set(
          consents.items
            .filter((item) => item.status === "granted")
            .map((item) => item.scope),
        );
        setResearchConsentGranted(activeScopes.has("research"));
        setAiConsentGranted(activeScopes.has("ai_explanation"));
      } else {
        setResearchConsentGranted(false);
        setAiConsentGranted(false);
      }
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not load EEG saving profile.",
      );
    } finally {
      setLoadedUid(user.uid);
    }
  }, [client, syncSubjectId, user]);

  useEffect(() => {
    if (!client || !user) return;
    let active = true;
    void (async () => {
      try {
        let sid = syncSubjectId;
        const subjects = await client.listSubjects();
        if (!active) return;
        setSubjectIds(subjects.items.map(item => item.id));
        sid ??= subjects.items[0]?.id ?? null;
        setResolvedSubjectId(sid);
        if (sid) {
          const consents = await client.listConsents(sid);
          if (!active) return;
          const activeScopes = new Set(
            consents.items
              .filter((item) => item.status === "granted")
              .map((item) => item.scope),
          );
          setResearchConsentGranted(activeScopes.has("research"));
          setAiConsentGranted(activeScopes.has("ai_explanation"));
        } else {
          setResearchConsentGranted(false);
          setAiConsentGranted(false);
        }
        if (active) setError(null);
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error ? err.message : "Could not load EEG saving profile.",
          );
        }
      } finally {
        if (active) setLoadedUid(user.uid);
      }
    })();
    return () => {
      active = false;
    };
  }, [client, syncSubjectId, user]);

  const ensureEegConsents = useCallback(
    async ({
      saveToHistory,
      useAiExplanation,
    }: {
      saveToHistory: boolean;
      useAiExplanation: boolean;
    }): Promise<{ subjectId: string; token: string } | null> => {
      if (!saveToHistory || !client || !user) return null;

      let sid = subjectId;
      if (!sid) {
        const created = await client.createSubject();
        sid = created.id;
        setResolvedSubjectId(sid);
      }

      if (!researchConsentGranted && !syncConsentGranted) {
        await client.createConsent(sid, {
          scope: "research",
          version: "v1",
          idempotencyKey: newConsentIdempotencyKey(),
        });
        setResearchConsentGranted(true);
      }

      if (useAiExplanation && !aiConsentGranted) {
        await client.createConsent(sid, {
          scope: "ai_explanation",
          version: "v1",
          idempotencyKey: newConsentIdempotencyKey(),
        });
        setAiConsentGranted(true);
      }

      const token = await user.getIdToken();
      return { subjectId: sid, token };
    },
    [aiConsentGranted, client, researchConsentGranted, subjectId, syncConsentGranted, user],
  );

  const loading = Boolean(client && user && loadedUid !== user.uid && !error);

  return {
    client,
    apiBaseUrl,
    subjectId,
    subjectIds,
    loading,
    error,
    researchConsentGranted: researchConsentGranted || syncConsentGranted,
    aiConsentGranted,
    ensureEegConsents,
    refresh,
  };
}
