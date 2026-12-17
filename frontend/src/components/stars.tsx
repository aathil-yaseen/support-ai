import { Star } from "lucide-react";

import { cn } from "@/lib/utils";

/** A read-only 1-5 star rating. */
export function Stars({ value }: { value: number }) {
  return (
    <span className="inline-flex" aria-label={`${value} of 5`}>
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          className={cn(
            "size-4",
            n <= value ? "fill-amber-400 text-amber-400" : "text-muted-foreground/40",
          )}
          aria-hidden
        />
      ))}
    </span>
  );
}
