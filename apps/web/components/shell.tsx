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
  Coins,
  FlaskConical,
  KeyRound,
  LayoutDashboard,
  LineChart,
  LogOut,
  PiggyBank,
  Plug,
  Radio,
  Scale,
  Settings,
  ShieldAlert,
  ShieldCheck,
  UserRound,
  Wallet,
} from "lucide-react";
import { useEffect, useState } from "react";
import { AccountMenu } from "@/components/account-menu";
import { api, clearTokens, getToken } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { User } from "@/lib/types";

const NAV = [
  { href: "/market", label: "Market Overview", icon: CandlestickChart },
  { href: "/market-data", label: "Market Data", icon: LineChart },
  { href: "/agent", label: "AI Agent", icon: Bot },
  { href: "/research", label: "Strategy Research", icon: FlaskConical },
  { href: "/trade", label: "Paper Trading", icon: Activity },
  { href: "/portfolio", label: "Virtual Portfolio", icon: Wallet },
  { href: "/analytics", label: "Performance", icon: BarChart3 },
  { href: "/analytics/binance", label: "Earn Analytics", icon: PiggyBank },
  { href: "/earnings-history", label: "Earnings History", icon: Coins },
  { href: "/bot-history", label: "Bot History", icon: Bot },
  { href: "/portfolio-analytics", label: "Portfolio Analytics", icon: LineChart },
  { href: "/binance-monitoring", label: "Binance Monitoring", icon: Radio },
  { href: "/audit-reconciliation", label: "Audit & Reconciliation", icon: Scale },
  { href: "/risk", label: "Risk Monitoring", icon: ShieldAlert },
  { href: "/journal", label: "Trade Journal", icon: BookOpen },
  { href: "/notifications", label: "Notifications", icon: Bell },
  { href: "/integrations", label: "Integrations", icon: Plug },
  { href: "/settings/ai-providers", label: "AI Providers", icon: KeyRound },
  { href: "/settings/security", label: "Security", icon: ShieldCheck },
  { href: "/settings/profile", label: "Profile", icon: UserRound },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    api
      .me()
      .then((u) => {
        setUser(u);
        setReady(true);
      })
      .catch(() => {
        clearTokens();
        router.replace("/login");
      });
  }, [router]);

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center text-xs text-slate-500">
        Loading workspace…
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-ink-700/60 bg-ink-900/60 lg:flex">
        <div className="flex items-center gap-2.5 px-4 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <LayoutDashboard className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tracking-tight text-slate-100">Open Trade</p>
            <p className="text-2xs text-slate-500">Paper trading workspace</p>
          </div>
        </div>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-4">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] transition",
                  active
                    ? "bg-accent/10 font-medium text-accent"
                    : "text-slate-400 hover:bg-ink-800 hover:text-slate-200",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-ink-700/60 p-3">
          <div className="mb-2 rounded-lg bg-warn/5 px-2.5 py-2">
            <p className="text-2xs font-semibold uppercase tracking-wide text-warn">Simulated</p>
            <p className="mt-0.5 text-2xs leading-relaxed text-slate-500">
              Virtual capital only. No real funds, no live orders.
            </p>
          </div>
          <div className="flex items-center justify-between gap-2 px-1">
            <div className="min-w-0 flex-1">
              <AccountMenu user={user} />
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
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-ink-700/60 bg-ink-950/85 px-4 py-2.5 backdrop-blur lg:hidden">
          <span className="text-sm font-semibold text-slate-100">Open Trade</span>
          <span className="rounded border border-warn/30 bg-warn/10 px-1.5 py-0.5 text-2xs font-medium uppercase text-warn">
            Simulated
          </span>
          <div className="ml-auto">
            <AccountMenu user={user} placement="down" />
          </div>
        </header>
        <nav className="flex gap-1 overflow-x-auto border-b border-ink-700/60 px-2 py-1.5 lg:hidden">
          {NAV.map(({ href, label }) => (
            <Link
              key={href}
              href={href}
              className={cn(
                "whitespace-nowrap rounded-md px-2 py-1 text-2xs",
                pathname === href ? "bg-accent/10 text-accent" : "text-slate-500",
              )}
            >
              {label}
            </Link>
          ))}
        </nav>
        <main className="min-w-0 flex-1 p-4 lg:p-6">{children}</main>
      </div>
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
