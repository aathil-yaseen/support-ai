"use client";

import {
  BarChart3,
  BookOpen,
  Gauge,
  Home,
  Inbox,
  MessagesSquare,
  ScrollText,
  Settings,
  Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Brand } from "@/components/brand";
import { useAuth } from "@/lib/auth/auth-provider";
import { cn } from "@/lib/utils";

import { ThemeToggle } from "./theme-toggle";
import { UserMenu } from "./user-menu";
import { WorkspaceSwitcher } from "./workspace-switcher";

const NAV = [
  { href: "/home", label: "Home", icon: Home, permission: null },
  { href: "/inbox", label: "Inbox", icon: Inbox, permission: "tickets:read" },
  { href: "/analytics", label: "Analytics", icon: BarChart3, permission: "tickets:read" },
  { href: "/conversations", label: "AI chats", icon: MessagesSquare, permission: "tickets:read" },
  { href: "/knowledge", label: "Knowledge base", icon: BookOpen, permission: "knowledge:read" },
  { href: "/members", label: "Members", icon: Users, permission: "members:read" },
  { href: "/ai-usage", label: "AI usage", icon: Gauge, permission: "audit:read" },
  { href: "/audit", label: "Audit log", icon: ScrollText, permission: "audit:read" },
  { href: "/settings", label: "Settings", icon: Settings, permission: "org:read" },
] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const { can } = useAuth();
  const pathname = usePathname();
  const wide = pathname.startsWith("/inbox") || pathname.startsWith("/tickets/");
  const items = NAV.filter((item) => item.permission === null || can(item.permission));

  const nav = (orientation: "vertical" | "horizontal") => (
    <nav
      aria-label="Main"
      className={cn(
        "flex gap-1",
        orientation === "vertical" ? "flex-col" : "overflow-x-auto px-4 pb-2 md:hidden",
      )}
    >
      {items.map(({ href, label, icon: Icon }) => {
        const active =
          pathname === href ||
          pathname.startsWith(`${href}/`) ||
          (href === "/inbox" && pathname.startsWith("/tickets/"));
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex shrink-0 items-center gap-2 rounded-md px-2.5 py-1.5 text-sm font-medium transition-colors",
              active
                ? "bg-sidebar-accent text-sidebar-accent-foreground"
                : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-foreground",
            )}
          >
            <Icon className="size-4" aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-svh">
      <aside className="hidden w-60 shrink-0 flex-col gap-6 border-r bg-sidebar p-4 md:flex">
        <Link href="/home" className="px-1">
          <Brand />
        </Link>
        <WorkspaceSwitcher />
        {nav("vertical")}
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b bg-background/90 backdrop-blur">
          <div className="flex h-14 items-center justify-between gap-3 px-4 md:px-6">
            <div className="flex items-center gap-3 md:hidden">
              <Brand />
            </div>
            <div className="hidden md:block" />
            <div className="flex items-center gap-1">
              <ThemeToggle />
              <UserMenu />
            </div>
          </div>
          <div className="md:hidden">
            <div className="px-4 pb-2">
              <WorkspaceSwitcher />
            </div>
            {nav("horizontal")}
          </div>
        </header>
        <main className={cn("mx-auto w-full flex-1 p-4 md:p-8", wide ? "max-w-7xl" : "max-w-5xl")}>
          {children}
        </main>
      </div>
    </div>
  );
}
