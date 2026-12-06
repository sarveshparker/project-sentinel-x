import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Incident Replay",
  description: "Reconstruct an incident step by step from recorded events: metrics before and after, detection, AI investigation, approval, recovery, verification and the audit trail.",
  alternates: { canonical: "/replay" },
  openGraph: { title: "Incident Replay · Sentinel X", url: "/replay" },
};

export default function Layout({ children }: LayoutProps<"/replay">) {
  return children;
}
