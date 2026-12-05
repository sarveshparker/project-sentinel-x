import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Incidents",
  description: "Every detected incident, its severity, status and recovery outcome.",
  alternates: { canonical: "/incidents" },
  openGraph: { title: "Incidents · SentinelArena", url: "/incidents" },
};

export default function Layout({ children }: LayoutProps<"/incidents">) {
  return children;
}
