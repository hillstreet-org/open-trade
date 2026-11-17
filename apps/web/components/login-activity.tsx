"use client";

import { AlertTriangle, CheckCircle2, Laptop, LogOut, Monitor, Smartphone } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Badge, Empty, Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { LoginActivityResponse, LoginSession } from "@/lib/types-readonly";

function DeviceIcon({ device }: { device: string }) {
  const cls = "h-4 w-4 shrink-0 text-slate-500";
  if (/iPhone|Android|iPad/i.test(device)) return <Smartphone className={cls} />;
  if (/Windows|macOS|Linux|ChromeOS/i.test(device)) return <Laptop className={cls} />;
  return <Monitor className={cls} />;
}

/**
 * Login activity and session security.
 *
 * The session list is the actionable half: revoking a row revokes the refresh
 * token behind it, which is what actually ends that session. The activity feed
 * below includes failed attempts, so someone guessing a password is visible
 * rather than silent.
 */
export function LoginActivityPanel() {
  const [data, setData] = useState<LoginActivityResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.loginActivity());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(session: LoginSession) {
    setBusy(`one:${session.id}`);
    setNotice(null);
    try {
      const { revoked } = await api.revokeSession(session.id);
      setNotice(
        revoked > 0
          ? "Session revoked. That device can no longer refresh its access."
          : "That session was already inactive.",
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function revokeOthers() {
    setBusy("others");
    setNotice(null);
    try {
      const { revoked } = await api.revokeAllSessions();
      setNotice(
        `Signed out ${revoked} other session${revoked === 1 ? "" : "s"}. This device stays signed in.`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }

  const others = (data?.sessions ?? []).filter((s) => s.active && !s.is_current);

  return (
    <div className="space-y-4">
      {error && (
        <div className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="flex items-start gap-2 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2 text-xs text-accent">
          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <Panel
        title="Where you're signed in"
        subtitle="Each row is a live session you can end"
        actions={
          others.length > 0 ? (
            <button
              className="btn"
              onClick={() => void revokeOthers()}
              disabled={busy === "others"}
            >
              <LogOut className="h-3.5 w-3.5" />
              {busy === "others" ? "Signing out…" : `Sign out ${others.length} other`}
            </button>
          ) : undefined
        }
      >
        {data?.current && (
          <div className="mb-3 rounded-lg border border-accent/25 bg-accent/5 px-3 py-2">
            <p className="text-2xs font-semibold uppercase tracking-wide text-accent">
              This device
            </p>
            <p className="mt-0.5 text-xs text-slate-300">
              {data.current.device} · {data.current.browser}
            </p>
            <p className="text-2xs text-slate-500">
              {data.current.location ?? "location not available"} ·{" "}
              {data.current.ip_address ?? "no IP recorded"} · since{" "}
              {when(data.current.created_at)}
            </p>
          </div>
        )}

        {(data?.sessions ?? []).length === 0 ? (
          <Empty
            icon={<Monitor className="h-6 w-6" />}
            title="No sessions recorded yet"
            body="Sessions appear here after a sign-in. Each one can be revoked individually."
          />
        ) : (
          <ul className="divide-y divide-ink-800/60">
            {(data?.sessions ?? []).map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0">
                <div className="flex min-w-0 items-center gap-2.5">
                  <DeviceIcon device={s.device} />
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-slate-200">
                      {s.device} · {s.browser}
                      {s.is_current && <Badge tone="good">current</Badge>}
                      {!s.active && (
                        <Badge tone="neutral">{s.revoked ? "revoked" : "expired"}</Badge>
                      )}
                    </p>
                    <p className="truncate text-2xs text-slate-600">
                      {s.location ?? "location not available"} · {s.ip_address ?? "no IP"} ·{" "}
                      {when(s.created_at)}
                    </p>
                  </div>
                </div>
                {s.active && !s.is_current && (
                  <button
                    className="btn btn-danger shrink-0 px-2 py-1 text-2xs"
                    onClick={() => void revoke(s)}
                    disabled={busy === `one:${s.id}`}
                  >
                    {busy === `one:${s.id}` ? "Revoking…" : "Revoke"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="Login activity" subtitle="Recent sign-in attempts, including failures">
        {(data?.activity ?? []).length === 0 ? (
          <p className="text-xs text-slate-500">No activity recorded yet.</p>
        ) : (
          <ul className="divide-y divide-ink-800/60">
            {(data?.activity ?? []).slice(0, 25).map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 py-2 first:pt-0">
                <div className="min-w-0">
                  <p className="truncate text-xs text-slate-300">
                    {a.device} · {a.browser}
                    {a.location ? ` · ${a.location}` : ""}
                  </p>
                  <p className="truncate text-2xs text-slate-600">
                    {a.ip_address ?? "no IP"} · {when(a.created_at)}
                    {a.detail ? ` · ${a.detail}` : ""}
                  </p>
                </div>
                <Badge
                  tone={
                    a.outcome === "success"
                      ? a.is_current
                        ? "good"
                        : "neutral"
                      : a.outcome === "failure"
                        ? "bad"
                        : "warn"
                  }
                >
                  {a.outcome === "success" && a.is_current ? "current" : a.outcome}
                </Badge>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
