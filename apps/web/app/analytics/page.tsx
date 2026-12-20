"use client";

import { BarChart3 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader, Shell } from "@/components/shell";
import { Empty, ErrorState, Loading, Panel, SimulatedNote, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { money, pct, php, tone, when } from "@/lib/format";
import type { Analytics } from "@/lib/types";

function EquityChart({ points }: { points: { equity: string }[] }) {
  if (points.length < 2)
    return (
      <div className="flex h-40 items-center justify-center text-2xs text-slate-600">
        Not enough history yet — the scheduler records a snapshot every few minutes.
      </div>
    );
  const vals = points.map((p) => Number(p.equity));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const w = 800;
  const h = 160;
  const pts = vals
    .map((v, i) => `${(i / (vals.length - 1)) * w},${h - ((v - min) / span) * h}`)
    .join(" ");
  const up = vals[vals.length - 1] >= vals[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-40 w-full" preserveAspectRatio="none">
      <defs>
        <linearGradient id="eq" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={up ? "#4ade80" : "#f87171"} stopOpacity="0.25" />
          <stop offset="100%" stopColor={up ? "#4ade80" : "#f87171"} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={`0,${h} ${pts} ${w},${h}`} fill="url(#eq)" />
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

export default function AnalyticsPage() {
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setData(await api.analytics());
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

  const m = data?.metrics ?? {};

  return (
    <Shell>
      <PageHeader
        title="Performance Analytics"
        description="Returns, drawdown and risk-adjusted metrics computed from the simulated equity curve. Nothing here reflects real money."
      />

      {loading ? (
        <Panel>
          <Loading label="Computing analytics" />
        </Panel>
      ) : error && !data ? (
        <Panel>
          <ErrorState message={error} onRetry={() => void load()} />
        </Panel>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat
              label="Total return"
              value={pct(m.total_return_pct as string)}
              tone={tone((m.total_return_pct as string) ?? 0)}
              hint={`${money(m.equity as string, 2)} USDT equity`}
            />
            <Stat
              label="Max drawdown"
              value={pct(m.max_drawdown_pct as string)}
              tone="text-warn"
              hint="peak to trough, simulated"
            />
            <Stat
              label="Sharpe ratio"
              value={m.sharpe_ratio !== undefined ? Number(m.sharpe_ratio).toFixed(2) : "—"}
              hint="annualised, risk-free 0%"
            />
            <Stat
              label="Win rate"
              value={pct(m.win_rate_pct as string)}
              hint={`${m.trade_count ?? 0} closed trades`}
            />
          </div>

          <Panel
            title="Equity curve"
            subtitle={
              data?.period_start
                ? `${when(data.period_start)} → ${when(data.period_end)}`
                : "Recorded by the scheduler"
            }
          >
            <EquityChart points={data?.equity_curve ?? []} />
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Allocation" subtitle="Share of simulated equity by market">
              {!data?.allocation.length ? (
                <Empty
                  icon={<BarChart3 className="h-6 w-6" />}
                  title="No allocation to show"
                  body="The account holds no positions, so 100% of equity is in cash."
                />
              ) : (
                <div className="space-y-2.5">
                  {data.allocation.map((a) => (
                    <div key={a.symbol}>
                      <div className="mb-1 flex justify-between text-2xs">
                        <span className="text-slate-300">{a.symbol.replace("USDT", "/USDT")}</span>
                        <span className="num text-slate-500">
                          {money(a.value, 2)} · {Number(a.weight_pct).toFixed(1)}%
                        </span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-ink-800">
                        <div
                          className="h-full rounded-full bg-accent/70"
                          style={{ width: `${Math.min(100, Number(a.weight_pct))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel title="Metric detail" subtitle="Every figure is derived from the simulated ledger">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                {Object.entries(m).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 border-b border-ink-800/60 pb-1.5">
                    <dt className="truncate text-slate-600">{k.replace(/_/g, " ")}</dt>
                    <dd className="num shrink-0 text-slate-300">
                      {typeof v === "number" ? v.toFixed(3) : String(v)}
                    </dd>
                  </div>
                ))}
              </dl>
              {data && (
                <p className="mt-3 text-2xs text-slate-600">
                  Equity in PHP: {php(m.equity_php as string)} at the recorded FX rate.
                </p>
              )}
            </Panel>
          </div>

          <SimulatedNote />
        </div>
      )}
    </Shell>
  );
}
