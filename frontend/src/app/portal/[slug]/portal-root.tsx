"use client";

import { LifeBuoy, MessageCircle } from "lucide-react";
import Link from "next/link";

import { LogoMark } from "@/components/brand";
import { PageTransition } from "@/components/motion";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { ThemeToggle } from "@/components/app-shell/theme-toggle";
import { FullPageLoader } from "@/components/full-page-loader";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { PortalProvider, usePortal } from "@/lib/portal/portal-provider";

import { PortalLiveUpdates } from "./portal-live-updates";

// Pages a signed-out visitor may open.
const PUBLIC_PAGES = new Set(["login", "register", "verify", "forgot-password", "reset-password"]);

export function PortalRoot({ children }: { children: React.ReactNode }) {
  const { slug } = useParams<{ slug: string }>();
  return (
    <PortalProvider key={slug} slug={slug}>
      <PortalFrame>{children}</PortalFrame>
    </PortalProvider>
  );
}

function PortalFrame({ children }: { children: React.ReactNode }) {
  const { info, infoError, status, customer, signOut, href } = usePortal();
  const pathname = usePathname();
  const router = useRouter();
  const page = pathname.split("/")[3] ?? "";
  const isPublic = PUBLIC_PAGES.has(page);

  useEffect(() => {
    if (status === "anonymous" && !isPublic) {
      router.replace(`${href("/login")}?next=${encodeURIComponent(pathname)}`);
    }
    if (status === "authenticated" && (page === "login" || page === "register")) {
      // Go back to the page that asked for sign-in, if it is in this portal.
      const next = new URLSearchParams(window.location.search).get("next");
      router.replace(next?.startsWith(href("/")) ? next : href());
    }
  }, [status, isPublic, page, pathname, router, href]);

  if (infoError instanceof ApiError && infoError.status === 404) {
    return (
      <div className="flex min-h-svh flex-col items-center justify-center gap-2 p-6 text-center">
        <LifeBuoy className="size-8 text-muted-foreground" aria-hidden />
        <h1 className="text-lg font-semibold">This support portal does not exist</h1>
        <p className="text-sm text-muted-foreground">Check the link you were given.</p>
      </div>
    );
  }
  if (!info || status === "loading" || (status === "anonymous" && !isPublic)) {
    return <FullPageLoader />;
  }

  return (
    <div className="ambient flex min-h-svh flex-col">
      <header className="glass sticky top-0 z-30 border-x-0 border-t-0">
        <div className="mx-auto flex h-14 max-w-5xl items-center gap-3 px-4">
          <Link href={href()} className="flex min-w-0 items-center gap-2 font-semibold">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-[image:var(--ai-gradient)] text-white shadow-[0_4px_12px_-4px_rgb(37_99_235/0.6)]">
              <LifeBuoy className="size-4" aria-hidden />
            </span>
            <span className="truncate">{info.name}</span>
            <span className="hidden shrink-0 font-normal text-muted-foreground sm:inline">
              Help center
            </span>
          </Link>
          <div className="ml-auto flex items-center gap-1">
            {status === "authenticated" ? (
              <>
                {info.chat_enabled ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    nativeButton={false}
                    render={<Link href={href("/chat")} />}
                  >
                    <MessageCircle aria-hidden /> Ask the assistant
                  </Button>
                ) : null}
                <span className="hidden truncate text-sm text-muted-foreground md:inline">
                  {customer?.email}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={async () => {
                    await signOut();
                    router.replace(href("/login"));
                  }}
                >
                  Sign out
                </Button>
              </>
            ) : null}
            <ThemeToggle />
          </div>
        </div>
      </header>
      {status === "authenticated" ? <PortalLiveUpdates /> : null}
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8">
        <PageTransition>{children}</PageTransition>
      </main>
      <footer className="flex items-center justify-center gap-1.5 py-6 text-xs text-muted-foreground">
        <LogoMark className="size-4" /> Powered by SupportAI ·{" "}
        <Link href="/privacy" className="hover:underline">
          Privacy
        </Link>
      </footer>
    </div>
  );
}
