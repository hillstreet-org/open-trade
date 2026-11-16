"use client";

import { RefreshCw, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, money, pct, php, qty, tone, when } from "@/lib/format";
import type { LedgerEntry, Portfolio } from "@/lib/types";

export default function PortfolioPage() {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [p, l] = await Promise.all([api.portfolio(), api.ledger(100)]);
      setPortfolio(p);
      setLedger(l);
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

  async function reset() {
    if (!window.confirm("Reset the simulated portfolio back to its initial virtual capital? This clears positions and orders."))
      return;
    setBusy(true);
    try {
      setPortfolio(await api.resetPortfolio());
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const totalWeight = portfolio?.positions.reduce((s, p) => s + Number(p.quantity) * Number(p.last_mark), 0) ?? 0;

  return (
    <Shell>
      <PageHeader
        title="Virtual Portfolio"
        description="A simulated account funded with ₱500 of virtual capital, converted to USDT at a recorded FX rate. Every line in the ledger is simulated."
        actions={
          <>
            <button className="btn" onClick={() => void load()}>
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
            <button className="btn btn-danger" disabled={busy} onClick={() => void reset()}>
              <RotateCcw className="h-3.5 w-3.5" /> Reset
            </button>
          </>
        }
      />

      {loading ? (
        <Panel>
          <Loading label="Loading portfolio" />
        </Panel>
      ) : error && !portfolio ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Equity (PHP)"
              value={php(portfolio?.equity_php)}
              hint={`${money(portfolio?.equity, 2)} USDT`}
            />
            <Stat
              label="Total return"
              value={pct(portfolio?.total_return_pct)}
              tone={tone(portfolio?.total_return_pct ?? 0)}
              hint={`from ${php(portfolio?.initial_capital_php)}`}
            />
            <Stat label="Cash" value={`${money(portfolio?.cash, 2)} USDT`} hint="available to trade" />
            <Stat
              label="Positions value"
              value={`${money(portfolio?.positions_value, 2)} USDT`}
              hint={`${portfolio?.positions.length ?? 0} open`}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Account" subtitle="Simulated paper account" className="lg:col-span-1">
              <dl className="space-y-2 text-xs">
                {[
                  ["Account", portfolio?.name ?? "—"],
                  ["Account ID", portfolio?.account_id ?? "—"],
                  ["Base currency", portfolio?.base_currency ?? "—"],
                  ["Display currency", portfolio?.display_currency ?? "—"],
                  ["Initial capital", `${money(portfolio?.initial_capital, 2)} USDT`],
                  ["Initial capital (PHP)", php(portfolio?.initial_capital_php)],
                  ["Realized P&L", `${money(portfolio?.realized_pnl, 2)} USDT`],
                  ["Unrealized P&L", `${money(portfolio?.unrealized_pnl, 2)} USDT`],
                  ["Fees paid", `${money(portfolio?.fees_paid, 4)} USDT`],
                ].map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3 border-b border-ink-800/60 pb-1.5 last:border-0">
                    <dt className="text-slate-600">{k}</dt>
                    <dd className="num truncate text-right text-slate-300">{v}</dd>
                  </div>
                ))}
              </dl>
              <div className="mt-3 rounded-lg bg-ink-850 px-3 py-2">
                <p className="label">FX used</p>
                <p className="num mt-1 text-sm text-slate-200">₱{money(portfolio?.fx_rate, 2)} / USDT</p>
                <p className="mt-0.5 text-2xs text-slate-600">
                  observed {ago(portfolio?.fx_observed_at)} · {portfolio?.fx_is_live ? "live" : "indicative"}
                </p>
              </div>
            </Panel>

            <Panel title="Holdings" subtitle="Marked to the latest available price" className="lg:col-span-2">
              {!portfolio?.positions.length ? (
                <Empty
                  title="No holdings"
                  body="The simulated account is fully in cash. Open a position from Paper Trading to see it here."
                />
              ) : (
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-ink-700/60">
                      <th className="th">Market</th>
                      <th className="th">Qty</th>
                      <th className="th">Avg cost</th>
                      <th className="th">Mark</th>
                      <th className="th">Value</th>
                      <th className="th">Weight</th>
                      <th className="th">Unrealized</th>
                    </tr>
                  </thead>
                  <tbody>
                    {portfolio.positions.map((p) => {
                      const value = Number(p.quantity) * Number(p.last_mark);
                      const pnl = (Number(p.last_mark) - Number(p.average_cost)) * Number(p.quantity);
                      return (
                        <tr key={p.symbol} className="border-b border-ink-800/60 last:border-0">
                          <td className="td font-medium text-slate-200">{p.symbol.replace("USDT", "/USDT")}</td>
                          <td className="td num">{qty(p.quantity)}</td>
                          <td className="td num">{money(p.average_cost, 2)}</td>
                          <td className="td num">{money(p.last_mark, 2)}</td>
                          <td className="td num">{money(value, 2)}</td>
                          <td className="td num text-slate-500">
                            {totalWeight > 0 ? `${((value / totalWeight) * 100).toFixed(1)}%` : "—"}
                          </td>
                          <td className={`td num ${tone(pnl)}`}>{money(pnl, 2)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>

          <Panel title="Ledger" subtitle="Append-only record of every simulated cash movement">
            {ledger.length === 0 ? (
              <Empty title="Ledger is empty" body="The opening deposit and every subsequent fill, fee and P&L booking appear here." />
            ) : (
              <div className="max-h-96 overflow-y-auto">
                <table className="w-full">
                  <thead className="sticky top-0 bg-ink-900">
                    <tr className="border-b border-ink-700/60">
                      <th className="th">#</th>
                      <th className="th">Time</th>
                      <th className="th">Type</th>
                      <th className="th">Amount</th>
                      <th className="th">Balance</th>
                      <th className="th">Memo</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ledger.map((e) => (
                      <tr key={e.seq} className="border-b border-ink-800/60 last:border-0">
                        <td className="td num text-slate-600">{e.seq}</td>
                        <td className="td text-2xs text-slate-500">{when(e.created_at)}</td>
                        <td className="td">
                          <Badge
                            tone={
                              e.entry_type === "deposit"
                                ? "info"
                                : e.entry_type === "fee"
                                  ? "warn"
                                  : e.entry_type === "realized_pnl"
                                    ? "good"
                                    : "neutral"
                            }
                          >
                            {e.entry_type.replace(/_/g, " ")}
                          </Badge>
                        </td>
                        <td className={`td num ${tone(e.amount)}`}>{money(e.amount, 4)}</td>
                        <td className="td num text-slate-400">{money(e.balance_after, 2)}</td>
                        <td className="td text-2xs text-slate-500">{e.memo || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
