import type { Metadata } from "next";

import { AnalyticsView } from "./analytics-view";

// Shown only after the sign-in check in the browser, so it can't be validated for instant
// navigation at build time (Next's documented opt-out for auth-gated segments).
export const instant = false;

export const metadata: Metadata = { title: "Analytics" };

export default function AnalyticsPage() {
  return <AnalyticsView />;
}
