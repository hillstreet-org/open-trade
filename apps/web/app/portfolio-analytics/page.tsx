"use client";

import { Eye, Info, RefreshCw, TrendingUp, Wallet } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, qty, tone, when } from "@/lib/format";
import type { MarginReport, PortfolioHistory, PortfolioReport } from "@/lib/types-readonly";

export default function PortfolioAnalyticsPage() {
  const [report, setReport] = useState<PortfolioReport | null>(null);
  const [history, setHistory] = useState<PortfolioHistory | null>(null);
  const [margin, setMargin] = useState<MarginReport | null>(null);
  const [days, setDays] = useState(90);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [r, h, m] = await Promise.all([
        api.portfolioReport(days),
        api.portfolioHistory(days),
        api.marginReport(days),
      ]);
      setReport(r);
      setHistory(h);
      setMargin(m);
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

  const maxPoint = history
    ? Math.max(1, ...history.points.map((p) => Number(p.value) || 0))
    : 1;

  return (
    <Shell>
      <PageHeader
        title="Portfolio Analytics"
        description="Historical balances, valuation, unrealized and realized P&L, fees and interest, net change, plus margin exposure. Actual account data is kept separate from simulated data."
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

      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-info/30 bg-info/10 px-3 py-2">
        <Eye className="h-3.5 w-3.5 shrink-0 text-info" />
        <span className="text-2xs font-semibold uppercase tracking-wide text-info">Read-only</span>
        <span className="text-2xs leading-relaxed text-slate-400">
          Balances come from mirrored operator statements. No exchange credential is held, so nothing
          here can move funds.
        </span>
      </div>

      {error && <Panel><ErrorState message={error} onRetry={() => void load()} /></Panel>}
      {loading && !report && <Panel><Loading label="Computing portfolio analytics" /></Panel>}

      {report && (
        <>
          {report.metrics_incomplete && (
            <div className="mb-4 flex items-start gap-2 rounded-lg border border-warn/30 bg-warn/10 px-3 py-2">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" />
              <div>
                <p className="text-2xs font-semibold uppercase tracking-wide text-warn">
                  Metrics incomplete
                </p>
                <p className="mt-0.5 text-2xs leading-relaxed text-slate-400">
                  {report.incomplete_reason || "History is incomplete, so derived metrics are marked incomplete rather than invented."}
                </p>
              </div>
            </div>
          )}

          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Total value"
              value={`$${money(report.total_value, 2)}`}
              hint={`${report.currency} · ${report.data_origin}`}
            />
            <Stat
              label="Net change"
              value={report.net_change === null ? "—" : `$${money(report.net_change, 2)}`}
              tone={report.net_change === null ? "text-slate-500" : tone(report.net_change)}
              hint={report.opening_value ? `from $${money(report.opening_value, 2)}` : "no opening value"}
            />
            <Stat
              label="Realized P&L"
              value={report.realized_pnl === null ? "—" : `$${money(report.realized_pnl, 2)}`}
              tone={report.realized_pnl === null ? "text-slate-500" : tone(report.realized_pnl)}
              hint={report.realized_pnl === null ? "no trade rows in window" : "closed positions"}
            />
            <Stat
              label="Unrealized P&L"
              value={report.unrealized_pnl === null ? "—" : `$${money(report.unrealized_pnl, 2)}`}
              tone={report.unrealized_pnl === null ? "text-slate-500" : tone(report.unrealized_pnl)}
              hint={report.unrealized_pnl === null ? "no cost basis stored" : "open positions"}
            />
          </div>

          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Fees paid" value={`$${money(report.fees_paid, 2)}`} hint="trading fees" />
            <Stat label="Rewards earned" value={`$${money(report.rewards_earned, 2)}`} hint="Earn rewards" />
            <Stat label="Net deposits" value={`$${money(report.net_deposits, 2)}`} hint="deposits − withdrawals" />
            <Stat
              label="Source"
              value={<Badge tone="info">{report.source}</Badge>}
              hint="attribution for every figure"
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Panel title="Holdings" subtitle="Latest observed balance per asset">
              {report.holdings.length === 0 ? (
                <Empty
                  icon={<Wallet className="h-5 w-5" />}
                  title="No balances observed"
                  body="No external account snapshot has been recorded. Balances appear once a statement is mirrored."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                        <th className="pb-2 pr-3 font-medium">Asset</th>
                        <th className="pb-2 pr-3 text-right font-medium">Quantity</th>
                        <th className="pb-2 pr-3 text-right font-medium">Value</th>
                        <th className="pb-2 pr-3 font-medium">Origin</th>
                        <th className="pb-2 font-medium">Observed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.holdings.map((h) => (
                        <tr key={h.asset} className="border-b border-ink-800/60 last:border-0">
                          <td className="py-2 pr-3 font-medium text-slate-200">{h.asset}</td>
                          <td className="num py-2 pr-3 text-right text-slate-300">{qty(h.quantity)}</td>
                          <td className="num py-2 pr-3 text-right text-slate-200">
                            ${money(h.value, 2)}
                          </td>
                          <td className="py-2 pr-3">
                            <Badge tone={h.data_origin === "actual" ? "info" : "warn"}>
                              {h.data_origin}
                            </Badge>
                          </td>
                          <td className="py-2 text-slate-500">{when(h.observed_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>

            <Panel title="Valuation history" subtitle={`${history?.point_count ?? 0} snapshots`}>
              {!history || history.points.length === 0 ? (
                <Empty
                  icon={<TrendingUp className="h-5 w-5" />}
                  title="No valuation history"
                  body={history?.incomplete_reason || "No performance snapshot has been stored for this period."}
                />
              ) : (
                <div className="space-y-1">
                  {history.points.slice(-24).map((p) => (
                    <div key={p.at} className="flex items-center gap-2">
                      <span className="num w-24 shrink-0 text-2xs text-slate-500">{when(p.at)}</span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-800">
                        <div
                          className="h-full rounded-full bg-info/70"
                          style={{ width: `${Math.max(2, (Number(p.value) / maxPoint) * 100)}%` }}
                        />
                      </div>
                      <span className="num w-20 shrink-0 text-right text-2xs text-slate-300">
                        ${money(p.value, 2)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <Panel
            title="Margin exposure"
            subtitle="Observation only — no borrow, repay or margin-order route exists"
          >
            {!margin || margin.liabilities.length === 0 ? (
              <Empty
                icon={<Wallet className="h-5 w-5" />}
                title="No margin liabilities observed"
                body={margin?.incomplete_reason || "No margin liability snapshot has been recorded."}
              />
            ) : (
              <>
                <div className="mb-3 grid gap-3 sm:grid-cols-3">
                  <Stat
                    label="Outstanding liability"
                    value={`$${money(margin.total_liability_usdt, 2)}`}
                    tone="text-danger"
                  />
                  <Stat
                    label="Interest accrued"
                    value={`$${money(margin.total_interest_accrued, 2)}`}
                    tone="text-warn"
                  />
                  <Stat label="Assets borrowed" value={margin.liabilities.length} />
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ink-700/60 text-left text-2xs uppercase tracking-wide text-slate-500">
                        <th className="pb-2 pr-3 font-medium">Asset</th>
                        <th className="pb-2 pr-3 text-right font-medium">Borrowed</th>
                        <th className="pb-2 pr-3 text-right font-medium">Interest</th>
                        <th className="pb-2 pr-3 text-right font-medium">Liability</th>
                        <th className="pb-2 font-medium">Observed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {margin.liabilities.map((l) => (
                        <tr key={l.asset} className="border-b border-ink-800/60 last:border-0">
                          <td className="py-2 pr-3 font-medium text-slate-200">{l.asset}</td>
                          <td className="num py-2 pr-3 text-right text-slate-300">
                            {qty(l.borrowed_quantity)}
                          </td>
                          <td className="num py-2 pr-3 text-right text-warn">
                            {qty(l.interest_accrued)}
                          </td>
                          <td className="num py-2 pr-3 text-right text-danger">
                            ${money(l.liability_value_usdt, 2)}
                          </td>
                          <td className="py-2 text-slate-500">{when(l.observed_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="mt-3 text-2xs leading-relaxed text-slate-600">{margin.note}</p>
              </>
            )}
          </Panel>
        </>
      )}
    </Shell>
  );
}
