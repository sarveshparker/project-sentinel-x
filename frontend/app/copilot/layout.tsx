import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Copilot",
  description: "Ask Sentinel X about status, incidents, logs, metrics, recoveries and dependencies. Read-only answers with cited evidence.",
  alternates: { canonical: "/copilot" },
  openGraph: { title: "Copilot · Sentinel X", url: "/copilot" },
};

export default function Layout({ children }: LayoutProps<"/copilot">) {
  return children;
}
