import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Sentinel X · Autonomous AI-SRE",
    short_name: "Sentinel X",
    description: "Detect. Understand. Recover. Verify.",
    start_url: "/",
    display: "standalone",
    background_color: "#f3ebdd",
    theme_color: "#16734a",
    icons: [
      { src: "/favicon.ico", sizes: "48x48 32x32", type: "image/x-icon" },
      { src: "/apple-icon", sizes: "180x180", type: "image/png" },
    ],
  };
}
