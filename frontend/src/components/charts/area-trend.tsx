"use client";

import { motion } from "motion/react";
import { useEffect, useId, useRef, useState } from "react";

export type Series = { key: string; label: string; color: string; values: number[] };

const W = 720;
const PAD = { top: 12, right: 72, bottom: 24, left: 32 };

function niceMax(max: number) {
  if (max <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(max));
  return Math.ceil(max / step) * step;
}

function smooth(points: [number, number][]) {
  // Monotone-ish cubic through the points: soft curves without overshooting below zero.
  if (points.length < 2) return points.map(([x, y]) => `M${x},${y}`).join("");
  let d = `M${points[0][0]},${points[0][1]}`;
  for (let i = 1; i < points.length; i++) {
    const [x0, y0] = points[i - 1];
    const [x1, y1] = points[i];
    const cx = (x0 + x1) / 2;
    d += ` C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
  }
  return d;
}

/**
 * Line + soft area chart: one y axis, legend, end labels when they fit, a hover crosshair with
 * tooltip, and lines that draw in on first view. Narrow screens keep a readable width and scroll.
 */
export function AreaTrend({
  labels,
  series,
  formatLabel,
  height = 220,
  area = true,
}: {
  labels: string[];
  series: Series[];
  formatLabel: (label: string) => string;
  height?: number;
  area?: boolean;
}) {
  const H = height;
  const [hover, setHover] = useState<number | null>(null);
  const uid = useId().replace(/:/g, "");
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [labels.length]);

  const n = labels.length;
  const max = niceMax(Math.max(1, ...series.flatMap((s) => s.values)));
  const x = (i: number) => PAD.left + (n <= 1 ? 0 : (i / (n - 1)) * (W - PAD.left - PAD.right));
  const y = (v: number) => PAD.top + (1 - v / max) * (H - PAD.top - PAD.bottom);
  const ticks = [0, max / 2, max];
  const every = Math.max(1, Math.ceil(n / 6));
  const ends = series.map((s) => y(s.values.at(-1) ?? 0)).sort((a, b) => a - b);
  const endLabelsFit = ends.every((v, i) => i === 0 || v - ends[i - 1] >= 14);

  return (
    <div>
      {series.length > 1 ? (
        <ul className="mb-2 flex flex-wrap gap-4 text-xs text-muted-foreground" aria-hidden>
          {series.map((s) => (
            <li key={s.key} className="flex items-center gap-1.5">
              <span className="h-0.5 w-4 rounded" style={{ background: s.color }} />
              {s.label}
            </li>
          ))}
        </ul>
      ) : null}
      <div ref={scroller} className="-mx-1 overflow-x-auto px-1">
        <div className="relative min-w-[560px]">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="h-auto w-full touch-pan-x select-none"
            role="img"
            aria-label={series
              .map((s) => `${s.label}: ${s.values.reduce((a, b) => a + b, 0)} in total`)
              .join(", ")}
            onMouseLeave={() => setHover(null)}
            onPointerMove={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              const px = ((e.clientX - box.left) / box.width) * W;
              const i = Math.round(((px - PAD.left) / (W - PAD.left - PAD.right)) * (n - 1));
              setHover(Math.min(n - 1, Math.max(0, i)));
            }}
          >
            <defs>
              {series.map((s) => (
                <linearGradient key={s.key} id={`${uid}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor={s.color} stopOpacity="0.22" />
                  <stop offset="1" stopColor={s.color} stopOpacity="0" />
                </linearGradient>
              ))}
            </defs>
            {ticks.map((t) => (
              <g key={t}>
                <line
                  x1={PAD.left}
                  x2={W - PAD.right}
                  y1={y(t)}
                  y2={y(t)}
                  className="stroke-border"
                  strokeDasharray={t === 0 ? undefined : "2 4"}
                />
                <text
                  x={PAD.left - 8}
                  y={y(t)}
                  dy="0.32em"
                  textAnchor="end"
                  className="fill-muted-foreground text-[10px]"
                >
                  {Math.round(t)}
                </text>
              </g>
            ))}
            {labels.map((l, i) =>
              i % every === 0 || i === n - 1 ? (
                <text
                  key={l}
                  x={x(i)}
                  y={H - 6}
                  textAnchor="middle"
                  className="fill-muted-foreground text-[10px]"
                >
                  {formatLabel(l)}
                </text>
              ) : null,
            )}
            {series.map((s, si) => {
              const pts = s.values.map((v, i) => [x(i), y(v)] as [number, number]);
              const line = smooth(pts);
              return (
                <g key={s.key}>
                  {area ? (
                    <motion.path
                      d={`${line} L${x(n - 1)},${y(0)} L${x(0)},${y(0)} Z`}
                      fill={`url(#${uid}-${s.key})`}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ duration: 0.6, delay: 0.3 + si * 0.1 }}
                    />
                  ) : null}
                  <motion.path
                    d={line}
                    fill="none"
                    stroke={s.color}
                    strokeWidth={2}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    initial={{ pathLength: 0 }}
                    animate={{ pathLength: 1 }}
                    transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1], delay: si * 0.1 }}
                  />
                </g>
              );
            })}
            {endLabelsFit && series.length > 1
              ? series.map((s) => (
                  <text
                    key={s.key}
                    x={x(n - 1) + 8}
                    y={y(s.values.at(-1) ?? 0)}
                    dy="0.32em"
                    className="fill-foreground text-[11px]"
                  >
                    {s.label}
                  </text>
                ))
              : null}
            {hover !== null ? (
              <g>
                <line
                  x1={x(hover)}
                  x2={x(hover)}
                  y1={PAD.top}
                  y2={H - PAD.bottom}
                  className="stroke-muted-foreground"
                  strokeDasharray="3 3"
                />
                {series.map((s) => (
                  <circle
                    key={s.key}
                    cx={x(hover)}
                    cy={y(s.values[hover])}
                    r={4}
                    fill={s.color}
                    className="stroke-card"
                    strokeWidth={2}
                  />
                ))}
              </g>
            ) : null}
          </svg>
          {hover !== null ? (
            <div
              className="pointer-events-none absolute top-2 rounded-lg border bg-popover/95 px-2.5 py-1.5 text-xs shadow-[var(--shadow-lift)] backdrop-blur"
              style={{
                left: `${(x(hover) / W) * 100}%`,
                transform: hover > n / 2 ? "translateX(calc(-100% - 10px))" : "translateX(10px)",
              }}
            >
              <p className="font-medium">{formatLabel(labels[hover])}</p>
              {series.map((s) => (
                <p key={s.key} className="flex items-center gap-1.5">
                  <span className="size-2 rounded-full" style={{ background: s.color }} />
                  {s.label}: <span className="font-medium tabular-nums">{s.values[hover]}</span>
                </p>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
