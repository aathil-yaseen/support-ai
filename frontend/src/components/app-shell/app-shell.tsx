"use client";

import { Dialog as DialogPrimitive } from "@base-ui/react/dialog";
import {
  BarChart3,
  BookOpen,
  Gauge,
  Inbox,
  LayoutDashboard,
  Menu,
  MessagesSquare,
  PanelLeftClose,
  PanelLeftOpen,
  ScrollText,
  Settings,
  Users,
  X,
} from "lucide-react";
import { motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, useSyncExternalStore } from "react";

import { Brand } from "@/components/brand";
import { PageTransition, SPRING } from "@/components/motion";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useTicketCounts } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { cn } from "@/lib/utils";

import { ThemeToggle } from "./theme-toggle";
import { UserMenu } from "./user-menu";
import { WorkspaceSwitcher } from "./workspace-switcher";

type Item = {
  href: string;
  label: string;
  icon: typeof Inbox;
  permission: string | null;
  count?: "unassigned";
};

const GROUPS: { label: string; items: Item[] }[] = [
  {
    label: "Support",
    items: [
      { href: "/home", label: "Command center", icon: LayoutDashboard, permission: null },
      {
        href: "/inbox",
        label: "Inbox",
        icon: Inbox,
        permission: "tickets:read",
        count: "unassigned",
      },
      {
        href: "/conversations",
        label: "AI chats",
        icon: MessagesSquare,
        permission: "tickets:read",
      },
      { href: "/knowledge", label: "Knowledge base", icon: BookOpen, permission: "knowledge:read" },
    ],
  },
  {
    label: "Insights",
    items: [
      { href: "/analytics", label: "Analytics", icon: BarChart3, permission: "tickets:read" },
      { href: "/ai-usage", label: "AI usage", icon: Gauge, permission: "audit:read" },
    ],
  },
  {
    label: "Workspace",
    items: [
      { href: "/members", label: "Members", icon: Users, permission: "members:read" },
      { href: "/audit", label: "Audit log", icon: ScrollText, permission: "audit:read" },
      { href: "/settings", label: "Settings", icon: Settings, permission: "org:read" },
    ],
  },
];

const COLLAPSE_KEY = "supportai.sidebar.collapsed";

// The collapsed state lives in localStorage; this store keeps every reader in step with it.
function subscribeCollapse(onChange: () => void) {
  window.addEventListener(COLLAPSE_KEY, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(COLLAPSE_KEY, onChange);
    window.removeEventListener("storage", onChange);
  };
}
const readCollapse = () => localStorage.getItem(COLLAPSE_KEY) === "1";

function isActive(pathname: string, href: string) {
  return (
    pathname === href ||
    pathname.startsWith(`${href}/`) ||
    (href === "/inbox" && pathname.startsWith("/tickets/"))
  );
}

function NavList({
  collapsed,
  layoutId,
  onNavigate,
}: {
  collapsed: boolean;
  layoutId: string;
  onNavigate?: () => void;
}) {
  const { can } = useAuth();
  const pathname = usePathname();
  const counts = useTicketCounts();

  return (
    <nav aria-label="Main" className="flex flex-col gap-5">
      {GROUPS.map((group) => {
        const items = group.items.filter((i) => i.permission === null || can(i.permission));
        if (!items.length) return null;
        return (
          <div key={group.label} className="flex flex-col gap-0.5">
            <p
              className={cn(
                "mb-1 px-3 text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase transition-opacity duration-200",
                collapsed && "opacity-0",
              )}
              aria-hidden={collapsed}
            >
              {group.label}
            </p>
            {items.map(({ href, label, icon: Icon, count }) => {
              const active = isActive(pathname, href);
              const n = count ? counts.data?.[count] : undefined;
              const link = (
                <Link
                  href={href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  aria-label={collapsed ? label : undefined}
                  className={cn(
                    "group relative flex h-9 items-center gap-3 rounded-lg px-3 text-sm font-medium transition-colors duration-150",
                    active ? "text-primary" : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {active ? (
                    <motion.span
                      layoutId={layoutId}
                      transition={SPRING}
                      className="absolute inset-0 rounded-lg border border-[color-mix(in_oklab,var(--ring)_30%,transparent)] bg-[linear-gradient(90deg,var(--secondary),color-mix(in_oklab,var(--secondary)_40%,transparent))] shadow-[0_1px_2px_rgb(37_99_235/0.08)]"
                    >
                      <span className="absolute top-1/2 left-0 h-4 w-[3px] -translate-y-1/2 rounded-r-full bg-[image:var(--ai-gradient)]" />
                    </motion.span>
                  ) : (
                    <span className="absolute inset-0 rounded-lg bg-muted opacity-0 transition-opacity duration-150 group-hover:opacity-100" />
                  )}
                  <Icon
                    className="relative size-[18px] shrink-0 transition-transform duration-200 group-hover:scale-110"
                    aria-hidden
                  />
                  <span
                    className={cn(
                      "relative flex-1 truncate transition-opacity duration-200",
                      collapsed && "sr-only",
                    )}
                  >
                    {label}
                  </span>
                  {n ? (
                    <span
                      className={cn(
                        "relative rounded-full bg-primary px-1.5 text-[11px] leading-5 font-semibold text-primary-foreground tabular-nums",
                        collapsed && "absolute top-0.5 right-0.5 px-1 text-[10px] leading-4",
                      )}
                      title={`${n} unassigned`}
                    >
                      {n}
                      <span className="sr-only"> unassigned</span>
                    </span>
                  ) : null}
                </Link>
              );
              return collapsed ? (
                <Tooltip key={href}>
                  <TooltipTrigger render={link} />
                  <TooltipContent side="right">{label}</TooltipContent>
                </Tooltip>
              ) : (
                <div key={href}>{link}</div>
              );
            })}
          </div>
        );
      })}
    </nav>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const collapsed = useSyncExternalStore(subscribeCollapse, readCollapse, () => false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const wide =
    pathname.startsWith("/inbox") || pathname.startsWith("/tickets/") || pathname === "/home";

  function toggle() {
    localStorage.setItem(COLLAPSE_KEY, collapsed ? "0" : "1");
    window.dispatchEvent(new Event(COLLAPSE_KEY));
  }

  return (
    <div className="ambient flex min-h-svh">
      {/* Desktop sidebar */}
      <motion.aside
        animate={{ width: collapsed ? 76 : 256 }}
        initial={false}
        transition={SPRING}
        className="sticky top-0 hidden h-svh shrink-0 flex-col gap-6 overflow-hidden border-r border-sidebar-border bg-sidebar/80 px-3 py-4 backdrop-blur-xl md:flex"
      >
        <Link href="/home" className="flex h-9 items-center px-2" aria-label="SupportAI home">
          <Brand compact={collapsed} />
        </Link>
        <div
          className={cn(
            "transition-opacity duration-200",
            collapsed && "pointer-events-none opacity-0",
          )}
        >
          {collapsed ? null : <WorkspaceSwitcher />}
        </div>
        <div className="-mx-1 flex-1 overflow-y-auto px-1">
          <NavList collapsed={collapsed} layoutId="nav-active" />
        </div>
        <button
          type="button"
          onClick={toggle}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          className="flex h-9 items-center gap-3 rounded-lg px-3 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none"
        >
          {collapsed ? (
            <PanelLeftOpen className="size-[18px]" aria-hidden />
          ) : (
            <PanelLeftClose className="size-[18px]" aria-hidden />
          )}
          <span className={cn(collapsed && "sr-only")}>Collapse</span>
        </button>
      </motion.aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="glass sticky top-0 z-30 border-x-0 border-t-0">
          <div className="flex h-14 items-center justify-between gap-3 px-4 md:px-8">
            <div className="flex items-center gap-2 md:hidden">
              <DialogPrimitive.Root open={mobileOpen} onOpenChange={setMobileOpen}>
                <DialogPrimitive.Trigger
                  aria-label="Open menu"
                  className="flex size-9 items-center justify-center rounded-lg hover:bg-muted focus-visible:ring-4 focus-visible:ring-ring/25 focus-visible:outline-none"
                >
                  <Menu className="size-5" aria-hidden />
                </DialogPrimitive.Trigger>
                <DialogPrimitive.Portal>
                  <DialogPrimitive.Backdrop className="fixed inset-0 z-50 bg-[rgb(16_42_67/0.25)] backdrop-blur-sm transition-opacity duration-200 data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
                  <DialogPrimitive.Popup className="fixed inset-y-0 left-0 z-50 flex w-[min(19rem,86vw)] flex-col gap-6 border-r bg-sidebar px-3 py-4 shadow-[var(--shadow-lift)] transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] data-[ending-style]:-translate-x-full data-[starting-style]:-translate-x-full">
                    <div className="flex items-center justify-between px-2">
                      <DialogPrimitive.Title render={<span />}>
                        <Brand />
                      </DialogPrimitive.Title>
                      <DialogPrimitive.Close
                        aria-label="Close menu"
                        className="flex size-9 items-center justify-center rounded-lg hover:bg-muted"
                      >
                        <X className="size-5" aria-hidden />
                      </DialogPrimitive.Close>
                    </div>
                    <WorkspaceSwitcher />
                    <div className="flex-1 overflow-y-auto">
                      <NavList
                        collapsed={false}
                        layoutId="nav-active-mobile"
                        onNavigate={() => setMobileOpen(false)}
                      />
                    </div>
                  </DialogPrimitive.Popup>
                </DialogPrimitive.Portal>
              </DialogPrimitive.Root>
              <Brand />
            </div>
            <div className="hidden md:block" />
            <div className="flex items-center gap-1">
              <ThemeToggle />
              <UserMenu />
            </div>
          </div>
        </header>
        <main
          className={cn(
            "mx-auto w-full flex-1 px-4 py-6 md:px-8 md:py-8",
            wide ? "max-w-[88rem]" : "max-w-6xl",
          )}
        >
          <PageTransition>{children}</PageTransition>
        </main>
      </div>
    </div>
  );
}
