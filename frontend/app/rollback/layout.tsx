import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Deployments",
  description: "Releases of the monitored service: what is running, how each deploy compared with the one before, and approval-gated rollback verified by the running version.",
  alternates: { canonical: "/rollback" },
  openGraph: { title: "Deployments · Sentinel X", url: "/rollback" },
};

export default function Layout({ children }: LayoutProps<"/rollback">) {
  return children;
}
