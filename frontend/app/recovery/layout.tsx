import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Recovery Center",
  description: "Human-approved, allowlisted, verified recovery operations.",
  alternates: { canonical: "/recovery" },
  openGraph: { title: "Recovery Center · Sentinel X", url: "/recovery" },
};

export default function Layout({ children }: LayoutProps<"/recovery">) {
  return children;
}
