import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Services",
  description: "Health and resource usage of every component Sentinel observes.",
  alternates: { canonical: "/services" },
  openGraph: { title: "Services · Sentinel X", url: "/services" },
};

export default function Layout({ children }: LayoutProps<"/services">) {
  return children;
}
