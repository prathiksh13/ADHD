import type { Metadata } from "next";
import { FirebaseEegUpload } from "@/features/eeg/firebase-eeg-upload";

export const metadata: Metadata = {
  title: "Upload EEG",
  description: "Analyze Eyes Closed and optional Eyes Open recordings for electrode coverage, quality and scalp signal plots.",
};
export const instant = false;
export default function UploadPage() { return <FirebaseEegUpload />; }
