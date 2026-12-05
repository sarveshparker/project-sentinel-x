import type { Metadata } from "next";
import { Archivo, IBM_Plex_Mono, Inter_Tight } from "next/font/google";
import { Shell } from "@/components/Shell";
import "./globals.css";

// Text: Inter Tight (grotesk) · labels and numbers: IBM Plex Mono · wordmark: Archivo at its widest, heaviest setting.
const sans = Inter_Tight({ variable: "--font-inter-tight", subsets: ["latin"] });
const mono = IBM_Plex_Mono({ variable: "--font-plex-mono", subsets: ["latin"], weight: ["400", "500", "600"] });
const display = Archivo({ variable: "--font-archivo", subsets: ["latin"], axes: ["wdth"] });

const DESCRIPTION =
  "Don't just monitor systems. Make them resilient. AI-powered detection, diagnosis, and verified self-healing.";

export const metadata: Metadata = {
  metadataBase: new URL("https://sentinel-x-command-center.vercel.app"),
  title: { default: "Sentinel X · Autonomous AI-SRE", template: "%s · Sentinel X" },
  description: DESCRIPTION,
  applicationName: "Sentinel X",
  // An operations console: keep it out of search indexes (see also app/robots.ts).
  robots: { index: false, follow: false },
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    siteName: "Sentinel X",
    title: "Sentinel X · Autonomous AI-SRE",
    description: DESCRIPTION,
    url: "/",
  },
  twitter: { card: "summary", title: "Sentinel X · Autonomous AI-SRE", description: DESCRIPTION },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable} ${display.variable} h-full antialiased`}>
      <body className="min-h-full">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
