import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Priority",
  description: "Active incidents ranked by a reproducible priority score, with the reason for every point, affected components, investigation order and recommended response.",
  alternates: { canonical: "/priority" },
  openGraph: { title: "Priority · Sentinel X", url: "/priority" },
};

export default function Layout({ children }: LayoutProps<"/priority">) {
  return children;
}
