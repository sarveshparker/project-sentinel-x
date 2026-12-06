import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "CODE HIRA · Autonomous AI-SRE",
    short_name: "CODE HIRA",
    description: "Detect. Understand. Recover. Verify.",
    start_url: "/",
    display: "standalone",
    background_color: "#e8e8e2",
    theme_color: "#0e0e08",
    icons: [
      { src: "/favicon.ico", sizes: "48x48 32x32", type: "image/x-icon" },
      { src: "/apple-icon", sizes: "180x180", type: "image/png" },
    ],
  };
}
