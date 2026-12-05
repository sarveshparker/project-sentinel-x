import type { MetadataRoute } from "next";

const BASE = "https://sentinel-x-command-center.vercel.app";
const ROUTES = ["/", "/services", "/incidents", "/investigation", "/recovery", "/history", "/settings"];

export default function sitemap(): MetadataRoute.Sitemap {
  return ROUTES.map((path) => ({ url: `${BASE}${path === "/" ? "" : path}` }));
}
