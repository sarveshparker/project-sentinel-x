import type { MetadataRoute } from "next";

// CODE HIRA is an operations console, not a public site: ask crawlers not to index any of it.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: { userAgent: "*", disallow: "/" },
    sitemap: "https://sentinel-x-command-center.vercel.app/sitemap.xml",
  };
}
