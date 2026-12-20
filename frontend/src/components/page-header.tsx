import type { LucideIcon } from "lucide-react";

export function PageHeader({
  title,
  description,
  actions,
  icon: Icon,
}: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  icon?: LucideIcon;
}) {
  return (
    <div className="mb-7 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex min-w-0 items-center gap-3.5">
        {Icon ? (
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-[color-mix(in_oklab,var(--ring)_25%,var(--border))] bg-[linear-gradient(160deg,var(--card),var(--secondary))] text-primary shadow-[var(--shadow-soft)]">
            <Icon className="size-5" aria-hidden />
          </span>
        ) : null}
        <div className="min-w-0">
          <h1 className="text-[26px] leading-tight font-semibold tracking-[-0.02em]">{title}</h1>
          {description ? (
            <div className="mt-0.5 text-sm text-muted-foreground">{description}</div>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}
