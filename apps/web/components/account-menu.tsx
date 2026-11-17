"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Bell, ChevronDown, KeyRound, LogOut, Plug, Settings, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, clearTokens } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { User } from "@/lib/types";

/** Initials fallback when an account has no avatar. */
export function initials(name: string | undefined, email: string | undefined): string {
  const source = (name || email || "?").trim();
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return source.slice(0, 2).toUpperCase();
}

export function Avatar({
  user,
  size = 28,
  className,
}: {
  user: Pick<User, "display_name" | "email" | "avatar_url"> | null;
  size?: number;
  className?: string;
}) {
  const [broken, setBroken] = useState(false);
  const url = user?.avatar_url ?? null;
  const style = { width: size, height: size };

  if (url && !broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt=""
        style={style}
        onError={() => setBroken(true)}
        className={cn("shrink-0 rounded-full object-cover ring-1 ring-ink-600", className)}
      />
    );
  }
  return (
    <span
      style={style}
      className={cn(
        "flex shrink-0 items-center justify-center rounded-full bg-accent/15 text-2xs font-semibold text-accent ring-1 ring-ink-600",
        className,
      )}
    >
      {initials(user?.display_name, user?.email)}
    </span>
  );
}

/**
 * Account menu in the sidebar footer.
 *
 * This menu is the home of everything that used to sit in a "Workspace" sidebar
 * group: Integrations, AI Providers, Profile & password (which also carries 2FA,
 * login activity and session revocation) and Settings. Nothing here is also in
 * the sidebar, so there is exactly one way to reach each page.
 *
 * It closes on outside click and on Escape so it behaves like a normal menu on
 * both desktop and touch.
 */
export function AccountMenu({
  user,
  placement = "up",
  collapsed = false,
  onOpenNotifications,
}: {
  user: User | null;
  placement?: "up" | "down";
  collapsed?: boolean;
  /** Opens the notification panel — notifications is a panel, not a page. */
  onOpenNotifications?: () => void;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const items = [
    { href: "/settings/profile", label: "Profile & password", icon: UserRound },
    { href: "/integrations", label: "Integrations", icon: Plug },
    { href: "/settings/ai-providers", label: "AI Providers", icon: KeyRound },
    { href: "/settings", label: "Settings", icon: Settings },
  ];

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={cn(
          "flex w-full items-center gap-2 rounded-lg px-1 py-1 text-left transition hover:bg-ink-800",
          collapsed && "justify-center px-0",
        )}
      >
        <Avatar user={user} size={28} />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-xs font-medium text-slate-300">
                {user?.display_name || user?.email}
              </span>
              <span className="block truncate text-2xs uppercase tracking-wide text-slate-600">
                {user?.role}
              </span>
            </span>
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 shrink-0 text-slate-500 transition",
                open && "rotate-180",
              )}
            />
          </>
        )}
      </button>

      {open && (
        <div
          role="menu"
          className={cn(
            "absolute left-0 z-30 w-full min-w-[13rem] overflow-hidden rounded-lg border border-ink-700 bg-ink-850 shadow-panel",
            placement === "up" ? "bottom-full mb-1" : "top-full mt-1",
          )}
        >
          <div className="border-b border-ink-700/60 px-3 py-2">
            <p className="truncate text-xs font-medium text-slate-200">
              {user?.display_name || "Account"}
            </p>
            <p className="truncate text-2xs text-slate-500">{user?.email}</p>
          </div>
          {onOpenNotifications && (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onOpenNotifications();
              }}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-slate-400 transition hover:bg-ink-800 hover:text-slate-200"
            >
              <Bell className="h-3.5 w-3.5 shrink-0" />
              Notifications
            </button>
          )}
          {items.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              role="menuitem"
              onClick={() => setOpen(false)}
              className="flex items-center gap-2 px-3 py-2 text-xs text-slate-400 transition hover:bg-ink-800 hover:text-slate-200"
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              {label}
            </Link>
          ))}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              clearTokens();
              router.replace("/login");
            }}
            className="flex w-full items-center gap-2 border-t border-ink-700/60 px-3 py-2 text-xs text-slate-400 transition hover:bg-ink-800 hover:text-danger"
          >
            <LogOut className="h-3.5 w-3.5 shrink-0" />
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
