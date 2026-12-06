import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Optimize",
  description: "Read-only resource review: over-provisioned memory, excessive use, repeated CPU spikes, leaks and idle demo time, with estimated savings kept apart from verified savings.",
  alternates: { canonical: "/optimize" },
  openGraph: { title: "Optimize · Sentinel X", url: "/optimize" },
};

export default function Layout({ children }: LayoutProps<"/optimize">) {
  return children;
}
