import type { TicketPriority, TicketStatus } from "@/lib/tickets/labels";
import { PRIORITY_LABELS, STATUS_LABELS } from "@/lib/tickets/labels";
import { cn } from "@/lib/utils";

/** Signal-strength bars for priority; critical gets a filled alert square. */
export function PriorityIcon({
  priority,
  className,
}: {
  priority: TicketPriority;
  className?: string;
}) {
  const label = `${PRIORITY_LABELS[priority]} priority`;
  if (priority === "CRITICAL") {
    return (
      <svg
        viewBox="0 0 16 16"
        className={cn("size-4 shrink-0", className)}
        role="img"
        aria-label={label}
      >
        <title>{label}</title>
        <rect x="1.5" y="1.5" width="13" height="13" rx="3.5" className="fill-destructive" />
        <rect x="7.25" y="4" width="1.5" height="5" rx="0.75" fill="white" />
        <circle cx="8" cy="11.25" r="0.9" fill="white" />
      </svg>
    );
  }
  const level = { LOW: 1, MEDIUM: 2, HIGH: 3 }[priority];
  return (
    <svg
      viewBox="0 0 16 16"
      className={cn("size-4 shrink-0", className)}
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      {[0, 1, 2].map((i) => (
        <rect
          key={i}
          x={2 + i * 4.5}
          y={10 - i * 3.5}
          width="3"
          height={4 + i * 3.5}
          rx="1"
          className={i < level ? "fill-foreground/75" : "fill-foreground/15"}
        />
      ))}
    </svg>
  );
}

/** A ring that fills as the ticket moves along: open, in progress, waiting, resolved, closed. */
export function StatusIcon({ status, className }: { status: TicketStatus; className?: string }) {
  const label = STATUS_LABELS[status];
  const tone = {
    OPEN: "text-sky-600 dark:text-sky-400",
    IN_PROGRESS: "text-primary",
    WAITING_FOR_CUSTOMER: "text-amber-600 dark:text-amber-400",
    RESOLVED: "text-emerald-600 dark:text-emerald-400",
    CLOSED: "text-muted-foreground",
  }[status];
  const fill = { OPEN: 0, IN_PROGRESS: 0.5, WAITING_FOR_CUSTOMER: 0.75, RESOLVED: 1, CLOSED: 1 }[
    status
  ];
  const r = 3.5;
  const c = 2 * Math.PI * r;
  return (
    <svg
      viewBox="0 0 16 16"
      className={cn("size-4 shrink-0", tone, className)}
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      <circle cx="8" cy="8" r="6.25" fill="none" stroke="currentColor" strokeWidth="1.5" />
      {fill === 1 ? (
        <>
          <circle cx="8" cy="8" r="6.25" fill="currentColor" />
          {status === "RESOLVED" ? (
            <path
              d="M5.2 8.2l1.9 1.9 3.7-4"
              fill="none"
              stroke="white"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ) : (
            <path
              d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8"
              stroke="white"
              strokeWidth="1.4"
              strokeLinecap="round"
            />
          )}
        </>
      ) : fill > 0 ? (
        <circle
          cx="8"
          cy="8"
          r={r}
          fill="none"
          stroke="currentColor"
          strokeWidth={r * 2}
          strokeDasharray={`${c * fill} ${c}`}
          transform="rotate(-90 8 8)"
        />
      ) : null}
    </svg>
  );
}
