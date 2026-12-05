import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Manrope, Space_Grotesk } from "next/font/google";
import { Shell } from "@/components/Shell";
import "./globals.css";

// Headings: Manrope · body: Inter · large metrics: Space Grotesk · technical logs: JetBrains Mono.
const heading = Manrope({ variable: "--font-manrope", subsets: ["latin"], weight: ["500", "600", "700", "800"] });
const body = Inter({ variable: "--font-inter", subsets: ["latin"] });
const metric = Space_Grotesk({ variable: "--font-space-grotesk", subsets: ["latin"], weight: ["400", "500", "600", "700"] });
const mono = JetBrains_Mono({ variable: "--font-jetbrains-mono", subsets: ["latin"], weight: ["400", "500", "600"] });

const DESCRIPTION =
  "Detect. Understand. Recover. Verify. An operations platform that diagnoses failures with AI, takes authorized action and proves recovery.";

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

export const viewport: Viewport = { themeColor: "#f3ebdd" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${heading.variable} ${body.variable} ${metric.variable} ${mono.variable} h-full antialiased`}>
      <body className="min-h-full">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
