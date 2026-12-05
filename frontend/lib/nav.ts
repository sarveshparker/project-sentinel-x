/** The seven sections of the command center, in navigation order (numbered in page headers). */
export const NAV = [
  { href: "/", label: "Command Center" },
  { href: "/services", label: "Services" },
  { href: "/incidents", label: "Incidents" },
  { href: "/investigation", label: "AI Investigation" },
  { href: "/recovery", label: "Recovery Center" },
  { href: "/history", label: "Incident History" },
  { href: "/settings", label: "Settings" },
] as const;

export const isOn = (href: string, path: string | null) => !!path && (href === "/" ? path === "/" : path.startsWith(href));
