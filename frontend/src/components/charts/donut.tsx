"use client";

import { motion } from "motion/react";
import { useState } from "react";

export type Slice = { key: string; label: string; value: number; color: string };

/**
 * Donut with a 2px gap between segments, segments sweeping in, a hover state per slice and the
 * total (or the hovered slice) in the middle. The legend beside it names every slice with its
 * value, so colour is never the only cue.
 */
export function Donut({
  slices,
  size = 148,
  centerLabel = "total",
}: {
  slices: Slice[];
  size?: number;
  centerLabel?: string;
}) {
  const [active, setActive] = useState<string | null>(null);
  const total = slices.reduce((a, s) => a + s.value, 0);
  const r = 42;
  const c = 2 * Math.PI * r;
  const gap = slices.filter((s) => s.value > 0).length > 1 ? 1.6 : 0;
  let offset = 0;
  const shown = slices.find((s) => s.key === active);

  return (
    <div className="flex flex-wrap items-center gap-5">
      <svg
        viewBox="0 0 100 100"
        width={size}
        height={size}
        className="shrink-0 -rotate-90"
        role="img"
        aria-label={slices.map((s) => `${s.label}: ${s.value}`).join(", ")}
      >
        <circle cx="50" cy="50" r={r} fill="none" className="stroke-muted" strokeWidth="11" />
        {total > 0
          ? slices.map((s, i) => {
              const len = (s.value / total) * c;
              const dash = Math.max(0, len - gap);
              const el = (
                <motion.circle
                  key={s.key}
                  cx="50"
                  cy="50"
                  r={r}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={active === s.key ? 13 : 11}
                  strokeLinecap="butt"
                  strokeDashoffset={-offset}
                  initial={{ strokeDasharray: `0 ${c}` }}
                  animate={{ strokeDasharray: `${dash} ${c - dash}` }}
                  transition={{ duration: 0.8, delay: 0.1 + i * 0.08, ease: [0.22, 1, 0.36, 1] }}
                  onMouseEnter={() => setActive(s.key)}
                  onMouseLeave={() => setActive(null)}
                  style={{ transition: "stroke-width 150ms" }}
                />
              );
              offset += len;
              return el;
            })
          : null}
        <g className="rotate-90" style={{ transformOrigin: "50px 50px" }}>
          <text
            x="50"
            y="49"
            textAnchor="middle"
            className="fill-foreground text-[17px] font-semibold"
          >
            {shown ? shown.value : total}
          </text>
          <text x="50" y="62" textAnchor="middle" className="fill-muted-foreground text-[7.5px]">
            {shown ? shown.label : centerLabel}
          </text>
        </g>
      </svg>
      <ul className="min-w-32 flex-1 space-y-1.5 text-sm">
        {slices.map((s) => (
          <li
            key={s.key}
            className="flex items-center gap-2 rounded-md px-1.5 py-0.5 transition-colors hover:bg-muted"
            onMouseEnter={() => setActive(s.key)}
            onMouseLeave={() => setActive(null)}
          >
            <span className="size-2.5 rounded-sm" style={{ background: s.color }} aria-hidden />
            <span className="flex-1 text-muted-foreground">{s.label}</span>
            <span className="font-medium tabular-nums">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
