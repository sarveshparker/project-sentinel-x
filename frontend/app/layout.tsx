import type { Metadata, Viewport } from "next";
import { Inter, Inter_Tight, JetBrains_Mono } from "next/font/google";
import { Shell } from "@/components/Shell";
import "./globals.css";

// Headings and large metrics: Inter Tight (variable, light weights) · body: Inter · technical logs: JetBrains Mono.
const heading = Inter_Tight({ variable: "--font-inter-tight", subsets: ["latin"] });
const body = Inter({ variable: "--font-inter", subsets: ["latin"] });
const mono = JetBrains_Mono({ variable: "--font-jetbrains-mono", subsets: ["latin"], weight: ["400", "500", "600"] });

const DESCRIPTION =
  "Detect. Understand. Recover. Verify. An operations platform that diagnoses failures with AI, takes authorized action and proves recovery.";

export const metadata: Metadata = {
  metadataBase: new URL("https://sentinel-x-command-center.vercel.app"),
  title: { default: "CODE HIRA · Autonomous AI-SRE", template: "%s · CODE HIRA" },
  description: DESCRIPTION,
  applicationName: "CODE HIRA",
  // An operations console: keep it out of search indexes (see also app/robots.ts).
  robots: { index: false, follow: false },
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    siteName: "CODE HIRA",
    title: "CODE HIRA · Autonomous AI-SRE",
    description: DESCRIPTION,
    url: "/",
  },
  twitter: { card: "summary", title: "CODE HIRA · Autonomous AI-SRE", description: DESCRIPTION },
};

export const viewport: Viewport = { themeColor: "#0e0e08" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${heading.variable} ${body.variable} ${mono.variable} h-full antialiased`}>
      <body className="min-h-full">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
