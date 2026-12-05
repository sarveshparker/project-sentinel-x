import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Incident History",
  description: "Closed incidents, diagnoses and recovery outcomes.",
  alternates: { canonical: "/history" },
  openGraph: { title: "Incident History · SentinelArena", url: "/history" },
};

export default function Layout({ children }: LayoutProps<"/history">) {
  return children;
}
