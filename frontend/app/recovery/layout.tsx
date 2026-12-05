import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Recovery Centre",
  description: "Human-approved, allowlisted, verified recovery operations.",
  alternates: { canonical: "/recovery" },
  openGraph: { title: "Recovery Centre · SentinelArena", url: "/recovery" },
};

export default function Layout({ children }: LayoutProps<"/recovery">) {
  return children;
}
