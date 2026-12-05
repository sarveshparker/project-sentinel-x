import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Live Monitoring",
  description: "CPU, memory, response time, error rate, availability, container status and logs of the monitored application.",
  alternates: { canonical: "/monitoring" },
  openGraph: { title: "Live Monitoring · SentinelArena", url: "/monitoring" },
};

export default function Layout({ children }: LayoutProps<"/monitoring">) {
  return children;
}
