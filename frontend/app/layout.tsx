import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Shell } from "@/components/Shell";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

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
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
