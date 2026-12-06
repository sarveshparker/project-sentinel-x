import type { Metadata } from "next";

// Page metadata lives here because page.tsx is a Client Component.
export const metadata: Metadata = {
  title: "Predict",
  description: "Early warning from trends in recorded metrics: predicted risks kept apart from confirmed incidents and detected anomalies, with the statistical evidence for every estimate.",
  alternates: { canonical: "/predict" },
  openGraph: { title: "Predict · Sentinel X", url: "/predict" },
};

export default function Layout({ children }: LayoutProps<"/predict">) {
  return children;
}
