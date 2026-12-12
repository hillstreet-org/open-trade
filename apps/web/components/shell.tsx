"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  CandlestickChart,
  ChevronsLeft,
  ChevronsRight,
  Coins,
  FlaskConical,
  LayoutDashboard,
  LineChart,
  LogOut,
  PiggyBank,
  Radio,
  Scale,
  ShieldAlert,
  Sparkles,
  Wallet,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AccountMenu } from "@/components/account-menu";
import { AgentConsole } from "@/components/agent-console";
import { NotificationBell, NotificationsPanel } from "@/components/notifications-panel";
import { api, clearTokens, getToken } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { User } from "@/lib/types";

/**
 * One entry per thing. Related pages are grouped rather than duplicated:
 * profile, password, 2FA and sessions all live on `/settings/profile`, so there
 * is no separate "Security" entry and no second route to the same data.
 *
 * There is deliberately no "Workspace" group. Notifications, Integrations, AI
 * Providers, Profile & password and Settings live in the account menu in the
 * sidebar footer (see `AccountMenu`), so they are one click away without
 * occupying the navigation. The bell in the top bar opens notifications.
 *
 * AI Providers is the case that used to break this rule: it appeared both here
 * and in the account menu, pointing at two different pages that managed the
 * same rows. It now lives only in the account menu (`/settings/ai-providers`),
 * because provider keys are account configuration, not day-to-day trading
 * navigation - they are set up once and then left alone.
 */
type NavItem = {
  href: string;
  label: string;
  icon: typeof Activity;
};

const NAV: { group: string; items: NavItem[] }[] = [
  {
    group: "Trading",
    items: [
      { href: "/market", label: "Market Overview", icon: CandlestickChart },
      { href: "/market-data", label: "Market Data", icon: LineChart },
      { href: "/trade", label: "Paper Trading", icon: Activity },
      { href: "/portfolio", label: "Portfolio", icon: Wallet },
      { href: "/analytics", label: "Performance", icon: BarChart3 },
    ],
  },
  {
    group: "Intelligence",
    items: [
      { href: "/agent", label: "AI Agent", icon: Bot },
      { href: "/agent/layer", label: "Agent Layer", icon: Sparkles },
      { href: "/research", label: "Strategy Research", icon: FlaskConical },
      { href: "/risk", label: "Risk Monitoring", icon: ShieldAlert },
      { href: "/journal", label: "Trade Journal", icon: BookOpen },
    ],
  },
  {
    group: "Binance (read-only)",
    items: [
      { href: "/binance-monitoring", label: "Binance Monitoring", icon: Radio },
      { href: "/analytics/binance", label: "Earn Analytics", icon: PiggyBank },
      { href: "/earnings-history", label: "Earnings History", icon: Coins },
      { href: "/bot-history", label: "Bot History", icon: Bot },
      { href: "/portfolio-analytics", label: "Portfolio Analytics", icon: LineChart },
      { href: "/audit-reconciliation", label: "Audit & Reconciliation", icon: Scale },
    ],
  },
];

const FLAT = NAV.flatMap((g) => g.items);

const MIN_WIDTH = 200;
const MAX_WIDTH = 380;
const DEFAULT_WIDTH = 240;
const STORAGE_KEY = "opentrade.sidebar";

type SidebarState = { collapsed: boolean; width: number };

function readSidebar(): SidebarState {
  if (typeof window === "undefined") return { collapsed: false, width: DEFAULT_WIDTH };
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { collapsed: false, width: DEFAULT_WIDTH };
    const parsed = JSON.parse(raw) as Partial<SidebarState>;
    const width = Number(parsed.width);
    return {
      collapsed: Boolean(parsed.collapsed),
      width: Number.isFinite(width)
        ? Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, width))
        : DEFAULT_WIDTH,
    };
  } catch {
    return { collapsed: false, width: DEFAULT_WIDTH };
  }
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const [sidebar, setSidebar] = useState<SidebarState>({
    collapsed: false,
    width: DEFAULT_WIDTH,
  });
  const [hydrated, setHydrated] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  // Restore the persisted sidebar state after mount (localStorage is not
  // available during SSR, so this cannot be a lazy initialiser).
  useEffect(() => {
    setSidebar(readSidebar());
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(sidebar));
    } catch {
      // Private mode / quota: the sidebar still works, it just will not persist.
    }
  }, [sidebar, hydrated]);

  // Drag-to-resize. Listeners live on the document so the pointer can leave the
  // 4px handle without the drag dying.
  useEffect(() => {
    if (!dragging) return;
    function onMove(e: MouseEvent) {
      const next = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, e.clientX));
      setSidebar((s) => ({ ...s, width: next, collapsed: false }));
    }
    function onUp() {
      setDragging(false);
    }
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
    return () => {
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
  }, [dragging]);

  useEffect(() => {
    let cancelled = false;

    type ClerkWindow = Window & {
      Clerk?: { session?: { getToken?: () => Promise<string | null> } };
    };

    /** A Clerk session token, when Clerk is loaded and signed in. */
    async function readClerkToken(): Promise<string | null> {
      if (typeof window === "undefined") return null;
      const clerk = (window as ClerkWindow).Clerk;
      if (!clerk?.session?.getToken) return null;
      try {
        return (await clerk.session.getToken()) ?? null;
      } catch {
        return null;
      }
    }

    /** Wait briefly for Clerk to hydrate; returns null when it has no session. */
    async function waitForClerkToken(maxMs = 4000): Promise<string | null> {
      const start = Date.now();
      while (Date.now() - start < maxMs) {
        const token = await readClerkToken();
        if (token) return token;
        await new Promise((resolve) => setTimeout(resolve, 150));
      }
      return null;
    }

    async function boot() {
      // Clerk session wins when it has one; the legacy local session token
      // keeps the app working on deployments without Clerk.
      let token = getToken();
      if (!token) token = await readClerkToken();
      // ClerkProvider may not have created window.Clerk yet at mount; poll
      // for it instead of checking for its presence up front. Returns null
      // quickly enough on deployments without Clerk when no session appears.
      if (!token) token = await waitForClerkToken();
      if (!token) {
        router.replace("/login");
        return;
      }
      try {
        const u = await api.me();
        if (!cancelled) {
          setUser(u);
          setReady(true);
        }
      } catch {
        clearTokens();
        router.replace("/login");
      }
    }

    void boot();
    return () => {
      cancelled = true;
    };
  }, [router]);

  // The legacy /notifications route forwards here with #notifications; open
  // the panel when it appears. Other links (e.g. /market#notifications) work
  // the same way. `hashchange` covers in-app navigation after mount.
  useEffect(() => {
    function syncFromHash() {
      if (window.location.hash === "#notifications") setNotificationsOpen(true);
    }
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  // Close the mobile drawer on navigation.
  useEffect(() => {
    setMobileNavOpen(false);
  }, [pathname]);

  const openNotifications = useCallback(() => setNotificationsOpen((v) => !v), []);

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center text-xs text-slate-500">
        Loading workspace…
      </div>
    );
  }

  const collapsed = sidebar.collapsed;
  const width = collapsed ? 64 : sidebar.width;

  function renderNav(onNavigate?: () => void) {
    return (
      <nav className="flex-1 space-y-3 overflow-y-auto px-2 pb-4">
        {NAV.map((group) => (
          <div key={group.group}>
            {!collapsed && (
              <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-600">
                {group.group}
              </p>
            )}
            <div className="space-y-0.5">
              {group.items.map(({ href, label, icon: Icon }) => {
                const active =
                  pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <Link
                    key={href}
                    href={href}
                    title={collapsed ? label : undefined}
                    onClick={onNavigate}
                    className={cn(
                      "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] transition",
                      active
                        ? "bg-accent/10 font-medium text-accent"
                        : "text-slate-400 hover:bg-ink-800 hover:text-slate-200",
                      collapsed && "justify-center px-0",
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    {!collapsed && <span className="truncate">{label}</span>}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
    );
  }

  return (
    <div className="flex min-h-screen">
      {/* Desktop sidebar */}
      <aside
        style={{ width }}
        className="sticky top-0 hidden h-screen shrink-0 flex-col border-r border-ink-700/60 bg-ink-900/60 lg:flex"
      >
        <div
          className={cn(
            "flex items-center gap-2.5 py-4",
            collapsed ? "justify-center px-2" : "px-4",
          )}
        >
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <LayoutDashboard className="h-4 w-4" />
          </div>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold tracking-tight text-slate-100">
                Open Trade
              </p>
              <p className="text-2xs text-slate-500">Trading workspace</p>
            </div>
          )}
          <button
            type="button"
            onClick={() => setSidebar((s) => ({ ...s, collapsed: !s.collapsed }))}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cn(
              "rounded-md p-1 text-slate-500 transition hover:bg-ink-800 hover:text-slate-200",
              collapsed && "absolute right-1 top-1",
            )}
          >
            {collapsed ? (
              <ChevronsRight className="h-3.5 w-3.5" />
            ) : (
              <ChevronsLeft className="h-3.5 w-3.5" />
            )}
          </button>
        </div>

        {renderNav()}

        <div className={cn("border-t border-ink-700/60 p-3", collapsed && "px-1.5")}>
          <div
            className={cn(
              "flex items-center gap-2",
              collapsed ? "flex-col" : "justify-between px-1",
            )}
          >
            <div className="min-w-0 flex-1">
              <AccountMenu user={user} collapsed={collapsed} />
            </div>
            <button
              className="rounded-md p-1.5 text-slate-500 transition hover:bg-ink-800 hover:text-danger"
              title="Sign out"
              onClick={() => {
                clearTokens();
                router.replace("/login");
              }}
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Drag handle: 4px of grab area on the right edge. */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize sidebar"
          onMouseDown={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDoubleClick={() => setSidebar((s) => ({ ...s, width: DEFAULT_WIDTH }))}
          className={cn(
            "absolute right-0 top-0 h-full w-1 cursor-col-resize transition",
            dragging ? "bg-accent/60" : "bg-transparent hover:bg-accent/30",
            collapsed && "hidden",
          )}
        />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top bar: mobile menu, notification bell. */}
        <header className="sticky top-0 z-20 flex items-center gap-2 border-b border-ink-700/60 bg-ink-950/85 px-3 py-2 backdrop-blur">
          <button
            type="button"
            onClick={() => setMobileNavOpen((v) => !v)}
            className="rounded-md p-1.5 text-slate-400 transition hover:bg-ink-800 lg:hidden"
            aria-label="Toggle navigation"
          >
            <LayoutDashboard className="h-4 w-4" />
          </button>
          <span className="text-sm font-semibold text-slate-100 lg:hidden">Open Trade</span>

          <div className="relative ml-auto flex items-center gap-1">
            <NotificationBell onOpen={openNotifications} />
            <div className="lg:hidden">
              <AccountMenu
                user={user}
                placement="down"
                onOpenNotifications={() => setNotificationsOpen(true)}
              />
            </div>
            <NotificationsPanel
              open={notificationsOpen}
              onClose={() => setNotificationsOpen(false)}
            />
          </div>
        </header>

        {/* Mobile drawer */}
        {mobileNavOpen && (
          <div className="fixed inset-0 z-30 lg:hidden">
            <div
              className="absolute inset-0 bg-black/50"
              onClick={() => setMobileNavOpen(false)}
            />
            <aside className="absolute left-0 top-0 flex h-full w-64 flex-col border-r border-ink-700 bg-ink-900">
              <div className="flex items-center gap-2.5 px-4 py-4">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/15 text-accent">
                  <LayoutDashboard className="h-4 w-4" />
                </div>
                <p className="text-sm font-semibold text-slate-100">Open Trade</p>
              </div>
              {renderNav(() => setMobileNavOpen(false))}
            </aside>
          </div>
        )}

        <main className="min-w-0 flex-1 p-4 lg:p-6">{children}</main>
      </div>

      {/* Floating agent console: a support-style bubble that opens a panel
          where the user types natural language and the agent acts on the app. */}
      <AgentConsole />
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-lg font-semibold tracking-tight text-slate-100">{title}</h1>
        <p className="mt-0.5 max-w-2xl text-xs leading-relaxed text-slate-500">{description}</p>
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}
