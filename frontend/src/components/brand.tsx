import { useId } from "react";

import { cn } from "@/lib/utils";

/** The SupportAI mark: a speech bubble whose tail becomes an intelligence node. */
export function LogoMark({ className }: { className?: string }) {
  // Unique per copy: a shared id breaks when the first copy sits in a hidden sidebar.
  const id = `sa-mark-${useId().replace(/:/g, "")}`;
  return (
    <svg viewBox="0 0 32 32" className={cn("size-7", className)} aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#38bdf8" />
          <stop offset="0.5" stopColor="#2563eb" />
          <stop offset="1" stopColor="#4f46e5" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${id})`} />
      <path
        d="M9 12.5a4.5 4.5 0 0 1 4.5-4.5h5A4.5 4.5 0 0 1 23 12.5v3a4.5 4.5 0 0 1-4.5 4.5H15l-4 3.5V19.4A4.5 4.5 0 0 1 9 15.5z"
        fill="none"
        stroke="white"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <circle cx="13.5" cy="14" r="1.3" fill="white" />
      <circle cx="18.5" cy="14" r="1.3" fill="white" opacity="0.75" />
      <circle cx="23.5" cy="7.5" r="2" fill="white" />
      <path d="M21.9 9.1 20 11" stroke="white" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  );
}

export function Brand({ className, compact }: { className?: string; compact?: boolean }) {
  return (
    <span className={cn("flex items-center gap-2.5 font-semibold tracking-tight", className)}>
      <LogoMark />
      {compact ? null : (
        <span className="text-[15px]">
          Support<span className="text-ai">AI</span>
        </span>
      )}
    </span>
  );
}
