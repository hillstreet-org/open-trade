"use client";

import { CheckCircle2, Play, Save } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, ErrorState, Loading, Panel, SimulatedNote } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { AutoTradeResult, AutoTradeStatus, Health, Setting, SettingField } from "@/lib/types";

export default function SettingsPage() {
  const [settings, setSettings] = useState<Setting[]>([]);
  const [fields, setFields] = useState<SettingField[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [autoTrade, setAutoTrade] = useState<AutoTradeStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<Record<string, string>>({});
  const [running, setRunning] = useState(false);
  const [autoSaving, setAutoSaving] = useState(false);
  const [autoError, setAutoError] = useState<string | null>(null);
  const [runResult, setRunResult] = useState<AutoTradeResult | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, f, h, a] = await Promise.all([
        api.settings(),
        api.settingFields(),
        api.health(),
        api.autoTradeStatus().catch(() => null),
      ]);
      setSettings(s);
      setFields(f);
      setHealth(h);
      setAutoTrade(a);
      setDraft(Object.fromEntries(s.map((x: Setting) => [x.key, String(x.value)])));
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

  async function save(field: SettingField) {
    const raw = draft[field.key];
    const value = field.kind === "text" ? raw : Number(raw);
    setFieldError((prev) => ({ ...prev, [field.key]: "" }));
    try {
      await api.saveSetting(field.key, value);
      setSaved(field.key);
      window.setTimeout(() => setSaved(null), 2000);
      await load();
    } catch (err) {
      // The API validates against the same bounds it advertises, so its message
      // is the one worth showing next to the field.
      setFieldError((prev) => ({
        ...prev,
        [field.key]: err instanceof Error ? err.message : String(err),
      }));
    }
  }

  async function saveAutoTrade(key: string, value: boolean | string) {
    setAutoSaving(true);
    setAutoError(null);
    try {
      await api.saveSetting(key, value);
      setAutoTrade(await api.autoTradeStatus());
    } catch (err) {
      setAutoError(err instanceof Error ? err.message : String(err));
    } finally {
      setAutoSaving(false);
    }
  }

  async function runNow() {
    setRunning(true);
    setRunResult(null);
    try {
      setRunResult(await api.autoTradeRun());
      await load();
    } catch (err) {
      setRunResult({
        user_id: "",
        account_id: "",
        ran: false,
        reason: err instanceof Error ? err.message : String(err),
        proposals: 0,
        executed: 0,
        skipped: 0,
        errors: [],
        order_ids: [],
        simulated: true,
        live_trading: false,
      });
    } finally {
      setRunning(false);
    }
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
            <Panel
              title="Simulation & risk"
              subtitle="Applied to every new simulated order"
            >
              <div className="space-y-3">
                {fields.map((field) => (
                  <div key={field.key}>
                    <div className="flex items-end gap-2">
                      <div className="min-w-0 flex-1">
                        <label className="label mb-1 block" htmlFor={field.key}>
                          {field.label}
                          {field.unit && (
                            <span className="ml-1 text-2xs font-normal text-slate-600">
                              ({field.unit})
                            </span>
                          )}
                        </label>
                        <input
                          id={field.key}
                          className="input num"
                          type={field.kind === "text" ? "text" : "number"}
                          step={field.kind === "int" ? 1 : "any"}
                          min={field.minimum ?? undefined}
                          max={field.maximum ?? undefined}
                          value={draft[field.key] ?? ""}
                          onChange={(e) =>
                            setDraft({ ...draft, [field.key]: e.target.value })
                          }
                        />
                      </div>
                      <button
                        className="btn shrink-0"
                        onClick={() => void save(field)}
                        title={`Save ${field.label}`}
                      >
                        {saved === field.key ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-accent" />
                        ) : (
                          <Save className="h-3.5 w-3.5" />
                        )}
                        {saved === field.key ? "Saved" : "Save"}
                      </button>
                    </div>
                    {fieldError[field.key] ? (
                      <p className="mt-1 text-2xs text-danger">{fieldError[field.key]}</p>
                    ) : (
                      field.help && (
                        <p className="mt-1 text-2xs text-slate-600">{field.help}</p>
                      )
                    )}
                  </div>
                ))}
              </div>
              <p className="mt-3 rounded-lg border border-warn/25 bg-warn/5 px-3 py-2 text-2xs leading-relaxed text-warn">
                These values price and gate simulated fills. They cannot enable live trading —
                there is no live order path in this application.
              </p>
            </Panel>

            <div className="space-y-4">
              <Panel
                title="Automated paper trading"
                subtitle="Agents decide, the simulation engine fills"
                actions={
                  autoTrade ? (
                    <Badge tone={autoTrade.enabled ? "good" : "neutral"}>
                      {autoTrade.enabled ? "on" : "off"}
                    </Badge>
                  ) : undefined
                }
              >
                {autoTrade ? (
                  <div className="space-y-2 text-xs">
                    <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                      <span className="text-slate-600">Interval</span>
                      <span className="num text-slate-300">
                        {Math.round(autoTrade.interval_seconds / 60)} min
                      </span>
                    </div>
                    <fieldset className="space-y-2" disabled={autoSaving || running}>
                      <legend className="label">Automated markets</legend>
                      <div className="flex flex-wrap gap-3">
                        {autoTrade.symbols.map((symbol) => (
                          <label className="flex items-center gap-1.5" key={symbol}>
                            <input type="checkbox" checked={autoTrade.active_symbols.includes(symbol)}
                              onChange={(event) => {
                                const active = autoTrade.active_symbols.filter((item) => item !== symbol);
                                if (event.target.checked) active.push(symbol);
                                void saveAutoTrade("auto_trade_active_symbols", active.join(","));
                              }} />
                            {symbol.replace(/USDT$/, "/USDT")}
                          </label>
                        ))}
                      </div>
                    </fieldset>
                    <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                      <span className="text-slate-600">Last cycle</span>
                      <span className="num text-slate-300">
                        {autoTrade.last_event_at ? when(autoTrade.last_event_at) : "never"}
                      </span>
                    </div>
                    <div className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                      <span className="text-slate-600">Last status</span>
                      <span className="num text-slate-300">
                        {autoTrade.last_event_status ?? "—"}
                      </span>
                    </div>
                    <button className="btn mr-2 mt-1" disabled={autoSaving || running}
                      onClick={() => void saveAutoTrade("auto_trade_enabled", !autoTrade.enabled)}>
                      {autoTrade.enabled ? "Pause paper automation" : "Enable paper automation"}
                    </button>
                    <button
                      className="btn btn-primary mt-1"
                      onClick={() => void runNow()}
                      disabled={running || autoSaving || !autoTrade.enabled || !autoTrade.active_symbols.length}
                    >
                      <Play className="h-3.5 w-3.5" />
                      {running ? "Running…" : "Run one cycle now"}
                    </button>
                    {autoError && <p role="alert" className="text-danger">{autoError}</p>}
                    {runResult && (
                      <div className="mt-2 rounded-lg border border-ink-700/60 bg-ink-900/40 px-3 py-2 text-2xs leading-relaxed">
                        <p className="text-slate-300">
                          {runResult.ran
                            ? `${runResult.executed} simulated order(s) placed, ${runResult.skipped} skipped.`
                            : `No orders: ${runResult.reason}`}
                        </p>
                        {runResult.errors.length > 0 && (
                          <p className="mt-1 text-slate-500">{runResult.errors.join("; ")}</p>
                        )}
                        <p className="mt-1 text-slate-600">
                          Simulated only — no real funds moved.
                        </p>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-xs text-slate-500">Automated trading status unavailable.</p>
                )}
              </Panel>

              <Panel title="System health" subtitle="Live status of every backend subsystem">
                {health && (
                  <div className="space-y-2 text-xs">
                    <div className="flex items-center justify-between border-b border-ink-800/60 pb-1.5">
                      <span className="text-slate-600">Overall</span>
                      <Badge tone={health.status === "ok" ? "good" : "warn"}>
                        {health.status}
                      </Badge>
                    </div>
                    {[
                      ["Version", health.version],
                      ["Environment", health.environment],
                      ["Uptime", `${Math.round(health.uptime_seconds / 60)} min`],
                      ["Database", health.database.ok ? "ok" : "down"],
                      ["Market feed", String(health.market_data.level ?? "—")],
                      ["Scheduler", health.scheduler.enabled ? "enabled" : "disabled"],
                      ["Agent queue", `${health.agent_queue.queued ?? 0} queued`],
                    ].map(([k, v]) => (
                      <div
                        key={k}
                        className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0"
                      >
                        <span className="text-slate-600">{k}</span>
                        <span className="num text-slate-300">{v}</span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </div>
          </div>

          <Panel title="All settings" subtitle="Raw key/value store">
            <dl className="grid gap-1.5 text-2xs sm:grid-cols-2">
              {settings.map((s) => (
                <div
                  key={s.key}
                  className="flex justify-between gap-2 border-b border-ink-800/60 pb-1"
                >
                  <dt className="truncate text-slate-600">{s.key}</dt>
                  <dd className="num shrink-0 text-slate-400">{String(s.value)}</dd>
                </div>
              ))}
            </dl>
          </Panel>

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
