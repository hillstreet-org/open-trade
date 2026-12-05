"use client";

import { ArrowDownUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Panel } from "@/components/ui";
import { api } from "@/lib/api";
import { money, qty } from "@/lib/format";
import type { CostPreview, Portfolio } from "@/lib/types";

export function MarketSwap({ symbols }: { symbols: string[] }) {
  const pairs = symbols.filter((symbol) => symbol.endsWith("USDT") && symbol.length > 4);
  const [selected, setSelected] = useState("BTCUSDT");
  const symbol = pairs.includes(selected) ? selected : pairs[0];
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [amount, setAmount] = useState("");
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [quote, setQuote] = useState<{ key: string; preview?: CostPreview; error?: string }>();
  const [result, setResult] = useState<{ message: string; error?: boolean }>();
  const [busy, setBusy] = useState(false);
  const base = symbol?.slice(0, -4);
  const from = side === "buy" ? "USDT" : base;
  const to = side === "buy" ? base : "USDT";
  const balance = side === "buy" ? portfolio?.cash : portfolio?.positions.find((p) => p.symbol === symbol)?.quantity ?? "0";
  const key = JSON.stringify([symbol, side, amount, portfolio?.as_of]);
  const currentQuote = quote?.key === key ? quote : undefined;
  const preview = currentQuote?.preview;

  useEffect(() => {
    let active = true;
    api.portfolio().then((value) => {
      if (active) setPortfolio(value);
    }).catch((error) => {
      if (active) setResult({ message: error.message, error: true });
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!symbol || !Number.isFinite(Number(amount)) || Number(amount) <= 0) return;
    let active = true;
    const timer = window.setTimeout(() => {
      const input = side === "buy" ? { quote_budget: amount } : { quantity: amount };
      api.costPreview({ symbol, side, ...input }).then((value) => {
        if (active) setQuote({ key, preview: value });
      }).catch((error) => {
        if (active) setQuote({ key, error: error.message });
      });
    }, 300);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [amount, key, side, symbol]);

  async function swap(event: React.FormEvent) {
    event.preventDefault();
    if (!symbol || !preview || busy) return;
    setBusy(true);
    setResult(undefined);
    try {
      const input = side === "buy" ? { quote_budget: amount } : { quantity: amount };
      const order = await api.placeOrder({ symbol, side, ...input });
      setResult(order.status === "filled"
        ? { message: `Swapped ${qty(order.filled_quantity)} ${base} at ${money(order.average_fill_price, 2)} USDT per ${base}.` }
        : { message: order.reject_reason ?? `Order ${order.status}`, error: true });
      setAmount("");
      setPortfolio(await api.portfolio());
    } catch (error) {
      setResult({ message: error instanceof Error ? error.message : String(error), error: true });
    } finally {
      setBusy(false);
    }
  }

  if (!symbol) return null;

  return (
    <Panel title="Coin marketplace" subtitle="Swap simulated balances using the current market price.">
      <form className="space-y-3" onSubmit={swap}>
        <div className="grid items-end gap-3 sm:grid-cols-[1fr_auto_1fr]">
          <label className="block">
            <span className="label mb-1 block">Pair</span>
            <select className="input" value={symbol} disabled={busy} onChange={(event) => {
              setSelected(event.target.value);
              setAmount("");
            }}>
              {pairs.map((pair) => <option key={pair} value={pair}>{pair.slice(0, -4)}/USDT</option>)}
            </select>
          </label>
          <button className="btn" type="button" disabled={busy} onClick={() => {
            setSide(side === "buy" ? "sell" : "buy");
            setAmount("");
          }}>
            <ArrowDownUp className="h-4 w-4" /> Reverse direction
          </button>
          <label className="block">
            <span className="label mb-1 block">From {from} to {to}</span>
            <input className="input num" type="number" min={side === "buy" ? "0.01" : "0.00000001"}
              step={side === "buy" ? "0.01" : "0.00000001"} value={amount} disabled={busy}
              onChange={(event) => setAmount(event.target.value)} required />
          </label>
        </div>
        {portfolio && <p className="text-xs text-slate-400">Available {side === "buy" ? money(balance, 2) : qty(balance)} {from}</p>}
        {preview && (
          <p className="text-xs text-slate-300" aria-live="polite">
            Estimated receipt {side === "buy" ? qty(preview.quantity) : money(Number(preview.notional) - Number(preview.fee), 2)} {to}
            {" · "} Fee {money(preview.fee, 2)} USDT
          </p>
        )}
        {currentQuote?.error && <p role="alert" className="text-xs text-danger">{currentQuote.error}</p>}
        {result && <p role="status" className={result.error ? "text-xs text-danger" : "text-xs text-accent"}>{result.message}</p>}
        <button className="btn btn-primary" type="submit" disabled={busy || !preview || !portfolio || Number(amount) > Number(balance)}>
          {busy ? "Swapping…" : `Swap ${from} to ${to}`}
        </button>
      </form>
    </Panel>
  );
}
