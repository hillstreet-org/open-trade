"use client";

import { Eye, Lock, RefreshCw, ShieldCheck, TrendingUp, Wallet } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, pct, php, qty, tone, when } from "@/lib/format";
import type { EarnAnalytics } from "@/lib/types";

export default function BinanceEarnPage() {
  const [data, setData] = useState<EarnAnalytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.earnAnalytics());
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

  return (
    <Shell>
      <PageHeader
        title="Binance Earn & Auto-Invest"
        description="Read-only analytics for Earn balances, auto-invest history, fees, earnings and P&L. This view cannot place an order, transfer or withdraw."
        actions={
          <button className="btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-info/30 bg-info/10 px-3 py-2">
        <Eye className="h-3.5 w-3.5 shrink-0 text-info" />
        <span className="text-2xs font-semibold uppercase tracking-wide text-info">Read-only</span>
        <span className="text-2xs leading-relaxed text-slate-400">
          No exchange credential is held. Order placement, transfers and withdrawals are not
          implemented — there is no route for them.
        </span>
      </div>

      {loading && !data ? (
        <Panel>
          <Loading label="Loading Earn analytics" />
        </Panel>
      ) : error && !data ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : data ? (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Earn value"
              value={`$${money(data.totals.earn_value_usdt, 2)}`}
              hint={php(data.totals.earn_value_php)}
            />
            <Stat
              label="Accrued earnings"
              value={`$${money(data.earnings.accrued_earn_usdt, 4)}`}
              hint={php(data.earnings.accrued_earn_php)}
              tone="text-accent"
            />
            <Stat
              label="Net P&L"
              value={`$${money(data.pnl.net_pnl_usdt, 4)}`}
              hint={`${pct(data.pnl.return_pct)} on invested`}
              tone={tone(data.pnl.net_pnl_usdt)}
            />
            <Stat
              label="Weighted APR"
              value={`${money(data.totals.weighted_apr_pct, 2)}%`}
              hint={`${data.totals.active_plans} active plan(s)`}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Earn balances" subtitle="Latest snapshot per asset and product" className="lg:col-span-2">
              {data.balances.length === 0 ? (
                <Empty
                  icon={<Wallet className="h-6 w-6" />}
                  title="No Earn balances recorded"
                  body="Earn positions appear here once an account statement has been mirrored. This view never connects to an exchange account."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ink-800/60 text-left text-2xs uppercase tracking-wide text-slate-600">
                        <th className="pb-1.5 pr-3 font-medium">Asset</th>
                        <th className="pb-1.5 pr-3 font-medium">Product</th>
                        <th className="pb-1.5 pr-3 text-right font-medium">Quantity</th>
                        <th className="pb-1.5 pr-3 text-right font-medium">APR</th>
                        <th className="pb-1.5 pr-3 text-right font-medium">Earnings</th>
                        <th className="pb-1.5 pr-3 text-right font-medium">Value (USDT)</th>
                        <th className="pb-1.5 text-right font-medium">Value (PHP)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.balances.map((b) => (
                        <tr key={`${b.asset}-${b.product}`} className="border-b border-ink-800/40 last:border-0">
                          <td className="py-1.5 pr-3 font-medium text-slate-200">{b.asset}</td>
                          <td className="py-1.5 pr-3 text-slate-500">{b.product}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-300">{qty(b.quantity)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-400">{money(b.apr_pct, 2)}%</td>
                          <td className="num py-1.5 pr-3 text-right text-accent">{money(b.accrued_earnings, 4)}</td>
                          <td className="num py-1.5 pr-3 text-right text-slate-300">{money(b.value_usdt, 2)}</td>
                          <td className="num py-1.5 text-right text-slate-400">{php(b.value_php)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <div className="space-y-4">
              <Panel title="Fees & earnings" subtitle="Cumulative, from mirrored history">
                <dl className="space-y-1.5 text-xs">
                  {[
                    ["Auto-invest fees (USDT)", money(data.fees.auto_invest_fees_usdt, 4)],
                    ["Auto-invest fees (PHP)", php(data.fees.auto_invest_fees_php)],
                    ["Accrued Earn (USDT)", money(data.earnings.accrued_earn_usdt, 4)],
                    ["Unrealized P&L (USDT)", money(data.pnl.unrealized_usdt, 4)],
                    ["Invested (USDT)", money(data.totals.auto_invest_invested_usdt, 2)],
                    ["Holdings (USDT)", money(data.totals.auto_invest_holdings_usdt, 2)],
                  ].map(([k, v]) => (
                    <div key={k} className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0">
                      <dt className="text-slate-600">{k}</dt>
                      <dd className="num shrink-0 text-slate-300">{v}</dd>
                    </div>
                  ))}
                </dl>
              </Panel>

              <Panel title="Data source" subtitle="Where these numbers come from">
                <div className="space-y-1.5 text-2xs leading-relaxed text-slate-500">
                  <p className="flex items-center gap-1.5">
                    <ShieldCheck className="h-3 w-3 shrink-0 text-accent" />
                    Source: <span className="num text-slate-400">{data.data_source}</span>
                  </p>
                  <p className="flex items-center gap-1.5">
                    <Lock className="h-3 w-3 shrink-0 text-slate-600" />
                    Exchange credentials held: <span className="text-slate-400">none</span>
                  </p>
                  <p className="flex items-center gap-1.5">
                    <TrendingUp className="h-3 w-3 shrink-0 text-slate-600" />
                    FX rate: <span className="num text-slate-400">{data.fx_rate} PHP/USDT</span>
                  </p>
                  <p className="num text-slate-600">as of {when(data.as_of)}</p>
                </div>
              </Panel>
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Auto-invest plans" subtitle="Mirrored from account statements">
              {data.plans.length === 0 ? (
                <p className="text-xs text-slate-500">No auto-invest plans recorded.</p>
              ) : (
                <div className="space-y-2">
                  {data.plans.map((p) => (
                    <div
                      key={p.external_id}
                      className="flex items-center justify-between gap-2 border-b border-ink-800/60 pb-1.5 last:border-0"
                    >
                      <div className="min-w-0">
                        <p className="text-xs text-slate-300">
                          {p.source_asset} → {p.target_asset}
                        </p>
                        <p className="num text-2xs text-slate-600">
                          {money(p.amount_per_cycle, 2)} {p.source_asset} · {p.frequency}
                        </p>
                      </div>
                      <Badge tone={p.status === "active" ? "good" : "neutral"}>{p.status}</Badge>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="Auto-invest history" subtitle="Executions, newest first">
              {data.executions.length === 0 ? (
                <p className="text-xs text-slate-500">No executions recorded.</p>
              ) : (
                <div className="max-h-72 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ink-800/60 text-left text-2xs uppercase tracking-wide text-slate-600">
                        <th className="pb-1.5 pr-2 font-medium">When</th>
                        <th className="pb-1.5 pr-2 font-medium">Asset</th>
                        <th className="pb-1.5 pr-2 text-right font-medium">Amount</th>
                        <th className="pb-1.5 pr-2 text-right font-medium">Qty</th>
                        <th className="pb-1.5 text-right font-medium">Fee</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.executions.map((e, i) => (
                        <tr key={`${e.plan_external_id}-${i}`} className="border-b border-ink-800/40 last:border-0">
                          <td className="num py-1.5 pr-2 text-slate-500">{when(e.executed_at)}</td>
                          <td className="py-1.5 pr-2 text-slate-300">{e.target_asset}</td>
                          <td className="num py-1.5 pr-2 text-right text-slate-300">{money(e.amount, 2)}</td>
                          <td className="num py-1.5 pr-2 text-right text-slate-400">{qty(e.quantity)}</td>
                          <td className="num py-1.5 text-right text-slate-500">{money(e.fee, 4)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>

          <p className="text-2xs leading-relaxed text-slate-600">{data.notice}</p>
        </div>
      ) : null}
    </Shell>
  );
}
