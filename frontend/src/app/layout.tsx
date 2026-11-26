import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Manrope } from "next/font/google";
import { FirebaseAuthProvider } from "@/features/auth/firebase-auth-provider";
import "./globals.css";

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
});

const manrope = Manrope({
  variable: "--font-manrope",
  subsets: ["latin"],
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: {
    default: "Attune — ADHD EEG & Cognitive Research Workspace",
    template: "%s · Attune",
  },
  description:
    "Attune is a research platform for resting-state EEG signal analysis, cognitive assessments, and longitudinal progress tracking. Not a diagnostic or treatment device.",
  applicationName: "Attune",
  category: "research",
};

export const viewport: Viewport = {
  themeColor: "#2563EB",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${manrope.variable} ${jetbrainsMono.variable} h-full`}
      data-scroll-behavior="smooth"
    >
      <body className="min-h-full">
        <FirebaseAuthProvider>{children}</FirebaseAuthProvider>
      </body>
    </html>
  );
}
