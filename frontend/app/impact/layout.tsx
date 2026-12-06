import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Impact",
  description: "Dependency map of the monitored service and the CODE HIRA platform, with live health, blast radius and recovery order.",
  alternates: { canonical: "/impact" },
  openGraph: { title: "Impact · CODE HIRA", url: "/impact" },
};

export default function Layout({ children }: LayoutProps<"/impact">) {
  return children;
}
