/** The sections of SentinelArena, in navigation order (numbered in page headers). */
export const NAV = [
  { href: "/", label: "Command Centre" },
  { href: "/monitoring", label: "Live Monitoring" },
  { href: "/incidents", label: "Incidents" },
  { href: "/investigation", label: "AI Investigation" },
  { href: "/recovery", label: "Recovery Centre" },
  { href: "/lab", label: "Failure Injection Lab" },
  { href: "/history", label: "Incident History" },
  { href: "/settings", label: "Settings" },
] as const;

export const NAV_TOTAL = NAV.length;

export const isOn = (href: string, path: string | null) => !!path && (href === "/" ? path === "/" : path.startsWith(href));
