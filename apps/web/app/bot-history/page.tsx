"use client";

import { Bot, Info, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, tone, when } from "@/lib/format";
import type { BotReport } from "@/lib/types-readonly";

export default function BotHistoryPage() {
  const [data, setData] = useState<BotReport | null>(null);
  const [days, setDays] = useState(90);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.botReport(days));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Shell>
      <PageHeader
        title="Bot History"
        description="Net P&L, fees, runtime, allocation and drawdown per bot. Drawdown is only shown where the stored periods actually support it."
        actions={
          <div className="flex items-center gap-2">
            <select
              className="input h-8 py-0 text-xs"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            >
              <option value={30}>30 days</option>
              <option value={90}>90 days</option>
              <option value={365}>1 year</option>
            </select>
            <button className="btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-warn/30 bg-warn/10 px-3 py-2">
        <Bot className="h-3.5 w-3.5 shrink-0 text-warn" />
        <span className="text-2xs font-semibold uppercase tracking-wide text-warn">
          Simulated data
        </span>
        <span className="text-2xs leading-relaxed text-slate-400">
          Bot performance is paper trading. It is kept in separate tables from actual account data and
          is never mixed into the portfolio figures.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}
      {loading && !data && <Panel><Loading label="Loading bot history" /></Panel>}

      {data && (
        <>
          {data.metrics_incomplete && (
            <div className="mb-4 flex items-start gap-2 rounded-lg border border-warn/30 bg-warn/10 px-3 py-2">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" />
              <div>
                <p className="text-2xs font-semibold uppercase tracking-wide text-warn">
                  Metrics incomplete
                </p>
                <p className="mt-0.5 text-2xs leading-relaxed text-slate-400">
                  {data.incomplete_reason || "Some periods are missing, so derived figures are marked incomplete rather than estimated."}
                </p>
              </div>
            </div>
          )}

          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Bots" value={data.bot_count} hint={`last ${data.days} days`} />
            <Stat
              label="Total net P&L"
              value={`$${money(data.total_net_pnl, 2)}`}
              tone={tone(data.total_net_pnl)}
              hint="sum across bots"
            />
            <Stat
              label="Data origin"
              value={<Badge tone="warn">{data.data_origin}</Badge>}
              hint={data.label}
            />
            <Stat
              label="Read-only"
              value={<Badge tone="good">{data.read_only ? "enforced" : "no"}</Badge>}
              hint="no order route exists"
            />
          </div>

          <Panel title="Per-bot performance" subtitle="Net P&L, fees, runtime, allocation, drawdown">
            {data.bots.length === 0 ? (
              <Empty
                icon={<Bot className="h-5 w-5" />}
                title="No bot history"
                body="No bot performance period has been recorded for this window. The analytics refresh job writes these rows."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">Bot</th>
                      <th className="pb-2 pr-3 text-right font-medium">Net P&L</th>
                      <th className="pb-2 pr-3 text-right font-medium">Fees</th>
                      <th className="pb-2 pr-3 text-right font-medium">Runtime</th>
                      <th className="pb-2 pr-3 text-right font-medium">Allocation</th>
                      <th className="pb-2 pr-3 text-right font-medium">Max DD</th>
                      <th className="pb-2 pr-3 text-right font-medium">Periods</th>
                      <th className="pb-2 font-medium">Last period</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.bots.map((b) => (
                      <tr key={b.bot_ref} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-2 pr-3 font-medium text-slate-200">{b.bot_ref}</td>
                        <td className={`num py-2 pr-3 text-right ${tone(b.net_pnl)}`}>
                          ${money(b.net_pnl, 2)}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">
                          ${money(b.fees, 2)}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">
                          {b.runtime_hours === null ? "—" : `${money(b.runtime_hours, 1)}h`}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">
                          {b.allocation_usdt === null ? "—" : `$${money(b.allocation_usdt, 2)}`}
                        </td>
                        <td className="num py-2 pr-3 text-right">
                          {b.drawdown_supported && b.max_drawdown !== null ? (
                            <span className="text-danger">{money(b.max_drawdown, 2)}%</span>
                          ) : (
                            <span className="text-2xs text-slate-600" title="Not enough periods to compute a drawdown">
                              not supported
                            </span>
                          )}
                        </td>
                        <td className="num py-2 pr-3 text-right text-slate-400">{b.periods}</td>
                        <td className="py-2 text-slate-500">{when(b.last_period_end)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="mt-4">
            <SimulatedNote>
              Every figure on this page is simulated paper-trading performance. No real funds are
              involved and no order reaches a real exchange.
            </SimulatedNote>
          </div>
        </>
      )}
    </Shell>
  );
}
