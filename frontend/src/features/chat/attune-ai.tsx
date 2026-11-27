"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { User } from "firebase/auth";
import { BookOpen, Copy, LoaderCircle, MessageSquare, PanelLeft, Pencil, Plus, RotateCcw, Search, Send, Square, Trash2 } from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useFirebaseAuth } from "@/features/auth/firebase-auth-provider";
import { useOptionalBackendSync } from "@/features/backend/backend-sync-provider";
import { getFrontendConfig } from "@/lib/config/frontend-config";
import { withBearerToken } from "@/lib/backend/client";

type Source = { id: number; title: string; organization: string; section: string; url: string; excerpt: string; credit: string; kind?: string };
type Turn = { message_id: string; question: string; answer: string; sources: Source[]; version?: number; generation_status: string; mode?: string; tools_used?: string[]; evidence_quality?: { confidence?: string } };
type Row = { id: string; title: string; version: number };
type Chat = Row & { turns: Turn[] };
type Mode = "general" | "eeg" | "cognitive" | "progress";
const modes: { value: Mode; label: string }[] = [
  { value: "general", label: "Public research" },
  { value: "eeg", label: "My EEG summaries" },
  { value: "cognitive", label: "My cognitive activities" },
  { value: "progress", label: "My progress" },
];
const suggestions = ["How is ADHD assessed in adults?", "What do EEG frequency bands measure?", "Which classroom strategies can support attention?"];
const fresh = (): Chat => ({ id: crypto.randomUUID(), title: "New conversation", version: 0, turns: [] });
const inputClass = "w-full rounded-lg border border-[#E2E8F0] bg-white px-3 py-2 text-sm outline-offset-2";
const iconClass = "inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-[#64748B] hover:bg-[#EFF6FF] hover:text-[#1E3A8A] disabled:opacity-40";

function Answer({ turn }: { turn: Turn }) {
  const withCitations = turn.answer.replace(/\[(\d+)\]/g, (whole, n) =>
    turn.sources.some(s => s.id === Number(n)) ? `[${n}](#ref-${turn.message_id}-${n})` : whole);
  return <div className="space-y-3">
    <div className="space-y-2 overflow-x-auto text-sm leading-7 [&_li]:ml-5 [&_ol]:list-decimal [&_ul]:list-disc [&_td]:border [&_td]:p-2 [&_th]:border [&_th]:p-2">
      <Markdown remarkPlugins={[remarkGfm]} components={{ img: () => null, a: ({ href, children }) =>
        href?.startsWith(`#ref-${turn.message_id}-`) ? <a className="font-semibold text-[#2563EB] underline" href={href} onClick={() => { const el = document.getElementById(href.slice(1)); if (el instanceof HTMLDetailsElement) el.open = true; }}>[{children}]</a> : <>{children}</> }}>{withCitations}</Markdown>
    </div>
    {turn.sources.length > 0 && <div className="space-y-1 border-l-2 border-[#E2E8F0] pl-3">
      {turn.sources.map(s => <details key={s.id} id={`ref-${turn.message_id}-${s.id}`} open={turn.generation_status === "source_excerpts" || undefined} className="text-xs leading-5">
        <summary className="cursor-pointer text-[#1E3A8A]">[{s.id}] {s.kind === "participant_record" ? "Your record" : s.organization} — {s.title}</summary>
        <p className="my-1">{s.section}</p><blockquote>{s.excerpt}</blockquote>
        {s.kind === "participant_record" ? <span>Private participant record</span> : <><a className="underline" href={s.url} target="_blank" rel="noopener noreferrer">Read source</a> — {s.credit}</>}
      </details>)}
    </div>}
  </div>;
}

function Workspace({ user, base, subjectId }: { user: User; base: string; subjectId: string | null }) {
  const [chat, setChat] = useState<Chat | null>(null);
  const [mode, setMode] = useState<Mode>("general");
  const [rows, setRows] = useState<Row[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [historyAvailable, setHistoryAvailable] = useState<boolean | null>(null);
  const [working, setWorking] = useState(false);
  const [sidebar, setSidebar] = useState(true);
  const [search, setSearch] = useState("");
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<{ question: string; text: string } | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<"rename" | "delete" | null>(null);
  const [title, setTitle] = useState("");
  const [refresh, setRefresh] = useState(0);
  const controller = useRef<AbortController | null>(null);
  const selection = useRef(0);
  const bottom = useRef<HTMLDivElement>(null);
  const api = useCallback(async (path: string, init: RequestInit = {}) => {
    const authorizedFetch = withBearerToken(fetch, force => user.getIdToken(force));
    const signal = path === "/stream" ? init.signal : AbortSignal.any([...(init.signal ? [init.signal] : []), AbortSignal.timeout(15000)]);
    const res = await authorizedFetch(base.replace(/\/$/, "") + "/api/v1/chat" + path, {
      ...init, signal, cache: "no-store", headers: { ...Object.fromEntries(new Headers(init.headers)), "Content-Type": "application/json" },
    });
    if (!res.ok) {
      const data = await res.json().catch(() => null);
      throw new Error(data?.error?.message || (res.status === 401 ? "Sign in again to continue." : "The chat service could not complete the request."));
    }
    return res;
  }, [base, user]);
  useEffect(() => {
    const c = new AbortController();
    api("/preferences", { signal: c.signal }).then(r => r.json()).then(v => {
      if (!c.signal.aborted) { setSaving(v.available !== false && v.enabled); setHistoryAvailable(v.available !== false); }
    }).catch(caught => {
      if (!c.signal.aborted) {
        setHistoryAvailable(false); setSaving(false);
        setError(caught instanceof Error ? caught.message : "Account history could not be loaded.");
      }
    });
    return () => { c.abort(); controller.current?.abort(); };
  }, [api]);
  useEffect(() => {
    const c = new AbortController();
    if (historyAvailable === false) return () => c.abort();
    const timer = setTimeout(() => { api("/conversations?q=" + encodeURIComponent(search), { signal: c.signal })
      .then(r => r.json()).then(v => { if (!c.signal.aborted) { setRows(v.items); setNext(v.next); } })
      .catch(() => { if (!c.signal.aborted) { setRows([]); setNext(null); } }); }, 150);
    return () => { clearTimeout(timer); c.abort(); };
  }, [api, search, refresh, historyAvailable]);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "nearest" }); }, [pending?.text, chat?.turns.length]);
  function newChat() {
    selection.current++;
    setChat(fresh()); setDraft(""); setPending(null); setError(""); setStatus(""); setEditing(null);
  }
  async function choose(id: string) {
    const seq = ++selection.current;
    try {
      const v = await (await api("/conversations/" + id)).json();
      if (seq === selection.current) { setChat(v); setPending(null); setError(""); setDraft(""); setEditing(null); }
    } catch { setError("The conversation could not be opened."); }
  }
  async function send(text: string, regenerate = false) {
    if (!text.trim() || controller.current || working) return;
    if (mode !== "general" && !subjectId) { setError("Grant research consent and create a participant record before using a personal mode."); return; }
    const current = chat ?? fresh();
    // Previously saved chats remain readable when saving is disabled. Further questions start a temporary copy.
    const target = !saving && current.version ? { ...current, id: crypto.randomUUID(), version: 0 } : current;
    const c = new AbortController();
    let timedOut = false;
    const timeout = setTimeout(() => { timedOut = true; c.abort(); }, 75000);
    controller.current = c;
    selection.current++;
    setChat(target); setDraft(""); setError(""); setStatus("Connecting…"); setWorking(true); setPending({ question: text, text: "" }); setEditing(null);
    const before = regenerate ? target.turns.slice(0, -1) : target.turns;
    try {
      const res = await api("/stream", { method: "POST", signal: c.signal, body: JSON.stringify({
        conversation_id: target.id, message_id: crypto.randomUUID(), version: target.version, question: text.trim(),
        history: before.filter(t => (t.mode ?? "general") === mode).slice(-5).map(t => ({ question: t.question, answer: t.answer })), save: saving, regenerate,
        mode, subject_id: mode === "general" ? null : subjectId,
      }) });
      if (!res.body) throw new Error("Streaming is unavailable.");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "", completed = false;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += value;
        let boundary: RegExpExecArray | null;
        while ((boundary = /\r?\n\r?\n/.exec(buffer)) !== null) {
          const event = buffer.slice(0, boundary.index); buffer = buffer.slice(boundary.index + boundary[0].length);
          const kind = event.match(/^event: (.+)$/m)?.[1];
          const json = event.match(/^data: (.+)$/m)?.[1];
          if (!json || c.signal.aborted) continue;
          const data = JSON.parse(json);
          if (kind === "status") setStatus(data);
          if (kind === "error") throw new Error(data);
          if (kind === "delta" || kind === "reset") setPending(prev => ({ question: text, text: (kind === "reset" ? "" : prev?.text || "") + data }));
          if (kind === "done") {
            completed = true;
            setChat({ ...target, title: target.turns.length ? target.title : text.slice(0,85), turns: [...before, data], version: data.version ?? 0 });
            setRefresh(n => n + 1); setStatus("");
          }
        }
        if (completed) { await reader.cancel(); break; }
      }
      if (!completed && !c.signal.aborted) throw new Error("The response was interrupted. Retry your question.");
    } catch (e) {
      if (timedOut) setError("The answer took too long. Please retry your question.");
      else if (c.signal.aborted) setStatus("Generation stopped."); else setError(e instanceof Error ? e.message : "Chat is unavailable.");
      setDraft(text);
    } finally { clearTimeout(timeout); controller.current = null; setWorking(false); setPending(null); }
  }
  async function action(kind: "rename" | "delete") {
    if (!chat) return;
    setWorking(true);
    try {
      await api("/conversations/" + chat.id, { method: kind === "delete" ? "DELETE" : "PATCH", body: kind === "rename" ? JSON.stringify({ title }) : undefined });
      if (kind === "delete") newChat(); else { setChat({ ...chat, title }); setEditing(null); }
      setRefresh(n => n + 1);
    } catch { setError("The conversation could not be updated."); } finally { setWorking(false); }
  }
  return <div className="flex min-h-[70vh] flex-col overflow-hidden rounded-2xl border border-[#E2E8F0] bg-white text-[#0F172A] md:flex-row">
    {sidebar && <aside className="w-full space-y-3 border-b border-[#E2E8F0] bg-[#F8FAFC] p-4 md:w-60 md:shrink-0 md:border-b-0 md:border-r">
      <button className="flex items-center gap-2 rounded-lg bg-[#2563EB] px-4 py-2 text-sm font-medium text-white" disabled={working} onClick={newChat}><Plus size={16}/>New chat</button>
      <label className="flex items-center gap-2"><Search size={16}/><input className={inputClass} aria-label="Search chats" placeholder="Search chats" value={search} onChange={e => setSearch(e.target.value)}/></label>
      <div className="max-h-40 overflow-y-auto md:max-h-[50vh]">{rows.map(r => <button disabled={working} onClick={() => choose(r.id)} key={r.id} className={`block w-full truncate rounded-md px-2 py-2 text-left text-sm hover:bg-[#EFF6FF] ${r.id === chat?.id ? "bg-[#EFF6FF] text-[#1E3A8A]" : ""}`}>{r.title}</button>)}
      {next && <button className="text-xs underline" onClick={async () => { try { const v = await (await api("/conversations?q="+encodeURIComponent(search)+"&after="+encodeURIComponent(next))).json(); setRows(prev => [...prev,...v.items]); setNext(v.next); } catch { setError("More chats could not be loaded."); } }}>More chats</button>}</div>
      <label className="flex gap-2 text-xs"><input type="checkbox" checked={saving} disabled={working || historyAvailable !== true} onChange={async e => { const enabled = e.target.checked; setSaving(enabled); setWorking(true); try { await api("/preferences", { method:"PATCH", body:JSON.stringify({enabled}) }); newChat(); } catch { setSaving(!enabled); setError("Chat history settings could not be saved."); } finally { setWorking(false); } }}/>Save new chats to my account</label>
      {historyAvailable === false && <p className="text-xs text-[#64748B]">Cloud chat history is unavailable. New chats will stay in this visit.</p>}
    </aside>}
    <main className="flex min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-[#E2E8F0] p-3"><button className={iconClass} aria-label="Toggle chat sidebar" aria-expanded={sidebar} onClick={() => setSidebar(!sidebar)}><PanelLeft size={18}/></button><h1 className="flex-1 truncate font-semibold">Attune AI</h1>
      {Boolean(chat?.version) && <><button disabled={working} aria-label="Rename conversation" className={iconClass} onClick={() => { setEditing("rename"); setTitle(chat!.title); }}><Pencil size={16}/></button><button disabled={working} aria-label="Delete conversation" className={iconClass} onClick={() => setEditing("delete")}><Trash2 size={16}/></button></>}</header>
      {editing && <form className="flex flex-wrap items-center gap-2 border-b p-3 text-sm" onSubmit={e => { e.preventDefault(); void action(editing); }}>
        {editing === "rename" ? <input aria-label="Conversation title" className={inputClass} maxLength={100} required value={title} onChange={e => setTitle(e.target.value)}/> : <span>Delete this saved conversation?</span>}
        <button disabled={working} className="font-medium text-[#2563EB]">{editing === "rename" ? "Save title" : "Delete chat"}</button><button type="button" onClick={() => setEditing(null)}>Cancel</button></form>}
      <div className="min-h-64 flex-1 space-y-6 overflow-auto p-4 sm:p-6 md:max-h-[58vh]">
        {!chat?.turns.length && !pending && <div className="mx-auto max-w-xl space-y-4 py-6"><BookOpen className="text-[#2563EB]"/><h2 className="text-2xl font-semibold">What would you like to understand?</h2><p className="text-sm text-[#64748B]">Explore ADHD, attention and EEG with cited public sources.</p>{suggestions.map(s => <button disabled={working} key={s} onClick={() => send(s)} className="block w-full rounded-xl border border-[#E2E8F0] p-3 text-left text-sm hover:bg-[#EFF6FF]">{s}</button>)}</div>}
        {chat?.turns.map((t,i) => <article key={t.message_id} className="space-y-3"><p className="ml-auto w-fit max-w-[90%] whitespace-pre-wrap rounded-xl bg-[#EFF6FF] px-4 py-2 text-sm">{t.question}</p><Answer turn={t}/><div className="flex gap-1"><button className={iconClass} aria-label="Copy answer" onClick={() => navigator.clipboard.writeText(t.answer + "\n" + t.sources.map(s => s.kind === "participant_record" ? `[${s.id}] ${s.title}` : `[${s.id}] ${s.url}`).join("\n")).then(() => setStatus("Answer copied.")).catch(() => setError("Copy unavailable."))}><Copy size={15}/></button>{i===chat.turns.length-1 && <button className={iconClass} aria-label="Regenerate answer" disabled={working} onClick={() => send(t.question,true)}><RotateCcw size={15}/></button>}</div></article>)}
        {pending && <div className="space-y-2 text-sm" aria-busy="true"><p className="ml-auto w-fit rounded-xl bg-[#EFF6FF] p-3">{pending.question}</p>{pending.text ? <div className="whitespace-pre-wrap">{pending.text}</div> : <div role="status" className="flex items-center gap-2 py-3 text-[#64748B]"><LoaderCircle aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none"/><span>{status || "Preparing your answer…"}</span></div>}</div>}
        <div ref={bottom}/>
      </div>
      {chat?.turns.length && !working ? <button className="mx-4 self-start text-xs text-[#2563EB] underline" onClick={() => send("What are the limitations of that evidence?")}>What are the limits of that evidence?</button> : null}
      <form className="mt-auto space-y-2 border-t border-[#E2E8F0] p-4" onSubmit={e => { e.preventDefault(); void send(draft); }}>
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#64748B]"><label htmlFor="attune-mode">Answer using</label><select id="attune-mode" aria-label="Answer sources" className="rounded-lg border border-[#E2E8F0] bg-white px-2 py-1 text-xs" value={mode} disabled={working} onChange={e => { const next = e.target.value as Mode; if (next !== "general" && !subjectId) { setError("Grant research consent and create a participant record before using a personal mode."); return; } setMode(next); setError(""); }}>{modes.map(item => <option key={item.value} value={item.value} disabled={item.value !== "general" && !subjectId}>{item.label}</option>)}</select>{mode !== "general" && <span>Needs active AI-explanation consent; only summaries are used.</span>}</div>
        <p role="status" className="text-xs text-[#64748B]">{status || (working ? "Working…" : "")}</p>{error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        <div className="flex items-end gap-2"><textarea aria-label="Message Attune AI" placeholder="Ask about ADHD or EEG…" className={inputClass} rows={2} maxLength={2000} value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(draft); } }}/>
        {pending ? <button type="button" aria-label="Stop generation" className={iconClass} onClick={() => controller.current?.abort()}><Square size={18}/></button> : <button aria-label="Send message" disabled={working || !draft.trim()} className="rounded-lg bg-[#2563EB] p-2 text-white disabled:opacity-50"><Send size={19}/></button>}</div>
        <p className="text-xs text-[#64748B]">Educational information only, not a diagnosis. Questions, recent context and the selected evidence summaries go to Groq. Chat history is saved only when you opt in.</p>
      </form>
    </main>
  </div>;
}

export function AttuneAI() {
  const { user } = useFirebaseAuth();
  const sync = useOptionalBackendSync();
  const config = getFrontendConfig();
  if (!user || !config.valid || !config.apiBaseUrl) return <p className="flex items-center gap-2"><MessageSquare size={18}/>{!user ? "Sign in to use Attune AI." : "Configure the analysis API to use Attune AI."}</p>;
  return <Workspace key={user.uid} user={user} base={config.apiBaseUrl} subjectId={sync?.subjectId ?? null}/>;
}
