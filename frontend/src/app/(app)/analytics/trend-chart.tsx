"use client";

import { useEffect, useId, useRef, useState } from "react";

export type Series = { key: string; label: string; color: string; values: number[] };

const W = 720;
const H = 220;
const PAD = { top: 12, right: 72, bottom: 24, left: 32 };

function niceMax(max: number) {
  if (max <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(max));
  return Math.ceil(max / step) * step;
}

/** A small line chart: one y axis, a legend, end labels and a hover crosshair. */
export function TrendChart({
  labels,
  series,
  formatLabel,
}: {
  labels: string[];
  series: Series[];
  formatLabel: (label: string) => string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const titleId = useId();
  const scroller = useRef<HTMLDivElement>(null);
  // On narrow screens, open at the most recent days.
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
  // Name the lines at their ends only when the ends sit apart; the legend always names them.
  const ends = series.map((s) => y(s.values.at(-1) ?? 0)).sort((a, b) => a - b);
  const endLabelsFit = ends.every((v, i) => i === 0 || v - ends[i - 1] >= 14);

  return (
    <div className="viz">
      <ul className="mb-2 flex flex-wrap gap-4 text-xs text-muted-foreground" aria-hidden>
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 rounded" style={{ background: s.color }} />
            {s.label}
          </li>
        ))}
      </ul>
      {/* Below ~560px the chart keeps its width and scrolls, so axis text stays readable. */}
      <div ref={scroller} className="-mx-1 overflow-x-auto px-1">
        <div className="relative min-w-[560px]">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="h-auto w-full touch-pan-x select-none"
            role="img"
            aria-labelledby={titleId}
            onMouseLeave={() => setHover(null)}
            onPointerMove={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              const px = ((e.clientX - box.left) / box.width) * W;
              const i = Math.round(((px - PAD.left) / (W - PAD.left - PAD.right)) * (n - 1));
              setHover(Math.min(n - 1, Math.max(0, i)));
            }}
          >
            <title id={titleId}>
              {series.map((s) => `${s.label}: ${s.values.reduce((a, b) => a + b, 0)}`).join(", ")}
            </title>
            {ticks.map((t) => (
              <g key={t}>
                <line
                  x1={PAD.left}
                  x2={W - PAD.right}
                  y1={y(t)}
                  y2={y(t)}
                  className="stroke-border"
                  strokeWidth={1}
                />
                <text
                  x={PAD.left - 6}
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
            {series.map((s) => (
              <polyline
                key={s.key}
                points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")}
                fill="none"
                stroke={s.color}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            ))}
            {endLabelsFit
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
                  strokeWidth={1}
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
              className="pointer-events-none absolute top-2 rounded-md border bg-popover px-2.5 py-1.5 text-xs shadow-sm"
              style={{
                left: `${(x(hover) / W) * 100}%`,
                transform: hover > n / 2 ? "translateX(calc(-100% - 8px))" : "translateX(8px)",
              }}
            >
              <p className="font-medium">{formatLabel(labels[hover])}</p>
              {series.map((s) => (
                <p key={s.key} className="flex items-center gap-1.5">
                  <span className="size-2 rounded-full" style={{ background: s.color }} />
                  {s.label}: <span className="tabular-nums">{s.values[hover]}</span>
                </p>
              ))}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
