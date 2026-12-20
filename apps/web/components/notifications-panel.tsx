"use client";

import Link from "next/link";
import { Bell, CheckCheck, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { when } from "@/lib/format";
import type { Notification } from "@/lib/types";

const POLL_MS = 60_000;

/**
 * The one notification surface in the app.
 *
 * The bell in the top bar and the "Notifications" sidebar entry both open this
 * same panel — there is no separate /notifications page to drift out of sync.
 * The unread badge comes from a dedicated COUNT endpoint so it stays cheap.
 */
export function NotificationsPanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [items, setItems] = useState<Notification[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await api.notifications());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void load();
  }, [open, load]);

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  async function markAll() {
    try {
      await api.markAllRead();
      await load();
      window.dispatchEvent(new Event("notifications:changed"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function markOne(id: string) {
    try {
      await api.markRead(id);
      setItems((prev) =>
        prev.map((n) => (n.id === id ? { ...n, read_at: new Date().toISOString() } : n)),
      );
      window.dispatchEvent(new Event("notifications:changed"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  if (!open) return null;

  const unread = items.filter((n) => !n.read_at).length;

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label="Notifications"
      className="absolute right-0 top-full z-40 mt-2 w-[min(22rem,calc(100vw-2rem))] overflow-hidden rounded-xl border border-ink-700 bg-ink-850 shadow-panel"
    >
      <div className="flex items-center justify-between gap-2 border-b border-ink-700/60 px-3 py-2">
        <div className="flex items-center gap-2">
          <Bell className="h-3.5 w-3.5 text-slate-400" />
          <span className="text-xs font-medium text-slate-200">Notifications</span>
          {unread > 0 && (
            <span className="rounded-full bg-accent/15 px-1.5 py-0.5 text-2xs font-semibold text-accent">
              {unread}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          {unread > 0 && (
            <button
              type="button"
              onClick={() => void markAll()}
              className="rounded p-1 text-slate-500 transition hover:bg-ink-800 hover:text-accent"
              title="Mark all as read"
            >
              <CheckCheck className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-500 transition hover:bg-ink-800 hover:text-slate-200"
            title="Close"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="max-h-[24rem] overflow-y-auto">
        {loading && items.length === 0 ? (
          <p className="px-3 py-6 text-center text-2xs text-slate-500">Loading…</p>
        ) : error ? (
          <p className="px-3 py-6 text-center text-2xs text-danger">{error}</p>
        ) : items.length === 0 ? (
          <p className="px-3 py-6 text-center text-2xs text-slate-500">
            Nothing yet. Risk alerts and automated paper-trade summaries appear here.
          </p>
        ) : (
          <ul className="divide-y divide-ink-800/60">
            {items.map((n) => {
              const body = (
                <div className="min-w-0 flex-1">
                  <p
                    className={cn(
                      "truncate text-xs",
                      n.read_at ? "text-slate-400" : "font-medium text-slate-200",
                    )}
                  >
                    {n.title}
                  </p>
                  {n.body && (
                    <p className="mt-0.5 line-clamp-2 text-2xs leading-relaxed text-slate-500">
                      {n.body}
                    </p>
                  )}
                  <p className="mt-1 text-2xs text-slate-600">
                    {n.category} · {when(n.created_at)}
                  </p>
                </div>
              );
              return (
                <li key={n.id} className="flex items-start gap-2 px-3 py-2.5">
                  {!n.read_at && (
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                  )}
                  {n.link ? (
                    <Link
                      href={n.link}
                      onClick={() => {
                        void markOne(n.id);
                        onClose();
                      }}
                      className="min-w-0 flex-1 hover:opacity-80"
                    >
                      {body}
                    </Link>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void markOne(n.id)}
                      className="min-w-0 flex-1 text-left"
                    >
                      {body}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}

/** Bell + unread badge. Polls the count so the badge is live without a socket. */
export function NotificationBell({ onOpen }: { onOpen: () => void }) {
  const [unread, setUnread] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const { unread: n } = await api.unreadCount();
      setUnread(n);
    } catch {
      // A failed poll must not break the header; keep the last known count.
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    const onChange = () => void refresh();
    window.addEventListener("notifications:changed", onChange);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("notifications:changed", onChange);
    };
  }, [refresh]);

  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
      className="relative rounded-lg p-1.5 text-slate-400 transition hover:bg-ink-800 hover:text-slate-200"
    >
      <Bell className="h-4 w-4" />
      {unread > 0 && (
        <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold leading-none text-white">
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </button>
  );
}
