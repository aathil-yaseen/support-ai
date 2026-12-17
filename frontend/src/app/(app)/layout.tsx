import { Suspense } from "react";

import { AppGuard } from "@/components/app-guard";
import { FullPageLoader } from "@/components/full-page-loader";

// The guard reads the current URL (for the sign-in redirect), which is only known at request
// time on dynamic routes, so it renders inside a Suspense boundary.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageLoader />}>
      <AppGuard>{children}</AppGuard>
    </Suspense>
  );
}
