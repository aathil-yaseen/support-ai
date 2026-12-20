import { cn } from "@/lib/utils";

export type OrbState = "idle" | "thinking" | "off";

/**
 * The SupportAI intelligence orb: layered light, a slowly turning conic ring and a breathing
 * core. Pure CSS and SVG (no canvas), decorative only. "thinking" turns faster while the AI is
 * working; "off" is still and desaturated when AI is not configured. Respects reduced motion.
 */
export function AiOrb({
  size = 96,
  state = "idle",
  className,
}: {
  size?: number;
  state?: OrbState;
  className?: string;
}) {
  const off = state === "off";
  const spin = state === "thinking" ? "3.2s" : "14s";
  return (
    <span
      aria-hidden
      className={cn(
        "relative inline-block shrink-0",
        off && "grayscale-[0.85] opacity-70",
        className,
      )}
      style={{ width: size, height: size }}
    >
      {/* ambient glow */}
      <span
        className="absolute -inset-[35%] rounded-full blur-2xl"
        style={{
          background:
            "radial-gradient(circle, rgb(56 189 248 / 0.35), rgb(59 130 246 / 0.18) 45%, transparent 70%)",
          animation: off ? undefined : "orb-breathe 5s ease-in-out infinite",
        }}
      />
      {/* conic ring */}
      <span
        className="absolute inset-0 rounded-full"
        style={{
          background: "conic-gradient(from 0deg, #38bdf8, #2563eb, #6366f1, #a5b4fc, #38bdf8)",
          animation: off ? undefined : `orb-spin ${spin} linear infinite`,
          mask: "radial-gradient(circle, transparent 58%, black 60%, black 70%, transparent 72%)",
          WebkitMask:
            "radial-gradient(circle, transparent 58%, black 60%, black 70%, transparent 72%)",
          opacity: 0.9,
        }}
      />
      {/* core sphere */}
      <span
        className="absolute inset-[18%] rounded-full shadow-[inset_0_-6px_18px_rgb(30_58_138/0.45),0_10px_30px_-8px_rgb(37_99_235/0.6)]"
        style={{
          background:
            "radial-gradient(circle at 32% 28%, #ffffff 0%, #bfdbfe 18%, #60a5fa 42%, #2563eb 68%, #312e81 100%)",
          animation: off ? undefined : "orb-breathe 4s ease-in-out infinite",
        }}
      />
      {/* orbiting node */}
      <span
        className="absolute inset-0"
        style={{
          animation: off
            ? undefined
            : `orb-spin ${state === "thinking" ? "1.6s" : "7s"} linear infinite`,
        }}
      >
        <span className="absolute top-[4%] left-1/2 size-[7%] -translate-x-1/2 rounded-full bg-white shadow-[0_0_10px_3px_rgb(56_189_248/0.8)]" />
      </span>
    </span>
  );
}

/** Three dots that pulse in turn: the AI is working. */
export function ThinkingDots({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1", className)} aria-hidden>
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          className="size-1.5 rounded-full bg-[var(--ai-2)]"
          style={{ animation: `orb-breathe 1.2s ease-in-out ${i * 0.18}s infinite` }}
        />
      ))}
    </span>
  );
}
