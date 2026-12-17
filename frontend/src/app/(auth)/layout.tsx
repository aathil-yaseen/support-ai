import Link from "next/link";

import { Brand } from "@/components/brand";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 bg-muted/40 p-6">
      <Link href="/" aria-label="SupportAI home">
        <Brand className="text-lg" />
      </Link>
      <main className="w-full max-w-sm">{children}</main>
      <p className="text-xs text-muted-foreground">
        <Link href="/privacy" className="hover:underline">
          Privacy
        </Link>
        {" · "}
        <Link href="/terms" className="hover:underline">
          Terms
        </Link>
        {" · "}
        <Link href="/data-deletion" className="hover:underline">
          Data deletion
        </Link>
      </p>
    </div>
  );
}
