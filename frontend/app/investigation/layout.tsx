import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "AI Investigation",
  description: "Evidence-based root-cause analysis with cited metrics and logs.",
  alternates: { canonical: "/investigation" },
  openGraph: { title: "AI Investigation · SentinelArena", url: "/investigation" },
};

export default function Layout({ children }: LayoutProps<"/investigation">) {
  return children;
}
