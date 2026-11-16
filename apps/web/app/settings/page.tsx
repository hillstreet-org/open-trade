"use client";

import { Save } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, ErrorState, Loading, Panel, SimulatedNote } from "@/components/ui";
import { api } from "@/lib/api";
import { money, when } from "@/lib/format";
import type { Health, Setting } from "@/lib/types";

const EDITABLE = [
  { key: "display_currency", label: "Display currency", type: "text" },
  { key: "fee_taker_bps", label: "Taker fee (bps)", type: "number" },
  { key: "slippage_base_bps", label: "Base slippage (bps)", type: "number" },
  { key: "risk_max_position_pct", label: "Max position (% equity)", type: "number" },
  { key: "risk_max_daily_loss_pct", label: "Max daily loss (%)", type: "number" },
  { key: "risk_max_drawdown_pct", label: "Max drawdown (%)", type: "number" },
  { key: "risk_max_open_positions", label: "Max open positions", type: "number" },
];

export default function SettingsPage() {
  const [settings, setSettings] = useState<Setting[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, h] = await Promise.all([api.settings(), api.health()]);
      setSettings(s);
      setHealth(h);
      setDraft(Object.fromEntries(s.map((x) => [x.key, String(x.value)])));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(key: string) {
    const raw = draft[key];
    const value = EDITABLE.find((e) => e.key === key)?.type === "number" ? Number(raw) : raw;
    await api.saveSetting(key, value);
    setSaved(key);
    window.setTimeout(() => setSaved(null), 2000);
    await load();
  }

  return (
    <Shell>
      <PageHeader
        title="Settings"
        description="Simulation parameters, risk limits and system health. Changes apply to future simulated orders only."
      />

      {loading ? (
        <Panel>
          <Loading label="Loading settings" />
        </Panel>
      ) : error && !settings.length ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Simulation & risk" subtitle="Applied to every new simulated order">
              <div className="space-y-3">
                {EDITABLE.map((field) => (
                  <div key={field.key} className="flex items-end gap-2">
                    <div className="min-w-0 flex-1">
                      <label className="label mb-1 block">{field.label}</label>
                      <input
                        className="input num"
                        type={field.type}
                        value={draft[field.key] ?? ""}
                        onChange={(e) => setDraft({ ...draft, [field.key]: e.target.value })}
                      />
                    </div>
                    <button className="btn shrink-0" onClick={() => void save(field.key)}>
                      <Save className="h-3.5 w-3.5" />
                      {saved === field.key ? "Saved" : "Save"}
                    </button>
                  </div>
                ))}
              </div>
            </Panel>

            <div className="space-y-4">
              <Panel title="System health" subtitle="Live status of every backend subsystem">
                {health && (
                  <div className="space-y-2 text-xs">
                    <div className="flex items-center justify-between border-b border-ink-800/60 pb-1.5">
                      <span className="text-slate-600">Overall</span>
                      <Badge tone={health.status === "ok" ? "good" : "warn"}>{health.status}</Badge>
                    </div>
                    {[
                      ["Version", health.version],
                      ["Environment", health.environment],
                      ["Uptime", `${Math.round(health.uptime_seconds / 60)} min`],
                      ["Database", String(health.database.status ?? "—")],
                      ["Market feed", String(health.market_data.level ?? "—")],
                      ["Scheduler", health.scheduler.running ? "running" : "stopped"],
                      ["Agent queue", `${health.agent_queue.queued ?? 0} queued`],
                    ].map(([k, v]) => (
                      <div key={k} className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0">
                        <span className="text-slate-600">{k}</span>
                        <span className="num text-slate-300">{v}</span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>

              <Panel title="All settings" subtitle="Raw key/value store">
                <dl className="space-y-1.5 text-2xs">
                  {settings.map((s) => (
                    <div key={s.key} className="flex justify-between gap-2 border-b border-ink-800/60 pb-1 last:border-0">
                      <dt className="truncate text-slate-600">{s.key}</dt>
                      <dd className="num shrink-0 text-slate-400">{String(s.value)}</dd>
                    </div>
                  ))}
                </dl>
              </Panel>
            </div>
          </div>

          <Panel title="Account" subtitle="Simulated paper account">
            <p className="text-xs leading-relaxed text-slate-500">
              This workspace is a paper-trading simulator. It holds no real funds, has no broker
              connection, and cannot place an order on any exchange. Every balance, fill and
              performance figure is computed by the deterministic simulation engine.
            </p>
          </Panel>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
