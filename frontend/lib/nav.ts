/** The sections of Sentinel X, in navigation order (numbered in page headers), in two groups. */
export const NAV = [
  { href: "/", label: "Command Centre", group: "core" },
  { href: "/monitoring", label: "Live Monitoring", group: "core" },
  { href: "/incidents", label: "Incidents", group: "core" },
  { href: "/investigation", label: "AI Investigation", group: "core" },
  { href: "/recovery", label: "Recovery Centre", group: "core" },
  { href: "/lab", label: "Failure Injection Lab", group: "core" },
  { href: "/history", label: "Incident History", group: "core" },
  { href: "/impact", label: "Impact", group: "advanced" },
  { href: "/copilot", label: "Copilot", group: "advanced" },
  { href: "/rollback", label: "Deployments", group: "advanced" },
  { href: "/predict", label: "Predict", group: "advanced" },
  { href: "/priority", label: "Priority", group: "advanced" },
  { href: "/replay", label: "Replay", group: "advanced" },
  { href: "/knowledge", label: "Knowledge", group: "advanced" },
  { href: "/optimize", label: "Optimize", group: "advanced" },
  { href: "/settings", label: "Settings", group: "system" },
] as const;

export const NAV_GROUPS = [
  { id: "core", label: "Core operations" },
  { id: "advanced", label: "Advanced intelligence" },
  { id: "system", label: "System" },
] as const;

export const NAV_TOTAL = NAV.length;

/** 1-based section number of a page, for its header. */
export const sectionOf = (href: string) => NAV.findIndex((n) => n.href === href) + 1;

export const isOn = (href: string, path: string | null) => !!path && (href === "/" ? path === "/" : path.startsWith(href));
