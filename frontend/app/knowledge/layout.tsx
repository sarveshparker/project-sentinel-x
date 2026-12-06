import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Knowledge",
  description: "What CODE HIRA has learned from past incidents: search, similar incidents, failure patterns, runbooks, and suggestions re-checked against current conditions and recovery policy.",
  alternates: { canonical: "/knowledge" },
  openGraph: { title: "Knowledge · CODE HIRA", url: "/knowledge" },
};

export default function Layout({ children }: LayoutProps<"/knowledge">) {
  return children;
}
