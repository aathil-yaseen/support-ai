import { useId } from "react";

import { cn } from "@/lib/utils";

// A fixed, hand-placed constellation (no randomness, so server and client render the same).
const NODES: [number, number, number][] = [
  [8, 18, 2.2],
  [22, 9, 1.6],
  [34, 24, 2.6],
  [18, 38, 1.8],
  [46, 12, 1.5],
  [58, 30, 2.4],
  [42, 46, 2],
  [70, 14, 1.8],
  [82, 34, 2.6],
  [66, 52, 1.6],
  [90, 60, 2],
  [28, 62, 2.4],
  [52, 70, 1.8],
  [76, 78, 2.2],
  [12, 80, 1.6],
  [38, 88, 2],
  [62, 92, 1.5],
  [94, 86, 1.8],
];
const LINKS: [number, number][] = [
  [0, 1],
  [0, 3],
  [1, 2],
  [2, 3],
  [2, 4],
  [2, 5],
  [4, 7],
  [5, 6],
  [5, 8],
  [7, 8],
  [6, 9],
  [8, 9],
  [8, 10],
  [9, 10],
  [3, 11],
  [6, 11],
  [11, 12],
  [9, 12],
  [12, 13],
  [10, 13],
  [11, 14],
  [14, 15],
  [12, 15],
  [15, 16],
  [13, 16],
  [13, 17],
  [10, 17],
];

/** Decorative neural-network field: faint links, softly drifting nodes, one travelling pulse. */
export function NeuralField({
  className,
  tone = "light",
}: {
  className?: string;
  tone?: "light" | "dark";
}) {
  const id = `nf-pulse-${useId().replace(/:/g, "")}`;
  const line = tone === "dark" ? "rgb(191 219 254 / 0.22)" : "rgb(37 99 235 / 0.16)";
  const node = tone === "dark" ? "#bfdbfe" : "#3b82f6";
  return (
    <svg
      viewBox="0 0 100 100"
      preserveAspectRatio="xMidYMid slice"
      className={cn("pointer-events-none absolute inset-0 size-full", className)}
      aria-hidden
    >
      {LINKS.map(([a, b], i) => (
        <line
          key={i}
          x1={NODES[a][0]}
          y1={NODES[a][1]}
          x2={NODES[b][0]}
          y2={NODES[b][1]}
          stroke={line}
          strokeWidth={0.18}
        />
      ))}
      {/* a signal travelling along one path */}
      <path
        d={`M${NODES[0][0]} ${NODES[0][1]} L${NODES[2][0]} ${NODES[2][1]} L${NODES[5][0]} ${NODES[5][1]} L${NODES[8][0]} ${NODES[8][1]} L${NODES[10][0]} ${NODES[10][1]}`}
        fill="none"
        stroke={`url(#${id})`}
        strokeWidth={0.45}
        strokeLinecap="round"
        strokeDasharray="8 140"
        style={{ animation: "nf-travel 6s linear infinite" }}
      />
      <defs>
        <linearGradient id={id}>
          <stop offset="0" stopColor="#38bdf8" stopOpacity="0" />
          <stop offset="1" stopColor="#38bdf8" />
        </linearGradient>
      </defs>
      {NODES.map(([x, y, r], i) => (
        <circle
          key={i}
          cx={x}
          cy={y}
          r={r * 0.32}
          fill={node}
          opacity={0.35 + (i % 3) * 0.15}
          style={
            {
              animation: `drift ${7 + (i % 5)}s ease-in-out ${i * 0.3}s infinite`,
              "--dx": `${(i % 2 ? 1 : -1) * 0.6}px`,
              "--dy": `${(i % 3 ? -1 : 1) * 0.8}px`,
            } as React.CSSProperties
          }
        />
      ))}
    </svg>
  );
}
