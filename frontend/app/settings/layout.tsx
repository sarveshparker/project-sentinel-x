import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Settings",
  description: "Anomaly thresholds, monitoring and recovery configuration.",
  alternates: { canonical: "/settings" },
  openGraph: { title: "Settings · CODE HIRA", url: "/settings" },
};

export default function Layout({ children }: LayoutProps<"/settings">) {
  return children;
}
