"use client";

import { ArrowDownRight, ArrowUpRight, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, php, qty, tone, when } from "@/lib/format";
import type { CostPreview, Fill, Order, Portfolio } from "@/lib/types";

const SYMBOLS = [
  "BTCUSDT",
  "ETHUSDT",
  "SOLUSDT",
  "BNBUSDT",
  "XRPUSDT",
  "DOGEUSDT",
  "ADAUSDT",
  "LINKUSDT",
  "AVAXUSDT",
  "LTCUSDT",
  "DOTUSDT",
];

const SWAP_ASSETS = ["USDT", "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "LINK", "AVAX", "LTC", "DOT"];

export default function TradePage() {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [fills, setFills] = useState<Fill[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [symbol, setSymbol] = useState("BTCUSDT");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [quantity, setQuantity] = useState("");
  const [preview, setPreview] = useState<CostPreview | null>(null);

  const [swapFrom, setSwapFrom] = useState("BTC");
  const [swapTo, setSwapTo] = useState("USDT");
  const [swapAmount, setSwapAmount] = useState("");

  const load = useCallback(async () => {
    try {
      const [p, o, f] = await Promise.all([api.portfolio(), api.orders(30), api.fills(30)]);
      setPortfolio(p);
      setOrders(o);
      setFills(f);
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

  useEffect(() => {
    const q = Number(quantity);
    if (!q || q <= 0) {
      setPreview(null);
      return;
    }
    const id = window.setTimeout(() => {
      api
        .costPreview({ symbol, side, quantity })
        .then(setPreview)
        .catch(() => setPreview(null));
    }, 350);
    return () => window.clearTimeout(id);
  }, [symbol, side, quantity]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const order = await api.placeOrder({ symbol, side, quantity, order_type: "market" });
      setNotice(
        order.status === "filled"
          ? `Simulated ${side} filled at ${money(order.average_fill_price, 2)} USDT (fee ${money(order.fee_paid, 4)}).`
          : `Order ${order.status}${order.reject_reason ? `: ${order.reject_reason}` : ""}`,
      );
      setQuantity("");
      setPreview(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const held = portfolio?.positions.find((p) => p.symbol === symbol);

  return (
    <Shell>
      <PageHeader
        title="Paper Trading"
        description="Place simulated market orders against live public prices. Fees and slippage are applied exactly as the engine would in a backtest."
        actions={
          <button className="btn" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        }
      />

      {loading ? (
        <Panel>
          <Loading label="Loading trading desk" />
        </Panel>
      ) : error && !portfolio ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Simulated equity" value={`${money(portfolio?.equity, 2)} USDT`} hint={php(portfolio?.equity_php)} />
            <Stat label="Cash available" value={`${money(portfolio?.cash, 2)} USDT`} hint="settled, simulated" />
            <Stat
              label="Unrealized P&L"
              value={`${money(portfolio?.unrealized_pnl, 2)}`}
              tone={tone(portfolio?.unrealized_pnl ?? 0)}
              hint="mark-to-market"
            />
            <Stat label="Fees paid" value={`${money(portfolio?.fees_paid, 4)}`} hint="cumulative, simulated" />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="New simulated order" className="lg:col-span-1">
              <form onSubmit={submit} className="space-y-3">
                <div>
                  <label className="label mb-1 block">Market</label>
                  <select className="input" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
                    {SYMBOLS.map((s) => (
                      <option key={s} value={s}>
                        {s.replace("USDT", "/USDT")}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  {(["buy", "sell"] as const).map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setSide(s)}
                      className={`flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium capitalize transition ${
                        side === s
                          ? s === "buy"
                            ? "border-accent/50 bg-accent/10 text-accent"
                            : "border-danger/50 bg-danger/10 text-danger"
                          : "border-ink-700 text-slate-400"
                      }`}
                    >
                      {s === "buy" ? <ArrowUpRight className="h-3.5 w-3.5" /> : <ArrowDownRight className="h-3.5 w-3.5" />}
                      {s}
                    </button>
                  ))}
                </div>

                <div>
                  <label className="label mb-1 block">Quantity (base asset)</label>
                  <input
                    className="input num"
                    type="number"
                    step="0.00000001"
                    min="0"
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                    placeholder="0.00000000"
                  />
                  {held && Number(held.quantity) > 0 && (
                    <button
                      type="button"
                      className="mt-1 text-2xs text-accent hover:underline"
                      onClick={() => setQuantity(held.quantity)}
                    >
                      Sell all {qty(held.quantity)} held
                    </button>
                  )}
                </div>

                {preview && (
                  <dl className="space-y-1 rounded-lg bg-ink-850 px-3 py-2 text-2xs">
                    <div className="flex justify-between">
                      <dt className="text-slate-600">Reference price</dt>
                      <dd className="num text-slate-300">{money(preview.reference_price, 2)}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-600">Simulated fill</dt>
                      <dd className="num text-slate-300">{money(preview.fill_price, 2)}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-600">Slippage</dt>
                      <dd className="num text-warn">{money(preview.slippage_total, 4)}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-600">Fee</dt>
                      <dd className="num text-warn">{money(preview.fee, 4)}</dd>
                    </div>
                    <div className="flex justify-between border-t border-ink-700/60 pt-1">
                      <dt className="text-slate-500">Notional</dt>
                      <dd className="num font-medium text-slate-200">{money(preview.notional, 2)}</dd>
                    </div>
                  </dl>
                )}

                {notice && (
                  <p className="rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-2xs text-accent">
                    {notice}
                  </p>
                )}
                {error && (
                  <p className="rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-2xs text-danger">
                    {error}
                  </p>
                )}

                <button className="btn btn-primary w-full" disabled={busy || !quantity} type="submit">
                  {busy ? "Submitting…" : `Simulate ${side}`}
                </button>
                <p className="text-2xs leading-relaxed text-slate-600">
                  Orders are matched by the simulation engine against the current public price. No
                  order is sent to any exchange.
                </p>
              </form>
            </Panel>

            <Panel title="Simulated asset swap" subtitle="Atomic paper swap, routed through USDT when needed">
              <form
                className="space-y-3"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!swapAmount || Number(swapAmount) <= 0 || swapFrom === swapTo) return;
                  setBusy(true);
                  setError(null);
                  try {
                    await api.swap({
                      from_asset: swapFrom,
                      to_asset: swapTo,
                      quantity: swapAmount,
                    });
                    setNotice(`Simulated swap ${swapFrom} → ${swapTo} filled.`);
                    setSwapAmount("");
                    await load();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <div className="grid grid-cols-2 gap-3">
                  <label className="space-y-1 text-2xs text-slate-500">
                    From
                    <select className="input w-full" value={swapFrom} onChange={(e) => setSwapFrom(e.target.value)}>
                      {SWAP_ASSETS.map((asset) => <option key={asset} value={asset}>{asset}</option>)}
                    </select>
                  </label>
                  <label className="space-y-1 text-2xs text-slate-500">
                    To
                    <select className="input w-full" value={swapTo} onChange={(e) => setSwapTo(e.target.value)}>
                      {SWAP_ASSETS.map((asset) => <option key={asset} value={asset}>{asset}</option>)}
                    </select>
                  </label>
                </div>
                <label className="block space-y-1 text-2xs text-slate-500">
                  Amount in {swapFrom}
                  <input
                    className="input w-full"
                    type="number"
                    min="0"
                    step="any"
                    value={swapAmount}
                    onChange={(e) => setSwapAmount(e.target.value)}
                    placeholder={swapFrom === "USDT" ? "USDT amount" : `${swapFrom} amount`}
                  />
                </label>
                <button
                  className="btn w-full"
                  type="submit"
                  disabled={busy || !swapAmount || swapFrom === swapTo}
                >
                  {busy ? "Submitting…" : `Simulate ${swapFrom} → ${swapTo}`}
                </button>
                <p className="text-2xs leading-relaxed text-slate-600">
                  BTC↔USDT, BTC↔ETH, BTC↔BNB, BTC↔XRP, other coin↔coin, and coin↔USDT paper swaps.
                  No exchange order or real funds.
                </p>
              </form>
            </Panel>

            <div className="space-y-4 lg:col-span-2">
              <Panel title="Open positions" subtitle="Marked to the latest available price">
                {!portfolio?.positions.length ? (
                  <Empty
                    title="No open positions"
                    body="Your simulated account is fully in cash. Place a buy order to open a position."
                  />
                ) : (
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-ink-700/60">
                        <th className="th">Market</th>
                        <th className="th">Quantity</th>
                        <th className="th">Avg cost</th>
                        <th className="th">Mark</th>
                        <th className="th">Unrealized</th>
                      </tr>
                    </thead>
                    <tbody>
                      {portfolio.positions.map((p) => {
                        const pnl = (Number(p.last_mark) - Number(p.average_cost)) * Number(p.quantity);
                        return (
                          <tr key={p.symbol} className="border-b border-ink-800/60 last:border-0">
                            <td className="td font-medium text-slate-200">{p.symbol.replace("USDT", "/USDT")}</td>
                            <td className="td num">{qty(p.quantity)}</td>
                            <td className="td num">{money(p.average_cost, 2)}</td>
                            <td className="td num">{money(p.last_mark, 2)}</td>
                            <td className={`td num ${tone(pnl)}`}>{money(pnl, 2)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </Panel>

              <Panel title="Recent orders" subtitle="Every order is simulated and audited">
                {orders.length === 0 ? (
                  <Empty title="No orders yet" body="Submitted orders appear here with their fill price, fee and slippage." />
                ) : (
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-ink-700/60">
                        <th className="th">Time</th>
                        <th className="th">Market</th>
                        <th className="th">Side</th>
                        <th className="th">Qty</th>
                        <th className="th">Fill</th>
                        <th className="th">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {orders.map((o) => (
                        <tr key={o.id} className="border-b border-ink-800/60 last:border-0">
                          <td className="td text-2xs text-slate-500">{when(o.created_at)}</td>
                          <td className="td">{o.symbol.replace("USDT", "/USDT")}</td>
                          <td className="td">
                            <Badge tone={o.side === "buy" ? "good" : "bad"}>{o.side}</Badge>
                          </td>
                          <td className="td num">{qty(o.quantity)}</td>
                          <td className="td num">{o.average_fill_price !== "0" ? money(o.average_fill_price, 2) : "—"}</td>
                          <td className="td">
                            <Badge tone={o.status === "filled" ? "good" : o.status === "rejected" ? "bad" : "neutral"}>
                              {o.status}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
            </div>
          </div>

          <Panel title="Recent fills" subtitle="Price, fee and slippage per simulated execution">
            {fills.length === 0 ? (
              <Empty title="No fills yet" body="A fill is recorded each time a simulated order executes." />
            ) : (
              <table className="w-full">
                <thead>
                  <tr className="border-b border-ink-700/60">
                    <th className="th">Time</th>
                    <th className="th">Market</th>
                    <th className="th">Side</th>
                    <th className="th">Qty</th>
                    <th className="th">Price</th>
                    <th className="th">Notional</th>
                    <th className="th">Fee</th>
                    <th className="th">Slippage</th>
                  </tr>
                </thead>
                <tbody>
                  {fills.map((f) => (
                    <tr key={f.id} className="border-b border-ink-800/60 last:border-0">
                      <td className="td text-2xs text-slate-500">{when(f.filled_at)}</td>
                      <td className="td">{f.symbol.replace("USDT", "/USDT")}</td>
                      <td className="td">
                        <Badge tone={f.side === "buy" ? "good" : "bad"}>{f.side}</Badge>
                      </td>
                      <td className="td num">{qty(f.quantity)}</td>
                      <td className="td num">{money(f.price, 2)}</td>
                      <td className="td num">{money(f.notional, 2)}</td>
                      <td className="td num text-warn">{money(f.fee, 4)}</td>
                      <td className="td num text-warn">{money(f.slippage, 4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
