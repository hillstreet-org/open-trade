"use client";

import { Coins, Eye, Info, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, when } from "@/lib/format";
import type { EarningsReport } from "@/lib/types-readonly";

export default function EarningsHistoryPage() {
  const [data, setData] = useState<EarningsReport | null>(null);
  const [days, setDays] = useState(365);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.earningsReport(days));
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

  const maxMonth = data ? Math.max(1, ...data.monthly.map((m) => Number(m.value_usdt) || 0)) : 1;

  return (
    <Shell>
      <PageHeader
        title="Earnings History"
        description="Rewards by product and asset, daily, monthly and lifetime totals, plus product history and maturity. Mirrored from operator statements — no authenticated Earn endpoint is called."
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
              <option value={1095}>3 years</option>
            </select>
            <button className="btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-info/30 bg-info/10 px-3 py-2">
        <Eye className="h-3.5 w-3.5 shrink-0 text-info" />
        <span className="text-2xs font-semibold uppercase tracking-wide text-info">Read-only</span>
        <span className="text-2xs leading-relaxed text-slate-400">
          Earn rewards are observed, never initiated. This application has no subscribe, redeem or
          transfer route.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}
      {loading && !data && <Panel><Loading label="Loading earnings" /></Panel>}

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
                  {data.incomplete_reason || "Some history is missing, so derived figures are marked incomplete rather than estimated."}
                </p>
              </div>
            </div>
          )}

          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Period total"
              value={`$${money(data.period_total_usdt, 2)}`}
              hint={`${data.reward_count} rewards in window`}
            />
            <Stat
              label="Lifetime total"
              value={`$${money(data.lifetime_total_usdt, 2)}`}
              hint={`${data.lifetime_reward_count} rewards all time`}
            />
            <Stat
              label="Products"
              value={data.products.length}
              hint="distinct product/asset pairs"
            />
            <Stat
              label="Data origin"
              value={<Badge tone="info">{data.data_origin}</Badge>}
              hint="mirrored statement data"
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Panel title="By product" subtitle="Reward value in USDT">
              {data.by_product.length === 0 ? (
                <Empty
                  icon={<Coins className="h-5 w-5" />}
                  title="No rewards in this window"
                  body="No Earn reward rows fall inside the selected period."
                />
              ) : (
                <div className="space-y-1.5">
                  {data.by_product.map((p) => (
                    <div
                      key={p.product}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="text-xs capitalize text-slate-300">{p.product}</span>
                      <span className="num text-xs text-slate-200">${money(p.value_usdt, 2)}</span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="By asset" subtitle="Reward value in USDT">
              {data.by_asset.length === 0 ? (
                <Empty
                  icon={<Coins className="h-5 w-5" />}
                  title="No rewards in this window"
                  body="No Earn reward rows fall inside the selected period."
                />
              ) : (
                <div className="space-y-1.5">
                  {data.by_asset.map((a) => (
                    <div
                      key={a.asset}
                      className="flex items-center justify-between gap-2 rounded-md border border-ink-700/60 px-2.5 py-1.5"
                    >
                      <span className="text-xs text-slate-300">{a.asset}</span>
                      <span className="num text-xs text-slate-200">${money(a.value_usdt, 2)}</span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <Panel title="Monthly" subtitle="Reward value per calendar month" className="mb-4">
            {data.monthly.length === 0 ? (
              <Empty
                icon={<Coins className="h-5 w-5" />}
                title="No monthly history"
                body="Nothing to chart for the selected period."
              />
            ) : (
              <div className="space-y-1.5">
                {data.monthly.map((m) => (
                  <div key={m.month} className="flex items-center gap-2">
                    <span className="num w-16 shrink-0 text-2xs text-slate-500">{m.month}</span>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-ink-800">
                      <div
                        className="h-full rounded-full bg-accent/70"
                        style={{ width: `${Math.max(2, (Number(m.value_usdt) / maxMonth) * 100)}%` }}
                      />
                    </div>
                    <span className="num w-20 shrink-0 text-right text-2xs text-slate-300">
                      ${money(m.value_usdt, 2)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel title="Product history & maturity" subtitle="Per product/asset pair">
            {data.products.length === 0 ? (
              <Empty
                icon={<Coins className="h-5 w-5" />}
                title="No product history"
                body="No Earn product has recorded a reward."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                      <th className="pb-2 pr-3 font-medium">Product</th>
                      <th className="pb-2 pr-3 font-medium">Asset</th>
                      <th className="pb-2 pr-3 text-right font-medium">Total</th>
                      <th className="pb-2 pr-3 font-medium">First</th>
                      <th className="pb-2 pr-3 font-medium">Last</th>
                      <th className="pb-2 pr-3 font-medium">Maturity</th>
                      <th className="pb-2 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.products.map((p) => (
                      <tr key={`${p.product}-${p.asset}`} className="border-b border-ink-800/60 last:border-0">
                        <td className="py-2 pr-3 capitalize text-slate-200">{p.product}</td>
                        <td className="py-2 pr-3 text-slate-300">{p.asset}</td>
                        <td className="num py-2 pr-3 text-right text-slate-200">
                          ${money(p.total_usdt, 2)}
                        </td>
                        <td className="py-2 pr-3 text-slate-500">{when(p.first_reward_at)}</td>
                        <td className="py-2 pr-3 text-slate-500">{when(p.last_reward_at)}</td>
                        <td className="py-2 pr-3 text-slate-500">{when(p.maturity_at)}</td>
                        <td className="py-2">
                          <Badge tone={p.status === "active" ? "good" : "neutral"}>{p.status}</Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </Shell>
  );
}
