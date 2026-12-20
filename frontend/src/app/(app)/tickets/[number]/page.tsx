import type { Metadata } from "next";
import { Suspense } from "react";

import { TicketWorkspace } from "./ticket-workspace";

// Shown only after the sign-in check in the browser, so it can't be validated for instant
// navigation at build time (Next's documented opt-out for auth-gated segments).
export const instant = false;

export const metadata: Metadata = { title: "Ticket" };

export default function TicketPage() {
  return (
    <Suspense>
      <TicketWorkspace />
    </Suspense>
  );
}
