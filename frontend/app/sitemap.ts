import type { MetadataRoute } from "next";
import { NAV } from "@/lib/nav";

const BASE = "https://sentinel-x-command-center.vercel.app";
const ROUTES = NAV.map((n) => n.href);

export default function sitemap(): MetadataRoute.Sitemap {
  return ROUTES.map((path) => ({ url: `${BASE}${path === "/" ? "" : path}` }));
}
