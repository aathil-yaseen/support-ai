import { cn } from "cn";

// A span (display: block) so a placeholder is valid inside text elements such as <p> too.
function Skeleton({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="skeleton"
      aria-hidden
      className={cn("shimmer block rounded-lg", className)}
      {...props}
    />
  );
}

export { Skeleton };
