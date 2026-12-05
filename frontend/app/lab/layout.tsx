import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Failure Injection Lab",
  description: "Controlled failure simulations against the authorized test application only.",
  alternates: { canonical: "/lab" },
  openGraph: { title: "Failure Injection Lab · SentinelArena", url: "/lab" },
};

export default function Layout({ children }: LayoutProps<"/lab">) {
  return children;
}
