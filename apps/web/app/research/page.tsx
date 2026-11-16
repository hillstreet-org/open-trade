"use client";

import { FlaskConical, Play, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Badge, Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, pct, tone, when } from "@/lib/format";
import type { Backtest, Strategy } from "@/lib/types";

const KINDS = [
  { key: "sma_crossover", label: "SMA crossover", params: { fast: 10, slow: 30 } },
  { key: "momentum", label: "Momentum", params: { lookback: 24, threshold: 0.02 } },
  { key: "buy_and_hold", label: "Buy & hold", params: {} },
];

function Curve({ points }: { points: { equity: string }[] }) {
  if (points.length < 2) return <div className="h-24" />;
  const vals = points.map((p) => Number(p.equity));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const w = 600;
  const h = 96;
  const pts = vals
    .map((v, i) => `${(i / (vals.length - 1)) * w},${h - ((v - min) / span) * h}`)
    .join(" ");
  const up = vals[vals.length - 1] >= vals[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-24 w-full" preserveAspectRatio="none">
      <polyline
        points={pts}
        fill="none"
        stroke={up ? "#4ade80" : "#f87171"}
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export default function ResearchPage() {
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [backtests, setBacktests] = useState<Backtest[]>([]);
  const [selected, setSelected] = useState<Backtest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval, setInterval] = useState("1h");
  const [kind, setKind] = useState("sma_crossover");
  const [bars, setBars] = useState(500);
  const [name, setName] = useState("");

  const load = useCallback(async () => {
    try {
      const [s, b] = await Promise.all([api.strategies(), api.backtests(20)]);
      setStrategies(s);
      setBacktests(b);
      setSelected((prev) => prev ?? b[0] ?? null);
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

  async function runBacktest() {
    setBusy(true);
    setError(null);
    try {
      const params = KINDS.find((k) => k.key === kind)?.params ?? {};
      const result = await api.backtest({ symbol, interval, kind, params, bars });
      setSelected(result);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveStrategy() {
    if (!name.trim()) return;
    setBusy(true);
    try {
      await api.createStrategy({
        name: name.trim(),
        kind,
        params: KINDS.find((k) => k.key === kind)?.params ?? {},
        symbols: [symbol],
        interval,
      });
      setName("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const m = selected?.metrics ?? {};

  return (
    <Shell>
      <PageHeader
        title="Strategy Research"
        description="Deterministic backtests over real historical candles. Same inputs always produce byte-identical output, and a series that fails the data-quality gate is refused."
      />

      {loading ? (
        <Panel>
          <Loading label="Loading research workspace" />
        </Panel>
      ) : (
        <div className="space-y-4">
          {error && (
            <div className="rounded-xl border border-danger/30 bg-danger/5 px-4 py-2.5 text-xs text-danger">
              {error}
            </div>
          )}

          <Panel title="Run a backtest" subtitle="Fees and slippage are applied to every simulated fill">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div>
                <label className="label mb-1 block">Market</label>
                <select className="input" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
                  <option value="BTCUSDT">BTC/USDT</option>
                  <option value="ETHUSDT">ETH/USDT</option>
                  <option value="SOLUSDT">SOL/USDT</option>
                </select>
              </div>
              <div>
                <label className="label mb-1 block">Interval</label>
                <select className="input" value={interval} onChange={(e) => setInterval(e.target.value)}>
                  {["15m", "1h", "4h", "1d"].map((i) => (
                    <option key={i} value={i}>
                      {i}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label mb-1 block">Strategy</label>
                <select className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
                  {KINDS.map((k) => (
                    <option key={k.key} value={k.key}>
                      {k.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label mb-1 block">Bars</label>
                <input
                  className="input num"
                  type="number"
                  min={50}
                  max={1000}
                  value={bars}
                  onChange={(e) => setBars(Number(e.target.value))}
                />
              </div>
              <div className="flex items-end">
                <button className="btn btn-primary w-full" disabled={busy} onClick={() => void runBacktest()}>
                  <Play className="h-3.5 w-3.5" /> {busy ? "Running…" : "Run"}
                </button>
              </div>
            </div>
          </Panel>

          {selected ? (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Stat
                  label="Final equity"
                  value={`${money(selected.final_equity, 2)} USDT`}
                  hint={`from ${money(selected.initial_capital, 2)} USDT`}
                />
                <Stat
                  label="Total return"
                  value={pct(m.total_return_pct as string)}
                  tone={tone((m.total_return_pct as string) ?? 0)}
                  hint={`${selected.bars_processed} bars`}
                />
                <Stat
                  label="Max drawdown"
                  value={pct(m.max_drawdown_pct as string)}
                  tone="text-warn"
                  hint="peak to trough"
                />
                <Stat
                  label="Sharpe"
                  value={m.sharpe_ratio !== undefined ? Number(m.sharpe_ratio).toFixed(2) : "—"}
                  hint={`${m.trade_count ?? 0} trades · win rate ${pct(m.win_rate_pct as string)}`}
                />
              </div>

              <Panel
                title="Equity curve"
                subtitle={`${selected.symbol} · ${selected.interval} · ${when(selected.created_at)}`}
                actions={<Badge tone={selected.status === "completed" ? "good" : "bad"}>{selected.status}</Badge>}
              >
                <Curve points={selected.equity_curve} />
                <div className="mt-3 grid grid-cols-2 gap-3 border-t border-ink-700/60 pt-3 text-2xs sm:grid-cols-4">
                  {Object.entries(m)
                    .filter(([k]) => !["total_return_pct", "max_drawdown_pct", "sharpe_ratio", "win_rate_pct", "trade_count"].includes(k))
                    .slice(0, 8)
                    .map(([k, v]) => (
                      <div key={k}>
                        <p className="text-slate-600">{k.replace(/_/g, " ")}</p>
                        <p className="num text-slate-300">
                          {typeof v === "number" ? v.toFixed(3) : String(v)}
                        </p>
                      </div>
                    ))}
                </div>
              </Panel>
            </>
          ) : (
            <Panel>
              <Empty
                icon={<FlaskConical className="h-6 w-6" />}
                title="No backtest selected"
                body="Run a backtest above to see its equity curve, drawdown and trade statistics. Results are stored so you can compare runs."
              />
            </Panel>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Saved strategies" subtitle="Reusable parameter sets">
              <div className="mb-3 flex gap-2">
                <input
                  className="input"
                  placeholder="Strategy name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
                <button className="btn shrink-0" disabled={busy || !name.trim()} onClick={() => void saveStrategy()}>
                  Save
                </button>
              </div>
              {strategies.length === 0 ? (
                <Empty title="No saved strategies" body="Save the current configuration to reuse it in later backtests." />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {strategies.map((s) => (
                    <li key={s.id} className="flex items-center justify-between gap-2 py-2 first:pt-0 last:pb-0">
                      <div className="min-w-0">
                        <p className="truncate text-xs font-medium text-slate-200">{s.name}</p>
                        <p className="text-2xs text-slate-600">
                          {s.kind} · {s.interval} · {s.symbols.join(", ") || "any"}
                        </p>
                      </div>
                      <button
                        className="rounded p-1 text-slate-600 hover:text-danger"
                        onClick={async () => {
                          await api.deleteStrategy(s.id);
                          await load();
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <Panel title="Recent runs" subtitle="Click to inspect">
              {backtests.length === 0 ? (
                <Empty title="No runs yet" body="Backtest results appear here with their metrics and data-quality verdict." />
              ) : (
                <ul className="divide-y divide-ink-800/60">
                  {backtests.map((b) => (
                    <li key={b.id}>
                      <button
                        onClick={() => setSelected(b)}
                        className={`flex w-full items-center justify-between gap-2 py-2 text-left first:pt-0 last:pb-0 ${
                          selected?.id === b.id ? "text-accent" : "text-slate-300"
                        }`}
                      >
                        <span className="min-w-0">
                          <span className="block truncate text-xs font-medium">
                            {b.symbol} · {b.interval}
                          </span>
                          <span className="block text-2xs text-slate-600">{when(b.created_at)}</span>
                        </span>
                        <span className="num shrink-0 text-xs">{pct(b.metrics.total_return_pct as string)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
