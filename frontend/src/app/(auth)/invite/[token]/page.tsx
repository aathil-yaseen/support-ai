import type { Metadata } from "next";
import { Suspense } from "react";

import { InviteForm } from "./invite-form";

export const metadata: Metadata = { title: "Join a workspace" };

export default function InvitePage() {
  return (
    <Suspense>
      <InviteForm />
    </Suspense>
  );
}
