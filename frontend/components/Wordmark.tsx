"use client";

import dynamic from "next/dynamic";
import { type ElementType, useCallback, useState } from "react";
import { cx } from "./ui";

// three.js loads after first paint, in its own chunk; until it is ready the plain text "X" is shown.
const BalloonX = dynamic(() => import("./BalloonX"), { ssr: false });

/**
 * Full-width SENTINEL X wordmark. The font size is a share of the container's own width (cqw),
 * so the word always runs edge to edge without overflowing, at any screen size.
 * `live` swaps the final X for a real-time 3D inflated chrome X ("light" on white paper, "dark" on black).
 */
export function Wordmark({ as: Tag = "div", label, className, live }: {
  as?: ElementType;
  label?: string;
  className?: string;
  live?: "light" | "dark";
}) {
  return (
    <Tag className={cx("@container w-full select-none overflow-x-clip", className)}>
      <span aria-hidden className="display-heavy block whitespace-nowrap text-[13.15cqw] leading-[0.74] pt-[0.06em]">
        SENTINEL {live ? <LiveX tone={live} /> : "X"}
      </span>
      {label && <span className="sr-only">{label}</span>}
    </Tag>
  );
}

function LiveX({ tone }: { tone: "light" | "dark" }) {
  const [ready, setReady] = useState(false);
  const onReady = useCallback(() => setReady(true), []);
  return (
    <span className="relative inline-block">
      {/* keeps the exact width of the glyph; fades out once the 3D letter has rendered its first frame */}
      <span className={cx("transition-opacity duration-300", ready && "opacity-0")}>X</span>
      <BalloonX tone={tone} onReady={onReady} />
    </span>
  );
}
