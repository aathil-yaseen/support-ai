import type { Metadata } from "next";
import { Suspense } from "react";

import { TicketWorkspace } from "./ticket-workspace";

export const metadata: Metadata = { title: "Ticket" };

export default function TicketPage() {
  return (
    <Suspense>
      <TicketWorkspace />
    </Suspense>
  );
}
