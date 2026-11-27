import Link from "next/link";
import type { Metadata } from "next";
import { DataPrivacyView } from "@/features/backend/data-privacy-view";

export const metadata: Metadata = {
  title: "Data & privacy",
  description: "Manage account saving and the data controls available for your current connection.",
};

export const instant = false;

export default function DataPrivacyPage() {
  return <><DataPrivacyView /><section className="mt-6 rounded-xl border border-line bg-surface p-5">
    <h2 className="font-semibold">Attune AI chat history</h2>
    <p className="mt-2 text-sm text-ink-muted">Chat history has its own saving preference. You can turn it off and delete individual conversations in Attune AI.</p>
    <Link className="mt-3 inline-block text-sm font-medium text-brand-700 underline" href="/participant/ai-buddy">Manage saved chats</Link>
  </section></>;
}
