import type { Metadata } from "next";
import { Suspense } from "react";

import { InboxView } from "./inbox-view";

// Shown only after the sign-in check in the browser, so it can't be validated for instant
// navigation at build time (Next's documented opt-out for auth-gated segments).
export const instant = false;

export const metadata: Metadata = { title: "Inbox" };

export default function InboxPage() {
  return (
    <Suspense>
      <InboxView />
    </Suspense>
  );
}
