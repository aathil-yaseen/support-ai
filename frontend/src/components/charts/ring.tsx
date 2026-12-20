"use client";

import { motion } from "motion/react";
import { useId } from "react";

/** A progress ring for a share (0..1); shows "—" when nothing can be measured. */
export function Ring({
  value,
  label,
  size = 76,
}: {
  value: number | null;
  label: string;
  size?: number;
}) {
  const id = `ring-ai-${useId().replace(/:/g, "")}`;
  const r = 30;
  const c = 2 * Math.PI * r;
  const pct = value === null ? null : Math.round(value * 100);
  return (
    <div className="flex flex-col items-center gap-2 text-center">
      <svg
        viewBox="0 0 76 76"
        width={size}
        height={size}
        role="img"
        aria-label={`${label}: ${pct === null ? "not measured" : `${pct}%`}`}
      >
        <circle cx="38" cy="38" r={r} fill="none" className="stroke-muted" strokeWidth="7" />
        {value !== null ? (
          <motion.circle
            cx="38"
            cy="38"
            r={r}
            fill="none"
            stroke={`url(#${id})`}
            strokeWidth="7"
            strokeLinecap="round"
            transform="rotate(-90 38 38)"
            initial={{ strokeDasharray: `0 ${c}` }}
            animate={{ strokeDasharray: `${value * c} ${c}` }}
            transition={{ duration: 1, ease: [0.22, 1, 0.36, 1], delay: 0.2 }}
          />
        ) : null}
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#38bdf8" />
            <stop offset="1" stopColor="#2563eb" />
          </linearGradient>
        </defs>
        <text
          x="38"
          y="38"
          dy="0.35em"
          textAnchor="middle"
          className="fill-foreground text-[15px] font-semibold"
        >
          {pct === null ? "—" : `${pct}%`}
        </text>
      </svg>
      <span className="text-xs text-muted-foreground">{label}</span>
    </div>
  );
}
