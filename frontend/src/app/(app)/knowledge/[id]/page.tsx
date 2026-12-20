import type { Metadata } from "next";
import { Suspense } from "react";

import { SourceView } from "./source-view";

// Shown only after the sign-in check in the browser, so it can't be validated for instant
// navigation at build time (Next's documented opt-out for auth-gated segments).
export const instant = false;

export const metadata: Metadata = { title: "Knowledge source" };

export default function KnowledgeSourcePage() {
  return (
    <Suspense>
      <SourceView />
    </Suspense>
  );
}
