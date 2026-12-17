import { Suspense } from "react";

import { FullPageLoader } from "@/components/full-page-loader";

import { PortalRoot } from "./portal-root";

// The customer portal of one workspace. The slug is read on the client (it is only known at
// request time), so the portal renders inside a Suspense boundary.
export default function PortalLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageLoader />}>
      <PortalRoot>{children}</PortalRoot>
    </Suspense>
  );
}
