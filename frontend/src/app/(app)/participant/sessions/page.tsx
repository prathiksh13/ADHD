import { EegSessionHistory } from "@/features/eeg/eeg-session-history";
export const metadata = { title: "Session History" };
export const instant = false;
export default function Page() { return <EegSessionHistory />; }
